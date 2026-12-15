"""Tessuto a maglie (2026-12-15): le maglie non si toccano mai (spazio
libero almeno uguale al gioco in tutte le direzioni) e ognuna è incatenata
alle vicine in diagonale (numero di allacciamento di Gauss = ±1)."""

import itertools

import numpy as np
import pytest

from app.services.fdm import fabric3d as F
from app.services.fdm import signs3d as S


def _sep(a, b):
    """Distanza fra due scatole allineate agli assi (0 se si toccano)."""
    d = [max(0.0, max(a[i], b[i]) - min(a[i + 3], b[i + 3])) for i in range(3)]
    return float(np.linalg.norm(d))


@pytest.mark.parametrize("mat,size", [("pla", "piccola"), ("pla", "media"), ("petg", "grande"),
                                      ("tpu", "piccola"), ("tpu", "media")])
def test_le_maglie_non_si_toccano(mat, size):
    k = F.dims(mat, size, F.MATERIALS[mat]["gap"])
    cs = F.centers("rettangolo", 70, 70, k)
    boxes = {i: F.link_boxes(x, y, k) for i, (x, y, _f) in enumerate(cs)}
    worst = 9.0
    for i, j in itertools.combinations(boxes, 2):
        xi, yi, _ = cs[i]
        xj, yj, _ = cs[j]
        if abs(xi - xj) > 3 * k["d"] or abs(yi - yj) > 3 * k["d"]:
            continue
        worst = min(worst, min(_sep(a, b) for a in boxes[i] for b in boxes[j]))
    assert worst >= k["gap"] - 1e-6, (mat, size, worst)


def _centerline(cx, cy, d, h):
    P = [(-d, -d, 0), (d, -d, 0), (d, -d, h), (d, d, h), (d, d, 0), (-d, d, 0), (-d, d, h), (-d, -d, h)]
    return np.array([(cx + x, cy + y, z) for x, y, z in P], float)


def _linking(A, B, n=24):
    def pts(P):
        out = []
        for a, b in zip(P, np.roll(P, -1, 0)):
            for t in range(n):
                out.append((a + (b - a) * (t + 0.5) / n, (b - a) / n))
        return out
    pa, pb = pts(A), pts(B)
    p = np.array([x for x, _ in pa]); dp = np.array([x for _, x in pa])
    q = np.array([x for x, _ in pb]); dq = np.array([x for _, x in pb])
    r = p[:, None, :] - q[None, :, :]
    cr = np.cross(dp[:, None, :], dq[None, :, :])
    return float((np.einsum("ijk,ijk->ij", cr, r) / np.linalg.norm(r, axis=2) ** 3).sum() / (4 * np.pi))


def test_vicine_in_diagonale_incatenate_le_altre_no():
    k = F.dims("pla", "media", 0.35)
    d, h, s = k["d"], k["h"] - k["b"] / 2, k["s"]
    A = _centerline(0, 0, d, h)
    for dx, dy in ((s, s), (s, -s), (-s, s), (-s, -s)):
        assert abs(abs(_linking(A, _centerline(dx, dy, d, h))) - 1) < 0.05
    for dx, dy in ((2 * s, 0), (0, 2 * s)):
        assert abs(_linking(A, _centerline(dx, dy, d, h))) < 0.05


def test_tessuto_forme_colori_e_limiti():
    m = S.build("tessuto", {"material": "pla", "width": 120, "height": 80})
    assert m.width <= 120 and m.depth <= 80 and m.process_set["enable_support"] == "0"
    assert m.process_set["brim_type"] == "no_brim" and m.bridges_only
    due = S.build("tessuto", {"shape": "cerchio", "colors": "due", "width": 100, "height": 100})
    assert {p.color for p in due.parts} == {0, 1}
    assert max(due.width, due.depth) <= 100
    tpu = S.build("tessuto", {"material": "tpu", "width": 120, "height": 120})
    assert tpu.sizes["gioco_mm"] == 0.5 and tpu.height > m.height
    assert S.build("tessuto", {"gap": 0.6}).sizes["gioco_mm"] == 0.6
    with pytest.raises(ValueError, match="troppo piccolo"):
        S.build("tessuto", {"width": 30, "height": 30, "mesh": "grande", "material": "tpu"})


def test_prova_del_gioco_tre_campioni():
    m = S.build("tessuto", {"what": "prova", "material": "tpu"})
    assert "1 = 0,40 mm, 2 = 0,50 mm, 3 = 0,60 mm" in m.notes[0]
    assert m.width < 180 and m.depth < 80        # entra anche nel piatto dell'A1 mini
