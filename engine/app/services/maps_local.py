"""Mappe di una nazione scaricate sul computer (facoltativo, 2026-12-13).

Chi non vuole dipendere dai server di OpenStreetMap (Overpass a volte
blocca o non risponde) scarica una volta la mappa della sua nazione, o di
una regione per le nazioni grandi, da Geofabrik (estratti gratuiti di
OpenStreetMap, licenza ODbL). Dal file .osm.pbf si tengono solo edifici,
strade, acqua e nomi dei luoghi, in un piccolo database SQLite con indice
geografico (R-tree): ~/.orcaforge/maps/<regione>.sqlite. Il .pbf si
cancella alla fine.

Il .pbf si legge con protobuf (gia' installato con onnxruntime, motore in
C): i messaggi del formato si costruiscono qui sotto, senza file .proto e
senza librerie in piu'. Tre passate sul file: relazioni (edifici fatti di
piu' pezzi), vie (edifici, strade, acqua e i pezzi delle relazioni), nodi
(solo le coordinate che servono, piu' i nomi di citta' e paesi).

maps.py chiede elements(kind, bbox): se una mappa scaricata copre tutta la
zona risponde con gli elementi nello stesso formato di Overpass «out geom»,
altrimenti None e si va su Overpass.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import struct
import threading
import time
import zlib
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Tuple

import numpy as np

from .. import config

GEOFABRIK_INDEX = "https://download.geofabrik.de/index-v1-nogeom.json"
ATTRIBUTION = "Mappa scaricata da Geofabrik: © OpenStreetMap e collaboratori (licenza ODbL)."
MAX_PBF_MB = 700            # oltre, la lettura chiede troppa memoria: meglio una regione
# misurato su Italia Sud (426 MB, 2026-12-13): picco ~3,5 GB di memoria e
# database da 801 MB, cioe' ~8 volte e ~2 volte il file scaricato
RAM_PER_MB = 9.0
DISK_PER_MB = 2.0


def total_ram() -> int:
    """Memoria del PC in byte (0 se non si sa)."""
    try:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return int(m.ullTotalPhys)
    except Exception:                                   # noqa: BLE001 - non Windows
        pass
    try:
        import os
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except (AttributeError, ValueError, OSError):
        return 0


def check_fits(total_bytes: int) -> None:
    mb = total_bytes / 1e6
    if mb > MAX_PBF_MB:
        raise LocalMapError(f"Questa mappa pesa {mb:.0f} MB: è troppo grande da preparare sul PC, "
                            "scegli una regione più piccola.")
    ram = total_ram()
    if ram and ram < total_bytes * RAM_PER_MB:
        raise LocalMapError(f"Per preparare questa mappa servono circa {total_bytes * RAM_PER_MB / 1e9:.1f} GB "
                            f"di memoria e il PC ne ha {ram / 1e9:.1f}: scegli una regione più piccola.")
    free = shutil.disk_usage(_dir() if _dir().exists() else Path.home()).free
    if free < total_bytes * (1 + DISK_PER_MB) + 2e9:
        raise LocalMapError("Non c'è abbastanza spazio sul disco per questa mappa "
                            f"(servono circa {total_bytes * (1 + DISK_PER_MB) / 1e9:.1f} GB liberi).")
DB_VERSION = 1

KEEP_TAGS = ("building", "height", "building:height", "building:levels", "levels", "highway",
             "natural", "waterway", "type", "name")
PLACE_RANK = {"city": 16, "town": 18, "village": 19, "suburb": 19, "hamlet": 20, "quarter": 20,
              "neighbourhood": 21, "isolated_dwelling": 22, "locality": 22}


class LocalMapError(RuntimeError):
    pass


# ------------------------------------------------------------ formato .pbf

_CLS: Dict[str, type] = {}


def _classes() -> Dict[str, type]:
    """I messaggi di fileformat.proto e osmformat.proto (solo i campi usati)."""
    if _CLS:
        return _CLS
    from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
    F = descriptor_pb2.FieldDescriptorProto
    fdp = descriptor_pb2.FileDescriptorProto(name="fabcompass_osmpbf.proto", package="fcosm", syntax="proto2")
    T = {"bytes": F.TYPE_BYTES, "string": F.TYPE_STRING, "int32": F.TYPE_INT32, "int64": F.TYPE_INT64,
         "sint64": F.TYPE_SINT64, "uint32": F.TYPE_UINT32}

    def msg(name: str, fields: List[tuple]) -> None:
        m = fdp.message_type.add(name=name)
        for fname, num, typ, rep, *default in fields:
            f = m.field.add(name=fname, number=num,
                            label=F.LABEL_REPEATED if rep else F.LABEL_OPTIONAL)
            if typ in T:
                f.type = T[typ]
                if rep:
                    f.options.packed = True
            else:
                f.type = F.TYPE_MESSAGE
                f.type_name = ".fcosm." + typ
            if default:
                f.default_value = str(default[0])

    msg("BlobHeader", [("type", 1, "string", False), ("indexdata", 2, "bytes", False),
                       ("datasize", 3, "int32", False)])
    msg("Blob", [("raw", 1, "bytes", False), ("raw_size", 2, "int32", False), ("zlib_data", 3, "bytes", False),
                 ("lzma_data", 4, "bytes", False)])
    msg("HeaderBBox", [("left", 1, "sint64", False), ("right", 2, "sint64", False),
                       ("top", 3, "sint64", False), ("bottom", 4, "sint64", False)])
    msg("HeaderBlock", [("bbox", 1, "HeaderBBox", False), ("required_features", 4, "string", True)])
    msg("StringTable", [("s", 1, "bytes", True)])
    msg("Node", [("id", 1, "sint64", False), ("keys", 2, "uint32", True), ("vals", 3, "uint32", True),
                 ("lat", 8, "sint64", False), ("lon", 9, "sint64", False)])
    msg("DenseNodes", [("id", 1, "sint64", True), ("lat", 8, "sint64", True), ("lon", 9, "sint64", True),
                       ("keys_vals", 10, "int32", True)])
    msg("Way", [("id", 1, "int64", False), ("keys", 2, "uint32", True), ("vals", 3, "uint32", True),
                ("refs", 8, "sint64", True)])
    msg("Relation", [("id", 1, "int64", False), ("keys", 2, "uint32", True), ("vals", 3, "uint32", True),
                     ("roles_sid", 8, "int32", True), ("memids", 9, "sint64", True), ("types", 10, "int32", True)])
    msg("PrimitiveGroup", [("nodes", 1, "Node", True), ("dense", 2, "DenseNodes", False),
                           ("ways", 3, "Way", True), ("relations", 4, "Relation", True)])
    msg("PrimitiveBlock", [("stringtable", 1, "StringTable", False), ("primitivegroup", 2, "PrimitiveGroup", True),
                           ("granularity", 17, "int32", False, 100), ("lat_offset", 19, "int64", False),
                           ("lon_offset", 20, "int64", False)])
    pool = descriptor_pool.DescriptorPool()
    fd = pool.Add(fdp)
    for name in fd.message_types_by_name:
        _CLS[name] = message_factory.GetMessageClass(pool.FindMessageTypeByName("fcosm." + name))
    return _CLS


def _blobs(path: Path, progress: Optional[Callable[[int], None]] = None) -> Iterator[Tuple[str, bytes]]:
    C = _classes()
    with open(path, "rb") as f:
        while True:
            head = f.read(4)
            if len(head) < 4:
                return
            bh = C["BlobHeader"].FromString(f.read(struct.unpack(">I", head)[0]))
            blob = C["Blob"].FromString(f.read(bh.datasize))
            if blob.HasField("raw"):
                raw = blob.raw
            elif blob.HasField("zlib_data"):
                raw = zlib.decompress(blob.zlib_data)
            else:
                raise LocalMapError("Il file della mappa usa una compressione che non so leggere.")
            if progress:
                progress(f.tell())
            yield bh.type, raw


def header_bbox(path: Path) -> Optional[Tuple[float, float, float, float]]:
    """(sud, ovest, nord, est) dichiarati nel file, se ci sono."""
    C = _classes()
    for typ, raw in _blobs(path):
        if typ == "OSMHeader":
            hb = C["HeaderBlock"].FromString(raw)
            if hb.HasField("bbox"):
                b = hb.bbox
                return b.bottom * 1e-9, b.left * 1e-9, b.top * 1e-9, b.right * 1e-9
        return None
    return None


def _blocks(path: Path, progress=None):
    C = _classes()
    for typ, raw in _blobs(path, progress):
        if typ == "OSMData":
            yield C["PrimitiveBlock"].FromString(raw)


def _tags(st: List[str], keys, vals) -> Dict[str, str]:
    return {st[k]: st[v] for k, v in zip(keys, vals)}


def _want_way(t: Dict[str, str]) -> Optional[str]:
    if "building" in t and t["building"] != "no":
        return "b"
    if "highway" in t:
        return "h"
    if t.get("natural") == "water" or t.get("waterway") in ("river", "canal"):
        return "w"
    return None


def _small(t: Dict[str, str]) -> str:
    return json.dumps({k: t[k] for k in KEEP_TAGS if k in t}, ensure_ascii=False, separators=(",", ":"))


def _seg_cumsum(flat: np.ndarray, lens: np.ndarray) -> np.ndarray:
    """Somma cumulata dentro ogni pezzo (gli id delle vie sono a differenze)."""
    if flat.size == 0:
        return flat
    cs = np.cumsum(flat)
    starts = np.concatenate([[0], np.cumsum(lens)[:-1]])
    base = np.where(starts > 0, cs[np.maximum(starts - 1, 0)], 0)
    return cs - np.repeat(base, lens)


def import_pbf(pbf: Path, db: Path, meta: Dict[str, str],
               progress: Optional[Callable[[str, float], None]] = None) -> Dict[str, int]:
    """Legge il .pbf e scrive il database (prima in un file .tmp)."""
    size = max(1, pbf.stat().st_size)

    def step(name: str, k: int):
        def cb(pos: int):
            if progress:
                progress(name, (k + pos / size) / 3)
        return cb

    # 1) relazioni: edifici fatti di piu' pezzi (cortili, palazzi grandi)
    rels: List[Tuple[int, str, List[Tuple[str, int]]]] = []
    for blk in _blocks(pbf, step("relazioni", 0)):
        st = [s.decode("utf-8", "replace") for s in blk.stringtable.s]
        for g in blk.primitivegroup:
            for r in g.relations:
                t = _tags(st, r.keys, r.vals)
                if t.get("type") != "multipolygon" or "building" not in t or t["building"] == "no":
                    continue
                ids = np.cumsum(np.fromiter(r.memids, np.int64, len(r.memids)))
                mem = [(st[role], int(i)) for role, i, ty in zip(r.roles_sid, ids, r.types) if ty == 1]
                if mem:
                    rels.append((int(r.id), _small(t), mem))
    member_ids = np.unique(np.array([i for _r, _t, m in rels for _role, i in m] or [0], np.int64))

    # 2) vie: edifici, strade, acqua e i pezzi delle relazioni
    way_ids: List[np.ndarray] = []
    way_kind: List[str] = []
    way_tags: List[str] = []
    ref_blocks: List[np.ndarray] = []
    ref_lens: List[np.ndarray] = []
    for blk in _blocks(pbf, step("vie", 1)):
        st = None
        for g in blk.primitivegroup:
            if not g.ways:
                continue
            if st is None:
                st = [s.decode("utf-8", "replace") for s in blk.stringtable.s]
            ids, lens, flat = [], [], []
            for w in g.ways:
                t = _tags(st, w.keys, w.vals) if len(w.keys) else {}
                kind = _want_way(t)
                if kind is None:
                    j = np.searchsorted(member_ids, w.id)
                    if j >= member_ids.size or member_ids[j] != w.id:
                        continue
                    kind = "m"                          # solo pezzo di una relazione
                ids.append(w.id)
                way_kind.append(kind)
                way_tags.append(_small(t) if kind != "m" else "")
                lens.append(len(w.refs))
                flat.extend(w.refs)
            if ids:
                lens_a = np.array(lens, np.int64)
                way_ids.append(np.array(ids, np.int64))
                ref_lens.append(lens_a)
                ref_blocks.append(_seg_cumsum(np.array(flat, np.int64), lens_a))
    if not way_ids:
        raise LocalMapError("Nel file della mappa non ho trovato né edifici né strade.")
    all_ids = np.concatenate(way_ids)
    all_lens = np.concatenate(ref_lens)
    all_refs = np.concatenate(ref_blocks)
    del ref_blocks
    need = np.unique(all_refs)

    # 3) nodi: solo le coordinate che servono, piu' i nomi dei luoghi
    node_id = np.full(need.size, -1, np.int64)
    node_lat = np.zeros(need.size, np.float64)
    node_lon = np.zeros(need.size, np.float64)
    places: List[Tuple[str, str, float, float, int]] = []
    for blk in _blocks(pbf, step("nodi", 2)):
        gran, lat0, lon0 = blk.granularity, blk.lat_offset, blk.lon_offset
        st = None
        for g in blk.primitivegroup:
            d = g.dense
            if not len(d.id):
                continue
            ids = np.cumsum(np.fromiter(d.id, np.int64, len(d.id)))
            lat = (lat0 + gran * np.cumsum(np.fromiter(d.lat, np.int64, len(d.lat)))) * 1e-9
            lon = (lon0 + gran * np.cumsum(np.fromiter(d.lon, np.int64, len(d.lon)))) * 1e-9
            j = np.searchsorted(need, ids)
            j[j >= need.size] = 0
            hit = need[j] == ids
            node_id[j[hit]] = ids[hit]
            node_lat[j[hit]] = lat[hit]
            node_lon[j[hit]] = lon[hit]
            if len(d.keys_vals):
                if st is None:
                    st = [s.decode("utf-8", "replace") for s in blk.stringtable.s]
                    try:
                        place_k = st.index("place")
                    except ValueError:
                        place_k = -1
                if place_k > 0:
                    places += _dense_places(np.fromiter(d.keys_vals, np.int64, len(d.keys_vals)),
                                            st, place_k, lat, lon)

    # geometrie e database
    tmp = db.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.executescript("""
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE feat(id INTEGER PRIMARY KEY, kind TEXT, tags TEXT, geom BLOB);
        CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
        CREATE TABLE places(name TEXT, lname TEXT, lat REAL, lon REAL, rank INTEGER);
    """)
    found = node_id >= 0
    offs = np.concatenate([[0], np.cumsum(all_lens)])
    pos = np.searchsorted(need, all_refs)
    ok = found[pos]
    member_geom: Dict[int, np.ndarray] = {}
    counts = {"edifici": 0, "strade": 0, "acqua": 0, "luoghi": len(places)}
    rows, boxes = [], []
    fid = 0
    for i in range(all_ids.size):
        a, b = offs[i], offs[i + 1]
        sel = pos[a:b][ok[a:b]]
        if sel.size < 2:
            continue
        xy = np.stack([node_lon[sel], node_lat[sel]], 1)
        if way_kind[i] == "m" or (member_ids.size and _isin(member_ids, int(all_ids[i]))):
            member_geom[int(all_ids[i])] = xy
        if way_kind[i] == "m":
            continue
        fid += 1
        rows.append((fid, way_kind[i], way_tags[i], xy.astype(np.float32).tobytes()))
        boxes.append((fid, float(xy[:, 0].min()), float(xy[:, 0].max()), float(xy[:, 1].min()), float(xy[:, 1].max())))
        counts[{"b": "edifici", "h": "strade", "w": "acqua"}[way_kind[i]]] += 1
        if len(rows) >= 20000:
            _flush(con, rows, boxes)
    for _rid, tags, mem in rels:
        parts = [(role, member_geom[i]) for role, i in mem if i in member_geom]
        if not parts:
            continue
        allxy = np.concatenate([p for _r, p in parts])
        fid += 1
        geom = json.dumps([[role or "outer", np.round(p, 7).tolist()] for role, p in parts]).encode("utf-8")
        rows.append((fid, "r", tags, geom))
        boxes.append((fid, float(allxy[:, 0].min()), float(allxy[:, 0].max()),
                      float(allxy[:, 1].min()), float(allxy[:, 1].max())))
        counts["edifici"] += 1
    _flush(con, rows, boxes)
    con.executemany("INSERT INTO places VALUES (?,?,?,?,?)", places)
    con.execute("CREATE INDEX places_name ON places(lname)")
    bb = header_bbox(pbf)
    if bb is None and found.any():
        bb = (float(node_lat[found].min()), float(node_lon[found].min()),
              float(node_lat[found].max()), float(node_lon[found].max()))
    meta = dict(meta, version=str(DB_VERSION), bbox=json.dumps(bb), counts=json.dumps(counts),
                date=time.strftime("%Y-%m-%d"))
    con.executemany("INSERT INTO meta VALUES (?,?)", list(meta.items()))
    con.commit()
    con.close()
    tmp.replace(db)
    return counts


def _isin(sorted_ids: np.ndarray, v: int) -> bool:
    j = np.searchsorted(sorted_ids, v)
    return bool(j < sorted_ids.size and sorted_ids[j] == v)


def _flush(con: sqlite3.Connection, rows: list, boxes: list) -> None:
    con.executemany("INSERT INTO feat VALUES (?,?,?,?)", rows)
    con.executemany("INSERT INTO idx VALUES (?,?,?,?,?)", boxes)
    rows.clear()
    boxes.clear()


def _dense_places(kv: np.ndarray, st: List[str], place_k: int, lat: np.ndarray,
                  lon: np.ndarray) -> List[Tuple[str, str, float, float, int]]:
    """Citta', paesi e frazioni fra i nodi «densi» (keys_vals: k v k v 0 ...)."""
    zeros = np.flatnonzero(kv == 0)
    cand = np.flatnonzero(kv == place_k)
    out = []
    for p in cand:
        node = int(np.searchsorted(zeros, p))           # quanti nodi finiti prima
        start = int(zeros[node - 1]) + 1 if node > 0 else 0
        if (p - start) % 2:                             # era un valore, non una chiave
            continue
        end = int(zeros[node]) if node < zeros.size else kv.size
        t = {st[int(kv[q])]: st[int(kv[q + 1])] for q in range(start, end - 1, 2)}
        rank = PLACE_RANK.get(t.get("place", ""))
        name = t.get("name")
        if rank and name and node < lat.size:
            out.append((name, name.lower(), float(lat[node]), float(lon[node]), rank))
    return out


# ------------------------------------------------------------ uso

def _dir() -> Path:
    return Path(config.MAPS_LOCAL_DIR)


def installed() -> List[dict]:
    out = []
    d = _dir()
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.sqlite")):
        try:
            con = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
            meta = dict(con.execute("SELECT k, v FROM meta").fetchall())
            con.close()
        except sqlite3.Error:
            continue
        out.append({"id": f.stem, "name": meta.get("name", f.stem), "date": meta.get("date", ""),
                    "mb": round(f.stat().st_size / 1e6), "bbox": json.loads(meta.get("bbox") or "null"),
                    "counts": json.loads(meta.get("counts") or "{}")})
    return out


def _covering(bbox: Tuple[float, float, float, float]) -> Optional[Path]:
    s, w, n, e = bbox
    for m in installed():
        b = m["bbox"]
        if b and b[0] <= s and b[1] <= w and b[2] >= n and b[3] >= e:
            return _dir() / f"{m['id']}.sqlite"
    return None


def covering_name(bbox: Tuple[float, float, float, float]) -> Optional[str]:
    f = _covering(bbox)
    if f is None:
        return None
    return next((m["name"] for m in installed() if m["id"] == f.stem), f.stem)


def elements(kind: str, bbox: Tuple[float, float, float, float]) -> Optional[List[dict]]:
    """Elementi nel formato di Overpass «out geom», o None se nessuna mappa
    scaricata copre tutta la zona."""
    f = _covering(bbox)
    if f is None:
        return None
    kinds = ("b", "r") if kind == "edifici" else ("h", "w")
    s, w, n, e = bbox
    con = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
    try:
        q = (f"SELECT feat.kind, feat.tags, feat.geom FROM idx JOIN feat ON feat.id = idx.id "
             f"WHERE idx.maxx >= ? AND idx.minx <= ? AND idx.maxy >= ? AND idx.miny <= ? "
             f"AND feat.kind IN ({','.join('?' * len(kinds))})")
        res = con.execute(q, (w, e, s, n, *kinds)).fetchall()
    finally:
        con.close()
    out = []
    for k, tags, geom in res:
        t = json.loads(tags or "{}")
        if k == "r":
            mem = [{"type": "way", "role": role, "geometry": [{"lat": la, "lon": lo} for lo, la in pts]}
                   for role, pts in json.loads(geom)]
            out.append({"type": "relation", "tags": t, "members": mem})
        else:
            xy = np.frombuffer(geom, np.float32).reshape(-1, 2).astype(np.float64)
            out.append({"type": "way", "tags": t,
                        "geometry": [{"lat": float(la), "lon": float(lo)} for lo, la in xy]})
    return out


def find_place(q: str) -> Optional[Tuple[float, float, str]]:
    """Il luogo cercato fra citta' e paesi delle mappe scaricate (senza rete)."""
    word = q.split(",")[0].strip().lower()
    if not word:
        return None
    best = None
    for m in installed():
        con = sqlite3.connect(f"file:{_dir() / (m['id'] + '.sqlite')}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT name, lat, lon, rank FROM places WHERE lname = ? ORDER BY rank LIMIT 1",
                              (word,)).fetchone()
        finally:
            con.close()
        if row and (best is None or row[3] < best[3]):
            best = (row[0], row[1], row[2], row[3], m["name"])
    if best is None:
        return None
    return best[1], best[2], f"{best[0]} ({best[4]}, mappa sul PC)"


def remove(region_id: str) -> None:
    f = _dir() / f"{region_id}.sqlite"
    if f.is_file():
        f.unlink()


# ------------------------------------------------------------ elenco e download

_job: Dict[str, object] = {"running": False, "id": "", "phase": "", "pct": 0.0, "error": "", "done_id": ""}
_job_lock = threading.Lock()


def job() -> dict:
    return dict(_job)


def regions() -> List[dict]:
    """Nazioni e regioni di Geofabrik (copia su disco per 30 giorni)."""
    from . import maps
    data = maps._cache_read("geofabrik", "index.json", 30)
    if data is None:
        try:
            with maps._client() as c:
                r = c.get(GEOFABRIK_INDEX, timeout=60.0)
        except Exception:
            raise LocalMapError("Non riesco a scaricare l'elenco delle mappe: controlla la connessione.") from None
        if r.status_code != 200:
            raise LocalMapError("L'elenco delle mappe ora non risponde, riprova fra poco.")
        data = r.content
        maps._cache_write("geofabrik", "index.json", data)
    feats = json.loads(data)["features"]
    out = []
    for ft in feats:
        p = ft.get("properties", {})
        url = (p.get("urls") or {}).get("pbf")
        if url and p.get("id"):
            iso = p.get("iso3166-1:alpha2") or []
            out.append({"id": p["id"], "name": p.get("name", p["id"]), "parent": p.get("parent", ""),
                        "url": url, "iso": iso[0] if len(iso) == 1 else ""})
    return out


def region_size(region_id: str) -> int:
    from . import maps
    reg = next((r for r in regions() if r["id"] == region_id), None)
    if reg is None:
        raise LocalMapError("Regione sconosciuta.")
    with maps._client() as c:
        r = c.head(reg["url"], timeout=30.0)
    return int(r.headers.get("content-length", 0))


def start(region_id: str) -> dict:
    reg = next((r for r in regions() if r["id"] == region_id), None)
    if reg is None:
        raise LocalMapError("Regione sconosciuta.")
    with _job_lock:
        if _job["running"]:
            raise LocalMapError("Sto già scaricando una mappa: aspetta che finisca.")
        _job.update(running=True, id=region_id, phase="download", pct=0.0, error="", done_id="")
    threading.Thread(target=_run, args=(reg,), daemon=True).start()
    return job()


def _run(reg: dict) -> None:
    from . import maps
    d = _dir()
    pbf = d / f"{reg['id'].replace('/', '_')}.osm.pbf"
    try:
        d.mkdir(parents=True, exist_ok=True)
        with maps._client() as c:
            with c.stream("GET", reg["url"], timeout=120.0) as r:
                if r.status_code != 200:
                    raise LocalMapError("Il server delle mappe non risponde, riprova fra poco.")
                total = int(r.headers.get("content-length", 0))
                check_fits(total)
                done = 0
                with open(pbf, "wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
                        done += len(chunk)
                        if total:
                            _job["pct"] = 100.0 * done / total
        _job.update(phase="lettura", pct=0.0)

        def prog(name: str, frac: float):
            _job.update(phase=name, pct=100.0 * frac)
        db = d / f"{reg['id'].replace('/', '_')}.sqlite"
        import_pbf(pbf, db, {"name": reg["name"], "region": reg["id"]}, prog)
        _job.update(done_id=reg["id"])
    except Exception as exc:                               # noqa: BLE001 - va mostrato all'utente
        _job["error"] = str(exc) if isinstance(exc, (LocalMapError, OSError)) else f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if pbf.exists():
                pbf.unlink()
            tmp = pbf.with_suffix("").with_suffix(".tmp")
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        _job.update(running=False, phase="", pct=0.0)
