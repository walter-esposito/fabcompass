"""Test boxgen laser: generazione dello scatolo in SVG (mm).

Verifica l'API pubblica di app.services.laser.boxgen (BoxParams +
build_box) senza toccare il resto del pipeline. Copre: forma dell'output
SVG, parsibilita' con svgpathtools.svg2paths, chiusura dei path, numero
di pannelli (con/senza coperchio, con/senza divisori interni),
rientro nel viewBox e disgiunzione delle bounding box, sensibilita' al
kerf, validazione (ValueError, divisori inclusi), determinismo e
geometria delle giunzioni (sedi del fondo, spalle e linguette delle
pareti, divisori piatti con gioco di inserimento).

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


def _svg_div(dividers, lid=False):
    return build_box(BoxParams(lid=lid, dividers=dividers, **_P))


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


def _check_layout(svg, paths):
    """Ogni punto dentro il viewBox e bounding box dei pannelli
    disgiunte a due a due (layout senza sovrapposizioni)."""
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


@pytest.mark.parametrize("lid", [False, True])
def test_dentro_viewbox_e_disgiunti(tmp_path, lid):
    """Ogni punto sta dentro il viewBox e le bounding box dei pannelli
    sono disgiunte a due a due (layout senza sovrapposizioni)."""
    svg = _svg(lid)
    _check_layout(svg, _parse(tmp_path, svg))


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


# ---------------------------------------------------------------------
# Divisori interni (dividers): pannelli piatti che attraversano la
# depth e dividono la width in dividers+1 scomparti.

# Misure attese del divisore col setup di riferimento (mm):
# larghezza = depth - 2*thickness - kerf (apertura fronte/retro);
# altezza = height - kerf - 0.5 (gioco di inserimento _DIV_CLEARANCE).
_DIV_W = _P["depth"] - 2.0 * _P["thickness"] - _P["kerf"]
_DIV_H = _P["height"] - _P["kerf"] - 0.5


@pytest.mark.parametrize("dividers", [1, 2])
@pytest.mark.parametrize("lid", [False, True])
def test_divisori_numero_pannelli(tmp_path, dividers, lid):
    """dividers=N -> 5 + lid + N pannelli chiusi (ordine fisso: fondo,
    [coperchio], 4 pareti, poi div_1..div_N)."""
    paths = _parse(tmp_path, _svg_div(dividers, lid))
    assert len(paths) == 5 + (1 if lid else 0) + dividers


@pytest.mark.parametrize("dividers", [1, 2, 3])
def test_divisori_dentro_viewbox_e_disgiunti(tmp_path, dividers):
    """Con i divisori tutti i punti stanno nel viewBox e le bounding
    box restano disgiunte a due a due (layout senza sovrapposizioni)."""
    svg = _svg_div(dividers)
    _check_layout(svg, _parse(tmp_path, svg))


@pytest.mark.parametrize("dividers", [1, 2])
def test_divisori_misure(tmp_path, dividers):
    """I divisori sono gli ultimi pannelli, rettangoli piatti
    (4 vertici distinti) con la misura attesa: (depth - 2*thickness -
    kerf) x (height - kerf - 0.5)."""
    paths = _parse(tmp_path, _svg_div(dividers))
    divs = paths[-dividers:]
    assert len(divs) == dividers
    for cp in divs:
        assert _distinct(cp) == 4, _distinct(cp)
        mn_x, mx_x, mn_y, mx_y = _bbox(cp)
        assert abs((mx_x - mn_x) - _DIV_W) < 1e-6
        assert abs((mx_y - mn_y) - _DIV_H) < 1e-6


def test_divisori_sheet_cresce():
    """Con i divisori il telaio cresce: width (colonna propria) e
    height (righe aggiuntive) maggiori che con dividers=0, e l'height
    cresce col numero di divisori."""
    base = _viewbox(_svg(False))
    w1 = _viewbox(_svg_div(1))
    w2 = _viewbox(_svg_div(2))
    assert w1[1] > base[1]      # width telaio maggiore
    assert w1[3] > base[3]      # height telaio maggiore
    assert w2[3] > w1[3]        # un divisore in piu' -> riga in piu'


def test_divisori_zero_identico():
    """dividers=0 (o campo assente) -> output byte-identico
    all'output originale, con e senza coperchio."""
    assert build_box(BoxParams(**_P)) == build_box(
        BoxParams(dividers=0, **_P))
    assert build_box(BoxParams(lid=True, **_P)) == build_box(
        BoxParams(lid=True, dividers=0, **_P))


@pytest.mark.parametrize("dividers", [1, 2])
def test_divisori_determinismo(dividers):
    """Stesse misure con divisori -> output byte-identico."""
    a = build_box(BoxParams(dividers=dividers, **_P))
    b = build_box(BoxParams(dividers=dividers, **_P))
    assert a.encode("utf-8") == b.encode("utf-8")


@pytest.mark.parametrize("overrides", [
    dict(dividers=-1),                         # negativo
    dict(dividers=1.5),                        # non intero
    dict(dividers="2"),                        # non intero
    dict(dividers=True),                       # bool, non un int
    dict(width=8.5, dividers=1),               # width insufficiente (1)
    dict(width=11.0, dividers=2),              # width insufficiente (2)
    dict(depth=6.1, dividers=1),               # depth: apertura < kerf
    dict(height=0.7, finger_size=0.5,
         dividers=1),                          # height < kerf + gioco
])
def test_divisori_validazione(overrides):
    """I vincoli sui divisori violati sollevano ValueError."""
    with pytest.raises(ValueError):
        build_box(BoxParams(**{**_P, **overrides}))


def test_divisori_messaggio_width():
    """Il vincolo di width riporta un messaggio chiaro (ASCII, senza
    accenti)."""
    with pytest.raises(ValueError, match="width insufficiente"):
        build_box(BoxParams(**{**_P, "width": 8.5, "dividers": 1}))

# ---------------------------------------------------------------------
# Divisori orizzontali (dividers_horiz): pannelli che attraversano la
# width e dividono la depth in dividers_horiz+1 scomparti. Se anche
# dividers > 0 i divisori sono INCROCIATI con giunto a incastro a croce
# (cross-lap): ogni pannello resta singolo (div_1..div_N +
# divh_1..divh_N) e gli incavi di meta' altezza (verticali dal bordo
# basso, orizzontali dal bordo alto) risolvono gli incroci senza
# sovrapposizioni.


def _svg_divh(dividers, dividers_horiz, lid=False):
    return build_box(
        BoxParams(lid=lid, dividers=dividers,
                  dividers_horiz=dividers_horiz, **_P))


@pytest.mark.parametrize(
    ("dividers", "dividers_horiz", "count"),
    [
        (0, 0, 5),   # base: fondo + 4 pareti
        (2, 0, 7),   # solo verticali: 5 + 2
        (0, 2, 7),   # solo orizzontali: 5 + 2
        (2, 2, 9),   # incrociati: 5 + 2 + 2 (pannelli singoli, incavi)
    ],
)
def test_divisori_orizzontali_numero_pannelli(dividers, dividers_horiz, count):
    """Conteggio pannelli: 5 (base), 5+N (una sola famiglia) e
    5 + n_v + n_h (divisori incrociati: pannelli singoli con incavi)."""
    svg = _svg_divh(dividers, dividers_horiz)
    assert svg.count("<path") == count


def test_divisori_incrociati_incavi(tmp_path):
    """Incrociati: ogni pannello divisore ha incavi (piu' di 4 vertici
    distinti); una singola famiglia resta un rettangolo piatto
    (esattamente 4 vertici distinti)."""
    paths = _parse(tmp_path, _svg_divh(2, 2))
    for cp in paths[-4:]:
        assert _distinct(cp) > 4, _distinct(cp)
    plain = _parse(tmp_path, _svg_divh(2, 0))
    for cp in plain[-2:]:
        assert _distinct(cp) == 4, _distinct(cp)


def test_divisori_incrociati_bbox_invariato(tmp_path):
    """Incrociati: la bounding box di ogni pannello resta quella del
    rettangolo pieno (gli incavi sono ritagliati dai bordi):
    verticali (depth - 2*thickness - kerf) x (height - kerf - 0.5),
    orizzontali (width - 2*thickness - kerf) x (height - kerf - 0.5)."""
    hw = _P["width"] - 2.0 * _P["thickness"] - _P["kerf"]
    paths = _parse(tmp_path, _svg_divh(2, 2))
    for cp in paths[-4:-2]:  # verticali (div_1, div_2)
        mn_x, mx_x, mn_y, mx_y = _bbox(cp)
        assert abs((mx_x - mn_x) - _DIV_W) < 1e-6
        assert abs((mx_y - mn_y) - _DIV_H) < 1e-6
    for cp in paths[-2:]:  # orizzontali (divh_1, divh_2)
        mn_x, mx_x, mn_y, mx_y = _bbox(cp)
        assert abs((mx_x - mn_x) - hw) < 1e-6
        assert abs((mx_y - mn_y) - _DIV_H) < 1e-6


def test_divisori_orizzontali_zero_identico():
    """Baseline byte-identico: dividers=0 e dividers_horiz=0 -> output
    identico al default, con 5 pannelli (fondo + 4 pareti)."""
    base = build_box(BoxParams(**_P))
    assert base.count("<path") == 5
    assert build_box(BoxParams(dividers=0, dividers_horiz=0, **_P)) == base
    assert build_box(BoxParams(dividers_horiz=0, **_P)) == base


@pytest.mark.parametrize("dividers", [1, 2])
def test_divisori_orizzontali_determinismo(dividers):
    """Stesse misure con divisori incrociati -> output byte-identico."""
    a = _svg_divh(dividers, 2)
    b = _svg_divh(dividers, 2)
    assert a.encode("utf-8") == b.encode("utf-8")


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        (dict(dividers_horiz=1.5), "dividers_horiz deve essere un intero"),
        (dict(dividers_horiz="2"), "dividers_horiz deve essere un intero"),
        (dict(dividers_horiz=True), "dividers_horiz deve essere un intero"),
        (dict(dividers_horiz=-1), "dividers_horiz non puo' essere negativo"),
        (dict(width=6.1, depth=150.0, height=80.0, dividers_horiz=1),
         "width insufficiente per i divisori orizzontali"),
        (dict(width=200.0, depth=10.0, height=80.0, dividers_horiz=2),
         "divisori orizzontali"),  # depth insufficiente per 2
        (dict(width=200.0, depth=12.5, height=80.0, dividers=1,
              dividers_horiz=2),
         "spaziatura insufficiente tra i divisori incrociati"),
    ],
)
def test_divisori_orizzontali_validazione(overrides, match):
    """I vincoli sui divisori orizzontali violati sollevano ValueError
    col messaggio atteso."""
    with pytest.raises(ValueError, match=match):
        build_box(BoxParams(**{**_P, **overrides}))