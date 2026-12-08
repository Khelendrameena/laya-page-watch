"""Laya Page Watch — Chromium kholo, jo page kholo uska text real-time
Laya model se classify hota hai: baat aadmi (MAN) ki ho rahi hai ya
aurat (WOMAN) ki, dono ki (MIXED), ya kisi ki nahi (NEUTRAL).

Dashboard: http://localhost:8400 — live verdict, bars, aur har naye
text chunk ka log. Browser alag Chromium window me khulta hai.

Env:
  LAYA_MOCK=1     asli model ki jagah deterministic fake (plumbing test)
  START_URL=...   browser kis page se khule (default Google)
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from collections import deque

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .browser_watch import PageWatcher
from .classifier import GenderClassifier

STATIC = os.path.join(os.path.dirname(__file__), "static")
START_URL = os.environ.get("START_URL", "https://www.google.com")

app = FastAPI(title="Laya Page Watch")
classifier = GenderClassifier()

_buffer: list[dict] = []          # classify hone ka wait karte chunks
_buffer_chars = 0
_log: deque = deque(maxlen=60)    # dashboard ke liye recent verdicts
_sockets: set[WebSocket] = set()
_totals = {"man": 0.0, "woman": 0.0, "chunks": 0}
_page_latest: dict[str, dict] = {}  # url -> badge ke liye page ka kul verdict
_page_acc: dict[str, dict] = {}     # url -> {man, woman} jama evidence (decay ke saath)
_browser_status = {"status": "starting"}
_watcher = None  # PageWatcher — debug counters ke liye
_stats = {"captured_chars": 0, "chunks_seen": 0, "last_text_at": 0.0,
          "last_text_sample": ""}


def _on_text(title: str, url: str, text: str) -> None:
    global _buffer_chars
    _buffer.append({"title": title, "url": url, "text": text,
                    "at": time.time()})
    _buffer_chars += len(text)
    _stats["captured_chars"] += len(text)
    _stats["chunks_seen"] += 1
    _stats["last_text_at"] = time.time()
    _stats["last_text_sample"] = text[:120]


async def _broadcast(msg: dict) -> None:
    dead = []
    for ws in _sockets:
        try:
            await ws.send_text(json.dumps(msg))
        except Exception:
            dead.append(ws)
    for ws in dead:
        _sockets.discard(ws)


async def _classify_loop() -> None:
    """Buffer jama ho (>=200 chars) ya 5 sec guzar jayein (>=60 chars)
    to classify karke dashboard ko verdict bhejo.
    Threshold chhota rakha hai taaki Google homepage jaise kam-text
    wale page par bhi dashboard khaali na lage — pehle 350/120 tha,
    isliye chhote pages par kuch dikhta hi nahi tha."""
    global _buffer, _buffer_chars
    last_flush = time.time()
    while True:
        await asyncio.sleep(0.5)
        now = time.time()
        due = _buffer_chars >= 200 or (_buffer_chars >= 60
                                        and now - last_flush > 5)
        if not due or not _buffer:
            continue
        batch, _buffer = _buffer, []
        _buffer_chars = 0
        last_flush = now
        text = "\n".join(c["text"] for c in batch)
        head = batch[-1]
        result = await asyncio.to_thread(classifier.classify, text)
        entry = _record_verdict(result, text, head["title"], head["url"], now)
        await _broadcast({"type": "verdict", **entry})


def _record_verdict(result: dict, text: str, title: str, url: str,
                    now: float | None = None) -> dict:
    """Ek classify result ko log + totals me daalo, entry wapas do."""
    now = now or time.time()
    _totals["man"] += result["p_man"] * result["chars"]
    _totals["woman"] += result["p_woman"] * result["chars"]
    _totals["chunks"] += 1
    entry = {**result, "title": title, "url": url,
             "sample": text[:220], "at": now,
             "session": _session_verdict()}
    _log.appendleft(entry)
    if url and not url.startswith("test://"):
        # Badge har batch par ulta-seedha na ho — page ka verdict uske
        # saare batches ke kul evidence se banta hai (purana evidence
        # har batch me 0.75x halka hota hai, taaki nayi baat-cheet
        # dheere-dheere jeet sake).
        acc = _page_acc.setdefault(url, {"man": 0.0, "woman": 0.0})
        acc["man"] = acc["man"] * 0.75 + result["p_man"] * result["chars"]
        acc["woman"] = (acc["woman"] * 0.75
                        + result["p_woman"] * result["chars"])
        tot = acc["man"] + acc["woman"]
        if tot > 0:
            from .classifier import _verdict as _v
            pm, pw = acc["man"] / tot, acc["woman"] / tot
            _page_latest[url] = {"verdict": _v(pm, pw),
                                 "p_man": round(pm, 3),
                                 "p_woman": round(pw, 3)}
    return entry


def _badge_for(url: str) -> dict | None:
    """Page ke overlay badge ke liye usi page ka latest verdict."""
    return _page_latest.get(url)


def _session_verdict() -> dict:
    m, w = _totals["man"], _totals["woman"]
    tot = m + w
    if tot <= 0:
        return {"verdict": "neutral", "p_man": 0.0, "p_woman": 0.0}
    pm, pw = m / tot, w / tot
    from .classifier import _verdict
    return {"verdict": _verdict(pm, pw), "p_man": round(pm, 3),
            "p_woman": round(pw, 3)}


async def _watch_task() -> None:
    global _watcher
    watcher = PageWatcher(
        lambda t, u, x: _on_text(t, u, x), start_url=START_URL,
        badge_for=_badge_for)
    _watcher = watcher
    _browser_status["status"] = "starting"
    try:
        task = asyncio.create_task(watcher.run())
        while not task.done():
            _browser_status["status"] = watcher.status
            await asyncio.sleep(1.0)
        _browser_status["status"] = watcher.status
        if task.exception():
            _browser_status["status"] = f"error: {task.exception()}"
    except Exception as exc:
        _browser_status["status"] = f"error: {type(exc).__name__}: {exc}"


@app.on_event("startup")
async def _startup() -> None:
    asyncio.create_task(_classify_loop())
    asyncio.create_task(_watch_task())


@app.get("/api/status")
def status():
    debug = {
        "captured_chars": _stats["captured_chars"],
        "chunks_seen": _stats["chunks_seen"],
        "queued_chars": _buffer_chars,
        "verdicts": _totals["chunks"],
        "last_text_ago_s": (round(time.time() - _stats["last_text_at"], 1)
                            if _stats["last_text_at"] else None),
        "last_text_sample": _stats["last_text_sample"],
        "pages_seen": len(_watcher.pages_seen) if _watcher else 0,
        "browser_detail": _watcher.status if _watcher else "starting",
    }
    return {"model": {"status": classifier.status,
                      "engine": classifier.engine,
                      "error": classifier.error},
            "browser": _browser_status["status"],
            "session": _session_verdict(),
            "debug": debug,
            "log": list(_log)}


@app.post("/api/test-classify")
async def test_classify(payload: dict):
    """Dashboard ka 'Test karo' button: sample text turant classify karo.
    Isse pata chalta hai classifier theek hai ya browser capture atka hai —
    test verdict de to model theek, browsing par kuch na aaye to capture
    ki taraf dekho (galat Chrome window / khaali page / Chromium na khula)."""
    text = (payload or {}).get("text", "") or ""
    if len(text.strip()) < 10:
        return {"error": "kam se kam 10 characters ka text do"}
    result = await asyncio.to_thread(classifier.classify, text)
    entry = _record_verdict(result, text, "Test (sample text)", "test://")
    await _broadcast({"type": "verdict", **entry})
    return entry


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    _sockets.add(sock)
    await sock.send_text(json.dumps(
        {"type": "init", "log": list(_log), "session": _session_verdict(),
         "model": classifier.status, "browser": _browser_status["status"]}))
    try:
        while True:
            await sock.receive_text()
    except WebSocketDisconnect:
        _sockets.discard(sock)


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


app.mount("/static", StaticFiles(directory=STATIC), name="static")
