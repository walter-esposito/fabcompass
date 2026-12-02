"""Libreria vinish.dev (CC BY 4.0): indice, ricerca in italiano, dettaglio
col credito, GLB -> 3MF a colori."""

import asyncio
import io

import numpy as np
import pytest

from app.services.sites import vinish as V

NAV = {"cats": [["/free-3d-models/hats-and-caps", "Hats and Caps", "hats/fedora.webp", 2, "model"],
                ["/free-3d-models/cartoon-animals", "Cartoon Animals", "cartoon-animals/cartoon-fox.webp", 1,
                 "model"]]}
SRCH = {"packs": [["hats", [["fedora", "Fedora", "Grey felt hat"], ["beanie", "Beanie", "Red knit hat"]]],
                  ["cartoon-animals", [["cartoon-fox", "Cartoon Fox", "Sitting fox"]]]]}


@pytest.fixture
def idx(monkeypatch):
    ix = V.build_index(NAV, SRCH)

    async def _load(client=None):
        return ix
    monkeypatch.setattr(V, "_load_index", _load)
    return ix


def test_indice_categorie_e_modelli(idx):
    cats = asyncio.run(V.categories())
    assert [c["folder"] for c in cats] == ["hats", "cartoon-animals"]
    assert cats[0]["page"] == "https://vinish.dev/free-3d-models/hats-and-caps"
    assert len(idx["models"]) == 3


def test_ricerca_in_italiano_e_per_categoria(idx):
    r = asyncio.run(V.search("volpe"))
    assert [x["id"] for x in r] == ["cartoon-animals/cartoon-fox"]
    assert r[0]["license"] == "CC BY 4.0" and r[0]["thumbnail"].endswith("cartoon-fox.webp")
    assert len(asyncio.run(V.search("cappello"))) == 2
    assert len(asyncio.run(V.search("", folder="hats"))) == 2


def test_dettaglio_col_credito(idx):
    d = asyncio.run(V.detail("hats/fedora"))
    assert "vinish.dev" in d["description"] and "CC BY 4.0" in d["description"]
    assert d["files"][0]["name"] == "fedora.3mf" and d["files"][0]["url"].endswith("hats/fedora.glb")
    with pytest.raises(ValueError):
        asyncio.run(V.detail("niente"))


def test_glb_diventa_3mf_a_colori(tmp_path):
    import trimesh
    from app.services.fdm.glb_import import glb_parts
    a = trimesh.creation.box((0.04, 0.04, 0.04))
    a.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
        baseColorFactor=[255, 0, 0, 255]))
    b = trimesh.creation.icosphere(radius=0.015)
    b.apply_translation((0, 0.035, 0))
    b.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
        baseColorFactor=[0, 0, 255, 255]))
    data = trimesh.Scene([a, b]).export(file_type="glb")
    objs, hexes = glb_parts(data)
    assert len(objs) == 2 and len(hexes) == 2
    zs = np.vstack([np.asarray(o[2]) for o in objs])[:, 2]
    assert zs.min() > -1.0                       # appoggiato sul piatto, in mm
    f = tmp_path / "m.3mf"
    f.write_bytes(data)
    V.postprocess(f)
    assert f.read_bytes()[:2] == b"PK"           # ora è un 3MF (zip)
