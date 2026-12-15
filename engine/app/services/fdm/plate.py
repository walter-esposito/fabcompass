"""Piatto con oggetti diversi (2026-12-06). Codice originale.

Richiesta dell'utente: comporre un piatto di stampa aggiungendo oggetti
diversi (per esempio 4 mattoncini diversi + una targa + uno stencil, o un
file STL scaricato), disposti da soli in base al piatto della stampante.

- ogni oggetto e' un'idea di FabCompass (signs3d.build, con i suoi colori)
  o un file STL/3MF/OBJ dell'utente (un colore), con le sue copie;
- disposizione automatica a rettangoli (MaxRects, "best short side fit"),
  con lo spazio fra i pezzi e un margine dal bordo; un pezzo si gira di
  90 gradi solo se cosi' ci sta e dritto no;
- quello che non ci sta va su un secondo piatto (terzo...): mai pezzi
  fuori dal piatto o tolti in silenzio;
- colori uniti: due oggetti con lo stesso colore usano lo stesso filamento;
- impostazioni dello slicer: unite quando sono compatibili, se no si dice
  quale oggetto va stampato da solo (es. vaso in modalita' spirale).
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw

SPACING = 6.0      # mm fra due pezzi
MARGIN = 5.0       # mm dal bordo del piatto
MAX_INSTANCES = 200

# impostazioni che impediscono di stampare insieme ad altro
_ALONE = {"spiral_mode": "modalità vaso (una sola parete a spirale)"}


@dataclass
class Item:
    name: str
    parts: List[Tuple[str, str, np.ndarray, np.ndarray]]   # (nome, colore #rrggbb, vertici, triangoli)
    copies: int = 1
    process_set: Dict[str, str] = field(default_factory=dict)
    bridges_only: bool = False
    notes: List[str] = field(default_factory=list)

    def bounds(self) -> Tuple[float, float, float]:
        v = np.concatenate([p[2] for p in self.parts])
        lo, hi = v.min(0), v.max(0)
        return float(hi[0] - lo[0]), float(hi[1] - lo[1]), float(hi[2] - lo[2])


def _normalize(parts):
    """Centro XY del pezzo in (0, 0), appoggiato a z = 0."""
    v = np.concatenate([p[2] for p in parts])
    lo, hi = v.min(0), v.max(0)
    shift = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
    return [(n, c, np.asarray(vs, float) - shift, np.asarray(f, np.int64)) for n, c, vs, f in parts]


def from_idea(kind: str, params: Optional[dict], colors: Optional[List[str]] = None,
              multicolor: bool = True, copies: int = 1, label: Optional[str] = None) -> Item:
    from . import signs3d

    m = signs3d.build(kind, params or {}, colors, multicolor, False)
    if getattr(m, "pauses", None):
        raise ValueError(f"«{label or signs3d.KINDS[kind]['label']}» si ferma a metà stampa (per esempio per "
                         "stendere il tulle): va stampato da solo, dalla sua idea")
    parts = [(pt.name, m.colors[pt.color] if multicolor else m.colors[0], pt.mesh[0], pt.mesh[1])
             for pt in m.parts if len(pt.mesh[1])]
    if not parts:
        raise ValueError(f"{label or kind}: oggetto vuoto")
    name = label or signs3d.KINDS[kind]["label"]
    return Item(name, _normalize(parts), int(copies), dict(m.process_set or {}),
                bool(getattr(m, "bridges_only", False)), list(m.notes or []))


def from_file(data: bytes, filename: str, color: str = "#f2f2f2", copies: int = 1) -> Item:
    """STL / 3MF / OBJ / PLY dell'utente: un solo pezzo, un colore."""
    import trimesh

    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "stl").lower()
    if ext not in ("stl", "3mf", "obj", "ply"):
        raise ValueError("formato non supportato: servono STL, 3MF, OBJ o PLY")
    try:
        obj = trimesh.load(io.BytesIO(data), file_type=ext, force="mesh")
    except Exception as exc:
        raise ValueError(f"non riesco a leggere {filename}") from exc
    if obj is None or len(getattr(obj, "faces", [])) == 0:
        raise ValueError(f"{filename}: nessun oggetto 3D dentro")
    name = filename.rsplit(".", 1)[0][:40] or "Modello"
    return Item(name, _normalize([(name, color, np.asarray(obj.vertices), np.asarray(obj.faces))]),
                int(copies))


# ------------------------------------------------------------ disposizione


@dataclass
class Placed:
    item: int
    copy: int
    x: float          # centro sul piatto (mm, origine nell'angolo)
    y: float
    w: float
    d: float
    rotated: bool


def _maxrects(sizes: Sequence[Tuple[float, float]], W: float, H: float) -> List[Optional[Tuple[float, float, bool]]]:
    """Rettangoli (w, d) gia' con lo spazio, nel riquadro W x H: per ognuno
    (x, y, girato) dell'angolo in basso a sinistra, o None se non ci sta."""
    free = [(0.0, 0.0, W, H)]
    out: List[Optional[Tuple[float, float, bool]]] = []
    for w, d in sizes:
        best = None
        for fx, fy, fw, fh in free:
            for rw, rh, rot in ((w, d, False), (d, w, True)):
                if rw <= fw + 1e-9 and rh <= fh + 1e-9:
                    # girato solo se dritto non ci sta da nessuna parte
                    # (scritte e targhe restano leggibili)
                    score = (rot, min(fw - rw, fh - rh), max(fw - rw, fh - rh), fy, fx)
                    if best is None or score < best[0]:
                        best = (score, fx, fy, rw, rh, rot)
        if best is None:
            out.append(None)
            continue
        _, x, y, rw, rh, rot = best
        out.append((x, y, rot))
        nf = []
        for fx, fy, fw, fh in free:
            if x >= fx + fw or x + rw <= fx or y >= fy + fh or y + rh <= fy:
                nf.append((fx, fy, fw, fh))
                continue
            if x > fx:
                nf.append((fx, fy, x - fx, fh))
            if x + rw < fx + fw:
                nf.append((x + rw, fy, fx + fw - x - rw, fh))
            if y > fy:
                nf.append((fx, fy, fw, y - fy))
            if y + rh < fy + fh:
                nf.append((fx, y + rh, fw, fy + fh - y - rh))
        # via i rettangoli liberi contenuti in altri
        free = [a for i, a in enumerate(nf)
                if not any(j != i and a[0] >= b[0] - 1e-9 and a[1] >= b[1] - 1e-9
                           and a[0] + a[2] <= b[0] + b[2] + 1e-9 and a[1] + a[3] <= b[1] + b[3] + 1e-9
                           and (a != b or j < i) for j, b in enumerate(nf))]
    return out


def layout(items: Sequence[Item], bed: Tuple[float, float], spacing: float = SPACING,
           margin: float = MARGIN) -> List[List[Placed]]:
    """Piatti pieni, in ordine. ValueError se un pezzo non sta nemmeno da solo."""
    W, H = float(bed[0]) - 2 * margin, float(bed[1]) - 2 * margin
    inst = []
    for i, it in enumerate(items):
        w, d, _h = it.bounds()
        if not ((w <= W and d <= H) or (d <= W and w <= H)):
            raise ValueError(f"«{it.name}» ({w:.0f} × {d:.0f} mm) è più grande del piatto "
                             f"({bed[0]:.0f} × {bed[1]:.0f} mm): rimpiccioliscilo o stampalo da solo")
        for k in range(max(1, int(it.copies))):
            inst.append((i, k, w, d))
    if len(inst) > MAX_INSTANCES:
        raise ValueError(f"troppi pezzi ({len(inst)}): al massimo {MAX_INSTANCES} per volta")
    # i grandi prima: si incastrano meglio
    inst.sort(key=lambda r: (-(r[2] * r[3]), -max(r[2], r[3])))
    plates: List[List[Placed]] = []
    todo = inst
    while todo:
        got = _maxrects([(w + spacing, d + spacing) for _i, _k, w, d in todo], W + spacing, H + spacing)
        plate, rest = [], []
        for (i, k, w, d), g in zip(todo, got):
            if g is None:
                rest.append((i, k, w, d))
                continue
            x, y, rot = g
            pw, pd = (d, w) if rot else (w, d)
            plate.append(Placed(i, k, margin + x + pw / 2, margin + y + pd / 2, pw, pd, rot))
        if not plate:      # non dovrebbe succedere: ogni pezzo sta da solo
            raise ValueError("non riesco a disporre i pezzi sul piatto")
        # il gruppo al centro del piatto (non nell'angolo)
        x0 = min(p.x - p.w / 2 for p in plate)
        x1 = max(p.x + p.w / 2 for p in plate)
        y0 = min(p.y - p.d / 2 for p in plate)
        y1 = max(p.y + p.d / 2 for p in plate)
        dx, dy = float(bed[0]) / 2 - (x0 + x1) / 2, float(bed[1]) / 2 - (y0 + y1) / 2
        for p in plate:
            p.x += dx
            p.y += dy
        plate.sort(key=lambda p: (p.item, p.copy))
        plates.append(plate)
        todo = rest
    return plates


# ---------------------------------------------------- colori e impostazioni


def palette(items: Sequence[Item]) -> List[str]:
    """Colori del piatto: uno per colore diverso, nell'ordine in cui compaiono."""
    out: List[str] = []
    for it in items:
        for _n, c, _v, _f in it.parts:
            c = c.lower()
            if c not in out:
                out.append(c)
    return out


def merged_settings(items: Sequence[Item]) -> Tuple[Dict[str, str], bool, List[str]]:
    """(impostazioni dello slicer, solo ponti, avvisi). ValueError se due
    oggetti vogliono impostazioni che non possono stare insieme."""
    if len(items) > 1 or (items and items[0].copies > 1):
        for it in items:
            for key, why in _ALONE.items():
                if str(it.process_set.get(key, "0")) not in ("0", "", "false"):
                    raise ValueError(f"«{it.name}» si stampa in {why}: va stampato da solo, "
                                     "non insieme ad altri oggetti")
    out: Dict[str, str] = {}
    notes: List[str] = []
    for it in items:
        for k, v in it.process_set.items():
            if k == "enable_support":
                if str(v) == "1":
                    out[k] = "1"
                continue
            if k in out and out[k] != v:
                raise ValueError(f"«{it.name}» chiede un'impostazione di stampa diversa dagli altri "
                                 f"oggetti ({k}): stampalo su un piatto a parte")
            out[k] = v
    if out.get("enable_support") == "1" and any(it.process_set.get("enable_support") != "1" for it in items):
        notes.append("Un oggetto chiede i supporti: lo slicer li mette solo dove servono.")
    bridges = bool(items) and all(it.bridges_only for it in items)
    return out, bridges, notes


def _rot(v: np.ndarray) -> np.ndarray:
    """90 gradi in senso antiorario attorno a Z."""
    return np.column_stack([-v[:, 1], v[:, 0], v[:, 2]])


def groups(items: Sequence[Item], plate: Sequence[Placed], pal: Sequence[str]) -> list:
    """Gruppi per color_export.write_3mf_plate: un oggetto composto per pezzo."""
    idx = {c: i for i, c in enumerate(pal)}
    out = []
    for p in plate:
        it = items[p.item]
        parts = []
        for n, c, v, f in it.parts:
            vv = _rot(v) if p.rotated else v
            parts.append((n, idx[c.lower()], vv.tolist(), f.tolist()))
        name = it.name if it.copies == 1 else f"{it.name} {p.copy + 1}"
        out.append((name, parts, (p.x, p.y)))
    return out


def plate_png(items: Sequence[Item], plate: Sequence[Placed], bed: Tuple[float, float],
              max_px: int = 640) -> bytes:
    """Il piatto visto dall'alto: ogni pezzo con i suoi colori, i piu' alti sopra."""
    k = max_px / max(bed)
    W, H = int(bed[0] * k), int(bed[1] * k)
    img = Image.new("RGB", (W + 1, H + 1), (236, 238, 241))
    dr = ImageDraw.Draw(img)
    grid = 10 if max(bed) <= 300 else 20
    for gx in np.arange(0, bed[0] + 0.1, grid):
        dr.line([(gx * k, 0), (gx * k, H)], fill=(222, 225, 229))
    for gy in np.arange(0, bed[1] + 0.1, grid):
        dr.line([(0, H - gy * k), (W, H - gy * k)], fill=(222, 225, 229))
    dr.rectangle([0, 0, W, H], outline=(150, 155, 162))
    tris = []
    for p in plate:
        for _n, c, v, f in items[p.item].parts:
            vv = _rot(v) if p.rotated else v
            xy = vv[:, :2] + (p.x, p.y)
            zt = vv[:, 2][f].max(1)
            rgb = tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
            for tri, z in zip(f, zt):
                tris.append((float(z), rgb, xy[tri]))
    tris.sort(key=lambda r: r[0])
    for z, rgb, pts in tris:
        sh = 0.82 + 0.18 * min(1.0, z / 10.0)
        col = tuple(int(min(255, ch * sh)) for ch in rgb)
        dr.polygon([(x * k, H - y * k) for x, y in pts], fill=col)
    for p in plate:
        dr.rectangle([(p.x - p.w / 2) * k, H - (p.y + p.d / 2) * k, (p.x + p.w / 2) * k, H - (p.y - p.d / 2) * k],
                     outline=(90, 110, 140))
    bio = io.BytesIO()
    img.save(bio, "PNG", optimize=True)
    return bio.getvalue()
