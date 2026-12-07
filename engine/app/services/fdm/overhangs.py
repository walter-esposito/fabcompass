"""Parti sospese senza supporti: "questo pezzo stampato cosi' cade nel vuoto?".

Con i supporti spenti, le superfici rivolte verso il basso e quasi
orizzontali (es. il cappello di un fungo) vengono stampate in aria: il
risultato e' un groviglio di fili o un pezzo a meta'. OrcaSlicer da riga di
comando non lo segnala, quindi lo calcoliamo dalla geometria del modello:

- facce con normale verso il basso e pendenza (dall'orizzontale) sotto la
  soglia del profilo (support_threshold_angle, come fa OrcaSlicer);
- escluse quelle appoggiate sul piatto (entro il primo strato);
- area totale, altezza e quota sul pezzo -> avviso se non e' trascurabile.

Euristica: un "ponte" corto tra due pareti viene contato anche se di solito
si stampa bene, per questo l'avviso dice "potrebbe".

Il 3MF e' letto qui (core + production extension di Orca/Bambu: oggetti
in file separati e trasformazioni item/component) per non dipendere dai
loader opzionali di trimesh; STL/OBJ/PLY passano da trimesh.
"""

from __future__ import annotations

import posixpath
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

DEFAULT_THRESHOLD_DEG = 30.0
BED_TOLERANCE_MM = 0.3       # facce entro il primo strato: appoggiate al piatto
MIN_AREA_MM2 = 10.0          # sotto questa area: dettagli trascurabili
MIN_AREA_FRACTION = 0.005    # ... o meno dello 0,5% della superficie


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _attr(el: ET.Element, name: str) -> Optional[str]:
    # attributi con o senza namespace (p:path, p:UUID, ...)
    for k, v in el.attrib.items():
        if _local(k) == name:
            return v
    return None


def _matrix(text: Optional[str]) -> np.ndarray:
    """Trasformazione 3MF "m00 m01 m02 m10 ... m32" -> matrice 4x4 per
    vettori riga ([x y z 1] @ M)."""
    m = np.identity(4)
    if text:
        v = [float(x) for x in text.split()]
        if len(v) == 12:
            m[:4, :3] = np.array(v).reshape(4, 3)
    return m


def _apply(tris: np.ndarray, m: np.ndarray) -> np.ndarray:
    return tris @ m[:3, :3] + m[3, :3]


class _Reader3mf:
    def __init__(self, zf: zipfile.ZipFile):
        self.zf = zf
        self.docs: Dict[str, Dict[str, ET.Element]] = {}

    def objects(self, path: str) -> Dict[str, ET.Element]:
        if path not in self.docs:
            root = ET.fromstring(self.zf.read(path.lstrip("/")))
            objs = {}
            for el in root.iter():
                if _local(el.tag) == "object" and el.get("id"):
                    objs[el.get("id")] = el
            self.docs[path] = objs
            self.docs[path + "#root"] = {"": root}
        return self.docs[path]

    def triangles(self, path: str, obj_id: str, depth: int = 0) -> np.ndarray:
        if depth > 8:
            return np.zeros((0, 3, 3))
        obj = self.objects(path).get(obj_id)
        if obj is None:
            return np.zeros((0, 3, 3))
        parts: List[np.ndarray] = []
        for child in obj:
            kind = _local(child.tag)
            if kind == "mesh":
                parts.append(self._mesh(child))
            elif kind == "components":
                for comp in child:
                    if _local(comp.tag) != "component":
                        continue
                    sub = _attr(comp, "path") or path
                    t = self.triangles(sub, comp.get("objectid", ""), depth + 1)
                    parts.append(_apply(t, _matrix(comp.get("transform"))))
        return np.concatenate(parts) if parts else np.zeros((0, 3, 3))

    @staticmethod
    def _mesh(mesh: ET.Element) -> np.ndarray:
        # vertici e triangoli letti in blocco (2026-12-07): i progetti
        # MakerWorld arrivano a 90 MB di XML, un elemento alla volta erano
        # piu' di 10 secondi
        vs = ts = None
        for child in mesh:
            name = _local(child.tag)
            if name == "vertices":
                vs = child
            elif name == "triangles":
                ts = child
        if vs is None or ts is None or len(vs) == 0 or len(ts) == 0:
            return np.zeros((0, 3, 3))
        verts = np.array([(e.get("x"), e.get("y"), e.get("z")) for e in vs], dtype=float)
        faces = np.array([(e.get("v1"), e.get("v2"), e.get("v3")) for e in ts], dtype=np.int64)
        return verts[faces]


def _root_model(zf: zipfile.ZipFile) -> str:
    try:
        rels = ET.fromstring(zf.read("_rels/.rels"))
        for el in rels:
            if el.get("Type", "").endswith("/3dmodel") and el.get("Target"):
                return el.get("Target").lstrip("/")
    except (KeyError, ET.ParseError):
        pass
    return "3D/3dmodel.model"


def load_3mf_triangles(path: Union[str, Path]) -> np.ndarray:
    """Triangoli (N,3,3) in mm di tutti gli oggetti stampabili del piatto,
    con le trasformazioni del progetto (scala, rotazione, posizione)."""
    with zipfile.ZipFile(path) as zf:
        reader = _Reader3mf(zf)
        root_path = "/" + _root_model(zf)
        reader.objects(root_path)
        root = reader.docs[root_path + "#root"][""]
        parts: List[np.ndarray] = []
        for el in root.iter():
            if _local(el.tag) != "item" or el.get("printable") == "0":
                continue
            t = reader.triangles(root_path, el.get("objectid", ""))
            parts.append(_apply(t, _matrix(el.get("transform"))))
        if not parts:
            return np.zeros((0, 3, 3))
        return np.concatenate(parts)


def load_triangles(path: Union[str, Path]) -> np.ndarray:
    p = Path(path)
    if p.suffix.lower() == ".3mf":
        return load_3mf_triangles(p)
    import trimesh  # STL/OBJ/PLY

    mesh = trimesh.load(str(p), force="mesh")
    return np.asarray(mesh.triangles, dtype=float)


FLAT_NZ = 0.999          # faccia "piatta": normale quasi verticale
REST_TOL_MM = 0.05       # stessa quota entro questa tolleranza


def _rests_on_part(tris: np.ndarray, nz: np.ndarray, valid: np.ndarray,
                   over: np.ndarray) -> np.ndarray:
    """Facce rivolte in basso che POGGIANO su un'altra parte del modello.

    Caso tipico: rilievi (scritte, QR) come parte/oggetto separato sopra
    una base: la loro faccia inferiore a z = spessore base non e' nel
    vuoto, sta sulla faccia superiore della base. Una faccia piatta rivolta
    in basso e' appoggiata se il suo baricentro cade dentro (in XY) una
    faccia piatta rivolta in alto alla stessa quota."""
    rests = np.zeros(len(tris), dtype=bool)
    cand = np.nonzero(over & (nz < -FLAT_NZ))[0]
    if len(cand) == 0:
        return rests
    up = np.nonzero(valid & (nz > FLAT_NZ))[0]
    if len(up) == 0:
        return rests
    up_z = tris[up][:, :, 2].mean(axis=1)
    cen = tris[cand].mean(axis=1)
    for zl in np.unique(np.round(cen[:, 2], 2)):
        ci = np.nonzero(np.abs(cen[:, 2] - zl) <= REST_TOL_MM)[0]
        ui = up[np.abs(up_z - zl) <= REST_TOL_MM]
        if len(ci) == 0 or len(ui) == 0:
            continue
        a = tris[ui, 0, :2]
        v0 = tris[ui, 1, :2] - a
        v1 = tris[ui, 2, :2] - a
        d00 = (v0 * v0).sum(1)
        d01 = (v0 * v1).sum(1)
        d11 = (v1 * v1).sum(1)
        den = d00 * d11 - d01 * d01
        ok_tri = np.abs(den) > 1e-12
        for s in range(0, len(ci), 512):
            chunk = ci[s:s + 512]
            p = cen[chunk, :2][:, None, :] - a[None, :, :]
            d20 = (p * v0[None]).sum(2)
            d21 = (p * v1[None]).sum(2)
            with np.errstate(divide="ignore", invalid="ignore"):
                v = (d11 * d20 - d01 * d21) / den
                w = (d00 * d21 - d01 * d20) / den
            inside = ok_tri & (v >= -1e-6) & (w >= -1e-6) & (v + w <= 1 + 1e-6)
            hit = inside.any(axis=1)
            rests[cand[chunk[hit]]] = True
    return rests | _inside_other_part(tris, nz, valid, over & ~rests)


INSIDE_MAX_TRIS = 60000   # oltre, il test e' troppo costoso: si salta


def _inside_other_part(tris: np.ndarray, nz: np.ndarray, valid: np.ndarray,
                       cand_mask: np.ndarray) -> np.ndarray:
    """Facce piatte rivolte in basso il cui baricentro (appena sotto) sta
    DENTRO un altro solido del modello: rilievi a 2 colori ancorati dentro
    la base, scritte a filo. Test di parita' con un raggio verso il basso
    (facce attraversate sotto il punto: numero dispari = dentro)."""
    out = np.zeros(len(tris), dtype=bool)
    cand = np.nonzero(cand_mask & (nz < -FLAT_NZ))[0]
    if len(cand) == 0 or len(tris) > INSIDE_MAX_TRIS:
        return out
    cross = np.nonzero(valid & (np.abs(nz) > 1e-6))[0]
    a3 = tris[cross, 0, :]
    a = a3[:, :2]
    v0 = tris[cross, 1, :2] - a
    v1 = tris[cross, 2, :2] - a
    z0 = a3[:, 2]
    dz1 = tris[cross, 1, 2] - z0
    dz2 = tris[cross, 2, 2] - z0
    d00 = (v0 * v0).sum(1)
    d01 = (v0 * v1).sum(1)
    d11 = (v1 * v1).sum(1)
    den = d00 * d11 - d01 * d01
    ok_tri = np.abs(den) > 1e-12
    pts = tris[cand].mean(axis=1)
    pts[:, 2] -= 0.02
    for s in range(0, len(cand), 256):
        chunk = np.arange(s, min(s + 256, len(cand)))
        p = pts[chunk, :2][:, None, :] - a[None, :, :]
        d20 = (p * v0[None]).sum(2)
        d21 = (p * v1[None]).sum(2)
        with np.errstate(divide="ignore", invalid="ignore"):
            v = (d11 * d20 - d01 * d21) / den
            w = (d00 * d21 - d01 * d20) / den
        # semiaperto su un lato: un punto su un lato condiviso conta una volta
        inside = ok_tri & (v > 1e-9) & (w >= 0) & (v + w <= 1)
        zt = z0[None, :] + v * dz1[None, :] + w * dz2[None, :]
        below = inside & (zt < pts[chunk, 2][:, None])
        out[cand[chunk[(below.sum(axis=1) % 2) == 1]]] = True
    return out


def analyze_triangles(tris: np.ndarray, threshold_deg: float = DEFAULT_THRESHOLD_DEG
                      ) -> Dict[str, Any]:
    """Superfici sospese: area, quota e verdetto (needs_support)."""
    if len(tris) == 0:
        return {"needs_support": False, "area_mm2": 0.0, "percent": 0.0,
                "from_mm": None, "to_mm": None, "height_mm": 0.0,
                "threshold_deg": threshold_deg}
    cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    norm = np.linalg.norm(cross, axis=1)
    valid = norm > 1e-12
    area = norm / 2.0
    nz = np.zeros(len(tris))
    nz[valid] = cross[valid, 2] / norm[valid]
    # pendenza dall'orizzontale di una faccia rivolta in basso: 0 = soffitto piatto
    slope = np.degrees(np.arccos(np.clip(-nz, -1.0, 1.0)))
    z_min = float(tris[:, :, 2].min())
    z_max = float(tris[:, :, 2].max())
    face_low = tris[:, :, 2].min(axis=1)
    over = valid & (nz < 0) & (slope < threshold_deg) & (face_low > z_min + BED_TOLERANCE_MM)
    over &= ~_rests_on_part(tris, nz, valid, over)
    total = float(area.sum())
    over_area = float(area[over].sum())
    needs = over_area >= max(MIN_AREA_MM2, MIN_AREA_FRACTION * total)
    zs = tris[over][:, :, 2] - z_min if over.any() else None
    return {
        "needs_support": bool(needs),
        "area_mm2": round(over_area, 1),
        "percent": round(100.0 * over_area / total, 1) if total else 0.0,
        "from_mm": round(float(zs.min()), 1) if zs is not None else None,
        "to_mm": round(float(zs.max()), 1) if zs is not None else None,
        "height_mm": round(z_max - z_min, 1),
        "threshold_deg": threshold_deg,
    }


def check_supports(design_path: Union[str, Path], gcode_cfg: Dict[str, str]) -> Dict[str, Any]:
    """Controllo "parti sospese" di un job FDM gia' affettato.

    gcode_cfg: blocco CONFIG del G-code (slicer.gcode_config): dice se i
    supporti erano attivi e con che soglia. Con i supporti attivi non serve
    analizzare il modello."""
    enabled = str(gcode_cfg.get("enable_support", "0")).strip() == "1"
    try:
        threshold = float(gcode_cfg.get("support_threshold_angle") or 0)
    except ValueError:
        threshold = 0.0
    if threshold <= 0:  # 0 = automatico in OrcaSlicer
        threshold = DEFAULT_THRESHOLD_DEG
    out: Dict[str, Any] = {"supports_enabled": enabled, "overhangs": None}
    if enabled:
        return out
    out["overhangs"] = analyze_triangles(load_triangles(design_path), threshold)
    return out
