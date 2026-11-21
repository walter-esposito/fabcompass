"""Foto a colori FDM (2026-11-21): mosaico e CMY + bianco a luce normale,
stampa di prova dei filamenti, palette dalle bobine, API e slice reale."""

import base64
import io
import os
import re
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import main as main_mod
from app.services.fdm import photo3d, pipeline
from app.services.fdm import photo_color as P

client = TestClient(main_mod.app)
ORCA = os.environ.get("ORCASLICER_PATH", "")


def _foto() -> bytes:
    """Bandiera a 4 colori netti (rosso, verde, blu, bianco) + un cerchio."""
    im = Image.new("RGB", (400, 300), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 133, 300], fill=(200, 30, 40))
    d.rectangle([134, 0, 266, 300], fill=(30, 150, 60))
    d.rectangle([267, 0, 400, 150], fill=(30, 60, 180))
    d.ellipse([300, 180, 380, 260], fill=(250, 210, 40))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def test_palette_trova_i_colori_della_foto():
    img = photo3d.load_image_rgb(_foto())
    pal = P.kmeans_palette(img, 5)
    lab = P.rgb_to_lab(np.array([P._rgb(c) for c in pal]))
    assert list(lab[:, 0]) == sorted(lab[:, 0])                    # dal piu' scuro
    assert P.palette_error(img, pal) < 3
    assert P.palette_error(img, pal[:2]) > P.palette_error(img, pal)


def test_mosaico_parti_volumi_e_specchio():
    data = _foto()
    pal = P.kmeans_palette(photo3d.load_image_rgb(data), 5)
    p = P.MosaicParams(colors=pal, width=80, frame=0)
    r = P.build_mosaic(data, p)
    assert len(r["meshes"]) == 5
    for v, f in r["meshes"]:
        if len(f):
            assert photo3d.signed_volume((v, f)) > 0
    # faccia sul piatto: i colori nei primi 0,6 mm e la foto a specchio
    zs = np.concatenate([m[0][:, 2] for m in r["meshes"][1:] if len(m[1])])
    assert zs.min() == pytest.approx(0) and zs.max() == pytest.approx(0.6)
    lbl, _px = P.mosaic_labels(photo3d.load_image_rgb(data), p, 90000)
    red = int(np.argmin([np.linalg.norm(P._rgb(c) - np.array([200, 30, 40])) for c in pal]))
    vr = r["meshes"][red][0] if red else None
    if vr is not None and len(vr):
        assert vr[:, 0].mean() > 0            # rosso a sinistra nella foto -> a destra da sotto
    up = P.build_mosaic(data, P.MosaicParams(colors=pal, width=80, frame=0, face_down=False))
    zs = np.concatenate([m[0][:, 2] for m in up["meshes"][1:] if len(m[1])])
    assert zs.min() == pytest.approx(2.0 - 0.6) and zs.max() == pytest.approx(2.0)
    assert r["error"] < 3


def test_mosaico_toglie_i_tasselli_isolati():
    lbl = np.zeros((30, 30), np.int32)
    lbl[15, 15] = 1                              # un pixel isolato
    lbl[5:12, 5:12] = 2
    out = P._mode_filter(lbl, 3)
    assert out[15, 15] == 0 and (out[6:11, 6:11] == 2).all()


def test_bobine_scelte_per_la_foto():
    spools = [{"id": i, "color": c, "material": "PLA", "name": n}
              for i, (c, n) in enumerate([("#c81e28", "rosso"), ("#1e963c", "verde"), ("#1e3cb4", "blu"),
                                          ("#ffffff", "bianco"), ("#ff00ff", "fucsia"), ("#804000", "marrone"),
                                          ("#fad228", "giallo")])]
    sug, err = P.suggest_mosaic(photo3d.load_image_rgb(_foto()), spools, 4)
    assert {s["name"] for s in sug} == {"rosso", "verde", "blu", "bianco"}
    assert err < 8


def test_cmy_modello_dei_colori():
    p = P.CmyParams()
    w = P.stack_color([0, 0, 0], p)
    assert np.allclose(w, P._rgb(p.colors[0]))
    c1, c5 = P.stack_color([1, 0, 0], p), P.stack_color([5, 0, 0], p)
    assert c5[0] < c1[0] < w[0]                 # piu' ciano = meno rosso
    green = P.stack_color([8, 0, 8], p)         # ciano sotto, giallo sopra
    assert green[1] > green[0] and green[1] > green[2]
    combos, cols = P.cmy_table(p)
    assert (combos.max(0) <= np.array(P.max_layers(p))).all() and len(combos) > 200


def test_cmy_pezzo_e_prova():
    data = _foto()
    p = P.CmyParams(width=60)
    r = P.build_cmy(data, p, preview=True)
    assert len(r["meshes"]) == 4
    base = P._snap_base(p)
    for v, f in r["meshes"][1:]:
        if len(f):
            assert v[:, 2].min() >= base - 1e-9               # colori sopra la base bianca
            assert photo3d.signed_volume((v, f)) > 0
    assert r["height_mm"] <= base + sum(P.max_layers(p)) * p.layer + 1e-6
    cal = P.build_cmy_calibration(p)
    assert len(cal["meshes"]) == 4 and cal["steps"] == 12
    hs = sorted({round(z, 3) for z in cal["meshes"][1][0][:, 2]})
    assert hs[-1] == pytest.approx(base + 24 * p.layer)


def test_api_anteprima_modello_e_palette():
    img = _b64(_foto())
    r = client.post("/api/fdm/photo/palette", json={"image_b64": img, "colors": 4})
    assert r.status_code == 200 and len(r.json()["colors"]) == 4
    assert client.post("/api/fdm/photo/palette", json={"image_b64": img, "colors": 9}).status_code == 422
    for body in ({"image_b64": img, "mode": "mosaico", "colors": r.json()["colors"]},
                 {"image_b64": img, "mode": "cmy", "td": [1.0, 1.5, 2.0]},
                 {"image_b64": "", "mode": "cmy", "calibration": True}):
        pv = client.post("/api/fdm/photo/preview", json=body)
        assert pv.status_code == 200, pv.text
        assert pv.json()["sim_png_b64"] and pv.json()["parts_stl_b64"]
        m = client.post("/api/fdm/photo/model", json=body)
        assert m.status_code == 200
        z = zipfile.ZipFile(io.BytesIO(m.content))
        assert "3D/3dmodel.model" in z.namelist()
    bad = client.post("/api/fdm/photo/preview", json={"image_b64": img, "mode": "cmy", "td": [0, 1, 1]})
    assert bad.status_code == 422
    bad = client.post("/api/fdm/photo/preview", json={"image_b64": img, "mode": "mosaico", "colors": ["#ffffff"]})
    assert bad.status_code == 422


@pytest.mark.skipif(not (ORCA and os.path.exists(ORCA)),
                    reason="OrcaSlicer assente (impostare ORCASLICER_PATH)")
def test_e2e_u1_mosaico_colori_solo_nei_primi_strati(tmp_path):
    img = _b64(_foto())
    pal = client.post("/api/fdm/photo/palette", json={"image_b64": img, "colors": 4}).json()["colors"]
    body = main_mod.PhotoParamsIn(image_b64=img, mode="mosaico", colors=pal, width=60)
    p, r = main_mod._photo_build(body, False)
    f = tmp_path / "mosaico.3mf"
    f.write_bytes(main_mod._photo_3mf(body, p, r))
    res = pipeline.generate(f, main_mod.MACHINES["snapmaker_u1"],
                            {"process_set": P.mosaic_process(p)})
    g = open(res["gcode_path"], encoding="utf-8", errors="replace").read()
    z, tool, feat, used = 0.0, None, None, {}
    for line in g.splitlines():
        if line.startswith(";Z:"):
            z = float(line[3:])
        elif re.match(r"^T\d\s*$", line):
            tool = line.strip()
        elif line.startswith(";TYPE:"):
            feat = line[6:]
        elif line.startswith("G1") and " E" in line and feat in ("Outer wall", "Inner wall", "Top surface",
                                                                  "Bottom surface", "Solid infill"):
            used.setdefault(round(z, 2), set()).add(tool)
    assert {"T0", "T1", "T2", "T3"} <= set().union(*used.values())
    assert all(t == {"T0"} for zz, t in used.items() if zz > 0.8)   # sopra: solo la lastra
