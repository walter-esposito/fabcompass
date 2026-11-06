"""Test qr3d FDM: QR code -> STL ASCII (piatta base + moduli estrusi).

Verifica l'API pubblica di app.services.fdm.qr3d (QrParams +
build_qr_stl) senza toccare il resto del pipeline. Copre: forma dell'output
STL, struttura delle facet (parse manuale: 3 vertici e 12 float per block),
geometria (estensioni Z e XY attese dai parametri e dalla matrice segno),
determinismo e validazione (ValueError).

Si esegue da engine/ con:  python -m pytest tests/test_fdm_qr3d.py -q
(Stile e convenzioni come tests/test_fdm_overhangs.py; offline e veloce.)
"""

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import segno
from app.services.fdm.qr3d import (QrParams, build_qr_stl,
                                   build_qr_split, raster_qr)

# Parametri di riferimento del pezzo d'esempio
_P = QrParams("https://example.com", height=12, cell=2, quiet=4, base=2)
_N = len(segno.make("https://example.com").matrix)  # lato matrice (25, v2)


def _stl():
    return build_qr_stl(_P)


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
            for m in [line.split()[1:]]]


def test_forma_output():
    stl = _stl()
    assert isinstance(stl, str)
    assert stl.startswith("solid")
    assert "endsolid" in stl


def test_facet_struttura():
    stl = _stl()
    blocks = _blocks(stl)
    assert len(blocks) > 0
    assert len(blocks) % 2 == 0  # 12 facet per box: tot pari
    for b in blocks:
        assert b[0].startswith("facet normal") and b[-1] == "endfacet"
        assert sum(1 for l in b if l.startswith("vertex")) == 3
        floats = re.findall(r"-?\d+\.\d+", " ".join(b))
        assert len(floats) == 12  # 3 della normale + 3x3 dei vertici
        # normale unitaria (3 decimali di approssimazione)
        nx, ny, nz = map(float, floats[:3])
        assert abs(nx * nx + ny * ny + nz * nz - 1.0) < 1e-2


def test_geometria_estensioni():
    stl = _stl()
    vs = _verts(stl)
    zs = [v[2] for v in vs]
    xs = [v[0] for v in vs]
    ys = [v[1] for v in vs]
    # Z: da 0 a height (12.0)
    assert max(zs) - min(zs) == pytest.approx(12.0, abs=1e-3)
    assert min(zs) == pytest.approx(0.0, abs=1e-3)
    # XY: (n + 2*quiet) * cell = (25 + 8) * 2 = 66.0 mm
    span = (_N + 2 * _P.quiet) * _P.cell
    assert max(xs) - min(xs) == pytest.approx(span, abs=1e-3)
    assert max(ys) - min(ys) == pytest.approx(span, abs=1e-3)


def test_determinismo():
    assert _stl() == _stl()
    # testo diverso -> matrice diversa -> output diverso
    assert build_qr_stl(QrParams("https://example.com")) != \
        build_qr_stl(QrParams("https://example.org"))


@pytest.mark.parametrize("params,errore_in_input", [
    (dict(text="   "), "testo vuoto"),
    (dict(text="a", height=2.0, base=2.0), "height <= base"),
    (dict(text="a", height=0.0), "height = 0"),
    (dict(text="a", cell=-1.0), "cell negativa"),
    (dict(text="a", base=-0.5), "base negativa"),
    (dict(text="a", quiet=-1), "quiet negativa"),
], ids=[
    "testo_vuoto", "height_eq_base", "height_zero",
    "cell_negativa", "base_negativa", "quiet_negativa",
])
def test_validazione_valueerror(params, errore_in_input):
    with pytest.raises(ValueError):
        build_qr_stl(QrParams(**params))


def test_testo_troppo_lungo():
    # 5000 caratteri: oltre la capacita' massima di qualsiasi QR
    with pytest.raises(ValueError, match="troppo lungo"):
        build_qr_stl(QrParams("x" * 5000))

# --- split: base + features (export 3MF multi-colore) ---

def test_split_facet_count():
    stl = _stl()
    base, feats = build_qr_split(_P)
    assert stl.count("facet normal") == (
        base.count("facet normal") + feats.count("facet normal"))


def test_split_stessa_geometria():
    stl = _stl()
    base, feats = build_qr_split(_P)
    # stessa sequenza di vertici: base poi features (stesso ordine di
    # build_qr_stl)
    assert _verts(base) + _verts(feats) == _verts(stl)
    # base: nessun vertice sopra lo spessore della piastra
    zb = [v[2] for v in _verts(base)]
    assert max(zb) == pytest.approx(_P.base, abs=1e-3)
    assert min(zb) == pytest.approx(0.0, abs=1e-3)
    # features: nessun vertice sotto la quota della piastra
    zf = [v[2] for v in _verts(feats)]
    assert min(zf) == pytest.approx(_P.base, abs=1e-3)
    assert max(zf) == pytest.approx(_P.height, abs=1e-3)


def test_split_validazione():
    with pytest.raises(ValueError, match="testo vuoto"):
        build_qr_split(QrParams("   "))
    with pytest.raises(ValueError, match="troppo lungo"):
        build_qr_split(QrParams("x" * 5000))


# --- raster: canvas 2D a colori (modalita' flat, per PNG) ---

def test_raster_qr():
    base_color = (255, 255, 255)
    feature_color = (16, 24, 32)
    pixels, w, h = raster_qr(_P, base_color, feature_color)
    size = (_N + 2 * _P.quiet) * _P.cell * 4  # px_per_mm = 4 (default)
    assert w == size
    assert h == size
    assert len(pixels) == h
    assert all(len(r) == w for r in pixels)
    # angoli nel quiet zone: colore base
    assert pixels[0][0] == base_color
    assert pixels[-1][-1] == base_color
    # moduli scuri presenti e solo i due colori
    n_feat = sum(1 for r in pixels for px in r if px == feature_color)
    assert n_feat > 0
    assert all(px in (base_color, feature_color)
               for r in pixels for px in r)


def test_raster_qr_valueerror():
    with pytest.raises(ValueError, match="testo vuoto"):
        raster_qr(QrParams("   "), (0, 0, 0), (1, 1, 1))
    with pytest.raises(ValueError, match="px_per_mm"):
        raster_qr(_P, (0, 0, 0), (1, 1, 1), px_per_mm=0)
