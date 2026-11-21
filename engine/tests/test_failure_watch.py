"""Controllo errori con la fotocamera (services/failure_watch.py)."""

import asyncio

import numpy as np
from fastapi.testclient import TestClient

from app import main
from app.services import failure_watch as F


def test_nms_keeps_best_of_overlapping():
    boxes = np.array([[0, 0, 1, 1], [0.05, 0.05, 1, 1], [2, 2, 3, 3]], np.float32)
    keep = F._nms(boxes, np.array([0.9, 0.5, 0.3]), 0.45)
    assert keep == [0, 2]


def test_watch_alerts_and_pauses_on_sustained_score(monkeypatch):
    monkeypatch.setattr(F, "model_ready", lambda: True)
    scores = iter([0.0, 0.9, 0.9, 0.9, 0.9, 0.9])
    monkeypatch.setattr(F, "detect", lambda jpeg: [(next(scores, 0.9), (0, 0, 1, 1))])
    states = ["printing"] * 6 + ["idle"]
    paused = []

    async def status():
        return {"state": states.pop(0) if states else "idle"}

    async def snap(cam):
        return b"jpeg"

    async def pause():
        paused.append(1)

    async def run():
        w = F.start("u1", 0.01, True, status, snap, pause)
        await w.task
        return w

    w = asyncio.run(run())
    assert w.checks >= 5 and w.alert_at is not None
    assert paused                      # punteggio medio oltre la soglia di pausa


def test_single_bad_frame_does_not_alarm(monkeypatch):
    monkeypatch.setattr(F, "model_ready", lambda: True)
    scores = iter([0.0, 0.0, 0.0, 0.8, 0.0, 0.0])
    monkeypatch.setattr(F, "detect", lambda jpeg: [(next(scores, 0.0), (0, 0, 1, 1))])
    states = ["printing"] * 6 + ["complete"]

    async def status():
        return {"state": states.pop(0) if states else "complete"}

    async def snap(cam):
        return b"jpeg"

    async def pause():
        raise AssertionError("non deve mettere in pausa")

    async def run():
        w = F.start("a1", 0.01, True, status, snap, pause)
        await w.task
        return w

    assert asyncio.run(run()).alert_at is None


def test_api_requires_model(monkeypatch):
    monkeypatch.setattr(F, "model_ready", lambda: False)
    with TestClient(main.app) as c:
        r = c.get("/api/printers/snapmaker_u1/watch")
        assert r.status_code == 200 and r.json()["model"]["ready"] is False
