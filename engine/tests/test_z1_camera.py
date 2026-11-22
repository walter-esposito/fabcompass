"""Telecamera integrata della Makera Z1 (2026-11-22): WebSocket :82/ws_video,
'start_stream' -> fotogrammi JPEG. Qui con un finto server locale."""

import asyncio

import pytest
import websockets
from fastapi.testclient import TestClient

from app.main import app
from app.services.cnc import z1_camera

JPG = b"\xff\xd8\xff\xe0" + b"x" * 100 + b"\xff\xd9"


def _serve(started: list):
    async def handler(ws):
        msg = await ws.recv()
        started.append(msg)
        for i in range(50):
            await ws.send(JPG + bytes([i]))
            await asyncio.sleep(0.02)

    return handler


def test_url():
    assert z1_camera.camera_url("192.168.1.49") == "ws://192.168.1.49:82/ws_video"


def test_snapshot_e_mjpeg(monkeypatch):
    started: list = []

    async def main():
        async with websockets.serve(_serve(started), "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setattr(z1_camera, "camera_url", lambda host: f"ws://127.0.0.1:{port}")
            z1_camera._FEEDS.clear()
            jpg = await z1_camera.snapshot("finta")
            assert jpg.startswith(b"\xff\xd8") and started == ["start_stream"]
            parts = []
            gen = z1_camera.mjpeg("finta", fps=25)
            async for part in gen:
                parts.append(part)
                if len(parts) == 2:
                    break
            await gen.aclose()
            assert parts[0].startswith(b"--frame\r\nContent-Type: image/jpeg") and parts[0] != parts[1]
            # un solo collegamento condiviso: snapshot e video non ne aprono un secondo
            assert started == ["start_stream"]
            z1_camera._FEEDS["finta"]._close()

    asyncio.run(main())


def test_telecamera_spenta(monkeypatch):
    monkeypatch.setattr(z1_camera, "camera_url", lambda host: "ws://127.0.0.1:9")
    monkeypatch.setattr(z1_camera, "FIRST_FRAME_S", 1.0)
    z1_camera._FEEDS.clear()

    async def main():
        with pytest.raises(z1_camera.CameraError):
            await z1_camera.snapshot("spenta")
        z1_camera._FEEDS["spenta"]._close()

    asyncio.run(main())


def test_endpoint_solo_makera_collegata():
    c = TestClient(app)
    assert c.get("/api/cnc/machines/genmitsu_3018_rex/camera/snapshot").status_code == 422
    # Z1 senza IP salvato (connessioni isolate nei test) -> 409
    r = c.get("/api/cnc/machines/makera_z1pro/camera/snapshot")
    assert r.status_code == 409
