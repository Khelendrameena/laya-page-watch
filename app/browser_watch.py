"""Chromium watcher — Playwright se ek real Chromium window khulta hai.
User jo bhi page khole, uska text real-time nikalta hai:

1. Har page me ek MutationObserver inject hota hai — page par naya text
   add/update hote hi wo queue me chala jata hai (real-time).
2. Saath me har 1 sec full innerText ka line-diff bhi chalta hai, taaki
   observer se kuch miss ho (page load ka text, SPA quirks) to wo pakda jaye.

Dono streams ek hi callback ko naye text chunks bhejte hain.
"""
from __future__ import annotations

import asyncio
import hashlib
import os

OBSERVER_JS = r"""
() => {
  if (window.__layaWatchInstalled) return;
  window.__layaWatchInstalled = true;
  window.__layaQueue = [];
  const push = (t) => {
    if (!t) return;
    t = t.replace(/\s+/g, ' ').trim();
    if (t.length >= 3) window.__layaQueue.push(t);
    if (window.__layaQueue.length > 500) window.__layaQueue.splice(0, 200);
  };
  const obs = new MutationObserver((muts) => {
    for (const m of muts) {
      if (m.type === 'characterData') push(m.target.textContent);
      for (const n of m.addedNodes || []) {
        if (n.nodeType === 3) push(n.textContent);
        else if (n.nodeType === 1) push(n.innerText || n.textContent);
      }
    }
  });
  const start = () => {
    if (document.body) obs.observe(document.body,
      {subtree: true, childList: true, characterData: true});
  };
  if (document.body) start();
  else document.addEventListener('DOMContentLoaded', start);
  window.__layaDrain = () => {
    const q = window.__layaQueue.slice();
    window.__layaQueue.length = 0;
    return q;
  };
}
"""

MAX_SEEN_PER_PAGE = 4000


class PageWatcher:
    """on_text(page_title, page_url, text) callback par naye chunks."""

    def __init__(self, on_text, start_url: str = "https://www.google.com"):
        self.on_text = on_text
        self.start_url = start_url
        self.browser = None
        self.context = None
        self._seen: dict[str, set[str]] = {}
        self._emitted: set[str] = set()  # dono streams ke duplicate rokne ko
        self.status = "starting"
        self.pages_seen: set[str] = set()
        self.chunks_emitted = 0
        self.last_text_at = None

    async def run(self) -> None:
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            headless = os.environ.get("HEADLESS", "") == "1"
            exe = os.environ.get("CHROMIUM_PATH") or None
            try:
                self.browser = await pw.chromium.launch(
                    headless=headless, executable_path=exe)
            except Exception as exc:
                # WSL me display na mile to headful launch fail hota hai —
                # tab headless me chalao taaki dashboard + test button to
                # kaam karein, aur status me saaf likho ki window nahi khuli.
                if headless:
                    raise
                self.status = (f"headful launch fail ({exc}) — "
                               "headless fallback chalu hai")
                self.browser = await pw.chromium.launch(
                    headless=True, executable_path=exe)
                self.status = ("running-headless: Chromium window nahi khuli "
                               "(display nahi mila) — browsing capture ke liye "
                               "WSLg/display chahiye; test button se classifier "
                               "check kar sakte ho")
            self.context = await self.browser.new_context()
            await self.context.add_init_script(
                f"({OBSERVER_JS})()")
            page = await self.context.new_page()
            await page.goto(self.start_url)
            if self.status == "starting":
                self.status = "running"
            while True:
                if self.browser and not self.browser.is_connected():
                    self.status = "closed"
                    break
                for pg in list(self.context.pages):
                    self.pages_seen.add(pg.url)
                    await self._poll_page(pg)
                await asyncio.sleep(1.0)

    async def _poll_page(self, page) -> None:
        try:
            url = page.url
            title = await page.title()
            # 1) MutationObserver queue (real-time additions)
            try:
                chunks = await page.evaluate("window.__layaDrain && window.__layaDrain()")
            except Exception:
                chunks = None
            if chunks:
                for c in chunks:
                    self._emit(url, title, c)
            # 2) innerText line-diff (jo observer miss kar de)
            try:
                text = await page.evaluate(
                    "document.body ? document.body.innerText : ''")
            except Exception:
                text = ""
            if text:
                seen = self._seen.setdefault(url, set())
                for line in text.split("\n"):
                    line = " ".join(line.split())
                    if len(line) < 12:
                        continue
                    h = hashlib.md5(line.encode()).hexdigest()
                    if h not in seen:
                        seen.add(h)
                        self._emit(url, title, line)
                if len(seen) > MAX_SEEN_PER_PAGE:
                    self._seen[url] = set(list(seen)[-2000:])
        except Exception:
            pass  # page band ho gayi / navigate ho rahi hai — agla poll

    def _emit(self, url: str, title: str, text: str) -> None:
        text = " ".join((text or "").split())
        if len(text) < 3:
            return
        h = hashlib.md5(text.encode()).hexdigest()
        if h in self._emitted:
            return  # observer aur diff dono se aaya — ek hi baar bhejo
        self._emitted.add(h)
        import time as _time
        self.chunks_emitted += 1
        self.last_text_at = _time.time()
        if len(self._emitted) > 4000:
            self._emitted = set(list(self._emitted)[-2000:])
        self.on_text(title or "", url or "", text)
