"""Immagini con FLUX.2 klein (2026-11-24, services/imagegen.py, modello
facoltativo "imagegen"). Il programma vero (stable-diffusion.cpp) e i 5 GB di
modello non si usano mai nei test: subprocess.run finto che scrive un PNG."""

import base64

import numpy as np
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
        assert v is None or v in G.TEXT_STYLES or v == "pupazzetto"
    assert seen["formina"] == seen["stencil"] == seen["timbro"] == "disegno"
    assert seen["lampada"] == seen["rilievo"] == seen["foto"] == "foto"
    # la foto vera dei propri attrezzi non si inventa
    assert seen["attrezzi"] is None


def test_pupazzetto_nomina_solo_i_dettagli_scelti():
    # provato il 2026-12-01: "barba o occhiali, se ci sono" li metteva a tutti
    d = G.figurine_details({"chi": "donna", "capelli": "coda", "colore": "castani", "occhiali": "si",
                            "barba": "no"})
    assert d == " Details: a woman with brown long hair tied in a ponytail, glasses."
    assert "beard" not in d
    assert G.figurine_details({}) == ""
    assert "beard" not in G.FIGURINE_PROMPT and "glasses" not in G.FIGURINE_PROMPT
    u = G.figurine_details({"chi": "uomo", "capelli": "calvo", "barba": "corta", "altro": 'cappello "rosso"'})
    assert u.startswith(" Details: a man with bald head, no hair, a short beard.")
    assert "cappello 'rosso'" in u
    with pytest.raises(ValueError):
        G.figurine_details({"chi": "drago"})
    with pytest.raises(ValueError):
        G.figurine_details({"naso": "grande"})


def test_api_pupazzetto(monkeypatch):
    seen = {}

    def fake(prompt, ref=None, seed=42):
        seen.update(prompt=prompt, ref=ref, seed=seed)
        return _png()

    monkeypatch.setattr(G, "generate", fake)
    c = TestClient(app)
    foto = base64.b64encode(_png((10, 10, 10))).decode()
    r = c.post("/api/fdm/imagegen", json={"mode": "pupazzetto", "image": foto, "seed": 3,
                                          "details": {"chi": "uomo", "barba": "corta"}})
    assert r.status_code == 200 and r.json()["image"]
    assert "vinyl toy figure" in seen["prompt"] and "a man with a short beard" in seen["prompt"]
    assert seen["ref"] == base64.b64decode(foto) and seen["seed"] == 3
    assert c.post("/api/fdm/imagegen", json={"mode": "pupazzetto"}).status_code == 400
    assert c.post("/api/fdm/imagegen", json={"mode": "pupazzetto", "image": foto,
                                             "details": {"chi": "drago"}}).status_code == 400


def test_idea_pupazzetto():
    from app.services.fdm import signs3d as S
    k = S.KINDS["pupazzetto"]
    f = {x["key"]: x for x in k["fields"]}
    assert f["image"]["assist"] == "pupazzetto" and f["base"]["default"] == "basetta"
    assert f["ncolors"]["default"] == "4" and k["model"] == "triposr" and k["group"] == "Dalle foto"
    # l'oggetto 3D resta com'era
    assert next(x for x in S.KINDS["oggetto3d"]["fields"] if x["key"] == "image")["assist"] == "oggetto"


def test_colori_del_pupazzetto_solo_nel_pupazzetto(monkeypatch):
    # luminosità e retro regolati per il pupazzetto (luce uniforme), non per
    # l'oggetto 3D e il rilievo dalle foto vere
    from app.services.fdm import photo_object as P
    seen = []
    monkeypatch.setattr(P, "build_oggetto", lambda p, c, pr: seen.append(
        (P._t("L_WEIGHT"), P._t("BACK_MIN_SHARE"))) or "ok")
    assert P.build_pupazzetto({"forma": "ia"}, [], True) == "ok"
    assert seen == [(P.FIGURINE_TUNE["L_WEIGHT"], P.FIGURINE_TUNE["BACK_MIN_SHARE"])]
    assert P._t("L_WEIGHT") == P.L_WEIGHT == 0.35 and P._t("BACK_MIN_SHARE") == P.BACK_MIN_SHARE
    # snap_filaments usa la luminosità piena e poi rimette quella di prima
    tok = P._TUNE.set({"L_WEIGHT": 0.6})
    try:
        P.snap_filaments(np.array([[200, 30, 30]], np.float32))
        assert P._t("L_WEIGHT") == 0.6
    finally:
        P._TUNE.reset(tok)


def test_pupazzetto_zone_uniformi_e_righe_nette():
    # il tartan (righe chiare sul blu) diventa una maglia blu; il nero
    # (occhiali, bocca) resta dov'era
    from app.services.fdm import photo_object as P
    pal = np.array([[240, 200, 160], [20, 40, 160], [0, 0, 0]], np.float32)   # pelle, blu, nero
    out = np.full((60, 60), 0, np.int16)
    out[20:60, :] = 1
    out[20:60, ::4] = 0                       # righe chiare sottili sulla maglia
    out[5:7, 10:50] = 2                       # riga nera (occhiali)
    res = P._uniform_zones(out, pal, 6.0)
    assert (res[30:60, 5:55] == 1).mean() > 0.95
    assert (res[5:7, 10:50] == 2).all()
    assert (res[0:4, :] == 0).all()


def test_levigatura_non_rimpicciolisce():
    import manifold3d as m3
    from app.services.fdm import photo_object as P
    box = m3.Manifold.cube([10, 10, 10], True)
    smooth = P._taubin(box, 10)
    assert smooth.status() == m3.Error.NoError and not smooth.is_empty()
    assert smooth.volume() >= 0.9 * box.volume()
