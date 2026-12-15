"""Borsa montabile (2026-12-15): le cerniere girano verso l'interno senza
urti, la borsa montata non ha pezzi che si compenetrano e i perni passano."""

import itertools

import numpy as np
import pytest

from app.services.fdm import bag3d as B
from app.services.fdm import signs3d as S
from app.services.fdm.parametric3d import _mf

BASE = {"what": "borsa", "material": "pla", "width": 160, "height": 120, "depth": 60,
        "handles": "fessura", "closure": "aperta", "decor": "pieno", "pieces": "tutti", "hole": 0}


@pytest.mark.parametrize("mat", list(B.MATERIALS))
def test_cerniera_di_prova_si_piega_solo_verso_dentro(mat):
    mf = _mf()
    k = B.MATERIALS[mat]
    R = k["R"]
    a, b = B.test_pair(k)
    A = B.panel_solid(a, k)
    Bm = B.panel_solid(b, k).translate((0, 35, 0))
    pin = mf.Manifold.cylinder(80, 0.85, 0.85, 24).rotate((0, 90, 0)).translate((-15, 35, R))
    assert (A ^ pin).volume() == 0 and (Bm ^ pin).volume() == 0
    for th in range(0, 121, 15):
        Br = Bm.translate((0, -35, -R)).rotate((th, 0, 0)).translate((0, 35, R))
        assert (A ^ Br).volume() < 1e-3, (mat, th)
    Br = Bm.translate((0, -35, -R)).rotate((-20, 0, 0)).translate((0, 35, R))
    assert (A ^ Br).volume() > 1, "verso fuori deve bloccarsi"


def _assemble(p):
    """Pezzi della borsa montata e perni (cilindri sottili sugli assi)."""
    k = dict(B.MATERIALS[p["material"]])
    R = k["R"]
    W, H, D = float(p["width"]), float(p["height"]), float(p["depth"])
    lift = R + 2.5 if p["closure"] == "coperchio" else 0.0
    out = [(n, m) for n, _c, m in B.assembled(p)]
    hd = any(n.startswith("Manico") for n, _m in out)
    mf = _mf()

    def pin_x(y, z):
        return mf.Manifold.cylinder(W, 0.85, 0.85, 16).rotate((0, 90, 0)).translate((0, y, z))

    def pin_y(x):
        return mf.Manifold.cylinder(D, 0.85, 0.85, 16).rotate((-90, 0, 0)).translate((x, 0, 0))

    def pin_z(x, y):
        return mf.Manifold.cylinder(H, 0.85, 0.85, 16).translate((x, y, 0))

    pins = [pin_x(0, 0), pin_x(D, 0), pin_y(0), pin_y(W)] + [pin_z(x, y) for x in (0, W) for y in (0, D)]
    if lift:
        pins += [pin_x(D, H + lift), pin_x(-4, H + lift)]
    if hd:
        pins += [pin_x(0, H), pin_x(D, H)]
    return out, pins


@pytest.mark.parametrize("over", [
    {},
    {"closure": "coperchio", "handles": "anelli", "decor": "esagoni"},
    {"handles": "manici", "width": 200},
    {"material": "tpu", "closure": "coperchio", "handles": "fessura", "depth": 80},
])
def test_borsa_montata_senza_urti_e_perni_liberi(over):
    p = dict(BASE, **over)
    parts, pins = _assemble(p)
    for (na, a), (nb, b) in itertools.combinations(parts, 2):
        assert (a ^ b).volume() < 1e-2, (na, nb, (a ^ b).volume())
    for i, pin in enumerate(pins):
        for n, m in parts:
            assert (m ^ pin).volume() < 1e-3, (i, n)


def test_pezzi_e_note():
    m = S.build("borsa", dict(BASE), None, True, False)
    assert [pt.name for pt in m.parts].count("Fondo") == 1 and len(m.parts) == 5
    m = S.build("borsa", dict(BASE, closure="coperchio", handles="anelli"), None, True, False)
    assert {pt.name for pt in m.parts} >= {"Coperchio", "Pattina"}
    assert any("Calamite" in n for n in m.notes)
    m = S.build("borsa", dict(BASE, handles="manici", pieces="manici"), None, True, False)
    assert [pt.name for pt in m.parts] == ["Manico", "Manico"]
    m = S.build("borsa", dict(BASE, pieces="fianchi"), None, True, False)
    assert sorted(pt.name for pt in m.parts) == ["Fianco destro", "Fianco sinistro"]
    m = S.build("borsa", {"what": "prova", "material": "tpu"}, None, True, False)
    assert len(m.parts) == 2 and "2,30" in m.notes[0]
    assert m.process_set == {"enable_support": "0"} and m.bridges_only


def test_errori_chiari():
    with pytest.raises(ValueError, match="coperchio"):
        S.build("borsa", dict(BASE, closure="coperchio", handles="manici"), None, True, False)
    with pytest.raises(ValueError, match="maniglia"):
        S.build("borsa", dict(BASE, width=90, handles="fessura"), None, True, False)
    with pytest.raises(ValueError, match="non ha questo pezzo"):
        S.build("borsa", dict(BASE, handles="anelli", pieces="manici"), None, True, False)


def test_tratti_dispari_e_simmetrici():
    for L in (40, 60, 120, 300):
        for even in (True, False):
            s = B.segments(L, even)
            assert len(s) % 2 == 1
            mine = [(a, b) for a, b, m in s if m]
            flip = sorted((L - b, L - a) for a, b in mine)
            assert np.allclose(sorted(mine), flip)


def test_borsa_troppo_grande_per_il_piatto():
    """Prima di OrcaSlicer: messaggio chiaro con cosa fare."""
    from fastapi.testclient import TestClient

    from app import main
    c = TestClient(main.app)
    r = c.post("/api/fdm/retro/job", json={"kind": "borsa", "machine_id": "bambu_lab_a1_mini",
                                           "params": {"width": 150, "height": 110, "depth": 50}})
    assert r.status_code == 422
    d = r.json()["detail"]
    assert "180 × 180" in d and "un pezzo alla volta" in d
    r = c.post("/api/fdm/retro/job", json={"kind": "targa", "machine_id": "bambu_lab_a1_mini",
                                           "params": {"width": 300}})
    assert r.status_code == 422 and ("rimpicciolisci" in r.json()["detail"] or "Larghezza" in r.json()["detail"])
