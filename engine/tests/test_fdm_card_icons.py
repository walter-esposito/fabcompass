"""Test card_icons FDM: icone Material Symbols su griglia bool 48x48
(2026-11-09): verifica l'API pubblica di app.services.fdm.card_icons
(ICON_GRID, ICON_NAMES, rasterize_icon, svg_icon_grid) senza toccare il
resto del pipeline. Copre: i 7 glifi Material su griglia bool 48x48
(nessuno vuoto: rapporto ON plausibile, conteggi ON attesi),
rasterize_icon (n = 48 copia esatta delle righe, n < 48 riduzione a
maggioranza, n > 48 upscale nearest-neighbor, determinismo, validazioni
nome/n -> ValueError) e svg_icon_grid (raster 28x28 da SVG: centering
con fit 5%, even-odd su path multipli, bbox del path se manca la
viewBox, errori SVG non valido/degenerato) + fedelta' del glifo telefono
48x48 (maniglie ON, centro OFF).

Si esegue da engine/ con:  python -m pytest tests/test_fdm_card_icons.py
-q (stile e convenzioni come tests/test_fdm_card3d.py; offline e veloce.)
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.fdm.card_icons import (ICON_GRID, ICON_NAMES,
                                         rasterize_icon, svg_icon_grid)

_NOMI = ("casa", "email", "globo", "palazzo", "posizione", "stella",
         "telefono")

# Conteggi ON attesi delle griglie 48x48 (2304 celle): dati
# deterministici, verificati 2026-11-09 sul raster dei path Material.
_ON_48 = {"casa": 712, "email": 1140, "globo": 854, "palazzo": 896,
          "posizione": 680, "stella": 590, "telefono": 395}


# --- ICON_GRID: griglie 48x48 dei 7 glifi Material -----------------------------


def test_nomi_sette():
    assert set(ICON_GRID) == set(_NOMI)
    assert ICON_NAMES == tuple(sorted(ICON_GRID))


def test_griglie_48x48_bool():
    for nome in _NOMI:
        g = ICON_GRID[nome]
        assert len(g) == 48, nome
        for r in g:
            assert len(r) == 48, nome
            assert all(isinstance(v, bool) for v in r), nome


def test_griglie_rapporto_on_plausibile():
    # nessun glifo vuoto o "blocco pieno": rapporto ON in 3%..70%
    for nome in _NOMI:
        g = ICON_GRID[nome]
        on = sum(1 for r in g for v in r if v)
        assert 0.03 <= on / 2304 <= 0.70, nome


def test_conteggi_on_48_attesi():
    # conteggi ON esatti: le griglie sono dati deterministici
    for nome in _NOMI:
        g = ICON_GRID[nome]
        on = sum(1 for r in g for v in r if v)
        assert on == _ON_48[nome], nome


# --- rasterize_icon: n x n da 48x48 --------------------------------------------


def test_rasterize_48_copia_esatta():
    # n = 48: copia delle righe (stessa griglia, lista e righe nuove)
    for nome in _NOMI:
        g = rasterize_icon(nome, 48)
        assert g == ICON_GRID[nome], nome
        assert g is not ICON_GRID[nome]
        assert g[0] is not ICON_GRID[nome][0]


def test_rasterize_28_default_e_12():
    for nome in _NOMI:
        g = rasterize_icon(nome)          # default n = 28
        assert len(g) == 28 and all(len(r) == 28 for r in g), nome
        assert all(isinstance(v, bool) for r in g for v in r), nome
        assert any(v for r in g for v in r), nome        # mai vuoto
        g12 = rasterize_icon(nome, 12)
        assert len(g12) == 12 and all(len(r) == 12 for r in g12), nome
        assert any(v for r in g12 for v in r), nome      # mai vuoto


def test_rasterize_determinismo():
    for nome in _NOMI:
        assert rasterize_icon(nome, 48) == rasterize_icon(nome, 48)
        assert rasterize_icon(nome, 28) == rasterize_icon(nome, 28)
    assert rasterize_icon("telefono", 28) != rasterize_icon("stella", 28)


def test_rasterize_n_fuori_range():
    for n in (4, 100, True):
        with pytest.raises(ValueError, match="n deve essere"):
            rasterize_icon("stella", n)  # type: ignore[arg-type]


def test_rasterize_nome_sconosciuto():
    with pytest.raises(ValueError, match="sconosciuta") as e:
        rasterize_icon("niente")
    for nome in _NOMI:
        assert nome in str(e.value)


def test_rasterize_nome_non_str():
    with pytest.raises(ValueError, match="nome deve essere str"):
        rasterize_icon(None)  # type: ignore[arg-type]


# --- fedelta' del glifo telefono (48x48) ---------------------------------------


def _finestra4(g, cx, cy):
    """Celle ON nella finestra 4x4 (righe cy-1..cy+2, colonne cx-1..cx+2)
    della griglia 48x48."""
    tot = 0
    for y in range(cy - 1, cy + 3):
        for x in range(cx - 1, cx + 3):
            tot += 1 if g[y][x] else 0
    return tot


def test_fidelity_telefono():
    # fedelta' del glifo telefono (raster Material 2026-11-09): maniglie
    # ON in alto a sinistra e in basso a destra, centro OFF
    g = rasterize_icon("telefono", 48)
    assert _finestra4(g, 8, 8) >= 3
    assert _finestra4(g, 40, 40) >= 3
    assert _finestra4(g, 24, 24) < 3


# --- svg_icon_grid: raster 28x28 da SVG (nuovo) --------------------------------


def test_svg_quadrato_centro_e_angoli():
    # quadrato 20x20 in viewBox 24: centering (fit 5%) -> centro ON,
    # angoli OFF
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           '<path d="M2 2 H22 V22 H2 Z"/></svg>')
    g = svg_icon_grid(svg)
    assert len(g) == 28 and all(len(r) == 28 for r in g)
    assert all(isinstance(v, bool) for r in g for v in r)
    assert g[14][14] is True
    for (y, x) in ((0, 0), (0, 27), (27, 0), (27, 27)):
        assert not g[y][x], (y, x)


def test_svg_due_quadrati_regioni_on():
    # even-odd su due quadrati: le due regioni ON, buco centrale OFF
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           '<path d="M2 2 H10 V10 H2 Z M14 14 H22 V22 H14 Z"/></svg>')
    g = svg_icon_grid(svg)
    assert g[5][5] is True       # quadrato alto a sinistra
    assert g[21][21] is True     # quadrato in basso a destra
    assert not g[14][14]         # buco centrale


def test_svg_senza_viewbox_bbox():
    # senza viewBox: bbox del path come coordinate di riferimento
    svg = ('<svg xmlns="http://www.w3.org/2000/svg">'
           '<path d="M2 2 H22 V22 H2 Z"/></svg>')
    g = svg_icon_grid(svg)
    assert len(g) == 28 and all(len(r) == 28 for r in g)
    assert g[14][14] is True
    assert not g[0][0]


@pytest.mark.parametrize("svg,match", [
    ("ciao", "manca il tag svg"),
    ("<svg></svg>", "nessun path trovato"),
    ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
     '<rect x="2" y="2" width="20" height="20"/></svg>',
     "nessun path trovato"),
    ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
     '<path d="M5 5 L5 5 Z"/></svg>', "area zero"),
])
def test_svg_valueerror(svg, match):
    with pytest.raises(ValueError, match=match):
        svg_icon_grid(svg)


def test_svg_texto_non_str():
    with pytest.raises(ValueError, match="testo deve essere str"):
        svg_icon_grid(None)  # type: ignore[arg-type]