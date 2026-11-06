"""Test coaster3d FDM: coaster -> STL ASCII (disco, opz. foro, testo 5x7, QR).

Verifica l'API pubblica di app.services.fdm.coaster3d (CoasterParams,
build_coaster_stl e gli helper di geometria 2D) senza toccare il resto del
pipeline. Copre: forma dell'output STL, struttura delle facet (parse
manuale), estensioni Z e XY attese dai parametri, correttezza della
triangolazione (somma delle aree 2D delle facce base vs area teorica del
poligono, con e senza foro), determinismo, e validazione (ValueError).

Si esegue da engine/ con:  python -m pytest tests/test_fdm_coaster3d.py -q
(Stile e convenzioni come tests/test_fdm_card3d.py; offline e veloce.)
"""

import math
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.fdm.coaster3d import (
    CoasterParams,
    boolean_circle_minus_circle,
    build_coaster_stl,
    circle_points,
)

_NUM = r"-?\d+\.\d{3}"
_FACET_RE = re.compile(rf"facet normal {_NUM} {_NUM} {_NUM}$")
_VERT_RE = re.compile(rf"vertex {_NUM} {_NUM} {_NUM}$")


def _facets(stl):
    """Parse manuale: lista di facet [(x, y, z), x3] in ordine di comparsa.

    Ogni riga dell'STL deve essere una delle righe note (header, facet
    normal, outer loop, vertex, endloop, endfacet, endsolid) e i numeri
    devono avere 3 decimali: righe sconosciute alzano AssertionError.
    """
    facets, cur = [], None
    for line in stl.splitlines():
        s = line.strip()
        if s.startswith("facet normal"):
            assert cur is None
            assert _FACET_RE.match(s), s
            cur = []
        elif s == "outer loop" or s == "endloop":
            assert cur is not None
        elif s.startswith("vertex"):
            assert cur is not None and len(cur) < 3
            assert _VERT_RE.match(s), s
            cur.append(tuple(map(float, s.split()[1:4])))
        elif s == "endfacet":
            assert cur is not None and len(cur) == 3
            facets.append(cur)
            cur = None
        elif s in ("solid orcaforge_coaster", "endsolid orcaforge_coaster"):
            pass
        else:
            raise AssertionError(f"riga non valida: {line!r}")
    assert cur is None
    return facets


def _extents(stl):
    """(dx, dy, dz, zmin) da tutti i vertici dell'STL."""
    xs, ys, zs = [], [], []
    for f in _facets(stl):
        for v in f:
            xs.append(v[0])
            ys.append(v[1])
            zs.append(v[2])
    return (max(xs) - min(xs), max(ys) - min(ys),
            max(zs) - min(zs), min(zs))


def _area2d_stl(stl, z=0.0, tol=1e-6):
    """Somma delle aree 2D (x,y) delle facet piane sul piano z.

    Per ogni facet: 0.5*|shoelace| sulle coordinate x,y dei 3 vertici
    (0.5*|(v1-v0) x (v2-v0)| proiettata su xy).
    """
    tot = 0.0
    for f in _facets(stl):
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = f
        if abs(z0 - z) <= tol and abs(z1 - z) <= tol and abs(z2 - z) <= tol:
            tot += 0.5 * abs((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0))
    return tot


def _shoelace(pts):
    """Area 2D firmata del poligono chiuso (positiva se CCW)."""
    s = 0.0
    m = len(pts)
    for i in range(m):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % m]
        s += x0 * y1 - x1 * y0
    return 0.5 * s


def test_forma_output():
    stl = build_coaster_stl(CoasterParams(text="ABC"))
    lines = stl.splitlines()
    assert isinstance(stl, str)
    assert lines[0] == "solid orcaforge_coaster"
    assert lines[-1] == "endsolid orcaforge_coaster"
    assert stl.endswith("\n")


def test_facet_struttura():
    # 576 facet per la base anellata; i rilievi aggiungono multipli di 12
    facets = _facets(build_coaster_stl(CoasterParams(text="ABC")))
    assert len(facets) > 0
    assert (len(facets) - 576) % 12 == 0


def test_numero_facet_base():
    # base con foro: 4 anelli di 72 spigoli = 576 facet; senza foro 288
    assert len(_facets(build_coaster_stl(CoasterParams()))) == 576
    assert len(_facets(build_coaster_stl(CoasterParams(hole=0.0)))) == 288


def test_estensioni_con_testo():
    stl = build_coaster_stl(CoasterParams(text="ABC"))
    dx, dy, dz, zmin = _extents(stl)
    assert zmin == pytest.approx(0.0, abs=1e-3)
    assert dz == pytest.approx(3.0 + 1.0, abs=1e-3)
    assert dx == pytest.approx(50.0, abs=1e-3)
    assert dy == pytest.approx(50.0, abs=1e-3)


def test_estensioni_piano():
    # disco vuoto (senza testo/QR): Z = thickness, XY = diameter
    stl = build_coaster_stl(CoasterParams())
    dx, dy, dz, zmin = _extents(stl)
    assert zmin == pytest.approx(0.0, abs=1e-3)
    assert dz == pytest.approx(3.0, abs=1e-3)
    assert dx == pytest.approx(50.0, abs=1e-3)
    assert dy == pytest.approx(50.0, abs=1e-3)


def test_area_base_con_foro():
    # somma delle aree 2D delle facce base (z=0) = area dell'anello
    stl = build_coaster_stl(CoasterParams())
    a = _area2d_stl(stl, z=0.0)
    expected = math.pi * 25.0 ** 2 - math.pi * 3.0 ** 2
    assert abs(a - expected) / expected < 0.005


def test_area_base_ventaglio():
    # caso senza foro (fan dal centro) = area del disco
    stl = build_coaster_stl(CoasterParams(hole=0.0))
    a = _area2d_stl(stl, z=0.0)
    expected = math.pi * 25.0 ** 2
    assert abs(a - expected) / expected < 0.005


def test_circle_points_ccw():
    pts = circle_points(1.0, 2.0, 10.0, 8)
    assert len(pts) == 8
    assert pts[0] == pytest.approx((11.0, 2.0), abs=1e-9)
    for x, y in pts:
        assert math.hypot(x - 1.0, y - 2.0) == pytest.approx(10.0, abs=1e-9)
    step = 2.0 * math.pi / 8
    for i in range(8):
        a0 = math.atan2(pts[i][1] - 2.0, pts[i][0] - 1.0)
        a1 = math.atan2(pts[(i + 1) % 8][1] - 2.0, pts[(i + 1) % 8][0] - 1.0)
        assert (a1 - a0) % (2.0 * math.pi) == pytest.approx(step, abs=1e-9)


def test_boolean_foro_dentro():
    # foro dentro con margine: due anelli (esterno CCW poi foro CCW)
    res = boolean_circle_minus_circle((0.0, 0.0, 25.0), (0.0, 0.0, 3.0))
    assert len(res) == 144
    for x, y in res[:72]:
        assert math.hypot(x, y) == pytest.approx(25.0, abs=1e-9)
    for x, y in res[72:]:
        assert math.hypot(x, y) == pytest.approx(3.0, abs=1e-9)
    assert _shoelace(res[:72]) > 0  # anello esterno CCW
    assert _shoelace(res[72:]) > 0  # anello del foro CCW


def test_boolean_foro_fuori():
    # foro fuori: la regione e' solo il cerchio esterno
    res = boolean_circle_minus_circle((0.0, 0.0, 25.0), (40.0, 0.0, 3.0))
    assert len(res) == 72
    for x, y in res:
        assert math.hypot(x, y) == pytest.approx(25.0, abs=1e-9)


def test_boolean_intersezione():
    # cerchi intersecati: poligono unico CCW sui due archi
    res = boolean_circle_minus_circle((0.0, 0.0, 25.0), (23.0, 0.0, 10.0))
    a = _shoelace(res)
    assert a > 0.0  # orientamento CCW
    assert a < math.pi * 25.0 ** 2  # il foro ha tolto area
    for x, y in res:
        d1 = abs(math.hypot(x, y) - 25.0)
        d2 = abs(math.hypot(x - 23.0, y) - 10.0)
        assert min(d1, d2) == pytest.approx(0.0, abs=1e-6)


def test_determinismo():
    p = CoasterParams(text="ABC", qr="https://example.com", diameter=120.0)
    assert build_coaster_stl(p) == build_coaster_stl(p)


def test_testi_diversi_output_diversi():
    assert build_coaster_stl(CoasterParams(text="ABC")) != \
        build_coaster_stl(CoasterParams(text="ABD"))


def test_charset_segna_il_carattere():
    with pytest.raises(ValueError) as ei:
        build_coaster_stl(CoasterParams(text="ABC\u00d6"))
    assert "\u00d6" in str(ei.value)


@pytest.mark.parametrize("params", [
    dict(diameter=0.0),
    dict(diameter=-5.0),
    dict(thickness=0.0),
    dict(emboss=-1.0),
    dict(font=0.0),
    dict(qr_cell=-0.5),
    dict(hole=25.0),
    dict(hole=30.0),
    dict(hole=-1.0),
    dict(text="ABC\u00d6"),
    dict(text="a#b"),
    dict(qr="x" * 5000),
    dict(text="A" * 12, qr="A"),
], ids=[
    "diametro_zero",
    "diametro_negativo",
    "spessore_zero",
    "emboss_negativo",
    "font_zero",
    "qr_cell_negativo",
    "hole_uguale_mezza_diam",
    "hole_troppo_grande",
    "hole_negativo",
    "char_O_non_supportato",
    "char_hash_non_supportato",
    "qr_troppo_lungo",
    "testo_troppo_lungo_con_qr",
])
def test_validazione_valueerror(params):
    with pytest.raises(ValueError):
        build_coaster_stl(CoasterParams(**params))
