"""Timelapse delle stampe (services/timelapse.py)."""

import asyncio
import io

from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.services import timelapse as tl


def _jpeg(i: int) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (160, 120), (i * 30 % 255, 80, 120)).save(b, "JPEG")
    return b.getvalue()


def test_records_while_printing_then_builds():
    states = ["idle", "printing", "printing", "printing", "paused", "printing", "complete"]
    shots = []

    async def status():
        return {"state": states.pop(0) if states else "complete"}

    async def snap(cam):
        shots.append(cam)
        return _jpeg(len(shots))

    async def run():
        rec = tl.start("u1", 0.01, None, status, snap)
        await rec.task
        return rec

    rec = asyncio.run(run())
    assert rec.state == "finito" and rec.frames == 4      # in pausa nessuna foto
    vids = tl.videos("u1")
    assert len(vids) == 1 and vids[0]["frames"] == 4
    with Image.open(tl.video_path(vids[0]["name"])) as im:
        assert getattr(im, "n_frames", 1) == 4
    assert tl.delete(vids[0]["name"]) and tl.videos("u1") == []


def test_manual_stop_and_unsafe_names():
    async def status():
        return {"state": "printing"}

    async def snap(cam):
        return _jpeg(1)

    async def run():
        rec = tl.start("a1", 0.01, None, status, snap)
        await asyncio.sleep(0.1)
        tl.stop("a1")
        await rec.task
        return rec

    rec = asyncio.run(run())
    assert rec.frames >= 2 and tl.videos("a1")
    assert tl.video_path("../segreti") is None


def test_api_list_and_404():
    with TestClient(main.app) as c:
        r = c.get("/api/printers/snapmaker_u1/timelapse")
        assert r.status_code == 200 and r.json()["recording"] is None
        assert c.get("/api/timelapse/nope").status_code == 404
        assert c.post("/api/printers/snapmaker_u1/timelapse/start", json={"interval": 1}).status_code == 422
