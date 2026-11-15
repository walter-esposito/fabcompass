"""Test card3d FDM: business card -> STL ASCII (piatta + testo 5x7 + QR).

Verifica l'API pubblica di app.services.fdm.card3d (CardParams +
build_card_stl) senza toccare il resto del pipeline. Copre: forma dell'output
STL, struttura delle facet (parse manuale: 3 vertici e 12 float per block,
totale multiplo di 12), geometria (estensioni Z e XY attese dai parametri),
determinismo, e validazione (ValueError); i campi opzionali nuovi (lines:
fino a 4 righe con size proprio; icon: griglia bool nella zona sinistra) e
l'output byte-identico al codice originale quando i nuovi campi non sono
usati (snapshot sha256 sui set di parametri preesistenti).

Si esegue da engine/ con:  python -m pytest tests/test_fdm_card3d.py -q
(Stile e convenzioni come tests/test_fdm_qr3d.py; offline e veloce.)
"""

import base64
import hashlib
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import segno
from app.services.fdm.card3d import (FONT, _CONTENT_MARGIN, CardParams,
                                     build_card_stl, build_card_split,
                                     decode_icon_b64, raster_card)
from app.services.fdm.color_export import write_png

# Parametri di riferimento del pezzo d'esempio (ID-1 + QR; font 5.0: col
# margine contenuto di 2 mm l'area libera col QR e' ~34.1 mm)
_QR = "https://example.com"
_N = len(segno.make(_QR).matrix)  # lato matrice (25, v2)
_P = CardParams(name="WALTER", role="CEO", qr=_QR, font=5.0)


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


def _feat_verts(stl, p):
    """Vertici dei soli rilievi (z strettamente sopra la piastra base)."""
    return [v for v in _verts(stl) if v[2] > p.base + 1e-6]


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
    # 6 caratteri x font(5.5) = 33.0 mm <= area libera ~34.1 mm (36.1 -
    # margine contenuto 2 mm): nessuna eccezione
    p = CardParams(name="WALTER", qr=_QR, font=5.5)
    assert (p.width - (_N + 2 * 4) * p.qr_cell) - 2.0 - 33.0 > 1e-3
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

def _top_area(stl_text, z):
    """Area delle facce orizzontali alla quota z (impronta dei rilievi)."""
    v = _verts(stl_text)
    tot = 0.0
    for i in range(0, len(v), 3):
        a, b, c = v[i], v[i + 1], v[i + 2]
        if all(abs(q[2] - z) < 1e-6 for q in (a, b, c)):
            tot += abs((b[0] - a[0]) * (c[1] - a[1])
                       - (c[0] - a[0]) * (b[1] - a[1])) / 2.0
    return tot


def test_split_facet_count():
    # i rilievi del 3MF sono un solido unico (pareti interne tolte):
    # meno facet del pezzo unico, mai di piu'
    stl = _stl()
    base, feats = build_card_split(_P)
    assert base.count("facet normal") == 12
    assert feats.count("facet normal") > 12
    assert stl.count("facet normal") > 12


def test_split_stessa_geometria():
    stl = _stl()
    base, feats = build_card_split(_P)
    top = _P.base + _P.emboss
    # stessa impronta dei rilievi del pezzo unico
    assert _top_area(feats, top) == pytest.approx(_top_area(stl, top), abs=1e-6)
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

# --- compatibilita' byte: output identico al codice originale quando i
#     nuovi campi (lines/icon) non sono usati (snapshot sha256) ---

def _sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


_SNAP = {
    # (stl, base, feats): sha256 rimisurati col margine contenuto
#     _CONTENT_MARGIN (base plate e s3_empty invariati)
    "s1_default": (
        "179d7de83842b782a9913fd4e6c3c268f5f9afe5e3765c1815ae778310e66f77",
        "01196d81ae236afbe69ee3de3cca11152439dcd86c1b1b7091e7a0f3fd14c97b",
        "8c74a30c57b66b6c482277c928c6929c1d6ce1824a55b3ed62e032a97b43afa8",
    ),
    "s2_only_A": (
        "be2843ec166dee3e278d90e8a5f1f45a5442a222c5a9c976a1b2b8f7837c3391",
        "01196d81ae236afbe69ee3de3cca11152439dcd86c1b1b7091e7a0f3fd14c97b",
        "31f74e9c515c44473ef0db7b5c2d7835c73678b09f6345d2a0a15978a180367a",
    ),
    "s3_empty": (
        "4769aa975baa9b48585588426f1e6939225ad8f09d5f45e437d949178bb78fdb",
        "01196d81ae236afbe69ee3de3cca11152439dcd86c1b1b7091e7a0f3fd14c97b",
        "6a90a9a44ee9dff6412e42c4c334a7913c8b31605944fb7b16c5579499ff3ebd",
    ),
}


def test_snapshot_byte_identico_1():
    stl = _stl()
    base, feats = build_card_split(_P)
    assert _sha(stl) == _SNAP["s1_default"][0]
    assert _sha(base) == _SNAP["s1_default"][1]
    assert _sha(feats) == _SNAP["s1_default"][2]


def test_snapshot_byte_identico_2():
    p = CardParams(name="A")
    stl = build_card_stl(p)
    base, feats = build_card_split(p)
    assert _sha(stl) == _SNAP["s2_only_A"][0]
    assert _sha(base) == _SNAP["s2_only_A"][1]
    assert _sha(feats) == _SNAP["s2_only_A"][2]


def test_snapshot_byte_identico_3():
    p = CardParams()
    stl = build_card_stl(p)
    base, feats = build_card_split(p)
    assert _sha(stl) == _SNAP["s3_empty"][0]
    assert _sha(base) == _SNAP["s3_empty"][1]
    assert _sha(feats) == _SNAP["s3_empty"][2]

# --- righe aggiuntive (lines): fino a 4, ognuna col proprio size_mm ---

_LINES4 = [("VIA ROMA", 4.0), ("TEL 0123", 3.0),
           ("CITY", 2.5), ("WWW.EX.COM", 2.0)]


def test_4_righe_facet_cresce_z_invariata():
    # rispetto alla carta vuota (solo piastra base, 12 facet) le 4 righe
    # aggiungono facet; l'estensione Z resta 0..base+emboss
    base_n = build_card_stl(CardParams()).count("facet normal")
    stl = build_card_stl(CardParams(lines=_LINES4))
    assert stl.count("facet normal") > base_n
    assert stl.count("facet normal") % 12 == 0
    zs = [v[2] for v in _verts(stl)]
    # estensione Z invariata: da 0 a base + emboss
    assert max(zs) - min(zs) == pytest.approx(CardParams(lines=_LINES4).base
                                              + CardParams(lines=_LINES4).emboss,
                                              abs=1e-3)
    assert min(zs) == pytest.approx(0.0, abs=1e-3)


def test_riga_vuota_saltata():
    assert build_card_stl(CardParams(lines=[("", 3.0), ("A", 3.0)])) == \
        build_card_stl(CardParams(lines=[("A", 3.0)]))


def test_per_line_size_bbox():
    # una riga size 8 e' piu' alta (bbox y dei facet) di una size 2
    p8 = CardParams(lines=[("A", 8.0)])
    p2 = CardParams(lines=[("A", 2.0)])
    ext = {}
    for tag, p in (("s8", p8), ("s2", p2)):
        vs = _feat_verts(build_card_stl(p), p)
        ext[tag] = max(v[1] for v in vs) - min(v[1] for v in vs)
    assert ext["s8"] == pytest.approx(7.0 / 5.0 * 8.0, abs=1e-3)  # 11.2 mm
    assert ext["s2"] == pytest.approx(7.0 / 5.0 * 2.0, abs=1e-3)  # 2.8 mm
    assert ext["s8"] > 3 * ext["s2"]


def test_split_con_righe_e_icona():
    icon = [[True, False], [False, True]]
    p = CardParams(name="A", lines=[("B", 4.0)], icon=icon)
    stl = build_card_stl(p)
    base, feats = build_card_split(p)
    assert stl.count("facet normal") > 12
    assert base.count("facet normal") == 12      # solo la piastra
    assert feats.count("facet normal") > 12      # nome + riga + icona
    zf = [v[2] for v in _verts(feats)]
    assert min(zf) == pytest.approx(p.base, abs=1e-3)
    assert max(zf) == pytest.approx(p.base + p.emboss, abs=1e-3)

# --- icona laterale: griglia bool nella zona sinistra riservata ---

# 4x4 metta' accesa: 8 di 16 celle ON (~50%)
_ICON_HALF4 = [[True, True, False, False],
               [False, True, True, False],
               [True, False, False, True],
               [False, False, True, True]]

# 4x4 con 2 celle ON non adiacenti (angoli): nessun vertice condiviso
_ICON_ISO4 = [[True, False, False, False],
              [False, False, False, False],
              [False, False, False, False],
              [False, False, False, True]]


def test_icon_celle_solamente_nella_zona():
    p = CardParams(icon=_ICON_ISO4)
    stl = build_card_stl(p)
    vs = _feat_verts(stl, p)
    xs = [v[0] for v in vs]
    ys = [v[1] for v in vs]
    # zona icona: x in [3, 17] (margine 3 + 14 mm), y centrata [20, 34]
    assert min(xs) == pytest.approx(3.0, abs=1e-3)
    assert max(xs) == pytest.approx(17.0, abs=1e-3)
    assert min(ys) == pytest.approx(20.0, abs=1e-3)
    assert max(ys) == pytest.approx(34.0, abs=1e-3)
    # 2 celle ON non adiacenti -> 2 box: 4 vertici unici per box
    assert len(set(vs)) == 2 * 4


def test_icon_50_percento_celle():
    p = CardParams(icon=_ICON_HALF4)
    stl = build_card_stl(p)
    on = sum(1 for r in _ICON_HALF4 for v in r if v)
    assert on == 8
    # 12 facet della piastra + 12 per box: le celle accese sono unite in
    # rettangoli (fonts3d.grid_rects), quindi al massimo un box per cella
    boxes = (stl.count("facet normal") - 12) // 12
    assert 1 <= boxes <= on
    from app.services.fdm import fonts3d
    rects = fonts3d.grid_rects(_ICON_HALF4, 0.0, 0.0, 1.0)
    assert sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in rects) == on
    assert boxes == len(rects)


def test_icon_sposta_blocco_testo():
    p = CardParams(name="A", icon=_ICON_HALF4)
    stl = build_card_stl(p)
    vs = _feat_verts(stl, p)
    xs = {v[0] for v in vs}
    # il nome e' centrato nell'area libera [20, 85.6]: x0 = 20 + (85.6-20-6)/2
    x_name = 20.0 + (85.6 - 20.0 - 6.0) / 2.0
    assert any(abs(v - x_name) < 1e-3 for v in xs)
    # nessun rilievo nel gap tra zona icona (17) e inizio nome (52.8)
    assert not [v[0] for v in vs if 17.0 < v[0] < x_name - 1e-3]


def test_raster_card_icona():
    p = CardParams(icon=_ICON_HALF4)
    pixels, w, h = raster_card(p, (255, 255, 255), (0, 0, 0))
    s = 4  # px_per_mm default
    n_feat = 0
    for r in range(20 * s, 34 * s):
        for c in range(3 * s, 17 * s):
            if pixels[r][c] == (0, 0, 0):
                n_feat += 1
    # 8 celle ON di 3.5 mm (14 px): 8 x 14 x 14 pixel in feature_color
    assert n_feat == 8 * (14 * 14)
    # nulla fuori dalla zona icona (senza testo/QR)
    for r in range(h):
        for c in range(w):
            if 20 * s <= r < 34 * s and 3 * s <= c < 17 * s:
                continue
            assert pixels[r][c] == (255, 255, 255)


def test_raster_card_righe():
    p = CardParams(lines=[("A", 8.0)])
    pixels, w, h = raster_card(p, (255, 255, 255), (0, 0, 0))
    n_feat = sum(1 for r in pixels for px in r if px == (0, 0, 0))
    assert 0 < n_feat < w * h

# --- validazione dei nuovi campi (ValueError) ---

def test_5_righe_valueerror():
    with pytest.raises(ValueError, match="massimo 4"):
        build_card_stl(CardParams(lines=[("A", 3.0)] * 5))


def test_riga_size_fuori_range():
    with pytest.raises(ValueError, match="size_mm fuori range"):
        build_card_stl(CardParams(lines=[("A", 0.5)]))
    with pytest.raises(ValueError, match="size_mm fuori range"):
        build_card_stl(CardParams(lines=[("A", 10.5)]))


def test_righe_collide_qr():
    # riga di 25 caratteri x 3 mm = 75 mm: non sta nell'area libera (~36 mm)
    with pytest.raises(ValueError, match="testo troppo lungo per la card"):
        build_card_stl(CardParams(qr=_QR, lines=[("A" * 25, 3.0)]))


def test_icona_griglia_malformata():
    with pytest.raises(ValueError, match="icona"):
        build_card_stl(CardParams(icon=[[True, False], [True]]))
    with pytest.raises(ValueError, match="icona"):
        build_card_stl(CardParams(icon=[[1, 0], [0, 1]]))
    with pytest.raises(ValueError, match="icona"):
        build_card_stl(CardParams(icon=[]))


def test_icon_size_zero():
    with pytest.raises(ValueError, match="icon_size_mm"):
        build_card_stl(CardParams(icon=_ICON_HALF4, icon_size_mm=0.0))

# --- decode_icon_b64: base64 PNG 8-bit -> griglia bool 28x28 ---

def test_decode_icon_b64_ok():
    W = (255, 255, 255)
    B = (0, 0, 0)
    # quadranti: TL e BR bianchi, TR e BL neri
    px = [[W, W, B, B],
          [W, W, B, B],
          [B, B, W, W],
          [B, B, W, W]]
    b64 = base64.b64encode(write_png(px, 4, 4)).decode("ascii")
    grid, n = decode_icon_b64(b64)
    assert n == 28
    assert len(grid) == 28 and all(len(r) == 28 for r in grid)
    assert all(v in (True, False) for r in grid for v in r)
    # 2 quadranti ON (TL e BR) da 14x14: esattamente 392 celle su 784
    on = sum(1 for r in grid for v in r if v)
    assert on == 2 * 196
    assert grid[0][0] is True      # TL (bianco)
    assert grid[0][27] is False    # TR (nero)
    assert grid[27][0] is False    # BL (nero)
    assert grid[27][27] is True    # BR (bianco)


def test_decode_icon_b64_base64_ko():
    with pytest.raises(ValueError, match="base64"):
        decode_icon_b64("!!!non base64!!!")
    with pytest.raises(ValueError, match="base64"):
        decode_icon_b64(123)  # type: ignore[arg-type]


def test_decode_icon_b64_png_ko():
    b64 = base64.b64encode(b"NON-PNG").decode("ascii")
    with pytest.raises(ValueError, match="PNG"):
        decode_icon_b64(b64)

# --- lines: icona di riga e allineamento (nuovo) ---


def test_righe_2tupla_eq_4tupla_centro():
    a = build_card_stl(CardParams(qr=_QR, lines=[("TEL", 4.0)]))
    b = build_card_stl(CardParams(qr=_QR, lines=[
        ("TEL", 4.0, None, "centro")]))
    assert a == b
    c = build_card_stl(CardParams(qr=_QR, lines=[("TEL", 4.0,
                                                 "telefono")]))
    d = build_card_stl(CardParams(qr=_QR, lines=[
        ("TEL", 4.0, "telefono", "centro")]))
    assert c == d


def test_riga_3tupla_senza_icona_eq_2tupla():
    a = build_card_stl(CardParams(qr=_QR, lines=[("TEL", 4.0)]))
    b = build_card_stl(CardParams(qr=_QR, lines=[("TEL", 4.0, None)]))
    assert a == b


def test_riga_icona_bbox_e_testo_a_destra():
    p = CardParams(qr=_QR, lines=[("TEL", 4.0, "telefono", "sinistra")])
    vs = _feat_verts(build_card_stl(p), p)
    icon = [v for v in vs if v[0] < 9.0]
    text = [v for v in vs if v[0] >= 9.0]
    assert icon and text
    # quadrato icona 6 mm (size 4.0 * 1.5) contenente il glifo Material
    # (icone Material Symbols (2026-11-09): celle ON colonne 4..24 e righe
    # 3..23 su 28, cell = 6/28 mm): vertici = celle ON del glifo
    cell = 6.0 / 28.0
    assert min(v[0] for v in icon) == pytest.approx(2.0 + 4.0 * cell,
                                                    abs=1e-3)
    assert max(v[0] for v in icon) == pytest.approx(2.0 + 25.0 * cell,
                                                    abs=1e-3)
    assert min(v[1] for v in icon) == pytest.approx(20.4 + 3.0 * cell,
                                                    abs=1e-3)
    assert max(v[1] for v in icon) == pytest.approx(26.4 - 4.0 * cell,
                                                    abs=1e-3)
    # testo: margine 2 + icona 6 mm + spazio 2 mm -> bordo sinistro x = 10.0
    assert min(v[0] for v in text) == pytest.approx(10.0, abs=1e-3)


def test_riga_icona_margine_senza_icona_laterale():
    # senza icona laterale l'icona di riga (e il testo accanto) non e' a
    # filo del bordo sinistro: il quadrato icona parte da _CONTENT_MARGIN
    # dal bordo della carta (prima 0.0). Con il glifo Material (icone
    # Material Symbols (2026-11-09): celle ON colonne 4..24 su 28,
    # cell = 6/28 mm) il bordo ON del glifo sta a _CONTENT_MARGIN + 4*cell
    p = CardParams(lines=[("TEL", 4.0, "telefono", "sinistra")])
    vs = _feat_verts(build_card_stl(p), p)
    icon = [v for v in vs if v[0] < 9.0]
    assert icon
    cell = 6.0 / 28.0
    assert min(v[0] for v in icon) == pytest.approx(
        _CONTENT_MARGIN + 4.0 * cell, abs=1e-3)
    assert max(v[0] for v in icon) == pytest.approx(
        _CONTENT_MARGIN + 25.0 * cell, abs=1e-3)
    # minimo x di tutti i rilievi = il bordo ON del glifo (non il margine)
    assert min(v[0] for v in vs) == pytest.approx(
        _CONTENT_MARGIN + 4.0 * cell, abs=1e-3)


def test_riga_align_posizioni():
    area_w = 85.6 - (_N + 8) * 1.5
    lw = 3 * 4.0
    minx = {}
    for align in ("sinistra", "centro", "destra"):
        p = CardParams(qr=_QR, lines=[("TEL", 4.0, "telefono", align)])
        vs = [v for v in _feat_verts(build_card_stl(p), p)
              if v[0] >= 9.0]
        minx[align] = min(v[0] for v in vs)
    # zona testo: margine 2 + icona 6 + spazio 2 = 10 mm (x_start =
    # _CONTENT_MARGIN senza icona laterale)
    tx0 = _CONTENT_MARGIN + 6.0 + 2.0
    assert minx["sinistra"] < minx["centro"] < minx["destra"]
    assert minx["sinistra"] == pytest.approx(tx0, abs=1e-3)
    assert minx["centro"] == pytest.approx(
        tx0 + (area_w - tx0 - lw) / 2.0, abs=1e-3)
    assert minx["destra"] == pytest.approx(area_w - lw, abs=1e-3)


def test_riga_align_centro_senza_icona_posizione_originale():
    # senza icona il centro e' il centro dell'area libera
    # [_CONTENT_MARGIN, area_w] (margine sinistro del contenuto)
    area_w = 85.6 - (_N + 8) * 1.5
    x0 = _CONTENT_MARGIN + (area_w - _CONTENT_MARGIN - 3 * 4.0) / 2.0
    p = CardParams(qr=_QR, lines=[("TEL", 4.0, None, "centro")])
    vs = [v for v in _feat_verts(build_card_stl(p), p) if v[0] < 30.0]
    assert min(v[0] for v in vs) == pytest.approx(x0, abs=1e-3)


def test_riga_4_righe_icona_diverse():
    p = CardParams(qr=_QR, lines=[
        ("A", 2.0, "telefono", "sinistra"),
        ("B", 3.0, "email", "centro"),
        ("C", 4.0, "casa", "destra"),
        ("D", 5.0, "stella"),
    ])
    stl = build_card_stl(p)
    assert stl.count("facet normal") % 12 == 0


def test_riga_icona_sconosciuta_valueerror():
    with pytest.raises(ValueError, match="icona non supportata"):
        build_card_stl(CardParams(lines=[("A", 3.0, "niente")]))
    with pytest.raises(ValueError, match="icona non supportata"):
        build_card_stl(CardParams(lines=[("A", 3.0, "TELEFONO")]))


def test_riga_align_sconosciuto_valueerror():
    with pytest.raises(ValueError, match="align non supportato"):
        build_card_stl(CardParams(lines=[("A", 3.0, None, "basso")]))


def test_riga_5_elementi_valueerror():
    with pytest.raises(ValueError, match="lines"):
        build_card_stl(CardParams(
            lines=[("A", 3.0, "stella", "centro", "extra")]))


def test_riga_icona_testo_troppo_lungo_valueerror():
    # 20 x 3 = 60 mm: non sta nell'area libera a destra dell'icona
    with pytest.raises(ValueError, match="testo troppo lungo per la card"):
        build_card_stl(CardParams(
            qr=_QR, lines=[("A" * 20, 3.0, "telefono")]))


def test_riga_icona_split_features():
    p = CardParams(qr=_QR, lines=[("TEL", 4.0, "telefono", "sinistra")])
    base, feats = build_card_split(p)
    bvs = _verts(base)
    fvs = _verts(feats)
    # base = solo piastre 0..base; icona e testo sono nelle features
    # (icona di riga x in [2, 8] col margine _CONTENT_MARGIN, testo da 10)
    assert max(v[2] for v in bvs) == pytest.approx(p.base, abs=1e-6)
    assert any(v[0] < 9.0 for v in fvs)
    assert any(10.0 <= v[0] < 30.0 for v in fvs)


def test_raster_card_riga_icona():
    p = CardParams(qr=_QR, lines=[("TEL", 4.0, "telefono", "sinistra")])
    pixels, w, h = raster_card(p, (255, 255, 255), (0, 0, 0))
    s = 4
    # icona: y in [20.4, 26.4] mm, x in [2, 8] mm (margine _CONTENT_MARGIN)
    # -> righe y' = height - y
    r0 = int(round((54.0 - 26.4) * s))
    r1 = int(round((54.0 - 20.4) * s))
    n_icon = sum(1 for r in range(r0, r1)
                 for c in range(int(round(2.0 * s)), int(round(8.0 * s)))
                 if pixels[r][c] == (0, 0, 0))
    assert n_icon > 0
    # il gap tra icona (8 mm) e testo (10 mm) e' tutto base_color
    for r in range(r0, r1):
        for c in range(int(round(8.0 * s)), int(round(10.0 * s))):
            assert pixels[r][c] == (255, 255, 255)


def test_snapshot_righe_2tupla_4righe():
    # 4 righe come 2-tupla (forma pre-esistente): snapshot dell'output
    # (hash rimisurato col margine contenuto _CONTENT_MARGIN)
    p = CardParams(qr=_QR, lines=_LINES4)
    stl = build_card_stl(p)
    assert _sha(stl) == \
        "54e7a1df9a3fc615c0bbf8890e11a0b4ef181432767362f6f7a0414c8accbc9b"

# --- char_spacing: spaziatura orizzontale tra caratteri (mm, 0..5) ---


def test_char_spacing_default_zero():
    assert CardParams().char_spacing == 0.0


def test_char_spacing_nonzero_cambia_geometria():
    # con spaziatura non nulla i glifi non sono piu' a contatto:
    # l'output STL e' diverso
    assert build_card_stl(CardParams(name="ABC", char_spacing=2.0)) != \
        build_card_stl(CardParams(name="ABC"))


def test_char_spacing_negativo_valueerror():
    with pytest.raises(ValueError, match="char_spacing"):
        build_card_stl(CardParams(char_spacing=-0.1))


def test_char_spacing_eccessivo_valueerror():
    with pytest.raises(ValueError, match="char_spacing"):
        build_card_stl(CardParams(char_spacing=5.1))


def test_char_spacing_estremi_validi():
    # i due estremi del range 0..5 sono validi: nessuna eccezione
    build_card_stl(CardParams(name="ABC", char_spacing=5.0))
    build_card_stl(CardParams(name="ABC", char_spacing=0.0))


def test_char_spacing_allarga_testo():
    # stesso nome senza QR: il blocco testo e' centrato (si estende in
    # ambo i sensi) quindi si misura l'estensione X dei rilievi
    # (max_x - min_x dai vertici dell'STL, niente valori incostati):
    # e' strettamente maggiore con la spaziatura
    pa = CardParams(name="ABC")
    pb = CardParams(name="ABC", char_spacing=2.0)
    a = build_card_stl(pa)
    b = build_card_stl(pb)
    assert a != b
    xa = [v[0] for v in _feat_verts(a, pa)]
    xb = [v[0] for v in _feat_verts(b, pb)]
    assert (max(xb) - min(xb)) > (max(xa) - min(xa))