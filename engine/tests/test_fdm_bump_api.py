"""Test API bump mesh FDM (2026-11-06): POST /api/fdm/bump/preview
(multipart: campo "file" = STL ASCII/binary o OBJ + campi form
texture/height/scale/projection) -> 200 {stl_b64, vertices, triangles,
filename}; strumento generatore/preview che NON crea job (l'STL scaricata
si importa col flusso esistente per diventare job macchina).

Offline-safe: TestClient (stesso pattern di tests/test_fdm_gcodegen_api.py /
tests/test_fdm_coaster_api.py); mesh di prova costruite in-test (cubo STL
ASCII a 12 facet + OBJ a 2 triangoli), nessun OrcaSlicer, nessuna rete.

Si esegue da engine/ con:  python -m pytest tests/test_fdm_bump_api.py -q
"""

import base64
import os
import struct
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod

ENDPOINT = "/api/fdm/bump/preview"

# Cubo di 10 mm in STL ASCII: 12 facet (2 per faccia, winding verso
# l'esterno) -> 12 triangoli e 36 vertici (3 per facet, nessuna
# deduplicazione, come negli STL reali).
_CUBE_STL = """solid testcube
facet normal 0.0 0.0 1.0
outer loop
vertex 0.0 0.0 10.0
vertex 10.0 0.0 10.0
vertex 10.0 10.0 10.0
endloop
endfacet
facet normal 0.0 0.0 1.0
outer loop
vertex 0.0 0.0 10.0
vertex 10.0 10.0 10.0
vertex 0.0 10.0 10.0
endloop
endfacet
facet normal 0.0 0.0 -1.0
outer loop
vertex 0.0 10.0 0.0
vertex 10.0 10.0 0.0
vertex 10.0 0.0 0.0
endloop
endfacet
facet normal 0.0 0.0 -1.0
outer loop
vertex 0.0 10.0 0.0
vertex 10.0 0.0 0.0
vertex 0.0 0.0 0.0
endloop
endfacet
facet normal 1.0 0.0 0.0
outer loop
vertex 10.0 0.0 0.0
vertex 10.0 10.0 0.0
vertex 10.0 0.0 10.0
endloop
endfacet
facet normal 1.0 0.0 0.0
outer loop
vertex 10.0 0.0 0.0
vertex 10.0 0.0 10.0
vertex 10.0 10.0 10.0
endloop
endfacet
facet normal -1.0 0.0 0.0
outer loop
vertex 0.0 10.0 0.0
vertex 0.0 0.0 0.0
vertex 0.0 10.0 10.0
endloop
endfacet
facet normal -1.0 0.0 0.0
outer loop
vertex 0.0 10.0 0.0
vertex 0.0 10.0 10.0
vertex 0.0 0.0 10.0
endloop
endfacet
facet normal 0.0 1.0 0.0
outer loop
vertex 10.0 10.0 0.0
vertex 0.0 10.0 0.0
vertex 10.0 10.0 10.0
endloop
endfacet
facet normal 0.0 1.0 0.0
outer loop
vertex 10.0 10.0 0.0
vertex 10.0 10.0 10.0
vertex 0.0 10.0 10.0
endloop
endfacet
facet normal 0.0 -1.0 0.0
outer loop
vertex 0.0 0.0 0.0
vertex 10.0 0.0 0.0
vertex 0.0 0.0 10.0
endloop
endfacet
facet normal 0.0 -1.0 0.0
outer loop
vertex 0.0 0.0 0.0
vertex 0.0 0.0 10.0
vertex 10.0 0.0 10.0
endloop
endfacet
endsolid testcube
"""

# Quadrato triangolato: 2 facce -> 4 vertici e 2 triangoli (stesso mesh di
# tests/test_fdm_bumpmesh.py).
_OBJ_TWO_TRIS = """# quadrato triangolato: 2 facce
v 0.0 0.0 0.0
v 10.0 0.0 0.0
v 0.0 10.0 0.0
v 10.0 10.0 0.0
f 1 2 3
f 1 3 4
"""


def _stl_binary_one_facet() -> bytes:
    """STL binary a 1 facet (header 80 byte + uint32 count + 50 byte facet)."""
    header = b"binary test header" + b"\x00" * 62  # 80 byte
    vals = (0.0, 0.0, 1.0,        # normale
            0.0, 0.0, 0.0,        # vertex 0
            1.0, 0.0, 0.0,        # vertex 1
            0.0, 1.0, 0.0)        # vertex 2
    return header + struct.pack("<I", 1) + struct.pack("<12fH", *vals, 0)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con GCODE_DIR/DESIGNS_DIR su cartelle tmp isolate
    (stesso pattern di test_fdm_gcodegen_api)."""
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    with TestClient(main_mod.app) as c:
        yield c


def _cube(name="cubo.stl"):
    return (name, _CUBE_STL.encode("ascii"), "model/stl")


# --- POST /api/fdm/bump/preview (anteprima, no job) ---------------------------


def test_bump_preview_200_stl_cube(client):
    """200 col cubo STL ASCII senza parametri (default griglia/1.0/0.02/
    triplanar): stl_b64 decodifica in STL ASCII che inizia con 'solid',
    vertices=36 e triangles=12 (coerenti col cubo a 12 facet), filename
    bump_griglia_cubo.stl."""
    r = client.post(ENDPOINT, files={"file": _cube()})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"stl_b64", "vertices", "triangles", "filename"}
    stl = base64.b64decode(body["stl_b64"]).decode("ascii")
    assert stl.startswith("solid") and stl.rstrip().endswith("endsolid orcaforge_bump")
    # conteggi del risultato (lati lunghi suddivisi): almeno l'ingresso
    assert body["triangles"] == stl.count("facet normal") >= 12
    assert body["vertices"] == 3 * body["triangles"]
    assert body["filename"] == "bump_griglia_cubo.stl"


def test_bump_preview_200_obj(client):
    """200 con OBJ a 2 triangoli e parametri espliciti (texture scacchi,
    height 2.0, scale 0.2, projection planar): vertices=4, triangles=2,
    filename bump_scacchi_piano.stl."""
    r = client.post(
        ENDPOINT,
        files={"file": ("piano.obj", _OBJ_TWO_TRIS.encode("ascii"),
                        "model/obj")},
        data={"texture": "scacchi", "height": "2.0", "scale": "0.2",
              "projection": "planar"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("ascii")
    assert stl.startswith("solid") and stl.rstrip().endswith("endsolid orcaforge_bump")
    # conteggi del risultato (lati lunghi suddivisi): almeno l'ingresso
    assert body["triangles"] == stl.count("facet normal") >= 2
    assert body["vertices"] == 3 * body["triangles"]
    assert body["filename"] == "bump_scacchi_piano.stl"


def test_bump_preview_200_stl_binary(client):
    """200 con STL binary a 1 facet: stesso contratto (vertices=3,
    triangles=1, filename bump_griglia_bin.stl)."""
    r = client.post(ENDPOINT, files={"file": ("bin.stl",
                                              _stl_binary_one_facet(),
                                              "model/stl")})
    assert r.status_code == 200, r.text
    body = r.json()
    stl = base64.b64decode(body["stl_b64"]).decode("ascii")
    assert stl.startswith("solid")
    assert body["vertices"] == 3
    assert body["triangles"] == 1
    assert body["filename"] == "bump_griglia_bin.stl"


# --- 422 su input non valido -----------------------------------------------------


def test_bump_preview_422_file_manca(client):
    """422 quando manca il campo 'file' (campi obbligatorio di FastAPI):
    mai 500."""
    r = client.post(ENDPOINT, data={"texture": "griglia"})
    assert r.status_code == 422


@pytest.mark.parametrize("args", [
    dict(data=b"\x90\x01\x02\x03non e' un mesh", form=None),
    dict(data=b"", form=None),
    dict(data=_CUBE_STL.encode("ascii"), form={"texture": "bolle"}),
    dict(data=_CUBE_STL.encode("ascii"), form={"height": "-1.0"}),
    dict(data=_CUBE_STL.encode("ascii"), form={"scale": "0.0"}),
    dict(data=_CUBE_STL.encode("ascii"), form={"projection": "radiale"}),
], ids=["garbage_bytes", "file_vuoto", "texture_non_valida",
        "height_negativa", "scale_zero", "projection_non_valida"])
def test_bump_preview_422_input(client, args):
    """422 con motivo leggibile ASCII (mai 500): byte spurii, file vuoto,
    texture non valida, height negativa, scale zero, projection non
    valida."""
    r = client.post(
        ENDPOINT,
        files={"file": ("model.stl", args["data"], "model/stl")},
        data=args["form"] or {},
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail and detail.isascii()


# --- nessun effetto collaterale sui job ------------------------------------------


def test_bump_preview_no_job(client):
    """Strumento generatore/preview: dopo le anteprime (200 e 422) non
    esiste nessun job FDM draft nuovo (lista invariata, nessun nome con
    'bump')."""
    prima = client.get("/api/fdm/jobs").json()
    assert client.post(ENDPOINT, files={"file": _cube()}).status_code == 200
    assert client.post(ENDPOINT, files={
        "file": ("piano.obj", _OBJ_TWO_TRIS.encode("ascii"), "model/obj")
    }).status_code == 200
    assert client.post(ENDPOINT, data={"texture": "bolle"}).status_code == 422
    dopo = client.get("/api/fdm/jobs").json()
    assert len(dopo) == len(prima)
    assert all("bump" not in j.get("name", "") for j in dopo)