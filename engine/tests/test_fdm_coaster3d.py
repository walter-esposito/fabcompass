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

import base64
import math
import os
import re
import struct
import sys
import zlib

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.fdm.coaster3d import (
    CoasterParams,
    _layout,
    _square_points,
    boolean_circle_minus_circle,
    build_coaster_stl,
    build_coaster_split,
    circle_points,
    raster_coaster,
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
    stl = build_coaster_stl(CoasterParams(text="ABC", hole_y_mm=-20.0))
    lines = stl.splitlines()
    assert isinstance(stl, str)
    assert lines[0] == "solid orcaforge_coaster"
    assert lines[-1] == "endsolid orcaforge_coaster"
    assert stl.endswith("\n")


def test_facet_struttura():
    # 512 facet per la base anellata col foro spostato in bordo
    # (64 spigoli per anello); i rilievi aggiungono multipli di 12
    facets = _facets(build_coaster_stl(CoasterParams(text="ABC",
                                                     hole_y_mm=-20.0)))
    assert len(facets) > 0
    assert (len(facets) - 512) % 12 == 0


def test_numero_facet_base():
    # base con foro: 4 anelli di 72 spigoli = 576 facet; senza foro 288
    assert len(_facets(build_coaster_stl(CoasterParams()))) == 576
    assert len(_facets(build_coaster_stl(CoasterParams(hole=0.0)))) == 288


def test_estensioni_con_testo():
    stl = build_coaster_stl(CoasterParams(text="ABC", hole_y_mm=-20.0))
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
    p = CoasterParams(text="ABC", qr="https://example.com", diameter=120.0,
                      hole_y_mm=-55.0)
    assert build_coaster_stl(p) == build_coaster_stl(p)


def test_testi_diversi_output_diversi():
    assert build_coaster_stl(CoasterParams(text="ABC", hole_y_mm=-20.0)) != \
        build_coaster_stl(CoasterParams(text="ABD", hole_y_mm=-20.0))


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
    dict(text="A"),
    dict(text="A", hole_x_mm=100.0),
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
    "foro_centrale_con_testo",
    "foro_fuori_bordo",
])
def test_validazione_valueerror(params):
    with pytest.raises(ValueError):
        build_coaster_stl(CoasterParams(**params))

# ---------------------------------------------------------------------------
# build_coaster_split (base + features in 2 STL) e raster_coaster (canvas 2D)
# ---------------------------------------------------------------------------


def _facets_named(stl):
    """Parse facet da STL ASCII con solid name arbitrario (i file split).

    Stessa validazione di _facets (righe note, numeri a 3 decimali) ma accetta
    i nomi solid generici: i solidi di build_coaster_split si chiamano
    orcaforge_coaster_base / orcaforge_coaster_features.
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
        elif s.startswith("solid ") or s.startswith("endsolid "):
            pass
        else:
            raise AssertionError(f"riga non valida: {line!r}")
    assert cur is None
    return facets


def test_split_somma_facet():
    # base identica a quella del pezzo unico; i rilievi del 3MF sono un
    # solido unico chiuso con la stessa impronta (area in pianta) dei box
    for params in (CoasterParams(),
                   CoasterParams(text="ABC", hole_y_mm=-20.0),
                   CoasterParams(text="ABC", hole=0.0),
                   CoasterParams(text="A", qr="https://example.com",
                                 diameter=120.0, hole_y_mm=-55.0)):
        base, feats = build_coaster_split(params)
        whole = _facets(build_coaster_stl(params))
        nb = len(_facets_named(base))
        assert whole[:nb] == _facets_named(base)
        top = params.thickness + params.emboss

        def area(fs):
            return sum(abs((b[0] - a[0]) * (c[1] - a[1])
                           - (c[0] - a[0]) * (b[1] - a[1])) / 2.0
                       for a, b, c in fs if all(abs(v[2] - top) < 1e-6
                                                for v in (a, b, c)))
        assert area(_facets_named(feats)) == pytest.approx(area(whole[nb:]),
                                                           abs=1e-3)


def test_split_z_base_e_features():
    # base: nessun vertice sopra thickness; features: nessun vertice sotto
    p = CoasterParams(text="ABC", qr="A", diameter=120.0, hole_y_mm=-55.0)
    base, feats = build_coaster_split(p)
    zf = [v[2] for f in _facets_named(base) for v in f]
    assert max(zf) == pytest.approx(p.thickness, abs=1e-6)
    assert all(z <= p.thickness + 1e-6 for z in zf)
    zt = [v[2] for f in _facets_named(feats) for v in f]
    assert min(zt) == pytest.approx(p.thickness, abs=1e-6)
    assert all(z >= p.thickness - 1e-6 for z in zt)


def test_split_forma_file():
    # due STL ASCII validi, solid name propri, stessa forma del builder 3D
    base, feats = build_coaster_split(CoasterParams(text="A",
                                                    hole_y_mm=-20.0))
    assert base.splitlines()[0] == "solid orcaforge_coaster_base"
    assert base.splitlines()[-1] == "endsolid orcaforge_coaster_base"
    assert feats.splitlines()[0] == "solid orcaforge_coaster_features"
    assert feats.splitlines()[-1] == "endsolid orcaforge_coaster_features"
    assert base.endswith("\n") and feats.endswith("\n")


def test_split_senza_rilievi():
    # senza testo/QR: features a 0 facet, base identica all'output combinato
    base, feats = build_coaster_split(CoasterParams())
    assert len(_facets_named(base)) == 576
    assert len(_facets_named(feats)) == 0
    assert base.splitlines()[1:-1] == \
        build_coaster_stl(CoasterParams()).splitlines()[1:-1]


def test_split_determinismo():
    p = CoasterParams(text="ABC", qr="https://example.com", diameter=120.0,
                      hole_y_mm=-55.0)
    assert build_coaster_split(p) == build_coaster_split(p)


def test_split_validazione_valueerror():
    # stessi ValueError del builder combinato
    with pytest.raises(ValueError):
        build_coaster_split(CoasterParams(text="A" * 12, qr="A"))
    with pytest.raises(ValueError):
        build_coaster_split(CoasterParams(hole=25.0))
    with pytest.raises(ValueError):
        build_coaster_split(CoasterParams(text="A\u00d6"))

_BASE = (200, 100, 50)
_FEAT = (10, 200, 30)
_WHITE = (255, 255, 255)


def test_raster_forma_default():
    # default: canvas quadrata int(50*4)=200, corner fuori dal disco bianchi
    canvas, w, h = raster_coaster(CoasterParams(), _BASE, _FEAT)
    assert w == h == int(50 * 4)
    assert len(canvas) == h
    for row in canvas:
        assert len(row) == w
    assert canvas[0][0] == _WHITE
    assert canvas[0][w - 1] == _WHITE
    assert canvas[h - 1][0] == _WHITE
    assert canvas[h - 1][w - 1] == _WHITE


def test_raster_centro_base_color():
    # senza foro: il pixel centrale e' dentro il disco = base_color
    canvas, w, h = raster_coaster(CoasterParams(hole=0.0), _BASE, _FEAT)
    mid = w // 2
    assert canvas[mid][mid] == _BASE
    assert canvas[mid + 10][mid] == _BASE  # ~2.6 mm dal centro: nel disco


def test_raster_foro_centrale():
    # il foro e' concentrico (centrato nell'origine, come nel builder 3D):
    # col foro di default (6 mm) il pixel centrale e' bianco e appena fuori
    # dal raggio foro torna base_color
    canvas, w, h = raster_coaster(CoasterParams(), _BASE, _FEAT)
    mid = w // 2
    assert canvas[mid][mid] == _WHITE
    off = int(4.0 * 4) + 1  # ~4.4 mm dal centro: fuori dal foro, nel disco
    assert canvas[mid + off][mid] == _BASE


def test_raster_testo_feature_color():
    # con testo "A" ci sono pixel feature_color (e non tutta la canvas)
    canvas, w, h = raster_coaster(CoasterParams(text="A", hole_y_mm=-20.0),
                                                _BASE, _FEAT)
    cnt = sum(1 for row in canvas for px in row if px == _FEAT)
    assert cnt > 0
    assert cnt < w * h


def test_raster_qr_feature_color():
    # col QR ci sono pixel feature_color
    canvas, w, h = raster_coaster(CoasterParams(qr="https://example.com",
                                               diameter=120.0,
                                               hole_y_mm=-55.0),
                                  _BASE, _FEAT)
    cnt = sum(1 for row in canvas for px in row if px == _FEAT)
    assert cnt > 0


def test_raster_senza_rilievi_solo_disco():
    # testo e QR vuoti: solo disco e foro, zero pixel feature_color
    canvas, w, h = raster_coaster(CoasterParams(), _BASE, _FEAT)
    assert all(px != _FEAT for row in canvas for px in row)


def test_raster_determinismo():
    p = CoasterParams(text="A", qr="A", diameter=120.0, hole_y_mm=-55.0)
    assert raster_coaster(p, _BASE, _FEAT) == raster_coaster(p, _BASE, _FEAT)


def test_raster_validazione_valueerror():
    with pytest.raises(ValueError):
        raster_coaster(CoasterParams(), _BASE, _FEAT, px_per_mm=0)
    with pytest.raises(ValueError):
        raster_coaster(CoasterParams(), (1, 2), _FEAT)
    with pytest.raises(ValueError):
        raster_coaster(CoasterParams(), _BASE, (1, 2, 300))
    with pytest.raises(ValueError):
        raster_coaster(CoasterParams(hole=25.0), _BASE, _FEAT)


def test_shape_validation():
    with pytest.raises(ValueError) as ei:
        build_coaster_stl(CoasterParams(shape="oval"))
    assert "shape deve essere 'tondo' o 'quadrato'" in str(ei.value)


def test_text_pos_validation():
    with pytest.raises(ValueError) as ei:
        build_coaster_stl(CoasterParams(text_pos="x"))
    assert "text_pos deve essere 'lato', 'sopra' o 'sotto'" in str(ei.value)


def test_icona_validation():
    with pytest.raises(ValueError) as ei:
        build_coaster_stl(CoasterParams(icona="foo"))
    assert "icona non valida: foo" in str(ei.value)

# ---------------------------------------------------------------------------
# shape="quadrato": base quadrata (step 2)
# ---------------------------------------------------------------------------


def test_square_points_n4():
    # 4 punti: i centri dei 4 lati, CCW dal centro del lato +x
    pts = _square_points(0.0, 0.0, 25.0, 4)
    expected = [(25.0, 0.0), (0.0, 25.0), (-25.0, 0.0), (0.0, -25.0)]
    assert len(pts) == 4
    for (x, y), (ex, ey) in zip(pts, expected):
        assert abs(x - ex) <= 1e-6
        assert abs(y - ey) <= 1e-6


def test_square_points_72():
    # 72 punti distinti: ogni punto sta su uno dei 4 lati del quadrato
    pts = _square_points(0.0, 0.0, 25.0, 72)
    assert len(pts) == 72
    assert len(set(pts)) == 72
    for x, y in pts:
        assert abs(max(abs(x), abs(y)) - 25.0) <= 1e-6


def test_quadrato_stl_smoke():
    # base quadrata senza foro: STL ASCII valido (solid/endsolid/facet)
    stl = build_coaster_stl(CoasterParams(text="A", qr="", shape="quadrato",
                                          side=50.0, hole=0.0))
    assert stl.startswith("solid")
    assert stl.splitlines()[-1].startswith("endsolid")
    assert "facet normal" in stl


def test_quadrato_with_hole():
    # base quadrata col foro concentrico (6 mm): STL ASCII valido
    stl = build_coaster_stl(CoasterParams(shape="quadrato", side=50.0,
                                          hole=6.0))
    assert stl.startswith("solid")
    assert stl.splitlines()[-1].startswith("endsolid")
    assert len(_facets(stl)) > 0

# ---------------------------------------------------------------------------
# text_pos sopra/sotto: layout impilato (step 3)
# ---------------------------------------------------------------------------


def test_stacked_block_taller():
    # impilato: il blocco e' piu' alto e non piu' largo del layout lato
    pl = _layout(CoasterParams(text="A", qr="https://x.y", diameter=80.0,
                               hole=0.0, text_pos="lato"))
    ps = _layout(CoasterParams(text="A", qr="https://x.y", diameter=80.0,
                               hole=0.0, text_pos="sopra"))
    assert ps.block_h > pl.block_h
    assert ps.block_w <= pl.block_w


def test_sopra_smoke():
    # sopra: testo sopra il QR -> STL ASCII valido
    stl = build_coaster_stl(CoasterParams(text="HI", qr="https://x.y",
                                          diameter=80.0, hole=0.0,
                                          text_pos="sopra"))
    assert stl.startswith("solid")
    assert stl.splitlines()[-1].startswith("endsolid")
    assert "facet normal" in stl


def test_sotto_smoke():
    # sotto: testo sotto il QR -> STL ASCII valido
    stl = build_coaster_stl(CoasterParams(text="HI", qr="https://x.y",
                                          diameter=80.0, hole=0.0,
                                          text_pos="sotto"))
    assert stl.startswith("solid")
    assert stl.splitlines()[-1].startswith("endsolid")
    assert "facet normal" in stl


def test_no_qr_textpos_noop():
    # senza QR: text_pos e' un no-op, la riga resta centrata nell'origine
    p = CoasterParams(text="HI", qr="", diameter=80.0, hole=0.0,
                      text_pos="sotto")
    L = _layout(p)
    assert L.block_h == L.line_h
    assert build_coaster_stl(p).startswith("solid")

# ---------------------------------------------------------------------------
# logo: PNG base64 -> griglia 28x28 (decode_icon_b64 di card3d)
# ---------------------------------------------------------------------------


def _logo_px():
    """Griglia 28x28 8-bit (riga 0 = alto): quadranti TL/BR bianchi (255),
    TR/BL neri (0) -> 392 celle ON nella griglia bool 28x28 (1:1)."""
    return [[255 if (r < 14) == (c < 14) else 0
             for c in range(28)] for r in range(28)]


def _png_b64(px):
    """PNG 8-bit grayscale 28x28 in base64, solo stdlib (struct+zlib).

    px: 28 righe di 28 int 0..255 (riga 0 = alto); IHDR colortype 0
    (grayscale), bit depth 8, filtro 0 per riga, IDAT compresso con zlib
    (livello 9), CRC32 per chunk.
    """
    w = h = len(px)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(row) for row in px)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    return base64.b64encode(png).decode("ascii")


_LOGO_B64 = _png_b64(_logo_px())


def _n_features(canvas):
    """Numero di pixel feature_color (0,0,0) nel canvas."""
    return sum(1 for row in canvas for v in row if v == (0, 0, 0))


def test_logo_lato_smoke():
    # lato: testo+QR+logo -> STL valido, piu' facet del caso senza logo e
    # 2 build byte-identiche
    p = CoasterParams(text="HI", qr="https://x.y", diameter=100.0, hole=0.0,
                      logo_b64=_LOGO_B64)
    stl = build_coaster_stl(p)
    assert stl.startswith("solid")
    assert stl.splitlines()[-1].startswith("endsolid")
    assert len(_facets(stl)) > len(_facets(build_coaster_stl(
        CoasterParams(text="HI", qr="https://x.y", diameter=100.0,
                      hole=0.0))))
    assert stl == build_coaster_stl(p)


def test_logo_sopra_smoke():
    # sopra: testo+QR+logo -> STL valido, piu' facet, 2 build identiche
    p = CoasterParams(text="HI", qr="https://x.y", diameter=100.0, hole=0.0,
                      text_pos="sopra", logo_b64=_LOGO_B64)
    stl = build_coaster_stl(p)
    assert stl.startswith("solid")
    assert stl.splitlines()[-1].startswith("endsolid")
    assert len(_facets(stl)) > len(_facets(build_coaster_stl(
        CoasterParams(text="HI", qr="https://x.y", diameter=100.0,
                      hole=0.0, text_pos="sopra"))))
    assert stl == build_coaster_stl(p)


def test_logo_sotto_smoke():
    # sotto: testo+QR+logo -> STL valido, piu' facet, 2 build identiche
    p = CoasterParams(text="HI", qr="https://x.y", diameter=100.0, hole=0.0,
                      text_pos="sotto", logo_b64=_LOGO_B64)
    stl = build_coaster_stl(p)
    assert stl.startswith("solid")
    assert stl.splitlines()[-1].startswith("endsolid")
    assert len(_facets(stl)) > len(_facets(build_coaster_stl(
        CoasterParams(text="HI", qr="https://x.y", diameter=100.0,
                      hole=0.0, text_pos="sotto"))))
    assert stl == build_coaster_stl(p)


def test_logo_only_centered():
    # solo logo (senza testo/QR): i pixel feature del raster stanno dentro
    # la zona centrale di lato logo_size (15 mm), centrata nell'origine
    p = CoasterParams(text="", qr="", diameter=80.0, hole=0.0,
                      logo_b64=_LOGO_B64, logo_size=15.0)
    canvas, size, _ = raster_coaster(p, base_color=(255, 255, 255),
                                     feature_color=(0, 0, 0), px_per_mm=4)
    cm = (size - 1) / 2.0
    r = p.logo_size / 2.0
    assert _n_features(canvas) > 0
    for py in range(size):
        for px in range(size):
            if canvas[py][px] == (0, 0, 0):
                assert abs(px - cm) / 4.0 <= r + 0.25
                assert abs(cm - py) / 4.0 <= r + 0.25


def test_logo_b64_invalid():
    # base64 non valido: ValueError (messaggio in italiano di card3d)
    with pytest.raises(ValueError):
        build_coaster_stl(CoasterParams(logo_b64="!!!!"))


def test_logo_size_zero():
    # logo_size = 0: ValueError col messaggio esatto
    with pytest.raises(ValueError) as ei:
        build_coaster_stl(CoasterParams(logo_b64=_LOGO_B64, logo_size=0.0))
    assert str(ei.value) == "logo_size deve essere > 0"


def test_logo_overflow():
    # diametro 50 + logo 40 mm + testo: il fit alzza "testo troppo lungo"
    with pytest.raises(ValueError) as ei:
        build_coaster_stl(CoasterParams(text="HI", qr="", diameter=50.0,
                                        hole=0.0, logo_b64=_LOGO_B64,
                                        logo_size=40.0))
    assert str(ei.value) == "testo troppo lungo"


def test_logo_raster():
    # lato con testo+QR+logo: pixel feature sopra la banda (il logo) e
    # conteggio feature > caso senza logo
    p = CoasterParams(text="HI", qr="https://x.y", diameter=100.0, hole=0.0,
                      logo_b64=_LOGO_B64)
    canvas, size, _ = raster_coaster(p, base_color=(255, 255, 255),
                                     feature_color=(0, 0, 0), px_per_mm=4)
    c0, _, _ = raster_coaster(CoasterParams(text="HI", qr="https://x.y",
                                            diameter=100.0, hole=0.0),
                              base_color=(255, 255, 255),
                              feature_color=(0, 0, 0), px_per_mm=4)
    assert _n_features(canvas) > _n_features(c0)
    # banda testo/QR centrata nell'origine: bordo superiore =
    # (block_h senza logo)/2 = (block_h - gap - logo_size)/2; il logo
    # sta sopra la banda
    L = _layout(p)
    top = (L.block_h - (2.0 + p.logo_size)) / 2.0
    cm = (size - 1) / 2.0
    sopra = 0
    for py in range(size):
        if (cm - py) / 4.0 <= top:
            continue
        sopra += sum(1 for v in canvas[py] if v == (0, 0, 0))
    assert sopra > 0


# ---------------------------------------------------------------------------
# icona: glifo dot-matrix di card_icons (28x28) a sinistra della riga testo
# ---------------------------------------------------------------------------


def test_icona_lato_smoke():
    # lato: testo+QR+icona -> STL ok, piu' facet del caso equivalente senza
    # icona, e 2 build byte-identiche (determinismo)
    p = CoasterParams(text="HI", qr="https://x.y", diameter=100.0, hole=0.0,
                      icona="stella")
    stl = build_coaster_stl(p)
    assert stl.startswith("solid")
    assert stl.splitlines()[-1].startswith("endsolid")
    assert len(_facets(stl)) > len(_facets(build_coaster_stl(
        CoasterParams(text="HI", qr="https://x.y", diameter=100.0,
                      hole=0.0))))
    assert stl == build_coaster_stl(p)


def test_icona_sopra_smoke():
    # sopra: testo+QR+icona -> si costruisce ed e' deterministico
    p = CoasterParams(text="HI", qr="https://x.y", diameter=100.0, hole=0.0,
                      text_pos="sopra", icona="stella")
    stl = build_coaster_stl(p)
    assert stl.startswith("solid")
    assert stl.splitlines()[-1].startswith("endsolid")
    assert stl == build_coaster_stl(p)


def test_icona_no_text_noop():
    # senza testo l'icona e' ignorata: STL byte-identico al caso senza
    # icona
    a = build_coaster_stl(CoasterParams(text="", qr="", diameter=80.0,
                                         hole=0.0, icona="stella"))
    b = build_coaster_stl(CoasterParams(text="", qr="", diameter=80.0,
                                         hole=0.0))
    assert a == b


def test_icon_logo_combined():
    # icona + logo + testo + QR (sopra, quadrato): si costruisce ed e'
    # deterministico
    p = CoasterParams(text="HI", qr="https://x.y", diameter=120.0, hole=0.0,
                      side=120.0, shape="quadrato", text_pos="sopra",
                      icona="telefono", logo_b64=_LOGO_B64)
    stl = build_coaster_stl(p)
    assert stl.startswith("solid")
    assert stl.splitlines()[-1].startswith("endsolid")
    assert stl == build_coaster_stl(p)
