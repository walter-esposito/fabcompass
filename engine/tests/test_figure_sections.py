"""Pupazzetto «a sezioni» (2026-12-01, services/fdm/figure_sections.py):
figurina disegnata qui (niente modelli scaricati: ritaglio e profondità finti)."""

import base64
import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.services.fdm import cutout
from app.services.fdm import figure_sections as F
from app.services.fdm import photo_object as P
from app.services.fdm import signs3d as S

SKIN, HAIR, SHIRT, PANTS, SHOE, EYE = (242, 196, 160), (90, 50, 30), (30, 140, 220), (20, 40, 140), (120, 60, 30), (0, 0, 0)


def _figurina() -> Image.Image:
    im = Image.new("RGB", (300, 600), "white")
    d = ImageDraw.Draw(im)
    d.ellipse((70, 20, 230, 200), fill=SKIN)              # testa grande
    d.chord((70, 20, 230, 200), 180, 360, fill=HAIR)      # capelli in cima
    d.ellipse((115, 120, 135, 140), fill=EYE)
    d.ellipse((165, 120, 185, 140), fill=EYE)
    d.rectangle((140, 195, 160, 215), fill=SKIN)          # collo
    d.rectangle((100, 210, 200, 390), fill=SHIRT)         # busto
    d.rectangle((70, 220, 92, 360), fill=SKIN)            # braccia staccate dal busto...
    d.rectangle((208, 220, 230, 360), fill=SKIN)
    d.rectangle((70, 210, 230, 228), fill=SHIRT)          # ...ma unite dalle spalle
    d.rectangle((105, 390, 145, 560), fill=PANTS)         # gambe
    d.rectangle((155, 390, 195, 560), fill=PANTS)
    d.rectangle((100, 560, 148, 580), fill=SHOE)
    d.rectangle((152, 560, 200, 580), fill=SHOE)
    return im


def _png(im):
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


@pytest.fixture
def finto(monkeypatch):
    im = _figurina()
    a = np.asarray(im)
    mask = (a < 245).any(-1)
    monkeypatch.setattr(cutout, "subject_mask", lambda data, mode="auto": (mask, im, "modello"))
    from app.services import depth as D

    def niente(_im):
        raise RuntimeError("niente modello nei test")
    monkeypatch.setattr(D, "estimate", niente)
    return base64.b64encode(_png(im)).decode()


def test_parti_dalla_sagoma():
    m = (np.asarray(_figurina()) < 245).any(-1)
    part, r = F.segment(m)
    assert 190 <= r["neck"] <= 225                       # collo sotto la testa
    assert 380 <= r["crotch"] <= 400                     # gambe separate sotto il busto
    assert (part[100, 150] == F.HEAD) and (part[300, 150] == F.BODY)
    assert part[300, 80] == F.ARM and part[300, 220] == F.ARM
    assert part[480, 125] == F.LEG and part[480, 175] == F.LEG


def test_sezioni_tonde():
    m = np.zeros((10, 41), bool)
    m[:, 0:41] = True
    t = F._sections(m, 1.0, 1.0)
    assert abs(t[5, 20] - 20.5) < 0.6 and t[5, 0] < 7      # cerchio: alto al centro, basso ai bordi


def test_pupazzetto_a_sezioni(finto):
    k = S.KINDS["pupazzetto"]
    f = {x["key"]: x for x in k["fields"]}
    assert f["forma"]["default"] == "kit" and k["model_if"] == {"forma": ["ia"]}
    assert f["quality"]["show_if"] == {"forma": ["ia"]} and f["edits"]["show_if"] == {"forma": ["ia"]}
    m = S.build("pupazzetto", {"image": finto, "forma": "sezioni", "height": 80, "base": "piatto", "flat": 0},
                preview=True)
    assert 75 <= m.height <= 82
    assert m.depth < m.width                              # più largo che profondo, come un pupazzetto
    used = {pt.color for pt in m.parts}
    assert len(used) >= 3
    hexes = [m.colors[c].lower() for c in used]
    # capelli, pelle e maglia riconosciuti (agganciati ai filamenti comuni)
    assert any(h == "#f2c4a0" for h in hexes)
    assert any(P.FILAMENTS.index(h) >= 0 for h in hexes if h in P.FILAMENTS)
    assert any("senza il modello della profondità" in n.lower() for n in m.notes)


def test_capelli_dietro_la_testa(finto):
    # retro della testa = capelli (in cima alla testa c'è un colore diverso dal viso)
    m = (np.asarray(_figurina()) < 245).any(-1)
    part, r = F.segment(m)
    pal = np.array([SKIN, HAIR, SHIRT, EYE], np.float32)
    lab = np.full(m.shape, -1, np.int16)
    lab[m] = P.assign(np.asarray(_figurina(), np.float32)[m], pal)
    hair, face = F._hair_color(lab, part, r, line=3)
    assert hair == 1 and face == 0


def test_forma_ia_resta_triposr(monkeypatch):
    seen = []
    monkeypatch.setattr(P, "build_oggetto", lambda p, c, pr: seen.append("ia") or "ok")
    assert P.build_pupazzetto({"forma": "ia"}, [], True) == "ok" and seen == ["ia"]


# ------------------------------------------------------------ a kit
def test_kit_sceglie_dalla_foto(finto):
    from app.services.fdm import figure_kit as K
    img, m, part, r, meas, zc = K.measure(base64.b64decode(finto))
    ch = K.auto_choices({}, meas, zc)
    # capelli corti (in cima un colore diverso dal viso): uno degli stili corti
    assert ch["capelli"] in ("corti", "v_short-crop", "v_side-part", "v_buzz-cut", "ciuffo")
    assert ch["sotto"] == "pantaloni" and ch["maniche"] == "corte" and ch["barba"] == "no"
    # i dettagli del passo della foto vincono sull'immagine
    ch2 = K.auto_choices({"capelli": "coda", "occhiali": "si", "barba": "baffi"}, meas, zc)
    assert ch2["capelli"] == "coda" and ch2["occhiali"] == "si" and ch2["barba"] == "baffi"


def test_kit_colori_delle_parti():
    from app.services.fdm import figure_kit as K
    want = {"skin": (SKIN, 3.0), "top": (SHIRT, 3.0), "bottom": (PANTS, 2.0), "hair": (HAIR, 2.0),
            "shoes": (SHOE, 1.0)}
    pal, C = K.part_palette(want, 4)
    assert len(pal) == 4 and len(set(C.values())) == 4
    # le scarpe (marroni, poco importanti) vanno coi capelli castani, non la pelle
    assert C["shoes"] == C["hair"] and C["skin"] != C["hair"]


def test_kit_pupazzetto_intero(finto):
    m = S.build("pupazzetto", {"image": finto, "height": 80, "base": "basetta", "occhiali": "si",
                               "capelli": "coda"}, preview=True)
    assert 79 <= m.height <= 84                      # 80 mm + basetta
    assert len({pt.color for pt in m.parts}) >= 3
    assert any("Pupazzetto a kit" in n and "occhiali si" in n and "capelli coda" in n for n in m.notes)


def test_kit_parti_del_viso_e_collo(finto):
    """Le scelte dalle miniature (2026-12-02): ogni variante si costruisce e
    finisce nel pupazzetto; di serie le prime."""
    from app.services.fdm import figure_kit as K
    img, m, part, r, meas, zc = K.measure(base64.b64decode(finto))
    ch = K.auto_choices({}, meas, zc)
    assert (ch["occhi"], ch["sopracciglia"], ch["bocca"], ch["naso"], ch["orecchie"], ch["collo"]) == \
        ("tondi", "arco", "sorriso", "normale", "normali", "girocollo")
    m1 = S.build("pupazzetto", {"image": finto, "height": 80, "barba": "pizzetto", "occhiali": "tondi",
                                "occhi": "sorridenti", "sopracciglia": "folte", "bocca": "aperta",
                                "naso": "grande", "orecchie": "grandi", "collo": "v", "capelli": "rasati"},
                 preview=True)
    assert 79 <= m1.height <= 84
    with pytest.raises(ValueError):
        S.build("pupazzetto", {"image": finto, "occhi": "boh"}, preview=True)


def test_kit_scelte_dalla_foto_api(finto):
    from fastapi.testclient import TestClient
    from app import main as main_mod
    c = TestClient(main_mod.app)
    r = c.post("/api/fdm/figure/auto", json={"params": {"image": finto}})
    assert r.status_code == 200
    ch = r.json()["choices"]
    assert ch["capelli"] in ("corti", "v_short-crop", "v_side-part") and ch["barba"] == "no" and ch["maniche"] == "corte"
    assert c.post("/api/fdm/figure/auto", json={"params": {}}).status_code == 422


def test_kit_sei_colori_e_colore_delle_parti(finto):
    m = S.build("pupazzetto", {"image": finto, "height": 80, "ncolors": "6", "occhiali": "gatto",
                               "parti": "glasses:3,top:2"}, preview=True)
    assert len(m.colors) == 8 and len(m.labels) == 8
    parts = {p["key"]: p["filament"] for p in m.extra["parts"]}
    assert parts["glasses"] == 3 and parts["top"] == 2
    assert max(S.used_colors(m)) < 6


def test_kit_barba_sulle_guance(finto):
    from app.services.fdm import figure_kit as K
    assert K.CHEEKS[0] == "media"
    for v in K.CHEEKS:
        m = S.build("pupazzetto", {"image": finto, "height": 80, "barba": "corta", "guance": v,
                                   "occhiali": "si"}, preview=True)
        assert 79 <= m.height <= 84


def test_kit_nasi_con_la_forma(finto):
    for v in ("dritto", "patata", "insu", "punta"):
        m = S.build("pupazzetto", {"image": finto, "height": 80, "naso": v}, preview=True)
        assert 79 <= m.height <= 84


def test_kit_orecchie_e_ciocche(finto):
    for ear, hair in (("sventola", "corti"), ("punta", "medi"), ("attaccate", "lunghi"), ("grandi", "coda")):
        m = S.build("pupazzetto", {"image": finto, "height": 80, "orecchie": ear, "capelli": hair}, preview=True)
        assert 79 <= m.height <= 84


def test_kit_acconciature_con_movimento(finto):
    for hair in ("caschetto", "mossi", "ciuffo", "asimmetrico"):
        m = S.build("pupazzetto", {"image": finto, "height": 80, "capelli": hair, "occhiali": "si"}, preview=True)
        assert 79 <= m.height <= 84


def test_kit_capelli_dai_modelli(finto):
    """Acconciature di vinish.dev (CC BY 4.0): ci sono tutte, col credito, e
    si montano sulla testa del pupazzetto."""
    import json
    from app.services.fdm import figure_kit as K
    cr = json.loads((K.HAIR_DIR / "CREDITS.json").read_text(encoding="utf-8"))
    for n in K.MODEL_HAIR:
        assert (K.HAIR_DIR / f"{n}.npz").is_file() and "CC BY 4.0" in cr[n]
    for n in ("side-part", "curly-afro"):
        m = S.build("pupazzetto", {"image": finto, "height": 80, "capelli": "v_" + n}, preview=True)
        assert 79 <= m.height <= 84


def test_kit_occhiali_e_cappelli_dai_modelli(finto):
    """Occhiali e cappelli di vinish.dev (CC BY 4.0): ci sono tutti, col
    credito, e si montano; il cappello ha il suo colore fra le parti."""
    import json
    from app.services.fdm import figure_kit as K
    for d, names in ((K.GLASSES_DIR, K.MODEL_GLASSES), (K.HATS_DIR, [h for h in K.HATS if h != "no"])):
        cr = json.loads((d / "CREDITS.json").read_text(encoding="utf-8"))
        for n in names:
            assert (d / f"{n}.npz").is_file() and "CC BY 4.0" in cr[n]
    m = S.build("pupazzetto", {"image": finto, "height": 80, "occhiali": "m_round-wire-glasses",
                               "cappello": "fedora"}, preview=True)
    assert 79 <= m.height <= 86
    assert "hat" in {p["key"] for p in m.extra["parts"]}


def test_kit_vestiti_e_scarpe_dai_modelli(finto):
    """Vestiti e scarpe di vinish.dev (CC BY 4.0): ci sono tutti col credito
    e un completo si monta sul pupazzetto."""
    import json
    from app.services.fdm import figure_kit as K
    idx = K.clothes_index()
    cr = json.loads((K.CLOTHES_DIR / "CREDITS.json").read_text(encoding="utf-8"))
    assert len(idx) >= 40 and {"top", "bottom", "dress", "suit", "shoes"} <= {v["kind"] for v in idx.values()}
    for n in idx:
        assert (K.CLOTHES_DIR / f"{n}.npz").is_file() and "CC BY 4.0" in cr[n]
    m = S.build("pupazzetto", {"image": finto, "height": 80, "maglia_m": "t-shirt", "sotto_m": "blue-jeans",
                               "scarpe_m": "running-shoe"}, preview=True)
    assert 79 <= m.height <= 84


def test_kit_vestiti_dei_modelli_si_distinguono(finto):
    """2026-12-03: pantaloni e scarpe dei modelli venivano tutti uguali.
    Ora la sagoma resta quella del modello: i pantaloni larghi sono più
    larghi dei jeans in fondo, le scarpe alte più alte delle ballerine."""
    def verts(params, key):
        m = S.build("pupazzetto", dict({"image": finto, "height": 80, "ncolors": 8}, **params), preview=True)
        fil = next(p["filament"] for p in m.extra["parts"] if p["key"] == key)
        vs = [np.asarray(pt.mesh[0], float) for pt in m.parts if pt.color == fil]
        return np.vstack(vs)

    def hem_width(name):
        v = verts({"sotto_m": name}, "bottom")
        low = v[v[:, 2] < v[:, 2].min() + 3]
        return float(np.ptp(low[:, 0]))

    def shoe_top(name):
        v = verts({"scarpe_m": name, "sotto_m": "denim-shorts"}, "shoes")
        return float(v[v[:, 2] < 20][:, 2].max())

    assert hem_width("wide-leg-trousers") > hem_width("jogger-sweatpants") * 1.15
    assert shoe_top("canvas-high-top") > shoe_top("ballet-flat") * 1.6


def test_kit_vestiti_coi_colori_e_il_motivo_del_modello(finto):
    """2026-12-03: i capi dei modelli hanno i LORO colori e motivi (righe
    della maglia da rugby, quadri della flanella), non il colore della foto;
    la flanella ha le maniche lunghe anche se la foto le aveva corte."""
    from app.services.fdm import figure_kit as K
    rgb, lab, _c = K.model_colors("rugby-shirt", 3)
    assert len(rgb) >= 2 and len(lab) > 1000
    assert K.model_sleeves("flannel-shirt") == "lunghe" and K.model_sleeves("t-shirt") == "corte"
    m = S.build("pupazzetto", {"image": finto, "height": 80, "ncolors": 8, "maglia_m": "rugby-shirt"}, preview=True)
    keys = {p["key"]: p["filament"] for p in m.extra["parts"]}
    assert "top2" in keys and keys["top2"] != keys["top"]
    # le righe sono davvero sul pupazzetto (un pezzo di quel colore)
    assert any(pt.color == keys["top2"] for pt in m.parts)
