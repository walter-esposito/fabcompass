"""Test export colori FDM: 3MF multi-colore + PNG RGB puro (offline, veloci).

Verifica l'API pubblica di app.services.fdm.color_export (write_3mf,
write_png). Per il 3MF: apre il zip con zipfile, verifica i 5 nomi (incl. Slic3r_PE_model.config e
model_settings.config), conta
vertici/triangoli, controlla l'indice di materiale per faccia (p1/p2/p3 e
pid1/pid2/pid3), i basematerial con i colori esatti e il determinismo
(2 call -> stessi byte). Per il PNG: firma, decode IHDR + IDAT SENZA PIL
(zlib) e ricostruzione esatta dei pixel, piu' i ValueError.

Si esegue da engine/ con:  python -m pytest tests/test_fdm_color_export.py -q
(Stile e convenzioni come tests/test_fdm_qr3d.py; offline e veloce.)
"""

import io
import os
import struct
import sys
import zipfile
import zlib
import xml.etree.ElementTree as ET

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services.fdm.color_export import write_3mf, write_png

NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
NAMES = {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model",
        "Metadata/Slic3r_PE_model.config",
        "Metadata/model_settings.config"}
CT_3M = "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"

# 2 oggetti: angolo di cubo (1 faccia = 1 triangolo, 3 vertici) e un quad
# (2 triangoli, 4 vertici). Materiale 0 e 1 rispettivamente.
_V0 = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)]
_T0 = [(0, 1, 2)]
_V1 = [(20.0, 0.0, 0.0), (30.0, 0.0, 0.0),
       (30.0, 10.0, 0.0), (20.0, 10.0, 0.0)]
_T1 = [(0, 1, 2), (0, 2, 3)]
OBJECTS = [
    ("base_cubetto", 0, _V0, _T0),
    ("rilievo", 1, _V1, _T1),
]
COLORS = {0: "#e0e0e0", 1: "#111111"}


def _build() -> bytes:
    return write_3mf(OBJECTS, COLORS)


def _model_root(data: bytes) -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return ET.fromstring(z.read("3D/3dmodel.model"))


def test_namelist():
    with zipfile.ZipFile(io.BytesIO(_build())) as z:
        names = z.namelist()
        assert set(names) == NAMES
        assert len(names) == 5


def test_vertexi_e_triangoli():
    root = _model_root(_build())
    verts = root.findall(f".//{NS}vertex")
    tris = root.findall(f".//{NS}triangle")
    assert len(verts) == len(_V0) + len(_V1)          # 3 + 4 = 7
    assert len(tris) == len(_T0) + len(_T1)            # 1 + 2 = 3


def test_materiale_per_faccia():
    root = _model_root(_build())
    objs = root.findall(f".//{NS}object")
    assert len(objs) == 2
    for (_name, mat, _v, _t), obj in zip(OBJECTS, objs):
        tris = obj.findall(f".//{NS}triangle")
        assert len(tris) == len(_t)
        for t in tris:
            assert t.get("p1") == str(mat)
            assert t.get("p2") == str(mat)
            assert t.get("p3") == str(mat)
            assert t.get("pid1") == str(mat)
            assert t.get("pid2") == str(mat)
            assert t.get("pid3") == str(mat)


def test_basematerial_colori():
    root = _model_root(_build())
    mats = {m.get("id"): m.get("color")
            for m in root.findall(f".//{NS}basematerial")}
    assert mats == {"0": "#e0e0e0", "1": "#111111"}


def test_content_types():
    with zipfile.ZipFile(io.BytesIO(_build())) as z:
        ct = z.read("[Content_Types].xml").decode("utf-8")
        assert CT_3M in ct
        assert "Default" in ct
        rel = z.read("_rels/.rels").decode("utf-8")
        assert "3D/3dmodel.model" in rel


def test_slic3rpe_model_config():
    """Metadata/Slic3r_PE_model.config: un <object> per oggetto con l'id
    identico all'<object id>' del modello core, estruttore = mat_index+1
    (1-based) e volume che copre tutti i triangoli (firstid=0,
    lastid=ntri-1)."""
    with zipfile.ZipFile(io.BytesIO(_build())) as z:
        root = ET.fromstring(z.read("Metadata/Slic3r_PE_model.config"))
    assert root.tag == "config"
    objs = root.findall("object")
    assert len(objs) == len(OBJECTS)
    for oid, (name, mat, _v, tris) in enumerate(OBJECTS):
        obj = objs[oid]
        assert obj.get("id") == str(oid)
        meta = {m.get("key"): m.get("value")
                for m in obj.findall("metadata")}
        assert meta["name"] == name
        assert meta["extruder"] == str(mat + 1)
        vol = obj.find("volume")
        assert vol is not None
        assert vol.get("firstid") == "0"
        assert vol.get("lastid") == str(len(tris) - 1)


def test_model_settings_bambu():
    """Metadata/model_settings.config (layout Bambu/OrcaSlicer, la via di
    slice reale di OrcaSlicer v2.4.2): un <object> per oggetto con l'id
    identico al modello core, l'estruttore 1-based, un <part> intero
    (matrix identita' + mesh_stat) e una plate."""
    with zipfile.ZipFile(io.BytesIO(_build())) as z:
        root = ET.fromstring(z.read("Metadata/model_settings.config"))
    assert root.tag == "config"
    objs = root.findall("object")
    assert len(objs) == len(OBJECTS)
    for oid, (name, mat, _v, _t) in enumerate(OBJECTS):
        obj = objs[oid]
        assert obj.get("id") == str(oid)
        meta = {m.get("key"): m.get("value")
                for m in obj.findall("metadata")}
        assert meta["name"] == name
        assert meta["extruder"] == str(mat + 1)
        part = obj.find("part")
        assert part is not None
        assert part.get("subtype") == "normal_part"
        pmeta = {m.get("key"): m.get("value")
                 for m in part.findall("metadata")}
        assert pmeta["matrix"] == "1 0 0 0 0 1 0 0 0 0 1 0 0 0 1"
        assert part.find("mesh_stat") is not None
    plate = root.find("plate")
    assert plate is not None
    assert plate.find("metadata").get("key") == "plater_id"


def test_determinismo():
    assert _build() == _build()
    assert write_3mf(OBJECTS, COLORS) == write_3mf(OBJECTS, COLORS)


# --- PNG ---

def test_png_roundtrip():
    px = [[(255, 0, 0), (0, 255, 0)],
          [(0, 0, 255), (10, 20, 30)]]
    data = write_png(px, 2, 2)
    assert data[:8] == b"\x89PNG\r\n\x1a\n"

    # parse dei chunk: 8 byte magic, poi (len, tipo, dati, crc)
    off = 8
    chunks = []
    while off < len(data):
        ln = struct.unpack(">I", data[off:off + 4])[0]
        tag = data[off + 4:off + 8]
        body = data[off + 8:off + 8 + ln]
        crc = struct.unpack(">I", data[off + 8 + ln:off + 12 + ln])[0]
        assert crc == (zlib.crc32(tag + body) & 0xFFFFFFFF)
        chunks.append((tag, body))
        off += 12 + ln

    assert [c[0] for c in chunks] == [b"IHDR", b"IDAT", b"IEND"]

    # IHDR: w, h, bitdepth, colortype (RGB = 2)
    w, h, depth, ctype = struct.unpack(">IIBB", chunks[0][1][:10])
    assert (w, h, depth, ctype) == (2, 2, 8, 2)

    # decomprimi IDAT, togli i byte filtro (1 per riga) e ricostruisci i pixel
    raw = zlib.decompress(chunks[1][1])
    assert len(raw) == h * (1 + w * 3)
    stride = 1 + w * 3
    out = []
    for y in range(h):
        row = raw[y * stride:(y + 1) * stride]
        assert row[0] == 0  # filtro None
        out.append([tuple(row[1 + x * 3:1 + x * 3 + 3]) for x in range(w)])
    assert out == px


def test_valueerror():
    # 3MF: objects vuota, colori non validi, indici negativi/fuori range
    with pytest.raises(ValueError):
        write_3mf([], COLORS)
    with pytest.raises(ValueError):
        write_3mf(OBJECTS, {})
    with pytest.raises(ValueError):
        write_3mf(OBJECTS, {0: "e0e0e0"})       # colore senza #
    with pytest.raises(ValueError):
        write_3mf(OBJECTS, {"0": "#e0e0e0"})    # chiave non int
    with pytest.raises(ValueError):
        write_3mf([("a", -1, _V0, _T0)], COLORS)  # mat_index negativo
    with pytest.raises(ValueError):
        write_3mf([("a", 0, _V0, [(0, 1, 5)])],
                  COLORS)                        # indice triangolo fuori range
    with pytest.raises(ValueError):
        write_3mf([("a", 2, _V0, _T0)], COLORS)  # mat_index non in colors
    # PNG: dimensioni non coerenti
    with pytest.raises(ValueError):
        write_png([(255, 0, 0)], 2, 2)
    with pytest.raises(ValueError):
        write_png([[ (255, 0, 0) ]], 2, 1)
    with pytest.raises(ValueError):
        write_png([[ (300, 0, 0) ]], 1, 1)      # componente fuori range

def test_assembly_un_oggetto_con_parti():
    """assembly_name: un solo oggetto (components) con una parte per
    oggetto in ingresso, ognuna col proprio estruttore; deterministico."""
    data = write_3mf(OBJECTS, COLORS, assembly_name="Pezzo")
    assert data == write_3mf(OBJECTS, COLORS, assembly_name="Pezzo")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        top = ET.fromstring(z.read("3D/3dmodel.model"))
        sub = ET.fromstring(z.read("3D/Objects/object_1.model"))
        cfg = ET.fromstring(z.read("Metadata/model_settings.config"))
    assert {"3D/Objects/object_1.model", "3D/_rels/3dmodel.model.rels",
            "Metadata/model_settings.config"} <= names
    items = top.findall(f"{NS}build/{NS}item")
    assert len(items) == 1 and items[0].get("objectid") == "3"
    comps = top.findall(f".//{NS}component")
    assert [c.get("objectid") for c in comps] == ["1", "2"]
    meshes = sub.findall(f"{NS}resources/{NS}object")
    assert [m.get("id") for m in meshes] == ["1", "2"]
    assert len(meshes[1].findall(f".//{NS}triangle")) == 2
    obj = cfg.findall("object")
    assert len(obj) == 1 and obj[0].get("id") == "3"
    parts = obj[0].findall("part")
    assert [p.get("id") for p in parts] == ["1", "2"]
    assert [p.find("metadata[@key='extruder']").get("value")
            for p in parts] == ["1", "2"]


def test_upgrade_legacy_3mf_oggetti_separati_diventano_parti():
    """3MF di FabCompass vecchio formato (2 oggetti) -> un oggetto con 2
    parti, estrusori 1 e 2."""
    from app.services.fdm.color_export import upgrade_legacy_3mf
    new = upgrade_legacy_3mf(write_3mf(OBJECTS, COLORS))
    assert new is not None
    with zipfile.ZipFile(io.BytesIO(new)) as z:
        cfg = ET.fromstring(z.read("Metadata/model_settings.config"))
    parts = cfg.find("object").findall("part")
    assert [p.find("metadata[@key='extruder']").get("value")
            for p in parts] == ["1", "2"]


def test_upgrade_legacy_3mf_non_tocca_altri_file():
    from app.services.fdm.color_export import upgrade_legacy_3mf
    # gia' nel formato nuovo
    assert upgrade_legacy_3mf(write_3mf(OBJECTS, COLORS, assembly_name="X")) is None
    # non e' un 3MF
    assert upgrade_legacy_3mf(b"solid x\nendsolid x\n") is None
    # 3MF di un altro programma
    data = write_3mf(OBJECTS, COLORS).replace(b"", b"")
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(buf, "w") as out:
        for n in src.namelist():
            d = src.read(n)
            if n == "3D/3dmodel.model":
                d = d.replace(b">FabCompass<", b">AltroSlicer<")
            out.writestr(n, d)
    assert upgrade_legacy_3mf(buf.getvalue()) is None
