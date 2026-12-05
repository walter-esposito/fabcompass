"""Pezzi a incastro dal catalogo di LEGO.scad (2026-12-04)."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services import openscad
from app.services.fdm import bricks_catalog as B
from app.services.fdm import signs3d as S

HAS_OPENSCAD = openscad.find() is not None


def test_catalogo_completo_e_senza_marchi():
    cat = B.catalog()
    assert len(cat) == 179 and "4032" in cat and "98225" in cat and "3001" in cat and "1751" in cat and "1126" in cat
    assert not set(cat) & B.EXCLUDED
    assert cat["3001"]["label"] == "Mattoncino 2x4" and cat["3001"]["family"] == "mattoncini"
    assert cat["1751"]["label"] == "Tegola liscia 4x4"
    assert cat["3039"]["family"] == "pendenze"
    assert {it["family"] for it in cat.values()} == {k for k, _ in B.FAMILIES}
    for it in cat.values():
        assert "lego" not in it["label"].lower() and "duplo" not in it["label"].lower()


def test_campi_un_elenco_per_famiglia():
    fields = {f["key"]: f for f in S.KINDS["pezzo_catalogo"]["fields"]}
    for fam, _ in B.FAMILIES:
        f = fields["pezzo_" + fam]
        assert f["show_if"] == {"famiglia": [fam]}
        assert f["default"] in [o[0] for o in f["options"]]
    assert sum(len(fields["pezzo_" + k]["options"]) for k, _ in B.FAMILIES) == 179


def test_sorgente_openscad():
    src = B.scad_source("3001", "morbido", False)
    assert src.startswith("use <LEGO.scad>;\n")
    assert "width=2.0, length=4.0" in src and "stud_rescale=0.98" in src and "$fs=0.25" in src
    # le righe dei bottoncini (pezzi con i bottoncini solo in parte) restano una stringa sola
    src = B.scad_source("6178", "normale", True)
    assert src.count("\n") == 2 and '\\n*__' in src


def test_valori_strani_rifiutati():
    with pytest.raises(ValueError):
        B._lit('a"); import("x')


def test_senza_openscad_spiega_cosa_fare(tmp_path, monkeypatch):
    monkeypatch.setattr(B.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(openscad, "find", lambda: None)
    with pytest.raises(ValueError, match="serve OpenSCAD"):
        S.build("pezzo_catalogo", {"famiglia": "mattoncini", "pezzo_mattoncini": "3001"}, preview=True)


@pytest.mark.skipif(not HAS_OPENSCAD, reason="OpenSCAD non installato")
@pytest.mark.parametrize("fam,code,size", [
    ("mattoncini", "3001", (31.8, 15.8, 11.4)),     # 9,6 + bottoncini 1,8
    ("tegole", "1751", (31.8, 31.8, 3.2)),          # liscia: niente bottoncini
    ("tegole", "1126", (15.8, 7.8, 3.2)),
    ("grandi", "3437", (31.8, 31.8, 23.7)),         # formato grande: passo e altezza doppi
    ("tondi", "4032", (15.8, 15.8, 5.0)),           # tondo 2x2: i bottoncini ci sono (riga modificata)
])
def test_misure_dei_pezzi(fam, code, size):
    m = S.build("pezzo_catalogo", {"famiglia": fam, "pezzo_" + fam: code}, preview=True)
    v, f = m.parts[0].mesh
    ext = v.max(axis=0) - v.min(axis=0)
    assert np.allclose(ext, size, atol=0.15), ext
    assert abs(v[:, 2].min()) < 1e-6 and abs(v[:, 0].min() + v[:, 0].max()) < 1e-6
    assert m.bridges_only and code in m.notes[0]


@pytest.mark.skipif(not HAS_OPENSCAD, reason="OpenSCAD non installato")
def test_anteprima_api_e_pendenza_senza_ponti():
    c = TestClient(main_mod.app)
    r = c.post("/api/fdm/retro/preview", json={"kind": "pezzo_catalogo",
                                              "params": {"famiglia": "pendenze", "pezzo_pendenze": "3039"}})
    assert r.status_code == 200, r.text
    kinds = {k["id"]: k for k in c.get("/api/fdm/retro/kinds").json()["kinds"]}
    assert kinds["pezzo_catalogo"]["group"] == "Giochi"
    m = S.build("pezzo_catalogo", {"famiglia": "pendenze", "pezzo_pendenze": "3039"}, preview=True)
    assert not m.bridges_only
