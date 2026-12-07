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


def _mp4_frames(path) -> int:
    import av
    with av.open(str(path)) as box:
        st = box.streams.video[0]
        assert st.codec_context.name == "h264" and st.codec_context.pix_fmt == "yuv420p"
        return sum(1 for _f in box.decode(video=0))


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
    path = tl.video_path(vids[0]["name"])
    assert path.suffix == ".mp4" and _mp4_frames(path) == 4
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


def test_immagine_ferma_finche_non_si_clicca():
    """Archivio: si mostra l'ultimo fotogramma fermo, il video parte al clic
    (prima partivano tutti i timelapse insieme)."""
    d = tl._root() / "frames" / "u1_prova"
    d.mkdir(parents=True)
    for i in range(3):
        (d / f"{i:05d}.jpg").write_bytes(_jpeg(i + 1))
    tl.build(d, "u1_prova")
    r = TestClient(main.app).get("/api/timelapse/u1_prova/poster")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(r.content)) as im:
        assert im.size == (160, 120) and im.getpixel((5, 5))[0] in range(85, 96)   # l'ultimo (3*30)
    assert TestClient(main.app).get("/api/timelapse/nessuno/poster").status_code == 404
    assert tl.delete("u1_prova") and not (tl._root() / "u1_prova.jpg").exists()


def test_video_mp4_scaricabile_e_vecchi_webp_convertiti():
    """Il timelapse si scarica come MP4 H.264 (si apre in Windows); i vecchi
    WebP animati diventano MP4 la prima volta che servono."""
    imgs = [Image.new("RGB", (161, 121), (i * 40, 90, 140)) for i in range(5)]   # misure dispari
    root = tl._root()
    root.mkdir(parents=True, exist_ok=True)
    imgs[0].save(root / "u1_vecchio.webp", "WEBP", save_all=True, append_images=imgs[1:], duration=80, loop=0)
    (root / "u1_vecchio.json").write_text('{"name": "u1_vecchio", "frames": 5, "created": "2026-11-23 00:26"}')
    assert [v["name"] for v in tl.videos("u1")] == ["u1_vecchio"]
    with TestClient(main.app) as c:
        poster = c.get("/api/timelapse/u1_vecchio/poster")
        assert poster.status_code == 200
        with Image.open(io.BytesIO(poster.content)) as im:
            assert im.getpixel((5, 5))[0] in range(155, 166)       # l'ultimo fotogramma (4*40)
        r = c.get("/api/timelapse/u1_vecchio?download=1")
        assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
        assert 'filename="u1_vecchio.mp4"' in r.headers["content-disposition"]
        assert r.content[4:8] == b"ftyp"
        part = c.get("/api/timelapse/u1_vecchio", headers={"Range": "bytes=0-99"})
        assert part.status_code == 206 and len(part.content) == 100
    assert not (root / "u1_vecchio.webp").exists() and _mp4_frames(root / "u1_vecchio.mp4") == 5
    assert tl.videos("u1")[0]["name"] == "u1_vecchio"
    assert tl.delete("u1_vecchio") and not list(root.glob("u1_vecchio*"))
