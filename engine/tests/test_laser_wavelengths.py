"""Tipi di laser, nanometri e materiali (2026-12-06)."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.laser import ideas as I
from app.services.laser import wavelengths as W

ROOT = Path(__file__).resolve().parents[2]
MECPOW = json.loads((ROOT / "engine/profiles/machines/mecpow_x5pro.json").read_text(encoding="utf-8"))


def _laser(**kw) -> dict:
    return {"laser": dict({"max_power_w": 10}, **kw)}


@pytest.mark.parametrize("laser,fam", [
    ({"wavelength_nm": 445}, "diodo_blu"), ({"wavelength_nm": 455}, "diodo_blu"),
    ({"wavelength_nm": 1064}, "infrarosso"), ({"wavelength_nm": 10600}, "co2"),
    ({"wavelength_nm": 355}, "uv"), ({"wavelength_nm": 532}, "verde"),
    ({"source": "mopa", "wavelength_nm": 1064}, "infrarosso"), ({"source": "co2"}, "co2"),
    ({}, "diodo_blu"),            # senza dati: il laser più diffuso
])
def test_famiglia_dalla_lunghezza_d_onda(laser, fam):
    assert W.family({"laser": laser}) == fam


def test_ogni_famiglia_ha_nome_e_nm():
    for fam, (name, nm, light) in W.FAMILIES.items():
        assert name and nm and light
    d = W.describe(MECPOW)
    assert d["family"] == "diodo_blu" and d["nm"] == 445 and not d["assumed"]
    assert W.describe({"laser": {}})["assumed"]


def test_compatibilita_coerente():
    for mat, per_fam in W.COMPAT.items():
        assert mat in I.MATERIALS, mat
        for fam, (verdict, why) in per_fam.items():
            assert fam in W.FAMILIES and verdict in (W.OK, W.TRICK, W.NO) and len(why) > 20


def test_diodo_blu_fermato_sul_trasparente():
    pre = {p["id"]: p for p in I.presets(MECPOW)}
    assert pre["acrilico_trasparente"]["blocked"] and pre["acrilico_trasparente"]["fit"] == "no"
    assert "attraversa" in pre["acrilico_trasparente"]["fit_note"]
    assert pre["vetro"]["fit"] == "trucco" and not pre["vetro"]["blocked"]
    assert pre["acciaio_inox"]["fit"] == "trucco"
    assert pre["compensato_3"]["fit"] == "ok" and pre["compensato_3"]["fit_note"] is None
    with pytest.raises(ValueError, match="non si lavora con il diodo blu"):
        I.build("prova", {}, MECPOW, "acrilico_trasparente")
    # col trucco si prepara, con la spiegazione fra le note
    prog = I.build("prova", {}, MECPOW, "vetro")
    assert any("tempera" in n for n in prog.notes)


def test_altri_laser_altri_esiti():
    fibra = _laser(source="fiber", wavelength_nm=1064)
    co2 = _laser(wavelength_nm=10600)
    assert W.check("acciaio_inox", fibra)[0] == W.OK
    assert W.check("vetro", fibra)[0] == W.NO
    assert W.check("acrilico_trasparente", co2)[0] == W.OK
    assert W.check("vetro", co2)[0] == W.OK
    assert W.check("compensato_3", fibra)[0] == W.TRICK


def test_api_presets_e_anteprima_bloccata():
    c = TestClient(main_mod.app)
    mats = {m["id"]: m for m in c.get("/api/laser/presets?machine_id=mecpow_x5pro").json()["materials"]}
    assert mats["acrilico_trasparente"]["blocked"] is True
    r = c.post("/api/laser/ideas/preview", json={"kind": "prova", "params": {}, "machine_id": "mecpow_x5pro",
                                                 "material": "acrilico_trasparente"})
    assert r.status_code == 422 and "diodo blu" in r.json()["detail"]


# ------------------------------------------------ lezioni dell'Accademia

LESSONS = (ROOT / "frontend/src/features/academy/lessons.ts").read_text(encoding="utf-8")
EN = json.loads((ROOT / "frontend/src/i18n/locales/en.json").read_text(encoding="utf-8"))


def _laser_lessons():
    blocks = re.split(r'\n  \{\n    id: "', LESSONS)
    return {b.split('"', 1)[0]: b for b in blocks[1:] if b.startswith("laser-")}


def test_lezioni_laser_nuove_e_prova_materiale():
    ls = _laser_lessons()
    assert {"laser-10", "laser-11", "laser-12"} <= set(ls)
    assert 'tool: { to: "/laser?tab=prova"' in ls["laser-6"] and "sample:" not in ls["laser-6"]
    assert "nm" in ls["laser-10"] and "MOPA" in ls["laser-12"]


def test_lezioni_laser_tradotte():
    for lid, block in _laser_lessons().items():
        # sample e track sono codici, non testo da tradurre
        body = "\n".join(ln for ln in block.split("\n")[1:]
                         if not ln.strip().startswith(("sample:", "track:")))
        for s in re.findall(r'"((?:[^"\\]|\\.)*)"', body):
            s = json.loads(f'"{s}"')
            if s in ("laser",) or s.startswith("/laser"):
                continue
            assert s in EN, f"{lid}: manca la traduzione di {s[:60]!r}"
