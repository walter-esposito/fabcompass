"""Test bumpmesh FDM: bump mesh nativo (STL/OBJ in byte -> STL ASCII in rilievo).

Verifica l'API pubblica di app.services.fdm.bumpmesh (load_mesh, texel,
BumpParams, build_bumped_stl): letture mesh (STL ASCII, STL binary, OBJ),
forma e geometria dell'output STL (parse manuale: 3 vertici e 12 float per
block), estensioni col bump scacchi (dentro orig +/- height), spostamento
superficiale (un vertice del top con z > 10), differenza griglia vs scacchi,
determinismo, input OBJ, e validazione (ValueError).

Si esegue da engine/ con:  python -m pytest tests/test_fdm_bumpmesh.py -q
(offline e veloce; stile come tests/test_fdm_card3d.py).
"""

import os
import re
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.fdm.bumpmesh import (
    BumpParams,
    build_bumped_stl,
    load_mesh,
    texel,
)

_SIZE = 10.0     # lato del cubo di prova (mm)
_SUB = 2         # suddivisione per faccia (griglia _SUB x _SUB)
_P = BumpParams(texture="scacchi", height=2.0, scale=0.2, projection="triplanar")


def _cube_ascii(size: float = _SIZE, sub: int = _SUB) -> str:
    """Cubo [0, size]^3 in STL ASCII: ogni faccia e' una griglia sub x sub
    (2 triangoli per cella, winding verso l'esterno) con vertici duplicati
    per facet, come nei STL reali. Le facce sono definite da (origine,
    e1, e2, normale) con cross(e1, e2) parallelo alla normale.
    """
    faces = (
        ((0.0, 0.0, size), (size, 0.0, 0.0), (0.0, size, 0.0), (0.0, 0.0, 1.0)),
        ((0.0, size, 0.0), (size, 0.0, 0.0), (0.0, -size, 0.0), (0.0, 0.0, -1.0)),
        ((size, 0.0, 0.0), (0.0, size, 0.0), (0.0, 0.0, size), (1.0, 0.0, 0.0)),
        ((0.0, size, 0.0), (0.0, -size, 0.0), (0.0, 0.0, size), (-1.0, 0.0, 0.0)),
        ((size, size, 0.0), (-size, 0.0, 0.0), (0.0, 0.0, size), (0.0, 1.0, 0.0)),
        ((0.0, 0.0, 0.0), (size, 0.0, 0.0), (0.0, 0.0, size), (0.0, -1.0, 0.0)),
    )

    def pt(o, e1, e2, i, j):
        x = o[0] + i * e1[0] / sub + j * e2[0] / sub
        y = o[1] + i * e1[1] / sub + j * e2[1] / sub
        z = o[2] + i * e1[2] / sub + j * e2[2] / sub
        return (x, y, z)

    lines = ["solid orcaforge_test_cube"]
    for o, e1, e2, n in faces:
        for i in range(sub):
            for j in range(sub):
                p00 = pt(o, e1, e2, i, j)
                p10 = pt(o, e1, e2, i + 1, j)
                p01 = pt(o, e1, e2, i, j + 1)
                p11 = pt(o, e1, e2, i + 1, j + 1)
                for t in ((p00, p10, p11), (p00, p11, p01)):
                    lines.append(f"facet normal {n[0]:.3f} {n[1]:.3f} {n[2]:.3f}")
                    lines.append("outer loop")
                    for v in t:
                        lines.append(f"vertex {v[0]:.3f} {v[1]:.3f} {v[2]:.3f}")
                    lines.append("endloop")
                    lines.append("endfacet")
    lines.append("endsolid orcaforge_test_cube")
    return "\n".join(lines) + "\n"


_OBJ_TWO_TRIS = """# quadrato triangolato: 2 facce con riferimenti faccia-vertice
v 0.0 0.0 0.0
v 10.0 0.0
v 0.0 10.0 0.0
v 10.0 10.0 0.0
f 1/1 2/2 3/3
f 1/1 3/3 4/4
"""

_STL_ASCII_ONE_FACET = """solid one
facet normal 0.0 0.0 1.0
outer loop
vertex 0.0 0.0 0.0
vertex 1.0 0.0 0.0
vertex 0.0 1.0 0.0
endloop
endfacet
endsolid one
"""


def _stl_binary_one_facet() -> bytes:
    """STL binary a 1 facet (header 80 byte + uint32 count + 50 byte facet)."""
    header = b"binary test header" + b"\x00" * 62  # 80 byte
    vals = (0.0, 0.0, 1.0,        # normale
            0.0, 0.0, 0.0,        # vertex 0
            1.0, 0.0, 0.0,        # vertex 1
            0.0, 1.0, 0.0)        # vertex 2
    facet = struct.pack("<12fH", *vals, 0)
    assert len(facet) == 50
    return header + struct.pack("<I", 1) + facet


def _blocks(stl: str):
    """Parse manuale: lista di blocchi di righe (uno per 'facet normal')."""
    blocks, cur = [], None
    for line in stl.splitlines():
        s = line.strip()
        if s.startswith("facet normal"):
            cur = [s]
        elif cur is not None:
            if s == "endfacet":
                cur.append(s)
                blocks.append(cur)
                cur = None
            else:
                cur.append(s)
    return blocks


def _verts(stl: str):
    """Tutti i vertici (x, y, z) in float, in ordine di comparsa."""
    return [tuple(map(float, line.split()[1:4]))
            for line in stl.splitlines()
            if line.strip().startswith("vertex")]


def _check_wellformed(stl: str, n_facet: int):
    """Output STL ASCII ben formato: header, blocchi facet, 12 float latori."""
    assert isinstance(stl, str)
    assert stl.startswith("solid orcaforge_bump")
    assert stl.rstrip().endswith("endsolid orcaforge_bump")
    blocks = _blocks(stl)
    # i lati lunghi vengono suddivisi (2026-11-14): almeno le facet in ingresso
    assert len(blocks) >= n_facet
    for b in blocks:
        assert b[0].startswith("facet normal") and b[-1] == "endfacet"
        assert sum(1 for l in b if l.startswith("vertex")) == 3
        floats = re.findall(r"-?\d+\.\d+", " ".join(b))
        assert len(floats) == 12  # 3 della normale + 3x3 dei vertici
        nx, ny, nz = map(float, floats[:3])
        assert abs(nx * nx + ny * ny + nz * nz - 1.0) < 1e-2


# --- letture mesh ----------------------------------------------------------

def test_load_stl_ascii_cube():
    verts, tris = load_mesh(_cube_ascii().encode("ascii"))
    n_facet = 6 * _SUB * _SUB * 2
    assert len(tris) == n_facet
    assert len(verts) == 3 * n_facet  # 3 vertici per facet, nessuna dedup
    assert tris == [(3 * i, 3 * i + 1, 3 * i + 2) for i in range(n_facet)]
    for x, y, z in verts:
        assert 0.0 <= x <= _SIZE and 0.0 <= y <= _SIZE and 0.0 <= z <= _SIZE
    # i 8 angoli del cubo sono presenti
    corners = {(a, b, c) for a in (0.0, _SIZE)
               for b in (0.0, _SIZE) for c in (0.0, _SIZE)}
    assert corners.issubset(set(verts))


def test_load_obj():
    verts, tris = load_mesh(_OBJ_TWO_TRIS.encode("ascii"))
    assert len(verts) == 4
    assert verts[0] == (0.0, 0.0, 0.0)
    assert verts[1] == (10.0, 0.0, 0.0)  # 'v x y' -> z default 0
    assert tris == [(0, 1, 2), (0, 2, 3)]  # riferimenti 1-based -> 0-based


def test_load_stl_binary_eq_ascii():
    assert load_mesh(_stl_binary_one_facet()) == \
        load_mesh(_STL_ASCII_ONE_FACET.encode("ascii"))
    assert load_mesh(_stl_binary_one_facet()) == \
        ([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
         [(0, 1, 2)])


# --- bump ------------------------------------------------------------------

def test_bump_scacchi_cube_extents():
    stl = build_bumped_stl(_cube_ascii().encode("ascii"), _P)
    _check_wellformed(stl, 6 * _SUB * _SUB * 2)
    vs = _verts(stl)
    for ax in range(3):
        col = [v[ax] for v in vs]
        # estensioni dentro orig +/- height (margine di formattazione 3 dec)
        assert max(col) <= _SIZE + _P.height + 1e-3
        assert min(col) >= 0.0 - _P.height - 1e-3
    # vertici del top faccia con s > 0 si spostano in su
    assert max(v[2] for v in vs) > 10.0


def test_bump_griglia_diverso_da_scacchi():
    cube = _cube_ascii().encode("ascii")
    out_griglia = build_bumped_stl(cube, BumpParams(texture="griglia",
                                                    height=2.0, scale=0.2))
    out_scacchi = build_bumped_stl(cube, BumpParams(texture="scacchi",
                                                    height=2.0, scale=0.2))
    assert out_griglia != out_scacchi


def test_determinismo():
    cube = _cube_ascii().encode("ascii")
    assert build_bumped_stl(cube, _P) == build_bumped_stl(cube, _P)


def test_obj_input_output_wellformed():
    stl = build_bumped_stl(_OBJ_TWO_TRIS.encode("ascii"), BumpParams())
    _check_wellformed(stl, 2)


def test_planar_projection_wellformed():
    stl = build_bumped_stl(_cube_ascii().encode("ascii"),
                           BumpParams(projection="planar"))
    _check_wellformed(stl, 6 * _SUB * _SUB * 2)


# --- texture ----------------------------------------------------------------

def test_texel_valori_e_intervallo():
    assert texel("griglia", 0.25, 0.0) == pytest.approx(1.0)
    assert texel("scacchi", 0.5, 0.5) == 0.0
    assert texel("scacchi", 1.5, 0.5) == 1.0
    assert texel("punti", 0.5, 0.5) == pytest.approx(1.0)
    assert texel("punti", 0.5, 0.99) == 0.0
    for t in ("griglia", "scacchi", "punti"):
        for i in range(8):
            for j in range(8):
                v = texel(t, i * 0.5, j * 0.5)
                assert 0.0 <= v <= 1.0


# --- validazione -------------------------------------------------------------

@pytest.mark.parametrize("params", [
    dict(texture="bolle"),
    dict(projection="radiale"),
    dict(scale=0.0),
    dict(height=0.0),
], ids=["texture_non_valida", "projection_non_valida", "scale_zero",
        "height_zero"])
def test_validazione_valueerror(params):
    with pytest.raises(ValueError):
        build_bumped_stl(_cube_ascii().encode("ascii"), BumpParams(**params))


def test_garbage_bytes_valueerror():
    with pytest.raises(ValueError):
        load_mesh(b"\x90\x01\x02\x03non e' un mesh")
    with pytest.raises(ValueError):
        build_bumped_stl(b"hello world", BumpParams())


def test_mesh_vuota_valueerror():
    # STL binary con count 0 (84 byte): mesh vuota
    empty = b"\x00" * 80 + struct.pack("<I", 0)
    assert load_mesh(empty) == ([], [])
    with pytest.raises(ValueError, match="vuota"):
        build_bumped_stl(empty, BumpParams())

def test_cubo_liscio_riceve_la_texture_e_resta_chiuso():
    """Un cubo da 12 triangoli: prima la texture non compariva (solo 8
    vertici) e la mesh si apriva (vertici spostati per faccia)."""
    import collections
    from app.services.fdm.bumpmesh import _weld, load_mesh
    stl = _cube_ascii().encode("ascii")
    v0, t0 = _weld(*load_mesh(stl))
    out = build_bumped_stl(stl, BumpParams(texture="punti", scale=0.5))
    v, t = _weld(*load_mesh(out.encode()))
    assert len(t) > 50 * len(t0)
    edges = collections.Counter()
    for a, b, c in t:
        for i, j in ((a, b), (b, c), (c, a)):
            edges[(min(i, j), max(i, j))] += 1
    assert set(edges.values()) == {2}          # chiusa: niente buchi
