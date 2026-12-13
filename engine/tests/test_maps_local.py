"""Mappe di una nazione sul PC (maps_local, 2026-12-13): lettura di un
.osm.pbf fatto qui con gli stessi messaggi del formato vero, database e
risposte nel formato di Overpass."""

from __future__ import annotations

import json
import struct
import zlib

import numpy as np
import pytest

from app import config
from app.services import maps, maps_local as L


def _pbf(path):
    C = L._classes()
    st = ["", "building", "yes", "height", "12", "highway", "residential", "type", "multipolygon",
          "place", "town", "name", "Paesello", "outer"]
    S = {s: i for i, s in enumerate(st)}

    def blob(typ, msg):
        raw = msg.SerializeToString()
        b = C["Blob"](raw_size=len(raw), zlib_data=zlib.compress(raw)).SerializeToString()
        h = C["BlobHeader"](type=typ, datasize=len(b)).SerializeToString()
        return struct.pack(">I", len(h)) + h + b

    hb = C["HeaderBlock"]()
    hb.bbox.left, hb.bbox.right = int(9.0e9), int(11.0e9)
    hb.bbox.bottom, hb.bbox.top = int(44.0e9), int(46.0e9)
    hb.required_features.append("OsmSchema-V0.6")
    hb.required_features.append("DenseNodes")
    # nodi 1..10 su una griglia attorno a (45, 10): granularita' 100 -> 1e-7 gradi
    pts = {1: (45.0000, 10.0000), 2: (45.0000, 10.0003), 3: (45.0002, 10.0003), 4: (45.0002, 10.0000),
           5: (45.0010, 10.0000), 6: (45.0010, 10.0010),
           7: (44.9990, 9.9990), 8: (44.9990, 9.9995), 9: (44.9994, 9.9995), 10: (44.9994, 9.9990),
           11: (45.0005, 10.0005)}
    ids = sorted(pts)
    blk = C["PrimitiveBlock"]()
    blk.stringtable.s.extend([s.encode() for s in st])
    g = blk.primitivegroup.add()
    d = g.dense
    prev = (0, 0, 0)
    kv = []
    for i in ids:
        la, lo = (int(round(v * 1e7)) for v in pts[i])
        d.id.append(i - prev[0])
        d.lat.append(la - prev[1])
        d.lon.append(lo - prev[2])
        prev = (i, la, lo)
        if i == 11:
            kv += [S["place"], S["town"], S["name"], S["Paesello"]]
        kv.append(0)
    d.keys_vals.extend(kv)
    g2 = blk.primitivegroup.add()

    def way(wid, refs, tags):
        w = g2.ways.add(id=wid)
        for k, v in tags:
            w.keys.append(S[k])
            w.vals.append(S[v])
        last = 0
        for r in refs:
            w.refs.append(r - last)
            last = r
    way(100, [1, 2, 3, 4, 1], [("building", "yes"), ("height", "12")])
    way(101, [5, 6], [("highway", "residential")])
    way(102, [7, 8, 9], [])                     # due pezzi di un contorno, senza etichette
    way(103, [9, 10, 7], [])
    way(104, [1, 5], [])                        # una via qualsiasi: non serve
    g3 = blk.primitivegroup.add()
    r = g3.relations.add(id=200)
    for k, v in (("type", "multipolygon"), ("building", "yes")):
        r.keys.append(S[k])
        r.vals.append(S[v])
    r.roles_sid.extend([S["outer"], S["outer"]])
    r.memids.extend([102, 1])                   # 102, 103 (a differenze)
    r.types.extend([1, 1])
    path.write_bytes(blob("OSMHeader", hb) + blob("OSMData", blk))


def test_lettura_pbf_e_risposte_come_overpass(tmp_path, monkeypatch):
    pbf = tmp_path / "prova.osm.pbf"
    _pbf(pbf)
    assert L.header_bbox(pbf) == pytest.approx((44.0, 9.0, 46.0, 11.0))
    db = tmp_path / "maps" / "prova.sqlite"
    db.parent.mkdir()
    phases = []
    counts = L.import_pbf(pbf, db, {"name": "Prova"}, lambda name, frac: phases.append(name))
    assert counts == {"edifici": 2, "strade": 1, "acqua": 0, "luoghi": 1}
    assert {"relazioni", "vie", "nodi"} <= set(phases)
    monkeypatch.setattr(config, "MAPS_LOCAL_DIR", db.parent)
    assert [m["name"] for m in L.installed()] == ["Prova"]
    bb = maps._bbox(45.0, 10.0, 600)
    blds = L.elements("edifici", bb)
    assert sorted(e["type"] for e in blds) == ["relation", "way"]
    way = next(e for e in blds if e["type"] == "way")
    assert way["tags"]["height"] == "12"
    assert way["geometry"][0]["lat"] == pytest.approx(45.0, abs=1e-6)
    assert way["geometry"][1]["lon"] == pytest.approx(10.0003, abs=1e-6)
    rel = next(e for e in blds if e["type"] == "relation")
    assert len(rel["members"]) == 2 and rel["members"][0]["role"] == "outer"
    roads = L.elements("strade", bb)
    assert [e["tags"]["highway"] for e in roads] == ["residential"]
    # attraverso maps.py: altezza vera, la relazione diventa un contorno solo
    out, real = maps.buildings(45.0, 10.0, 600)
    assert len(out) == 2 and real == 1
    assert max(len(b["outer"]) for b in out) == 1
    # luogo senza rete
    lat, lon, name = L.find_place("paesello")
    assert (lat, lon) == pytest.approx((45.0005, 10.0005), abs=1e-6) and "Prova" in name
    # zona fuori dalla mappa: si va su Overpass
    assert L.elements("edifici", maps._bbox(40.0, 10.0, 600)) is None
    L.remove("prova")
    assert L.installed() == []


def test_luogo_senza_rete_dalla_mappa_scaricata(tmp_path, monkeypatch):
    pbf = tmp_path / "prova.osm.pbf"
    _pbf(pbf)
    (tmp_path / "maps").mkdir()
    monkeypatch.setattr(config, "MAPS_LOCAL_DIR", tmp_path / "maps")
    L.import_pbf(pbf, tmp_path / "maps" / "prova.sqlite", {"name": "Prova"})

    class Off:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, *a, **k):
            raise OSError("niente rete")
    monkeypatch.setattr(maps, "_client", lambda: Off())
    maps._geo_cache.clear()
    assert maps.geocode("Paesello")[:2] == pytest.approx((45.0005, 10.0005), abs=1e-6)
    with pytest.raises(maps.MapError, match="connessione"):
        maps.geocode("Città che non c'è")


def test_scelta_del_luogo_citta_non_provincia():
    res = [{"name": "Chieti", "place_rank": 12, "lat": "42.10", "lon": "14.41"},
           {"name": "Chieti", "place_rank": 16, "lat": "42.34", "lon": "14.16"}]
    assert maps.pick_place(res, "chieti")["lat"] == "42.34"
    assert maps.pick_place(res[:1], "chieti")["lat"] == "42.10"
    assert maps.pick_place([{"name": "Abruzzo", "place_rank": 8}], "abruzzo")["name"] == "Abruzzo"


def test_mappa_troppo_grande_o_poca_memoria(monkeypatch):
    """Italia Sud (426 MB) ha chiesto ~3,5 GB di memoria: si controlla prima."""
    monkeypatch.setattr(L, "total_ram", lambda: 16e9)
    L.check_fits(int(400e6))
    with pytest.raises(L.LocalMapError, match="troppo grande"):
        L.check_fits(int(2.2e9))
    monkeypatch.setattr(L, "total_ram", lambda: 2e9)
    with pytest.raises(L.LocalMapError, match="memoria"):
        L.check_fits(int(400e6))
