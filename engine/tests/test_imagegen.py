"""Immagini con FLUX.2 klein (2026-11-24, services/imagegen.py, modello
facoltativo "imagegen"). Il programma vero (stable-diffusion.cpp) e i 5 GB di
modello non si usano mai nei test: subprocess.run finto che scrive un PNG."""

import base64
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.services import imagegen as G
from app.services import optional_models as OM
from app.services.fdm import cutout


@pytest.fixture(autouse=True)
def _cartella(tmp_path, monkeypatch):
    monkeypatch.setattr(cutout, "MODELS_DIR", tmp_path / "models")
    G._CACHE.clear()
    yield
    G._CACHE.clear()


def _png(color=(200, 30, 30), size=(64, 40)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def _fake_install(monkeypatch):
    """Programma estratto finto e ready() vero: niente file da 5 GB."""
    exe = "sd-cli.exe" if G.sys.platform.startswith("win") else "sd-cli"
    dest = cutout.MODELS_DIR / OM.MODELS["imagegen"]["dirs"][0] / "bin"
    dest.mkdir(parents=True)
    (dest / exe).write_bytes(b"finto")
    monkeypatch.setattr(G.OM, "ready", lambda m: True)


class FakeRun:
    def __init__(self, fail_first=False):
        self.calls = []
        self.fail_first = fail_first

    def __call__(self, cmd, cwd, capture_output, timeout, creationflags=0):
        self.calls.append(cmd)
        if "-r" in cmd:
            self.ref_size = Image.open(cmd[cmd.index("-r") + 1]).size

        class R:
            stdout = b"log"
            stderr = b""
            returncode = 0
        if self.fail_first and len(self.calls) == 1:
            R.returncode = 1
            R.stderr = b"[E] vulkan device lost"
            return R
        out = cmd[cmd.index("-o") + 1]
        open(out, "wb").write(_png((10, 10, 10), (512, 512)))
        return R


def test_modello_facoltativo_dichiarato():
    st = OM.state("imagegen")
    assert st["ready"] is False and st["license"] == "Apache 2.0"
    # programma + FLUX.2 klein Q4 + Qwen3-4B + VAE: circa 5,2 GB
    assert 5000 < st["mb"] < 5300
    names = [f[0] for f in OM.files("imagegen")]
    assert names[0].endswith(".zip") and names[1].endswith(".gguf")
    for _n, url, sha, _s in OM.files("imagegen"):
        assert url.startswith("https://") and len(sha) == 64


def test_senza_modello_spiega_cosa_fare():
    with pytest.raises(ValueError, match="Scarica il modello"):
        G.from_text("un gufo")
    c = TestClient(app)
    r = c.post("/api/fdm/imagegen", json={"mode": "testo", "prompt": "un gufo"})
    assert r.status_code == 400 and "Scarica il modello" in r.json()["detail"]


def test_di_fronte_passa_la_foto_e_ricorda_il_risultato(monkeypatch):
    _fake_install(monkeypatch)
    run = FakeRun()
    monkeypatch.setattr(G.subprocess, "run", run)
    png = G.frontal(_png())
    assert Image.open(io.BytesIO(png)).size == (512, 512)
    cmd = run.calls[0]
    assert "-r" in cmd and "--steps" in cmd and cmd[cmd.index("--steps") + 1] == "4"
    # la foto arriva quadrata (niente deformazioni)
    assert run.ref_size == (64, 64)
    # stessa foto e stesso seme: niente secondo giro
    G.frontal(_png())
    assert len(run.calls) == 1
    G.frontal(_png(), seed=43)
    assert len(run.calls) == 2


def test_scheda_video_che_fallisce_riprova_sul_processore(monkeypatch):
    _fake_install(monkeypatch)
    run = FakeRun(fail_first=True)
    monkeypatch.setattr(G.subprocess, "run", run)
    G.from_text("un gufo stilizzato")
    assert len(run.calls) == 2
    assert "--backend" not in run.calls[0]
    assert run.calls[1][-2:] == ["--backend", "cpu"]
    # descrizione dell'utente + stile da statuina su fondo bianco
    p = run.calls[0][run.calls[0].index("-p") + 1]
    assert '"un gufo stilizzato"' in p and "Italian" in p and "white background" in p


def test_api_da_descrizione(monkeypatch):
    _fake_install(monkeypatch)
    monkeypatch.setattr(G.subprocess, "run", FakeRun())
    c = TestClient(app)
    r = c.post("/api/fdm/imagegen", json={"mode": "testo", "prompt": "un gufo"})
    assert r.status_code == 200
    im = Image.open(io.BytesIO(base64.b64decode(r.json()["image"])))
    assert im.size == (512, 512)
    assert c.post("/api/fdm/imagegen", json={"mode": "testo", "prompt": "  "}).status_code == 400
    assert c.post("/api/fdm/imagegen", json={"mode": "frontale"}).status_code == 400
    assert c.post("/api/fdm/imagegen", json={"mode": "boh"}).status_code == 400


def test_foto_quadrata_su_fondo_bianco():
    im = Image.open(io.BytesIO(G._square_png(_png(size=(300, 100)))))
    assert im.size == (300, 300)
    assert im.getpixel((150, 10)) == (255, 255, 255)      # sopra: bianco
    assert im.getpixel((150, 150)) == (200, 30, 30)       # al centro: la foto


def test_campo_foto_ha_l_aiuto():
    from app.services.fdm import signs3d as S
    f = next(f for f in S.KINDS["oggetto3d"]["fields"] if f["key"] == "image")
    assert f["assist"] == "oggetto"


def test_togliere_il_modello_toglie_anche_il_programma():
    cutout.MODELS_DIR.mkdir(parents=True)
    for name, *_r in OM.files("imagegen"):
        OM.path("imagegen", name).write_bytes(b"x")
    d = cutout.MODELS_DIR / OM.MODELS["imagegen"]["dirs"][0] / "bin"
    d.mkdir(parents=True)
    (d / "sd-cli.exe").write_bytes(b"x")
    OM.remove("imagegen")
    assert not any(cutout.MODELS_DIR.iterdir())


def test_stile_secondo_il_campo(monkeypatch):
    """2026-11-25: l'aiuto con l'IA anche sotto le altre foto dell'app; la
    frase per il modello cambia con quello che serve al campo."""
    _fake_install(monkeypatch)
    run = FakeRun()
    monkeypatch.setattr(G.subprocess, "run", run)
    c = TestClient(app)
    prompts = {}
    for style in ["oggetto", "sagoma", "disegno", "foto"]:
        r = c.post("/api/fdm/imagegen", json={"mode": "testo", "prompt": "un gatto", "style": style})
        assert r.status_code == 200, style
        prompts[style] = run.calls[-1][run.calls[-1].index("-p") + 1]
        assert '"un gatto"' in prompts[style]
    assert "figurine" in prompts["oggetto"]
    assert "black" in prompts["disegno"] and "no gray" in prompts["disegno"]
    assert "photo" in prompts["foto"] and "figurine" not in prompts["foto"]
    assert "head to toe" in prompts["sagoma"] and "gray background" in prompts["sagoma"]
    # senza stile: come prima (oggetto 3D)
    c.post("/api/fdm/imagegen", json={"mode": "testo", "prompt": "un gatto", "seed": 7})
    assert "figurine" in run.calls[-1][run.calls[-1].index("-p") + 1]
    assert c.post("/api/fdm/imagegen", json={"mode": "testo", "prompt": "un gatto",
                                             "style": "boh"}).status_code == 400


def test_ogni_campo_immagine_ha_il_suo_stile():
    from app.services.cnc import ideas as C
    from app.services.fdm import signs3d as S
    from app.services.laser import ideas as L
    seen = {}
    for kinds in (S.kinds(), C.kinds(), L.kinds()):
        for k in kinds:
            for f in k["fields"]:
                if f["type"] == "image":
                    seen[k["id"]] = f.get("assist")
    for v in seen.values():
        assert v is None or v in G.TEXT_STYLES
    assert seen["formina"] == seen["stencil"] == seen["timbro"] == "disegno"
    assert seen["lampada"] == seen["rilievo"] == seen["foto"] == "foto"
    # la foto vera dei propri attrezzi non si inventa
    assert seen["attrezzi"] is None
