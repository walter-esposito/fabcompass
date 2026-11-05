"""Test boxgen laser: generazione dello scatolo in SVG (mm).

Verifica l'API pubblica di app.services.laser.boxgen (BoxParams +
build_box) senza toccare il resto del pipeline. Copre: forma dell'output
SVG, parsibilita' con svgpathtools.svg2paths, chiusura dei path, numero
di pannelli (con/senza coperchio), rientro nel viewBox e disgiunzione
delle bounding box, sensibilita' al kerf, validazione (ValueError),
determinismo e geometria delle giunzioni (sedi del fondo, spalle e
linguette delle pareti).

Si esegue da engine/ con:  python -m pytest tests/test_laser_boxgen.py -q
(Stile e convenzioni come tests/test_laser.py.)
"""

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import svgpathtools
from app.services.laser.boxgen import BoxParams, build_box

# Parametri di riferimento: base 100x80, pareti alte 40, spessore 3,
# finger 10. Tutte le misure superano i vincoli di validazione e le
# giunzioni (sedi e linguette) restano libere dalle zone angolari.
_P = dict(width=100.0, depth=80.0, height=40.0, thickness=3.0,
          kerf=0.2, finger_size=10.0)


def _svg(lid=False):
    return build_box(BoxParams(lid=lid, **_P))


def _parse(tmp_path, svg, name="box.svg"):
    p = tmp_path / name
    p.write_text(svg, encoding="utf-8")
    paths, _attrs = svgpathtools.svg2paths(str(p))
    return paths


def _verts(cp):
    """Tutti i vertici (estremi dei segmenti) di un path svgpathtools.
    I nostri path sono solo M/L/Z, quindi i valori estremi del percorso
    stanno agli estremi dei segmenti: basta raccogliere p0/p1 di ogni
    lineetta (il segmento di chiusura Z e' incluso nell'iterazione)."""
    pts = []
    for seg in cp:
        pts.append(seg.point(0.0))
        pts.append(seg.point(1.0))
    return pts


def _distinct(cp):
    """Numero di vertici distinti (arrotondati a 3 decimali, come
    formattati in output, per eliminare il rumore di virgola mobile)."""
    return len({(round(p.real, 3), round(p.imag, 3)) for p in _verts(cp)})


def _bbox(cp):
    v = _verts(cp)
    xs = [p.real for p in v]
    ys = [p.imag for p in v]
    return (min(xs), max(xs), min(ys), max(ys))


def _viewbox(svg):
    """(minx, maxx, miny, maxy) del viewBox (unita' = mm, viewBox 1:1)."""
    m = re.search(r'viewBox="([0-9.]+) ([0-9.]+) ([0-9.]+) ([0-9.]+)"', svg)
    assert m, "viewBox non trovato nell'output"
    x, y, w, h = (float(v) for v in m.groups())
    return (x, x + w, y, y + h)


@pytest.mark.parametrize("lid", [False, True])
def test_output_svg(lid):
    """build_box restituisce una stringa SVG con almeno un path."""
    svg = _svg(lid)
    assert isinstance(svg, str)
    assert "<svg" in svg
    assert "<path" in svg


@pytest.mark.parametrize("lid", [False, True])
def test_svg2paths_chiuse(tmp_path, lid):
    """svgpathtools.svg2paths parse l'output; ogni path e' chiuso
    (start == end entro 1e-6)."""
    paths = _parse(tmp_path, _svg(lid))
    assert paths, "nessun path parseggiato"
    for cp in paths:
        assert cp.isclosed(), "path non chiuso"
        assert abs(cp.start - cp.end) < 1e-6, (cp.start, cp.end)


def test_numero_pannelli_senza_coperchio(tmp_path):
    """lid=False -> esattamente 5 pannelli chiusi (fondo + 4 pareti)."""
    assert len(_parse(tmp_path, _svg(False))) == 5


def test_numero_pannelli_con_coperchio(tmp_path):
    """lid=True -> esattamente 6 pannelli chiusi (5 + coperchio)."""
    assert len(_parse(tmp_path, _svg(True))) == 6


@pytest.mark.parametrize("lid", [False, True])
def test_dentro_viewbox_e_disgiunti(tmp_path, lid):
    """Ogni punto sta dentro il viewBox e le bounding box dei pannelli
    sono disgiunte a due a due (layout senza sovrapposizioni)."""
    svg = _svg(lid)
    paths = _parse(tmp_path, svg)
    vmin, vmax, ymin, ymax = _viewbox(svg)
    for cp in paths:
        for p in _verts(cp):
            assert vmin - 1e-9 <= p.real <= vmax + 1e-9, p
            assert ymin - 1e-9 <= p.imag <= ymax + 1e-9, p
    boxes = [_bbox(cp) for cp in paths]
    eps = 1e-6
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            # disgiunti se su almeno un asse i box non si sovrappongono
            separati = (b[0] - a[1], a[0] - b[1], b[2] - a[3], a[2] - b[3])
            assert any(g > -eps for g in separati), (i, j, a, b)


def test_sensibilita_kerf():
    """Un kerf diverso cambia l'output (pannelli e giunzioni ridotte)."""
    a = build_box(BoxParams(**{**_P, "kerf": 0.2}))
    b = build_box(BoxParams(**{**_P, "kerf": 0.5}))
    assert a != b


@pytest.mark.parametrize("overrides", [
    dict(width=1.0),          # width < 2*thickness
    dict(width=-5.0),         # dimensione negativa
    dict(finger_size=40.0),   # finger_size >= height
    dict(finger_size=0.0),    # finger_size <= 0
    dict(kerf=-0.1),          # kerf < 0
])
def test_validazione(overrides):
    """I vincoli violati sollevano ValueError."""
    with pytest.raises(ValueError):
        build_box(BoxParams(**{**_P, **overrides}))


def test_determinismo():
    """Stesse misure -> output byte-identico (niente timestamp/caso)."""
    a = build_box(BoxParams(**_P))
    b = build_box(BoxParams(**_P))
    assert a.encode("utf-8") == b.encode("utf-8")


@pytest.mark.parametrize("lid", [False, True])
def test_geometria_giunzioni(tmp_path, lid):
    """Il fondo ha le sedi di giunzione (piu' di 4 vertici) e almeno 3
    pareti hanno spalle + linguette (piu' di 9 vertici)."""
    paths = _parse(tmp_path, _svg(lid))
    bottom = paths[0]                                   # fondo sempre primo
    walls = [w for w in paths[1:] if _distinct(w) > 4]  # salta il coperchio
    assert walls, "nessuna parete riconosciuta"
    assert _distinct(bottom) > 4, _distinct(bottom)
    n = sum(1 for w in walls if _distinct(w) > 9)
    assert n >= 3, (n, [_distinct(w) for w in walls])
