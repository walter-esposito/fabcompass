"""Test card_icons FDM: icone di riga 12x12 originali + upscale nearest.

Verifica l'API pubblica di app.services.fdm.card_icons (ICON_GRID,
ICON_NAMES, rasterize_icon) senza toccare il resto del pipeline. Copre:
7 glifi originali su griglia bool 12x12 (nessuno vuoto/blocco: rapporto
ON plausibile), rasterize_icon (upscale nearest-neighbor deterministico:
default 28x28 come decode_icon_b64, n = 12 copia esatta, altre n,
selezione delle celle NN) e validazione (nome sconosciuto o non str,
griglia vuota, n non valido -> ValueError).

Si esegue da engine/ con:  python -m pytest tests/test_fdm_card_icons.py
-q (stile e convenzioni come tests/test_fdm_card3d.py; offline e veloce.)
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.fdm.card_icons import (ICON_GRID, ICON_NAMES,
                                         rasterize_icon)

_NOMI = ("telefono", "email", "casa", "palazzo", "globo", "stella",
         "posizione")


def test_set_iconi():
    assert set(ICON_GRID) == set(_NOMI)
    assert ICON_NAMES == tuple(sorted(ICON_GRID))


def test_griglie_12x12_bool():
    for nome in _NOMI:
        g = ICON_GRID[nome]
        assert len(g) == 12, nome
        for r in g:
            assert len(r) == 12, nome
            assert all(isinstance(v, bool) for v in r), nome


def test_griglie_rapporto_on_plausibile():
    # nessun glifo vuoto o "blocco pieno": rapporto ON in 5%..95%
    for nome in _NOMI:
        g = ICON_GRID[nome]
        on = sum(1 for r in g for v in r if v)
        assert 0.05 <= on / 144 <= 0.95, nome


def test_rasterize_default_28():
    for nome in _NOMI:
        g = rasterize_icon(nome)
        assert len(g) == 28 and all(len(r) == 28 for r in g), nome
        assert all(isinstance(v, bool) for r in g for v in r), nome
        on = sum(1 for r in g for v in r if v)
        assert 0.05 <= on / 784 <= 0.95, nome


def test_rasterize_deterministico():
    assert rasterize_icon("stella") == rasterize_icon("stella")
    assert rasterize_icon("telefono") != rasterize_icon("posizione")


def test_rasterize_n12_copia_esatta():
    for nome in _NOMI:
        assert rasterize_icon(nome, 12) == ICON_GRID[nome], nome


def test_rasterize_altre_n():
    for n in (1, 24, 48):
        g = rasterize_icon("stella", n)
        assert len(g) == n and all(len(r) == n for r in g), n
    # n = 1: cella unica = cella sorgente (0, 0)
    assert rasterize_icon("stella", 1) == [[ICON_GRID["stella"][0][0]]]


def test_rasterize_nn_selezione_celle():
    # n = 2: la NN sceglie le righe/colonne sorgente 0 e 6
    src = ICON_GRID["casa"]
    assert rasterize_icon("casa", 2) == \
        [[src[0][0], src[0][6]], [src[6][0], src[6][6]]]


def test_rasterize_nome_sconosciuto():
    for nome in ("", "niente", "TELEFONO"):
        with pytest.raises(ValueError, match="sconosciuta"):
            rasterize_icon(nome)


def test_rasterize_nome_non_str():
    with pytest.raises(ValueError, match="nome deve essere str"):
        rasterize_icon(None)  # type: ignore[arg-type]


def test_rasterize_griglia_vuota(monkeypatch):
    monkeypatch.setitem(ICON_GRID, "stella", [])
    with pytest.raises(ValueError, match="vuota"):
        rasterize_icon("stella")


def test_rasterize_n_invalidi():
    for n in (0, -1, 2.5, "28", True):
        with pytest.raises(ValueError, match="n deve essere"):
            rasterize_icon("stella", n)  # type: ignore[arg-type]
