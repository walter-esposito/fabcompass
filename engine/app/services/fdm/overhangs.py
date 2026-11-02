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
        verts: List[Tuple[float, float, float]] = []
        faces: List[Tuple[int, int, int]] = []
        for el in mesh.iter():
            name = _local(el.tag)
            if name == "vertex":
                verts.append((float(el.get("x")), float(el.get("y")), float(el.get("z"))))
            elif name == "triangle":
                faces.append((int(el.get("v1")), int(el.get("v2")), int(el.get("v3"))))
        if not verts or not faces:
            return np.zeros((0, 3, 3))
        return np.asarray(verts)[np.asarray(faces)]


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
