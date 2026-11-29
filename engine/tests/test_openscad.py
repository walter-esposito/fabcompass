"""File OpenSCAD con le misure modificabili (2026-11-29): lettura delle
variabili (convenzione del Customizer) e passaggio dei valori con -D.
OpenSCAD vero non serve: il programma esterno e' simulato."""

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services import openscad as O

SCAD = '''// Vite e dado M8 (fatto da Claude)
/* [Misure] */
// Lunghezza della vite
lunghezza = 30; // [10:5:120]
diametro = 8; // Diametro nominale
gioco = 0.2; // [0:0.05:0.6]
/* [Forma] */
testa = "esagonale"; // [esagonale, tonda, svasata]
passo = 1.25; // [1, 1.25, 1.5]
con_dado = true;
nome = "M8";
/* [Hidden] */
$fn = 64;
segreto = 3;

module vite() { cylinder(d = diametro, h = lunghezza); }
dopo = 5;
vite();
'''


def test_legge_le_variabili_come_il_customizer():
    ps = {p["name"]: p for p in O.parse_params(SCAD)}
    assert list(ps) == ["lunghezza", "diametro", "gioco", "testa", "passo", "con_dado", "nome"]
    L = ps["lunghezza"]
    assert L["label"] == "Lunghezza della vite" and L["group"] == "Misure"
    assert (L["min"], L["step"], L["max"], L["default"]) == (10, 5, 120, 30)
    assert ps["diametro"]["label"] == "Diametro nominale"
    assert ps["gioco"]["default"] == 0.2 and ps["gioco"]["max"] == 0.6
    assert ps["testa"]["type"] == "choice" and ps["testa"]["quoted"] is True
    assert [o[0] for o in ps["testa"]["options"]] == ["esagonale", "tonda", "svasata"]
    assert ps["passo"]["type"] == "choice" and not ps["passo"]["quoted"] and ps["passo"]["default"] == "1.25"
    assert ps["con_dado"]["type"] == "bool" and ps["con_dado"]["default"] is True
    assert ps["nome"]["type"] == "text" and ps["nome"]["group"] == "Forma"
    assert "segreto" not in ps and "dopo" not in ps          # Hidden e dopo il primo module


def test_valori_passati_in_modo_sicuro():
    ps = O.parse_params(SCAD)
    args = O.define_args(ps, {"lunghezza": "45", "testa": "tonda", "con_dado": False,
                              "nome": 'M8"); import("x', "ignoto": 99, "passo": "1.5"})
    d = dict(a.split("=", 1) for a in args[1::2])
    assert d["lunghezza"] == "45" and d["testa"] == '"tonda"' and d["con_dado"] == "false"
    assert d["passo"] == "1.5" and "ignoto" not in d
    assert d["nome"] == '"M8\\"); import(\\"x"'               # resta una stringa
    with pytest.raises(ValueError, match="da 10"):
        O.define_args(ps, {"lunghezza": 500})
    with pytest.raises(ValueError, match="scelta"):
        O.define_args(ps, {"testa": "quadra"})
    with pytest.raises(ValueError, match="numero"):
        O.define_args(ps, {"gioco": "tanto"})


def test_api_carica_e_crea_lstl(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path)
    monkeypatch.setattr(O, "find", lambda: "openscad-finto")
    seen = {}

    def fake_render(exe, scad, params, values, out, timeout=600.0):
        seen["args"] = O.define_args(params, values)
        out.write_bytes(b"solid x\n" + b"\0" * 200)
        return {"seconds": 1.2, "log": ""}

    monkeypatch.setattr(O, "render", fake_render)
    c = TestClient(main_mod.app)
    r = c.post("/api/scad/parse", files={"file": ("vite m8.scad", SCAD.encode(), "text/plain")})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["name"] == "vite_m8" and len(j["params"]) == 7 and j["openscad"] == "openscad-finto"
    r = c.post(f"/api/scad/{j['id']}/render", json={"values": {"lunghezza": 60}})
    assert r.status_code == 200 and r.headers["x-render-seconds"] == "1.2"
    assert "lunghezza=60" in seen["args"]
    assert c.post(f"/api/scad/{j['id']}/render", json={"values": {"lunghezza": 999}}).status_code == 422
    assert c.post("/api/scad/zzz/render", json={}).status_code == 404


def test_senza_openscad_spiega_dove_prenderlo(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path)
    monkeypatch.setattr(O, "find", lambda: None)
    c = TestClient(main_mod.app)
    j = c.post("/api/scad/parse", files={"file": ("a.scad", SCAD.encode(), "text/plain")}).json()
    r = c.post(f"/api/scad/{j['id']}/render", json={})
    assert r.status_code == 409 and "openscad.org" in r.json()["detail"]
