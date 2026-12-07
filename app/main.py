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
_browser_status = {"status": "starting"}


def _on_text(title: str, url: str, text: str) -> None:
    global _buffer_chars
    _buffer.append({"title": title, "url": url, "text": text,
                    "at": time.time()})
    _buffer_chars += len(text)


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
    """Buffer jama ho (>=350 chars) ya 8 sec guzar jayein (>=120 chars)
    to classify karke dashboard ko verdict bhejo."""
    global _buffer, _buffer_chars
    last_flush = time.time()
    while True:
        await asyncio.sleep(0.5)
        now = time.time()
        due = _buffer_chars >= 350 or (_buffer_chars >= 120
                                        and now - last_flush > 8)
        if not due or not _buffer:
            continue
        batch, _buffer = _buffer, []
        _buffer_chars = 0
        last_flush = now
        text = "\n".join(c["text"] for c in batch)
        head = batch[-1]
        result = await asyncio.to_thread(classifier.classify, text)
        _totals["man"] += result["p_man"] * result["chars"]
        _totals["woman"] += result["p_woman"] * result["chars"]
        _totals["chunks"] += 1
        entry = {**result, "title": head["title"], "url": head["url"],
                 "sample": text[:220], "at": now,
                 "session": _session_verdict()}
        _log.appendleft(entry)
        await _broadcast({"type": "verdict", **entry})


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
    watcher = PageWatcher(
        lambda t, u, x: _on_text(t, u, x), start_url=START_URL)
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
    return {"model": {"status": classifier.status,
                      "engine": classifier.engine,
                      "error": classifier.error},
            "browser": _browser_status["status"],
            "session": _session_verdict(),
            "log": list(_log)}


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
