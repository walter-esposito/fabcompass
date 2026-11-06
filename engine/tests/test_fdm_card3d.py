"""Test card3d FDM: business card -> STL ASCII (piatta + testo 5x7 + QR).

Verifica l'API pubblica di app.services.fdm.card3d (CardParams +
build_card_stl) senza toccare il resto del pipeline. Copre: forma dell'output
STL, struttura delle facet (parse manuale: 3 vertici e 12 float per block,
totale multiplo di 12), geometria (estensioni Z e XY attese dai parametri),
determinismo, e validazione (ValueError).

Si esegue da engine/ con:  python -m pytest tests/test_fdm_card3d.py -q
(Stile e convenzioni come tests/test_fdm_qr3d.py; offline e veloce.)
"""

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import segno
from app.services.fdm.card3d import (FONT, CardParams, build_card_stl,
                                    build_card_split, raster_card)

# Parametri di riferimento del pezzo d'esempio (ID-1 + QR)
_QR = "https://example.com"
_N = len(segno.make(_QR).matrix)  # lato matrice (25, v2)
_P = CardParams(name="WALTER", role="CEO", qr=_QR)


def _stl():
    return build_card_stl(_P)


def _blocks(stl):
    """Parse manuale: lista di blocchi di righe (una per "facet normal")."""
    blocks, cur = [], None
    for line in stl.splitlines():
        s = line.strip()
        if s.startswith("facet normal"):
            cur = [s]
        elif cur is not None:
            if s == "endfacet":
                cur.append(s)
                blocks.append(cur)
                cur = None
            else:
                cur.append(s)
    return blocks


def _verts(stl):
    """Tutti i vertici (x, y, z) in float, in ordine di comparsa."""
    return [tuple(map(float, m))
            for line in stl.splitlines()
            if line.strip().startswith("vertex")
            for m in [line.split()[1:4]]]


def test_forma_output():
    stl = _stl()
    assert isinstance(stl, str)
    assert stl.startswith("solid")
    assert "endsolid" in stl


def test_facet_struttura():
    stl = _stl()
    blocks = _blocks(stl)
    assert len(blocks) > 0
    assert len(blocks) % 12 == 0  # 12 facet per box: totale multiplo di 12
    for b in blocks:
        assert b[0].startswith("facet normal") and b[-1] == "endfacet"
        assert sum(1 for l in b if l.startswith("vertex")) == 3
        floats = re.findall(r"-?\d+\.\d+", " ".join(b))
        assert len(floats) == 12  # 3 della normale + 3x3 dei vertici
        nx, ny, nz = map(float, floats[:3])
        assert abs(nx * nx + ny * ny + nz * nz - 1.0) < 1e-2


def test_geometria_con_testo():
    stl = _stl()
    vs = _verts(stl)
    zs = [v[2] for v in vs]
    xs = [v[0] for v in vs]
    ys = [v[1] for v in vs]
    # Z: da 0 a base + emboss; XY: width x height (la piastra domina)
    assert max(zs) - min(zs) == pytest.approx(_P.base + _P.emboss, abs=1e-3)
    assert min(zs) == pytest.approx(0.0, abs=1e-3)
    assert max(xs) - min(xs) == pytest.approx(_P.width, abs=1e-3)
    assert max(ys) - min(ys) == pytest.approx(_P.height, abs=1e-3)


def test_geometria_carta_vuota():
    p = CardParams()
    stl = build_card_stl(p)
    vs = _verts(stl)
    zs = [v[2] for v in vs]
    xs = [v[0] for v in vs]
    ys = [v[1] for v in vs]
    # carta vuota: solo la piastra base (Z = base, XY = width x height)
    assert max(zs) - min(zs) == pytest.approx(p.base, abs=1e-3)
    assert max(xs) - min(xs) == pytest.approx(p.width, abs=1e-3)
    assert max(ys) - min(ys) == pytest.approx(p.height, abs=1e-3)


def test_determinismo():
    assert _stl() == _stl()


def test_testi_diversi_output_diversi():
    assert build_card_stl(CardParams(name="ABC")) != \
        build_card_stl(CardParams(name="ABD"))


def test_font_charset():
    expected = (set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
                | {" ", ".", ",", "-", "(", ")", "/", "@", "&", "+",
                   ";", ":", "!", "?", "'"})
    assert set(FONT) == expected
    for rows in FONT.values():
        assert len(rows) == 7
        assert all(0 <= r <= 31 for r in rows)


def test_nome_fitta_area_con_qr():
    # 6 caratteri x font(6) = 36.0 mm <= area libera ~36.1 mm: nessuna eccezione
    p = CardParams(name="WALTER", qr=_QR)
    assert (p.width - (_N + 2 * 4) * p.qr_cell) - 36.0 > 1e-3
    build_card_stl(p)


@pytest.mark.parametrize("params", [
    dict(name="Mario \u00c8"),
    dict(name="a#b"),
    dict(role="ruolo # 1"),
    dict(name="X", font=-1.0),
    dict(name="X", font=0.0),
    dict(name="X", width=-5.0),
    dict(name="X", height=0.0),
    dict(name="X", base=-0.5),
    dict(name="X", emboss=0.0),
    dict(name="X", qr_cell=-1.0),
], ids=[
    "char_E_non_supportato",
    "char_hash_non_supportato",
    "role_char_hash",
    "font_negativo",
    "font_zero",
    "width_negativo",
    "height_zero",
    "base_negativo",
    "emboss_zero",
    "qr_cell_negativo",
])
def test_validazione_valueerror(params):
    with pytest.raises(ValueError):
        build_card_stl(CardParams(**params))


def test_qr_troppo_lungo():
    # 5000 caratteri: oltre la capacita' massima di qualsiasi QR
    with pytest.raises(ValueError, match="troppo lungo"):
        build_card_stl(CardParams(qr="x" * 5000))


def test_nome_troppo_lungo_con_qr():
    # con il QR l'area libera e' ~36 mm: 12 caratteri (72 mm) non ci stanno
    with pytest.raises(ValueError, match="troppo lungo"):
        build_card_stl(CardParams(name="A" * 12, qr=_QR))

# --- split: base + features (export 3MF multi-colore) ---

def test_split_facet_count():
    stl = _stl()
    base, feats = build_card_split(_P)
    assert stl.count("facet normal") == (
        base.count("facet normal") + feats.count("facet normal"))


def test_split_stessa_geometria():
    stl = _stl()
    base, feats = build_card_split(_P)
    assert _verts(base) + _verts(feats) == _verts(stl)
    zb = [v[2] for v in _verts(base)]
    assert max(zb) == pytest.approx(_P.base, abs=1e-3)
    assert min(zb) == pytest.approx(0.0, abs=1e-3)
    zf = [v[2] for v in _verts(feats)]
    assert min(zf) == pytest.approx(_P.base, abs=1e-3)
    assert max(zf) == pytest.approx(_P.base + _P.emboss, abs=1e-3)


def test_split_carta_vuota():
    base, feats = build_card_split(CardParams())
    assert base.count("facet normal") == 12  # solo la piastra
    assert "facet normal" not in feats       # nessun rilievo


def test_split_validazione():
    with pytest.raises(ValueError, match="carattere non supportato"):
        build_card_split(CardParams(name="a#b"))
    with pytest.raises(ValueError, match="troppo lungo"):
        build_card_split(CardParams(name="A" * 12, qr=_QR))


# --- raster: canvas 2D a colori (modalita' flat, per PNG) ---

def test_raster_card_testo_A():
    p = CardParams(name="A")
    base_color = (250, 240, 230)
    feature_color = (12, 18, 24)
    pixels, w, h = raster_card(p, base_color, feature_color)
    assert w == int(round(p.width * 4))   # px_per_mm = 4 (default)
    assert h == int(round(p.height * 4))
    assert len(pixels) == h
    assert all(len(r) == w for r in pixels)
    # solo testo: pixel in feature_color presenti e limitati
    n_feat = sum(1 for r in pixels for px in r if px == feature_color)
    assert 0 < n_feat < w * h
    assert pixels[0][0] == base_color
    assert all(px in (base_color, feature_color)
               for r in pixels for px in r)


def test_raster_card_piana():
    # senza testo e QR: solo il colore base uniforme
    base_color = (7, 8, 9)
    pixels, w, h = raster_card(CardParams(), base_color, (1, 2, 3))
    assert w > 0 and h > 0
    assert all(px == base_color for r in pixels for px in r)


def test_raster_card_con_qr():
    # input valido (area libera rispettata): nessuna eccezione
    pixels, w, h = raster_card(_P, (255, 255, 255), (0, 0, 0))
    n_feat = sum(1 for r in pixels for px in r if px == (0, 0, 0))
    assert 0 < n_feat < w * h


def test_raster_card_valueerror():
    with pytest.raises(ValueError, match="troppo lungo"):
        raster_card(CardParams(name="A" * 12, qr=_QR), (255, 255, 255),
                    (0, 0, 0))
