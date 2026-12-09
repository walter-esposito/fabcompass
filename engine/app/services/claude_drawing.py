"""Disegni per laser e CNC fatti da Claude dentro FabCompass (2026-11-30).

Claude disegna in OpenSCAD 2D ed esporta due SVG: le linee da tagliare e
quelle da incidere (OpenSCAD esporta un colore solo). Qui FabCompass li
unisce in un solo SVG in millimetri con i colori che Laser e CNC capiscono
(rosso = taglio, blu = incisione, vedi cnc/pipeline._role_from_rgb) e fa
una foto del disegno COME LO VEDRA' LA MACCHINA, che Claude guarda per
controllarlo. Accetta anche un SVG gia' colorato scritto da Claude (`src`).
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

Point = Tuple[float, float]
CUT, ENGRAVE = "#FF0000", "#0000FF"


def _inside(base: Path, rel: str, must_exist: bool) -> Path:
    if not rel or "\x00" in rel:
        raise ValueError("percorso mancante")
    p = (base / rel).resolve()
    if base.resolve() not in p.parents or p.suffix.lower() != ".svg":
        raise ValueError(f"{rel}: serve un file .svg dentro la cartella dei disegni")
    if must_exist and not p.is_file():
        raise ValueError(f"{rel}: file non trovato (l'hai esportato con openscad -o?)")
    return p


def _load(path: Path, role: Optional[str]) -> List[Tuple[List[Point], bool, Optional[str]]]:
    """Forme in mm con Y verso l'alto, coordinate ASSOLUTE (non spostate
    sull'angolo del file): taglio e incisione esportati a parte restano
    allineati."""
    import svgpathtools

    from .cnc.pipeline import _svg_role, _svg_transform

    paths, attrs = svgpathtools.svg2paths(str(path))
    try:
        sx, sy, _ox, _top = _svg_transform(path)
    except Exception:
        sx = sy = 25.4 / 96.0
    out = []
    for cp, attr in zip(paths, attrs or [{}] * len(paths)):
        r = role or _svg_role(attr or {})
        for sub in cp.continuous_subpaths():
            segs = list(sub)
            if not segs:
                continue
            pts: List[Point] = []
            z = segs[0].point(0.0)
            pts.append((z.real * sx, -z.imag * sy))
            for seg in segs:
                n = 1 if isinstance(seg, svgpathtools.Line) else 12
                for i in range(1, n + 1):
                    v = seg.point(i / n)
                    pts.append((v.real * sx, -v.imag * sy))
            if len(pts) >= 2:
                out.append((pts, bool(sub.isclosed()), r))
    return out


def _png(shapes, w: float, h: float, png: Path) -> None:
    from PIL import Image, ImageDraw

    side = 900
    k = (side - 60) / max(w, h, 1.0)
    W, H = int(w * k) + 60, int(h * k) + 60
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    step = 10 if max(w, h) <= 300 else 50
    x = 0.0
    while x <= w + 1e-6:                       # quadretti da 1 cm
        d.line([(30 + x * k, 30), (30 + x * k, 30 + h * k)], fill=(232, 232, 232))
        x += step
    y = 0.0
    while y <= h + 1e-6:
        d.line([(30, 30 + (h - y) * k), (30 + w * k, 30 + (h - y) * k)], fill=(232, 232, 232))
        y += step
    col = {"cut": (220, 0, 0), "engrave": (0, 60, 230), None: (0, 0, 0)}
    for pts, closed, role in shapes:
        xy = [(30 + px * k, 30 + (h - py) * k) for px, py in pts]
        if closed:
            xy.append(xy[0])
        d.line(xy, fill=col[role], width=2)
    d.text((30, 8), f"{w:.1f} x {h:.1f} mm  (quadretti da {step} mm)", fill=(80, 80, 80))
    img.save(png)


def make(base: Path, out: str, cut: Optional[str] = None, engrave: Optional[str] = None,
         src: Optional[str] = None, bed: Optional[Tuple[float, float]] = None) -> dict:
    if not (cut or engrave or src):
        raise ValueError("indica almeno cut=…svg, engrave=…svg oppure src=…svg")
    target = _inside(base, out, False)
    shapes = []
    if src:
        shapes += _load(_inside(base, src, True), None)
    if cut:
        shapes += _load(_inside(base, cut, True), "cut")
    if engrave:
        shapes += _load(_inside(base, engrave, True), "engrave")
    allp = [p for s in shapes for p in s[0]]
    if not allp:
        raise ValueError("il disegno è vuoto: nessuna linea trovata")
    x0, y0 = min(p[0] for p in allp), min(p[1] for p in allp)
    w = max(p[0] for p in allp) - x0
    h = max(p[1] for p in allp) - y0
    shapes = [([(px - x0, py - y0) for px, py in pts], c, r) for pts, c, r in shapes]

    body = []
    for pts, closed, role in shapes:
        d = "M " + " L ".join(f"{px:.3f},{h - py:.3f}" for px, py in pts) + (" Z" if closed else "")
        stroke = CUT if role == "cut" else ENGRAVE if role == "engrave" else "#000000"
        body.append(f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="0.2"/>')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" '
        f'viewBox="0 0 {w:.3f} {h:.3f}">\n<!-- FabCompass: rosso = taglio, blu = incisione -->\n'
        + "\n".join(body) + "\n</svg>\n", encoding="utf-8")
    png = target.with_suffix(".png")
    _png(shapes, w, h, png)

    n = {"cut": 0, "engrave": 0, None: 0}
    for _p, _c, r in shapes:
        n[r] += 1
    warnings = []
    if w < 3 and h < 3:
        warnings.append("Il disegno è più piccolo di 3 mm: forse le misure non sono in millimetri.")
    if bed and (max(w, h) > max(bed) or min(w, h) > min(bed)):
        warnings.append(f"Il disegno ({w:.0f} × {h:.0f} mm) non entra nell'area di lavoro "
                        f"({bed[0]:.0f} × {bed[1]:.0f} mm).")
    opn = sum(1 for _p, c, r in shapes if not c and r == "cut")
    if opn:
        warnings.append(f"{opn} linee da tagliare non sono chiuse: il pezzo non si staccherebbe.")
    rel = lambda p: p.relative_to(base.resolve()).as_posix()  # noqa: E731
    return {"drawing": rel(target), "png": rel(png), "width_mm": round(w, 2), "height_mm": round(h, 2),
            "cut_shapes": n["cut"], "engrave_shapes": n["engrave"], "other_shapes": n[None],
            "warnings": warnings}
