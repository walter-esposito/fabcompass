"""CNC: idee pronte (2026-11-21). Codice e disegni originali FabCompass.

Scritte e insegne (fresa a V, in tasca, in rilievo), portachiavi,
sottobicchiere, tagliere, vassoio/svuotatasche, scatola a incastro (dai
pannelli del generatore di casse, con gli angoli "a osso di cane"),
puzzle, pannello porta-attrezzi dalla foto degli attrezzi.

Ogni idea diventa un Design (tela + lavorazioni). Le lavorazioni si
dividono in PASSI, uno per fresa (prima la V, poi la fresa piatta, il
ritaglio sempre per ultimo): ogni passo e' un file G-code a se', fra un
passo e l'altro si cambia fresa e si rifa' lo zero Z. Niente cambio
utensile dentro un file: su molte macchine non si ferma davvero.

Zero: X0 Y0 = angolo in basso a sinistra del materiale, Z0 = superficie.
"""

from __future__ import annotations

import base64
import io
import math
import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

from ..fdm import cutout
from ..fdm import signs3d as S
from ..fdm.signs3d import FONT_FIELD, Canvas, _choice, _f, bbox, check_text
from ..laser import boxgen
from ..laser.ideas import _shape, _text_block
from . import cam as C
from . import feeds as F
from .postprocessor import Move

Point = Tuple[float, float]


@dataclass
class Op:
    kind: str                     # vcarve | pocket | line | profile | chamfer
    tool: str                     # "v" | "flat"
    mask: Optional[np.ndarray] = None
    paths: Optional[List[List[Point]]] = None
    depth: float = 0.0
    tabs: bool = True
    dogbone: bool = False
    width: float = 0.0            # smusso: larghezza in superficie
    label: str = ""
    height: Optional[np.ndarray] = None   # rilievo: profondita' (mm) sulla tela
    finish: float = 0.5                   # rilievo: passo della finitura (mm)


@dataclass
class Design:
    cv: Canvas
    thickness: float
    ops: List[Op]
    title: str = ""
    part: Optional[np.ndarray] = None          # pezzo che resta (per l'anteprima)
    photo: Optional[Image.Image] = None
    photo_box: Optional[Tuple[float, float, float, float]] = None


class Ctx:
    def __init__(self, machine: dict, tool_d: float, v_angle: float):
        self.machine = machine
        self.tool_d = tool_d
        self.r = tool_d / 2
        self.v_angle = v_angle
        self.tanh = math.tan(math.radians(v_angle / 2))
        self.notes: List[str] = []

    def canvas(self, w: float, h: float) -> Canvas:
        cell = round(min(0.12, max(0.05, max(w, h) / 2600.0)), 3)
        return Canvas(w, h, cell, margin=self.tool_d * 2 + 6)


def _check_tool_fits(ctx: Ctx, size: float, what: str) -> None:
    if size < ctx.tool_d + 0.3:
        raise ValueError(f"{what} ({size:g} mm) è più stretto della fresa da {ctx.tool_d:g} mm: "
                         "scegli una fresa più piccola o aumenta la misura.")


def _text_ops(ink: np.ndarray, mode: str, depth: float, vmax: float, label: str) -> List[Op]:
    if not ink.any():
        return []
    if mode == "v":
        return [Op("vcarve", "v", mask=ink, depth=vmax, label=label + " (fresa a V)")]
    return [Op("pocket", "flat", mask=ink, depth=depth, label=label + " (in tasca)")]


def _cut(part: np.ndarray, thickness: float, dogbone: bool = False, label: str = "ritaglio") -> Op:
    return Op("profile", "flat", mask=part, depth=thickness + 0.3, dogbone=dogbone, label=label)


def _chamfer(part: np.ndarray, width: float = 1.5) -> Op:
    return Op("chamfer", "v", mask=part, width=width, label="smusso del bordo")


# ================================================================ idee

def build_scritta(p: dict, ctx: Ctx) -> Design:
    face = p["face"]
    t1 = check_text(p["text"], face, "Scritta")
    t2 = check_text(p["text2"], face, "Seconda riga")
    if not t1:
        raise ValueError("Scrivi la scritta.")
    h = p["height"]
    w = max(S.text_width(t1, face, h), S.text_width(t2, face, h * 0.55) if t2 else 0)
    m = p["margin"]
    H = h * (1.9 if t2 else 1.0)
    cv = ctx.canvas(w + 2 * m + 30, H + 2 * m + 30)
    ink = _text_block(cv, [(t1, h), (t2, h * 0.55)], face, 0, 1e6)
    x0, y0, x1, y1 = bbox(ink, cv)
    plate = None
    if p["plate"] == "rettangolo":
        plate = cv.rect(x0 - m, y0 - m, x1 + m, y1 + m)
    elif p["plate"] == "arrotondata":
        plate = cv.rect(x0 - m, y0 - m, x1 + m, y1 + m, min(m * 1.5, (y1 - y0) / 2 + m))
    elif p["plate"] == "ovale":
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        plate = cv.ellipse(cx, cy, (x1 - x0) / 2 * 1.22 + m, (y1 - y0) / 2 * 1.5 + m)
    th = p["thickness"] if plate is not None else 0.0
    vmax = p["v_depth"] if plate is None else min(p["v_depth"], th * 0.5)
    ops: List[Op] = []
    if p["mode"] == "rilievo":
        area = C.shrink(plate, 5.0, cv.cell) if plate is not None else cv.rect(x0 - 6, y0 - 6, x1 + 6, y1 + 6, 3)
        bg = area & ~ink
        ops.append(Op("pocket", "flat", mask=bg, depth=p["depth"], label="fondo attorno alle lettere"))
    else:
        ops += _text_ops(ink, p["mode"], p["depth"], vmax, "scritta")
    if plate is not None:
        if p["chamfer"] == "si":
            ops.append(_chamfer(plate))
        ops.append(_cut(plate, th))
        if p["mode"] != "v" and p["depth"] > th - 2:
            raise ValueError(f"Profondità {p['depth']:g} mm troppo vicina allo spessore ({th:g} mm): "
                             "lascia almeno 2 mm di fondo.")
    else:
        ctx.notes.append("Incidi su una tavola che hai già: fissala bene e fai lo zero sull'angolo "
                         "in basso a sinistra della zona da incidere.")
    return Design(cv, th, ops, part=plate)


def build_portachiavi(p: dict, ctx: Ctx) -> Design:
    face = p["face"]
    txt = check_text(p["text"], face, "Scritta")
    W = p["size"]
    shape = p["shape"]
    th = p["thickness"]
    hole_r = p["hole"] / 2
    _check_tool_fits(ctx, p["hole"], "Il foro per l'anellino")
    cv = ctx.canvas(W * 2 + 20, W * 1.2 + 20)
    if shape == "lettere":
        if not txt:
            raise ValueError("Scrivi la scritta del portachiavi.")
        hh = S.fit_height(txt, face, W * 0.3, W * 1.6)
        ink = cv.text(txt, face, hh, 0, 0)
        body = S.fill_holes(C.grow(ink, 3.0, cv.cell))
        x0, y0, x1, y1 = bbox(body, cv)
        hx, hy = x0 - hole_r, (y0 + y1) / 2
        body |= cv.circles([(hx, hy, hole_r + 3.0)]) | cv.rect(hx, hy - hole_r - 1.5, x0 + 6, hy + hole_r + 1.5, 2)
    else:
        H = W * (0.55 if shape == "osso" else 1.0 if shape in ("tondo", "cuore", "scudo") else 0.6)
        Wd = W * 1.55 if shape == "osso" else W
        body = _shape(cv, shape, Wd, H)
        if shape == "osso":
            hx, hy = -Wd / 2 + H * 0.3, 0.0
            tw, cy = Wd - 2 * H * 0.7, 0.0
        elif shape == "cuore":
            hx, hy = 0.0, H * 0.28
            tw, cy = W * 0.5, H * 0.02
        else:
            top = shape in ("tondo", "scudo")
            hx, hy = (0.0, H / 2 - hole_r - 3.0) if top else (-Wd / 2 + hole_r + 3.5, 0.0)
            tw, cy = (W * 0.72, -H * 0.06) if top else (Wd - 2 * (hole_r + 5), 0.0)
        ink = _text_block(cv, [(txt, H * 0.3)], face, cy, tw) if txt else cv.blank()
    hole = cv.circles([(hx, hy, hole_r)])
    ink &= C.shrink(body, 1.2, cv.cell) & ~C.grow(hole, 1.5, cv.cell)
    ops = _text_ops(ink, p["text_mode"], min(1.0, th * 0.3), min(1.5, th * 0.4), "scritta")
    if p["chamfer"] == "si":
        ops.append(_chamfer(body & ~hole, 0.8))
    ops.append(_cut(body & ~hole, th))
    return Design(cv, th, ops, part=body & ~hole)


def build_sottobicchiere(p: dict, ctx: Ctx) -> Design:
    face = p["face"]
    txt = check_text(p["text"], face, "Scritta")
    D = p["size"]
    th = p["thickness"]
    cv = ctx.canvas(D + 20, D + 20)
    if p["shape"] == "tondo":
        body = cv.ellipse(0, 0, D / 2)
    elif p["shape"] == "esagono":
        body = cv.polygon([(D / 2 * math.cos(a), D / 2 * math.sin(a)) for a in np.radians(np.arange(0, 360, 60))])
    else:
        body = cv.rect(-D / 2, -D / 2, D / 2, D / 2, 8)
    ops: List[Op] = []
    ink = _text_block(cv, [(txt, D * 0.2)], face, 0, D * 0.68) if txt else cv.blank()
    ops += _text_ops(ink, p["text_mode"], 1.5, min(3.0, th * 0.35), "scritta")
    if p["decor"] == "anello":
        rr = D / 2 - 7
        ring = [(rr * math.cos(a), rr * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 241)]
        if p["shape"] != "tondo":
            ring = C.loops(C.shrink(body, 7, cv.cell), cv)[0]
        ops.append(Op("line", "v", paths=[ring], depth=0.8, label="anello decorativo"))
    if p["chamfer"] == "si":
        ops.append(_chamfer(body))
    ops.append(_cut(body, th))
    return Design(cv, th, ops, part=body)


def build_tagliere(p: dict, ctx: Ctx) -> Design:
    face = p["face"]
    txt = check_text(p["text"], face, "Scritta")
    W, H, th = p["width"], p["height"], p["thickness"]
    cv = ctx.canvas(W + 20, H + 20)
    rad = min(p["radius"], H / 2)
    body = cv.rect(-W / 2, -H / 2, W / 2, H / 2, rad)
    hole = cv.blank()
    right = W / 2                     # bordo destro della zona utile (canale e nome)
    if p["handle"] == "asola":
        hx = W / 2 - 26
        hole = cv.rect(hx - 6, -16, hx + 6, 16, 6)
        right = hx - 6 - 8
    elif p["handle"] == "foro":
        hole = cv.circles([(W / 2 - 20, H / 2 - 20, 10)])
    ops: List[Op] = []
    gf, gw = p["groove_from"], p["groove_w"]
    left = -W / 2
    if p["groove"] == "si":
        _check_tool_fits(ctx, gw, "Il canale per i succhi")
        rr = max(2.0, rad - gf)
        outer = cv.rect(left + gf, -H / 2 + gf, right - gf, H / 2 - gf, rr)
        inner = cv.rect(left + gf + gw, -H / 2 + gf + gw, right - gf - gw, H / 2 - gf - gw, max(1.0, rr - gw))
        groove = outer & ~inner & ~C.grow(hole, 6, cv.cell)
        ops.append(Op("pocket", "flat", mask=groove, depth=p["groove_depth"], label="canale per i succhi"))
        left, right = left + gf + gw, right - gf - gw
    if txt:
        cx = (left + right) / 2
        ink = _text_block(cv, [(txt, min(H * 0.18, 30))], face, 0, max(20.0, right - left - 16))
        ink = np.roll(ink, int(round(cx / cv.cell)), axis=1)
        ops += _text_ops(ink, "v", 2.0, min(4.0, th * 0.3), "nome")
    part = body & ~hole
    if p["chamfer"] == "si":
        ops.append(_chamfer(part, 2.0))
    ops.append(_cut(part, th))
    return Design(cv, th, ops, part=part)


def build_vassoio(p: dict, ctx: Ctx) -> Design:
    W, H, th = p["width"], p["height"], p["thickness"]
    depth, wall, div = p["depth"], p["wall"], p["divider"]
    if depth > th - 3:
        raise ValueError(f"La tasca ({depth:g} mm) deve lasciare almeno 3 mm di fondo: con "
                         f"{th:g} mm di spessore al massimo {th - 3:g} mm.")
    cv = ctx.canvas(W + 20, H + 20)
    if p["shape"] == "ovale":
        body = cv.ellipse(0, 0, W / 2, H / 2)
    elif p["shape"] == "tondo":
        body = cv.ellipse(0, 0, W / 2)
        H = W
    else:
        body = cv.rect(-W / 2, -H / 2, W / 2, H / 2, min(12.0, H / 4))
    inner = C.shrink(body, wall, cv.cell)
    nx, ny = int(p["cols"]), int(p["rows"])
    x0, y0, x1, y1 = bbox(inner, cv)
    walls = cv.blank()
    for i in range(1, nx):
        x = x0 + (x1 - x0) * i / nx
        walls |= cv.rect(x - div / 2, y0 - 1, x + div / 2, y1 + 1)
    for j in range(1, ny):
        y = y0 + (y1 - y0) * j / ny
        walls |= cv.rect(x0 - 1, y - div / 2, x1 + 1, y + div / 2)
    region = inner & ~walls
    # angoli interni raccordati almeno al raggio della fresa (la fresa
    # tonda non fa angoli vivi): si vede gia' nell'anteprima
    region = C.grow(C.shrink(region, ctx.r, cv.cell), ctx.r, cv.cell)
    if depth > 3 * ctx.tool_d:
        ctx.notes.append(f"Tasca profonda {depth:g} mm: serve una fresa con la parte tagliente "
                         f"lunga almeno {depth + 2:g} mm.")
    ops = [Op("pocket", "flat", mask=region, depth=depth, label="scomparti"), _cut(body, th)]
    return Design(cv, th, ops, part=body)


def build_scatola(p: dict, ctx: Ctx) -> List[Design]:
    th = p["thickness"]
    _check_tool_fits(ctx, th, "Lo spessore del pannello (larghezza degli incastri)")
    finger = p["finger"] or max(10.0, th * 2)
    _check_tool_fits(ctx, finger, "La misura delle dita")
    lay = p["layout"]
    bp = boxgen.BoxParams(width=p["width"], depth=p["depth"], height=p["height"], thickness=th,
                          kerf=0.0, finger_size=finger, lid=p["lid"] == "si",
                          dividers=int(p["dividers"]) if lay in ("verticali", "incrociati") else 0,
                          dividers_horiz=int(p["dividers"]) if lay in ("orizzontali", "incrociati") else 0)
    bed = ctx.machine.get("bed") or {}
    bw, bh = float(bed.get("x") or 300), float(bed.get("y") or 300)
    gap = 2 * ctx.tool_d + 4
    sheets = boxgen.layout_sheets(bp, bw - 4, bh - 4, gap=gap, margin=ctx.tool_d + 3)
    out: List[Design] = []
    for i, sh in enumerate(sheets):
        W, H = sh["width_mm"], sh["height_mm"]
        cv = Canvas(W, H, 0.08 if max(W, H) > 150 else 0.05, margin=4)
        polys = []
        for d in __import__("re").findall(r' d="([^"]+)"', sh["svg"]):
            n = [float(v) for v in d.replace("M", " ").replace("L", " ").replace("Z", " ").split()]
            # SVG: y in giu', origine in alto a sinistra -> tela centrata, y in su
            polys.append([(x - W / 2, H / 2 - y) for x, y in zip(n[0::2], n[1::2])])
        part = cv.blank()
        for pg in polys:
            part ^= cv.polygon(pg)
        title = f"foglio {i + 1} di {len(sheets)}: " + ", ".join(boxgen.panel_label(n) for n in sh["panels"])
        out.append(Design(cv, th, [_cut(part, th, dogbone=True, label="pannelli")], title=title, part=part))
    if len(sheets) > 1:
        ctx.notes.append(f"I pannelli non stanno tutti sul piano: {len(sheets)} fogli, uno alla volta.")
    ctx.notes.append("Gli angoli interni degli incastri hanno la tacca «a osso di cane»: la fresa "
                     "tonda non fa angoli vivi e senza tacca i pannelli non entrerebbero fino in fondo.")
    return out


def _knob_edge(a: Point, b: Point, sgn: int, rng: random.Random) -> List[Point]:
    """Lato di un pezzo di puzzle da a a b con il dente (sgn = verso):
    collo stretto e testa tonda, misure in proporzione al lato L."""
    L = math.dist(a, b)
    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    nx, ny = -uy * sgn, ux * sgn

    def P(t: float, h: float) -> Point:          # t lungo il lato, h verso il dente (mm)
        return (a[0] + ux * t + nx * h, a[1] + uy * t + ny * h)
    c = L * (0.5 + rng.uniform(-0.06, 0.06))
    r = 0.1 * L * rng.uniform(0.95, 1.06)
    hc = 0.2 * L
    nw = 0.06 * L
    pts = [P(0, 0), P(c - nw - 0.04 * L, 0), P(c - nw, 0.02 * L)]
    a0, a1 = math.radians(217), math.radians(-37)
    for k in range(31):
        ang = a0 + (a1 - a0) * k / 30
        pts.append(P(c + r * math.cos(ang), hc + r * math.sin(ang)))
    pts += [P(c + nw, 0.02 * L), P(c + nw + 0.04 * L, 0), P(L, 0)]
    return pts


def build_puzzle(p: dict, ctx: Ctx) -> Design:
    W, H = p["width"], p["height"]
    photo = None
    if p.get("image"):
        photo = cutout.load_image(base64.b64decode(p["image"])).convert("RGB")
        # la foto entra nel riquadro larghezza x altezza senza deformarsi
        # (prima l'altezza era ignorata: una foto in verticale usciva
        # dall'area della Z1 con le misure di serie)
        k = min(W / photo.width, H / photo.height)
        W, H = photo.width * k, photo.height * k
    th = p["thickness"]
    cols, rows = int(p["cols"]), int(p["rows"])
    cw, ch = W / cols, H / rows
    if min(cw, ch) < 10 * ctx.tool_d:
        raise ValueError(f"Pezzi da {min(cw, ch):.0f} mm troppo piccoli per la fresa da {ctx.tool_d:g} mm: "
                         f"servono almeno {10 * ctx.tool_d:g} mm (meno pezzi o fresa più sottile, es. 1 mm).")
    cv = ctx.canvas(W + 20, H + 20)
    rng = random.Random(int(p["seed"]))
    lines: List[List[Point]] = []
    x0, y0 = -W / 2, -H / 2
    for r in range(1, rows):
        y = y0 + r * ch
        row: List[Point] = []
        for c in range(cols):
            e = _knob_edge((x0 + c * cw, y), (x0 + (c + 1) * cw, y), rng.choice((-1, 1)), rng)
            row += e if not row else e[1:]
        lines.append(row)
    for c in range(1, cols):
        x = x0 + c * cw
        col: List[Point] = []
        for r in range(rows):
            e = _knob_edge((x, y0 + r * ch), (x, y0 + (r + 1) * ch), rng.choice((-1, 1)), rng)
            col += e if not col else e[1:]
        lines.append(col)
    depth = th + 0.2 if p["hold"] == "biadesivo" else max(0.3, th - 0.3)
    body = cv.rect(x0, y0, x0 + W, y0 + H, 2)
    ops = [Op("line", "flat", paths=lines, depth=depth, label="tagli fra i pezzi"),
           _cut(body, th, label="bordo del puzzle")]
    if p["hold"] == "biadesivo":
        ctx.notes.append("Fissa il pannello con il biadesivo su TUTTA la superficie: i pezzi si "
                         "staccano durante il taglio.")
    else:
        ctx.notes.append("Resta un velo di 0,3 mm sotto i tagli: dopo il lavoro separa i pezzi "
                         "piegando piano e passa la carta vetro.")
    if photo is not None:
        ctx.notes.append("Incolla la foto stampata sul legno prima di tagliare (colla spray o vinilica "
                         "stesa sottile), poi una mano di vernice trasparente.")
    return Design(cv, th, ops, part=body, photo=photo, photo_box=(x0, y0, x0 + W, y0 + H))


def build_rilievo(p: dict, ctx: Ctx) -> Design:
    """Bassorilievo da una foto: forme stimate dal modello di profondità
    (services/depth.py) o chiaro in alto / scuro in basso, sgrossatura +
    finitura con la fresa piatta."""
    photo = cutout.load_image(base64.b64decode(p["image"])).convert("RGB")
    W = float(p["width"])
    H = W * photo.height / photo.width
    th = float(p["thickness"])
    D = float(p["depth"])
    if D > th - 1:
        raise ValueError(f"Rilievo di {D:g} mm su un materiale da {th:g} mm: lascia almeno 1 mm di fondo.")
    cv = ctx.canvas(W + 12, H + 12)
    x0, y0 = -W / 2, H / 2
    c0, r0 = cv.px(x0, y0)
    c0, r0 = int(round(c0)), int(round(r0))
    wpx, hpx = max(2, int(round(W / cv.cell))), max(2, int(round(H / cv.cell)))
    from .. import depth
    hgt, how, notes = depth.heights(photo, wpx, hpx, source=p["source"],
                                    subject=p["subject"] == "soggetto", detail=float(p["fine"]),
                                    smooth=float(p["smooth"]), light_high=p["light"] == "alto")
    ctx.notes += notes
    dep = ((1.0 - hgt) * D).astype(np.float32)
    height = np.zeros((cv.ny, cv.nx), np.float32)
    height[r0:r0 + hpx, c0:c0 + wpx] = dep[:cv.ny - r0, :cv.nx - c0]
    region = cv.rect(-W / 2, -H / 2, W / 2, H / 2, 0)
    finish = {"fine": 0.3, "normale": 0.5, "veloce": 0.9}[p["detail"]]
    ops = [Op("relief", "flat", mask=region, height=height, depth=D, finish=finish,
              label="rilievo 3D")]
    if p["border"] != "no":
        frame = cv.rect(-W / 2 - 4, -H / 2 - 4, W / 2 + 4, H / 2 + 4, 3) if p["border"] == "rettangolo"             else cv.ellipse(0, 0, W / 2 + 4, H / 2 + 4)
        ops.append(_cut(frame, th, label="ritaglio del quadro"))
    ctx.notes.append("Con la fresa piatta restano piccoli gradini: carta vetro fine alla fine. Con una "
                     "fresa a punta sferica il rilievo viene più liscio.")
    if finish <= 0.3:
        ctx.notes.append("Dettaglio fine: tante righe, ci vuole tempo. Prova prima su un pezzo piccolo.")
    # anteprima = il legno scavato (non la foto sopra)
    return Design(cv, th, ops, part=region)


def build_attrezzi(p: dict, ctx: Ctx) -> Design:
    data = base64.b64decode(p["image"] or "") if p.get("image") else b""
    if not data:
        raise ValueError("Carica la foto degli attrezzi.")
    im = cutout.load_image(data).convert("L")
    g = np.asarray(im, np.float32)
    hist, edges = np.histogram(g, 64, (0, 255))
    # soglia di Otsu: attrezzi scuri sul foglio chiaro
    w0 = np.cumsum(hist)
    w1 = w0[-1] - w0
    mids = (edges[:-1] + edges[1:]) / 2
    m0 = np.cumsum(hist * mids) / np.maximum(w0, 1)
    m1 = (np.sum(hist * mids) - np.cumsum(hist * mids)) / np.maximum(w1, 1)
    thr = mids[int(np.argmax(w0 * w1 * (m0 - m1) ** 2))]
    tools = g < thr
    px_mm = p["photo_w"] / im.width
    k = max(1, int(round(1.0 / px_mm)))
    tools = ndi.binary_opening(tools, iterations=k)
    lab, n = ndi.label(tools)
    if n == 0:
        raise ValueError("Non trovo gli attrezzi: fotografali dall'alto su un foglio bianco, con buona luce.")
    sizes = ndi.sum(tools, lab, range(1, n + 1)) * px_mm * px_mm
    keep = [i + 1 for i, s in enumerate(sizes) if s >= 40]
    # via cio' che tocca i bordi della foto (il tavolo attorno al foglio)
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    keep = [i for i in keep if i not in border]
    if not keep:
        raise ValueError("Gli attrezzi toccano il bordo della foto o sono troppo piccoli: lascia un "
                         "po' di foglio bianco tutto attorno.")
    tools = ndi.binary_fill_holes(np.isin(lab, keep))
    rows = np.flatnonzero(tools.any(1))
    cols = np.flatnonzero(tools.any(0))
    tools = tools[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    tw, thh = tools.shape[1] * px_mm, tools.shape[0] * px_mm
    m = p["margin"]
    W, H = tw + 2 * (m + p["clearance"]), thh + 2 * (m + p["clearance"])
    cv = ctx.canvas(W + 20, H + 20)
    big = np.zeros((cv.ny, cv.nx), bool)
    nw, nh = max(1, int(round(tw / cv.cell))), max(1, int(round(thh / cv.cell)))
    small = np.asarray(Image.fromarray(tools.astype(np.uint8) * 255).resize((nw, nh), Image.NEAREST)) > 127
    c0, r0 = cv.px(-tw / 2, thh / 2)
    c0, r0 = int(round(c0)), int(round(r0))
    big[r0:r0 + nh, c0:c0 + nw] = small[:cv.ny - r0, :cv.nx - c0]
    pocket = C.grow(big, p["clearance"], cv.cell)
    if p["notches"] == "si":
        lab2, n2 = ndi.label(big)
        circles = []
        for i, (sl_r, sl_c) in enumerate(ndi.find_objects(lab2)):
            cy = cv.h / 2 - (sl_r.start + sl_r.stop) / 2 * cv.cell
            cx = (sl_c.start + sl_c.stop) / 2 * cv.cell - cv.w / 2
            circles.append((cx, cy, 11.0))
        pocket |= cv.circles(circles)
    th = p["thickness"]
    if p["depth"] > th - 3:
        raise ValueError(f"Le tasche ({p['depth']:g} mm) devono lasciare almeno 3 mm di fondo "
                         f"(spessore {th:g} mm).")
    board = cv.rect(-W / 2, -H / 2, W / 2, H / 2, 6)
    ops = [Op("pocket", "flat", mask=pocket, depth=p["depth"], label="sagome degli attrezzi")]
    if p["cut"] == "si":
        ops.append(_cut(board, th, label="ritaglio del pannello"))
    ctx.notes.append(f"Trovati {len(keep)} attrezzi. Controlla la misura: il pannello è "
                     f"{W:.0f} × {H:.0f} mm. Se la foto è storta (presa di lato) le sagome vengono "
                     "deformate: meglio dall'alto, al centro del foglio.")
    return Design(cv, th, ops, part=board if p["cut"] == "si" else None)


# ============================================================== schema

FACE = _f("face", "Carattere", FONT_FIELD, "pieno")
TH = lambda d, lo=2, hi=40: _f("thickness", "Spessore del materiale (mm)", "number", d, min=lo, max=hi, step=0.5)  # noqa: E731
CHAMFER = _choice("chamfer", "Smusso del bordo (fresa a V)", "no", [("no", "No"), ("si", "Sì")], advanced=True)
TEXT_MODE = _choice("text_mode", "Come incidere la scritta", "v",
                    [("v", "Fresa a V (consigliata)"), ("tasca", "In tasca (fresa piatta)")])

KINDS: Dict[str, dict] = {
    "scritta": {"label": "Scritte e insegne", "group": "Scritte",
                "desc": "Il tuo nome o una scritta incisa con la fresa a V (lettere nitide con gli "
                        "spigoli vivi), in tasca o in rilievo, anche ritagliata come insegna.",
                "fields": [
                    _f("text", "Scritta", "text", "Casa", max=30),
                    _f("text2", "Seconda riga (facoltativa)", "text", "", max=40),
                    _f("face", "Carattere", FONT_FIELD, "classico"),
                    _f("height", "Altezza delle lettere (mm)", "number", 30, min=8, max=100, step=1),
                    _choice("mode", "Come incidere", "v",
                            [("v", "Fresa a V (consigliata)"), ("tasca", "In tasca (fresa piatta)"),
                             ("rilievo", "In rilievo (si scava il fondo)")]),
                    _choice("plate", "Insegna", "arrotondata",
                            [("nessuna", "No: incido su una tavola che ho"), ("rettangolo", "Rettangolo"),
                             ("arrotondata", "Angoli tondi"), ("ovale", "Ovale")]),
                    _f("margin", "Bordo attorno alla scritta (mm)", "number", 12, min=4, max=60, step=1,
                       show_if={"plate": ["rettangolo", "arrotondata", "ovale"]}),
                    TH(18) | {"show_if": {"plate": ["rettangolo", "arrotondata", "ovale"]}},
                    _f("depth", "Profondità (mm)", "number", 2.5, min=0.5, max=15, step=0.5,
                       show_if={"mode": ["tasca", "rilievo"]}),
                    _f("v_depth", "Profondità massima con la V (mm)", "number", 4, min=0.5, max=12, step=0.5,
                       advanced=True, show_if={"mode": ["v"]}),
                    CHAMFER | {"show_if": {"plate": ["rettangolo", "arrotondata", "ovale"]}},
                ]},
    "portachiavi": {"label": "Portachiavi", "group": "Oggetti",
                    "desc": "Portachiavi o medaglietta in legno, plexiglass o alluminio, con il nome e "
                            "il foro per l'anellino.",
                    "fields": [
                        _f("text", "Scritta", "text", "Luca", max=14), FACE,
                        _choice("shape", "Forma", "tondo",
                                [("tondo", "Tondo"), ("rettangolo", "Rettangolo"), ("osso", "Osso"),
                                 ("cuore", "Cuore"), ("scudo", "Scudo"), ("lettere", "Segue la scritta")]),
                        _f("size", "Misura (mm)", "number", 40, min=25, max=90, step=1),
                        TEXT_MODE, TH(4, 2, 12),
                        _f("hole", "Foro per l'anellino (mm)", "number", 5, min=3, max=10, step=0.5, advanced=True),
                        CHAMFER,
                    ]},
    "sottobicchiere": {"label": "Sottobicchiere", "group": "Casa",
                       "desc": "Sottobicchiere tondo, quadrato o esagonale con scritta e anello decorativo.",
                       "fields": [
                           _choice("shape", "Forma", "tondo", [("tondo", "Tondo"), ("quadrato", "Quadrato"),
                                                              ("esagono", "Esagono")]),
                           _f("size", "Misura (mm)", "number", 95, min=60, max=140, step=1),
                           _f("text", "Scritta", "text", "Salute!", max=16), FACE, TEXT_MODE,
                           _choice("decor", "Decorazione", "anello", [("nessuna", "Nessuna"),
                                                                     ("anello", "Anello inciso")]),
                           TH(8, 3, 20), CHAMFER,
                       ]},
    "tagliere": {"label": "Tagliere", "group": "Casa",
                 "desc": "Tagliere con il nome, il canale per i succhi e la maniglia.",
                 "fields": [
                     _f("width", "Larghezza (mm)", "number", 180, min=100, max=500, step=5),
                     _f("height", "Altezza (mm)", "number", 130, min=80, max=400, step=5),
                     _f("radius", "Raggio degli angoli (mm)", "number", 15, min=2, max=60, step=1),
                     _f("text", "Nome", "text", "Rossi", max=24), FACE,
                     _choice("groove", "Canale per i succhi", "si", [("si", "Sì"), ("no", "No")]),
                     _f("groove_from", "Distanza del canale dal bordo (mm)", "number", 12, min=6, max=40,
                        step=1, advanced=True, show_if={"groove": ["si"]}),
                     _f("groove_w", "Larghezza del canale (mm)", "number", 8, min=3, max=20, step=0.5,
                        advanced=True, show_if={"groove": ["si"]}),
                     _f("groove_depth", "Profondità del canale (mm)", "number", 3, min=1, max=8, step=0.5,
                        advanced=True, show_if={"groove": ["si"]}),
                     _choice("handle", "Maniglia", "asola", [("nessuno", "Nessuna"), ("asola", "Asola"),
                                                            ("foro", "Foro per appenderlo")]),
                     TH(18, 8, 40), CHAMFER,
                 ]},
    "vassoio": {"label": "Vassoio e svuotatasche", "group": "Casa",
                "desc": "Vassoio scavato nel legno, anche a scomparti (svuotatasche, porta-minuterie).",
                "fields": [
                    _choice("shape", "Forma", "rettangolo", [("rettangolo", "Rettangolo"), ("ovale", "Ovale"),
                                                            ("tondo", "Tondo")]),
                    _f("width", "Larghezza (mm)", "number", 180, min=50, max=500, step=5),
                    _f("height", "Altezza (mm)", "number", 120, min=40, max=400, step=5,
                       show_if={"shape": ["rettangolo", "ovale"]}),
                    TH(20, 8, 60),
                    _f("depth", "Profondità della tasca (mm)", "number", 12, min=2, max=50, step=0.5),
                    _f("wall", "Bordo (mm)", "number", 8, min=4, max=30, step=0.5),
                    _f("cols", "Scomparti in larghezza", "number", 1, min=1, max=8, step=1),
                    _f("rows", "Scomparti in altezza", "number", 1, min=1, max=6, step=1),
                    _f("divider", "Spessore delle pareti interne (mm)", "number", 6, min=3, max=20, step=0.5,
                       advanced=True),
                ]},
    "scatola": {"label": "Scatola a incastro", "group": "Oggetti",
                "desc": "Scatola con gli incastri a dita, per legno o compensato vero (spessore reale "
                        "del pannello), con le tacche negli angoli interni e i ponticelli.",
                "fields": [
                    _f("width", "Larghezza (mm)", "number", 120, min=40, max=400, step=1),
                    _f("depth", "Profondità (mm)", "number", 90, min=40, max=400, step=1),
                    _f("height", "Altezza (mm)", "number", 60, min=20, max=300, step=1),
                    _f("thickness", "Spessore del pannello (misuralo!) (mm)", "number", 6, min=3, max=20,
                       step=0.1),
                    _choice("lid", "Coperchio", "si", [("si", "Sì"), ("no", "No")]),
                    _choice("layout", "Divisori interni", "nessuno",
                            [("nessuno", "Nessuno"), ("verticali", "Verticali"),
                             ("orizzontali", "Orizzontali"), ("incrociati", "Incrociati")]),
                    _f("dividers", "Quanti divisori", "number", 1, min=1, max=6, step=1,
                       show_if={"layout": ["verticali", "orizzontali", "incrociati"]}),
                    _f("finger", "Misura delle dita (mm, 0 = automatica)", "number", 0, min=0, max=60,
                       step=1, advanced=True),
                ]},
    "puzzle": {"label": "Puzzle", "group": "Giochi",
               "desc": "Puzzle in legno: incolla una foto stampata sul compensato e la CNC taglia i "
                       "pezzi a incastro.",
               "flat_default": 1.0,
               "fields": [
                   _f("image", "Foto (facoltativa: dà le proporzioni)", "image", "", assist="foto"),
                   _f("width", "Larghezza (mm)", "number", 180, min=60, max=400, step=5),
                   _f("height", "Altezza massima (mm)", "number", 130, min=40, max=400, step=5),
                   _f("cols", "Pezzi in larghezza", "number", 5, min=2, max=20, step=1),
                   _f("rows", "Pezzi in altezza", "number", 4, min=2, max=20, step=1),
                   TH(3, 2, 8),
                   _choice("hold", "Come tieni fermo il pannello", "biadesivo",
                           [("biadesivo", "Biadesivo su tutto (taglio passante)"),
                            ("velo", "Lascio un velo sotto (poi stacco a mano)")]),
                   _f("seed", "Variante dei denti", "number", 1, min=1, max=999, step=1, advanced=True),
               ]},
    "attrezzi": {"label": "Pannello porta-attrezzi", "group": "Officina",
                 "desc": "Fotografa i tuoi attrezzi dall'alto su un foglio bianco: la CNC scava le "
                         "loro sagome nel legno o nella gommapiuma, ognuno al suo posto.",
                 "fields": [
                     _f("image", "Foto degli attrezzi (dall'alto, su foglio bianco)", "image", "", required=True),
                     _f("photo_w", "Larghezza reale della foto (mm)", "number", 297, min=50, max=1500, step=1),
                     _f("clearance", "Gioco attorno a ogni attrezzo (mm)", "number", 1.5, min=0.3, max=6,
                        step=0.1),
                     _f("depth", "Profondità delle sagome (mm)", "number", 12, min=2, max=50, step=0.5),
                     _choice("notches", "Incavo per le dita", "si", [("si", "Sì"), ("no", "No")]),
                     _f("margin", "Bordo del pannello (mm)", "number", 15, min=5, max=60, step=1),
                     TH(20, 5, 60),
                     _choice("cut", "Ritaglia il pannello", "si", [("si", "Sì"), ("no", "No, ho già la tavola")]),
                 ]},
    "rilievo": {"label": "Rilievo da foto", "group": "Foto",
                "desc": "Una foto diventa un bassorilievo nel legno: il modello capisce cosa è vicino "
                        "(resta in alto) e cosa è lontano (viene scavato). Gira sul tuo PC: la prima "
                        "volta scarica 27 MB.",
                "fields": [
                    _f("image", "Foto (volti, animali, oggetti)", "image", "", assist="foto", required=True),
                    _choice("source", "Come nasce il rilievo", "profondita",
                            [("profondita", "Forme vere in 3D (consigliato)"),
                             ("luce", "Chiaro in alto, scuro in basso")]),
                    _choice("subject", "Cosa va in rilievo", "tutto",
                            [("tutto", "Tutta la foto"), ("soggetto", "Solo il soggetto, sfondo piatto")]),
                    _f("width", "Larghezza (mm)", "number", 100, min=20, max=400, step=1),
                    _f("depth", "Profondità massima del rilievo (mm)", "number", 3, min=0.5, max=20, step=0.5),
                    _choice("light", "Le parti chiare", "alto", [("alto", "Restano in alto"),
                                                                  ("basso", "Vengono scavate")],
                            show_if={"source": ["luce"]}),
                    _choice("detail", "Finitura", "normale", [("fine", "Fine (lenta)"), ("normale", "Normale"),
                                                              ("veloce", "Veloce (righe visibili)")]),
                    _choice("border", "Ritaglia il quadro", "no", [("no", "No"), ("rettangolo", "Rettangolo"),
                                                                    ("ovale", "Ovale")]),
                    _f("fine", "Dettagli fini della foto (0 = solo le forme)", "number", 0.3, min=0, max=1,
                       step=0.1, advanced=True, show_if={"source": ["profondita"]}),
                    _f("smooth", "Ammorbidisci la foto", "number", 1.0, min=0, max=4, step=0.5, advanced=True),
                    TH(12, 3, 60),
                ]},
}

BUILDERS = {"scritta": build_scritta, "portachiavi": build_portachiavi,
            "sottobicchiere": build_sottobicchiere, "tagliere": build_tagliere,
            "vassoio": build_vassoio, "scatola": build_scatola, "puzzle": build_puzzle,
            "attrezzi": build_attrezzi, "rilievo": build_rilievo}


def kinds() -> List[dict]:
    faces = [[f["id"], f["label"]] for f in S.fonts3d.faces()]
    out = []
    for k, d in KINDS.items():
        fields = []
        for f in d["fields"]:
            f = dict(f)
            if f["type"] == FONT_FIELD:
                f["type"] = "choice"
                f["options"] = faces
            fields.append(f)
        out.append({"id": k, "label": d["label"], "group": d["group"], "desc": d["desc"],
                    "fields": fields, "flat_default": d.get("flat_default", 3.175)})
    return out


def parse(kind: str, raw: Optional[dict]) -> dict:
    if kind not in KINDS:
        raise ValueError("tipo non valido: " + ", ".join(KINDS))
    return S.parse_fields(KINDS[kind]["fields"], raw)


# ====================================================== passi e G-code

V_LABEL = "fresa a V {a:g}°"


def _steps_of(design: Design, ctx: Ctx, rec_flat: dict, rec_v: dict, post, rapid: float) -> List[dict]:
    """Un passo per fresa: V prima, poi la fresa piatta (ritaglio in fondo)."""
    cv = design.cv
    # ingombro del lavoro -> grezzo, zero nell'angolo in basso a sinistra
    occ = cv.blank()
    for op in design.ops:
        if op.mask is not None:
            occ |= C.grow(op.mask, ctx.tool_d + 0.5, cv.cell) if op.kind == "profile" else op.mask
        if op.paths:
            for pth in op.paths:
                for x, y in pth:
                    r, c = cv.px(x, y)
                    if 0 <= int(r) < cv.nx and 0 <= int(c) < cv.ny:
                        occ[int(c), int(r)] = True
    if design.part is not None:
        occ |= design.part
    x0, y0, x1, y1 = bbox(occ, cv)
    pad = 3.0
    sx0, sy0 = x0 - pad, y0 - pad
    stock = (round(x1 - x0 + 2 * pad, 1), round(y1 - y0 + 2 * pad, 1))
    steps = []
    for tool in ("v", "flat"):
        ops = [o for o in design.ops if o.tool == tool]
        if not ops:
            continue
        order = {"vcarve": 0, "chamfer": 1, "line": 2, "pocket": 3, "profile": 9}
        ops.sort(key=lambda o: order.get(o.kind, 5))
        rec = rec_v if tool == "v" else rec_flat
        cut = C.Cut(rec["feed"], rec["plunge"], rec["rpm"], rec["stepdown"])
        name = V_LABEL.format(a=ctx.v_angle) if tool == "v" else f"fresa piatta da {ctx.tool_d:g} mm"
        mv: List[Move] = C.start_moves(rec["rpm"], cut.clear_z, f"FabCompass - {name}")
        what = []
        for op in ops:
            if op.kind == "vcarve":
                segs, info = C.vcarve_segments(op.mask, cv, ctx.v_angle, op.depth)
                mv += C.vcarve_moves(segs, cut, op.label)
                what.append(f"{op.label}: fino a {info['depth']:g} mm")
                if info["flat"]:
                    ctx.notes.append(f"{op.label}: le parti larghe arrivano a {op.depth:g} mm e il fondo "
                                     "si fa a passate fitte (più lento). Con lettere più sottili o la V a "
                                     "90° si fa prima.")
            elif op.kind == "relief":
                from .relief import relief_moves
                cell = cv.cell
                mvr, rinfo = relief_moves(op.height, cell, -cv.w / 2, cv.h / 2, ctx.tool_d, cut.feed,
                                          cut.plunge, cut.stepdown, op.finish, cut.clear_z)
                mv += mvr
                what.append(f"{op.label}: sgrossatura in {rinfo['levels']} livelli + finitura "
                            f"({rinfo['rows']} righe), fino a {rinfo['deepest']:g} mm")
            elif op.kind == "chamfer":
                d = op.width / ctx.tanh
                lps = C.loops(op.mask, cv)
                mv += C.line_moves(lps, d, cut, op.label)
                what.append(f"{op.label}: {op.width:g} mm")
            elif op.kind == "line":
                c2 = cut
                if tool == "flat":
                    c2 = C.Cut(cut.feed * 0.7, cut.plunge, cut.rpm, cut.stepdown)   # taglio pieno
                mv += C.line_moves(op.paths or [], op.depth, c2, op.label)
                what.append(f"{op.label}: {op.depth:g} mm")
            elif op.kind == "pocket":
                plan = C.pocket_plan(op.mask, cv, ctx.r, rec["stepover"])
                if not plan.rings:
                    raise ValueError(f"{op.label}: troppo stretto per la fresa da {ctx.tool_d:g} mm.")
                mv += C.pocket_moves(plan, cv, op.depth, cut, ctx.tool_d, op.label)
                what.append(f"{op.label}: profondità {op.depth:g} mm")
                if plan.uncut_mm2 > 2:
                    ctx.notes.append(f"{op.label}: {plan.uncut_mm2:.0f} mm² negli angoli e nelle parti "
                                     f"strette restano pieni (la fresa da {ctx.tool_d:g} mm non entra): "
                                     "fresa più piccola o la V.")
            elif op.kind == "profile":
                notes: List[str] = []
                lps = C.profile_loops(op.mask, cv, ctx.r, dogbone=op.dogbone, notes=notes)
                ctx.notes += notes
                th = design.thickness
                tabs = C.Tabs(width=3.0 if th < 8 else 4.0, height=min(1.2, max(0.6, th * 0.25)))
                mv += C.profile_moves(lps, op.depth, cut, tabs if op.tabs else None, ctx.tool_d, op.label)
                n_tabs = sum(len(C.tab_intervals(lp, tabs, ctx.tool_d)) for lp in lps
                             if C.signed_area(lp) < 0)
                what.append(f"{op.label}: passante ({op.depth:g} mm)" +
                            (f", {n_tabs} ponticelli da staccare" if op.tabs and n_tabs else ""))
        mv = C.shift_moves(mv, -sx0, -sy0)
        steps.append({"tool": tool, "tool_name": name, "rec": rec, "moves": mv, "what": what,
                      "est_time_min": C.estimate_minutes(mv, rapid), "gcode": post.to_gcode(mv)})
    return [dict(s, stock=stock) for s in steps]


def build(kind: str, params: Optional[dict], machine: dict, material: str, tool_d: float,
          v_angle: float = 60.0, flutes: int = 2, with_moves: bool = True) -> dict:
    from .pipeline import _select_postprocessor
    p = parse(kind, params)
    if v_angle not in (30.0, 45.0, 60.0, 90.0, 120.0):
        raise ValueError("Angolo della fresa a V: 30, 45, 60, 90 o 120 gradi.")
    ctx = Ctx(machine, float(tool_d), float(v_angle))
    res = BUILDERS[kind](p, ctx)
    designs = res if isinstance(res, list) else [res]
    rec_flat = F.recommend(machine, material, tool_d, flutes)
    rec_v = F.recommend(machine, material, 6.35, 2, tool_type="vbit", v_angle=v_angle)
    post = _select_postprocessor(machine)
    rapid = float((machine.get("limits") or {}).get("max_rapid") or 3000)
    bed = machine.get("bed") or {}
    bx, by = float(bed.get("x") or 0), float(bed.get("y") or 0)
    steps: List[dict] = []
    pngs = []
    for i, d in enumerate(designs):
        sts = _steps_of(d, ctx, rec_flat, rec_v, post, rapid) if with_moves else []
        for s in sts:
            s["sheet"] = i
            s["title"] = d.title
            w, h = s["stock"]
            if bx and by and (w > bx + 0.5 or h > by + 0.5):
                raise ValueError(f"Il lavoro ({w:.0f} × {h:.0f} mm) non sta nell'area della macchina "
                                 f"({bx:g} × {by:g} mm): riduci le misure.")
        steps += sts
        pngs.append(render_png(d, ctx))
    notes = list(dict.fromkeys(ctx.notes))
    if F.MATERIALS[material].get("note"):
        notes.append(F.MATERIALS[material]["note"])
    return {"steps": steps, "pngs": pngs, "notes": notes,
            "thickness": designs[0].thickness, "sheets": len(designs)}


# ============================================================ anteprima

WOOD = np.array([214, 178, 128], np.float32)


def depth_map(design: Design, ctx: Ctx) -> np.ndarray:
    cv = design.cv
    dep = np.zeros((cv.ny, cv.nx), np.float32)
    th = design.thickness or 20.0
    for op in design.ops:
        if op.kind == "relief" and op.height is not None:
            dep = np.maximum(dep, op.height)
        elif op.kind == "vcarve":
            dep = np.maximum(dep, np.minimum(C.inside_dist(op.mask, cv.cell) / ctx.tanh, op.depth))
        elif op.kind == "pocket":
            safe = C.inside_dist(op.mask, cv.cell) >= ctx.r - 0.5 * cv.cell
            reach = C.grow(safe, ctx.r, cv.cell) & op.mask
            dep[reach] = np.maximum(dep[reach], op.depth)
        elif op.kind == "chamfer":
            s = C.inside_dist(op.mask, cv.cell)
            band = op.mask & (s < op.width)
            dep[band] = np.maximum(dep[band], (op.width - s[band]) / ctx.tanh)
        elif op.kind == "line":
            m = cv.blank()
            w = (ctx.tool_d if op.tool == "flat" else 2 * op.depth * ctx.tanh)
            for pth in op.paths or []:
                m |= cv.stroke(pth, max(w, cv.cell * 2))
            dep[m] = np.maximum(dep[m], op.depth)
    return np.minimum(dep, th + 1)


def render_png(design: Design, ctx: Ctx, max_px: int = 760) -> bytes:
    cv = design.cv
    th = design.thickness or 20.0
    dep = depth_map(design, ctx)
    part = design.part
    for op in design.ops:
        if op.kind == "profile" and op.dogbone and part is not None:
            part = part & ~C.dogbone_notches(op.mask, cv, ctx.r)
    through = np.zeros_like(dep, bool)
    scrap = np.zeros_like(dep, bool)
    if part is not None:
        kerf = C.grow(part, ctx.tool_d, cv.cell) & ~part
        holes = S.fill_holes(part) & ~part
        through = kerf | holes
        scrap = ~(part | through)
    through |= dep >= th - 1e-6
    base = np.ones(dep.shape + (3,), np.float32) * WOOD
    if design.photo is not None and design.photo_box is not None:
        x0, y0, x1, y1 = design.photo_box
        c0, r0 = cv.px(x0, y1)
        c1, r1 = cv.px(x1, y0)
        c0, r0, c1, r1 = int(c0), int(r0), int(c1), int(r1)
        ph = np.asarray(design.photo.resize((max(1, c1 - c0), max(1, r1 - r0))), np.float32)
        base[r0:r1, c0:c1] = ph[:base.shape[0] - r0, :base.shape[1] - c0]
    # luce radente da in alto a sinistra sulla superficie scavata
    gy, gx = np.gradient(-dep, cv.cell)
    shade = np.clip(1.0 - 0.42 * dep / max(th, 1.0) + 0.35 * (gx - gy) / 2, 0.35, 1.25)
    rgb = base * shade[..., None]
    rgb[scrap] = rgb[scrap] * 0.55 + np.array([235, 232, 226]) * 0.45
    rgb[through] = (46, 48, 54)
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    # ritaglio sul lavoro
    occ = (dep > 0) | through | (part if part is not None else False)
    if occ.any():
        rr = np.flatnonzero(occ.any(1))
        cc = np.flatnonzero(occ.any(0))
        pad = int(4 / cv.cell)
        img = img.crop((max(0, cc[0] - pad), max(0, rr[0] - pad),
                        min(img.width, cc[-1] + pad), min(img.height, rr[-1] + pad)))
    k = max_px / max(img.width, img.height)
    if k < 1:
        img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ===================================================== idee 2026-12-10
# Ingranaggi, orologio da parete, intarsio (stessi disegni di FDM e laser).

def build_ingranaggi_c(p: dict, ctx: Ctx) -> Design:
    from ..fdm import gears as GR

    m, th, bore = float(p["module"]), float(p["thickness"]), float(p["bore"])
    z1, z2 = int(p["teeth1"]), int(p["teeth2"])
    if m < ctx.tool_d * 1.1:
        raise ValueError(f"Con la fresa da {ctx.tool_d:g} mm lo spazio fra i denti di modulo {m:g} è "
                         f"troppo stretto: usa un modulo di almeno {math.ceil(ctx.tool_d * 1.1 * 2) / 2:g} "
                         "o una fresa più piccola.")
    if bore > 0:
        _check_tool_fits(ctx, bore, "Il foro centrale")
    ctx.notes += GR.check_pair(z1, z2, m)
    r1 = GR.radii(z1, m)
    pieces = [(GR.gear_outline(z1, m), 0.0, 0.0)]
    if p["what"] == "coppia":
        r2 = GR.radii(z2, m)
        gap = r1[2] + r2[2] + ctx.tool_d * 2 + 4
        pieces.append((GR.gear_outline(z2, m), gap, 0.0))
        ctx.notes.append(f"Distanza fra i centri: {GR.center_distance(z1, z2, m):.2f} mm. Rapporto {z2}:{z1}.")
    elif p["what"] == "cremagliera":
        n = max(4, int(p["rack_teeth"]))
        h = 8.0 + 1.25 * m
        pieces.append((GR.rack_outline(m, n, h), -n * math.pi * m / 2, -(r1[2] + h + m + ctx.tool_d * 2 + 4)))
    xs = [x + dx for pts, dx, _ in pieces for x, _ in pts]
    ys = [y + dy for pts, _, dy in pieces for _, y in pts]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    cv = ctx.canvas(max(xs) - min(xs) + 10, max(ys) - min(ys) + 10)
    part = cv.blank()
    for i, (pts, dx, dy) in enumerate(pieces):
        part |= cv.polygon([(x + dx - cx, y + dy - cy) for x, y in pts])
        if bore > 0 and not (p["what"] == "cremagliera" and i == 1):
            part &= ~cv.circles([(dx - cx, dy - cy, bore / 2)])
    ctx.notes.append("Il fondo fra i denti resta arrotondato come la fresa: è normale e non disturba "
                     "l'ingranamento. Per denti più precisi usa una fresa piccola (2 mm o meno).")
    return Design(cv, th, [_cut(part, th, label="ingranaggi")], part=part)


def build_orologio_c(p: dict, ctx: Ctx) -> Design:
    from ..fdm import makers3d as MK

    D, th = float(p["size"]), float(p["thickness"])
    cv = ctx.canvas(D + 10, D + 10)
    body, marks, hole = MK.clock_face(cv, D, p["style"], p["face"], p["text"], p["shape"])
    _check_tool_fits(ctx, MK.QUARTZ_HOLE, "Il foro del perno")
    ops = _text_ops(marks & body, p["text_mode"], 1.5, min(3.0, th * 0.4), "numeri")
    part = body & ~hole
    if p["chamfer"] == "si":
        ops.append(_chamfer(body))
    ops.append(_cut(part, th))
    ctx.notes.append("Serve un meccanismo al quarzo da parete con perno da 8 mm: il foro è già della "
                     "misura giusta.")
    if th > 6:
        ctx.notes.append(f"Il quadrante è spesso {th:g} mm: compra un meccanismo con il perno lungo "
                         "(filetto di almeno " + f"{th + 2:g} mm), quelli normali arrivano a 5-6 mm.")
    return Design(cv, th, ops, part=part)


def _inlay_shape(cv: Canvas, p: dict) -> np.ndarray:
    W = float(p["size"])
    if p["shape"] == "scritta":
        t = check_text(p["text"], p["face"], "Scritta")
        if not t:
            raise ValueError("Scrivi la scritta da intarsiare.")
        h = S.fit_height(t, p["face"], W * 0.6, W)
        return cv.text(t, p["face"], h, 0, 0)
    if p["shape"] == "stella":
        return cv.polygon(S.star_pts(0, 0, W / 2, 5, 0.45))
    return _shape(cv, p["shape"], W, W)


def build_intarsio(p: dict, ctx: Ctx) -> List[Design]:
    """Intarsio piatto: la sagoma si scava nella tavola chiara e si ritaglia
    dalla tavola scura. La fresa tonda arrotonda gli angoli della tasca:
    la sagoma viene arrotondata PRIMA (dentro e fuori) con lo stesso raggio,
    cosi' tasca e tassello hanno gli stessi angoli e si incastrano."""
    W, depth, th, ith = float(p["size"]), float(p["depth"]), float(p["thickness"]), float(p["insert_th"])
    clear = float(p["clearance"])
    if depth > th - 2:
        raise ValueError(f"La tasca ({depth:g} mm) deve lasciare almeno 2 mm di fondo nella tavola da {th:g} mm.")
    if ith < depth + 0.5:
        raise ValueError(f"Il tassello deve essere più spesso della tasca (almeno {depth + 0.5:g} mm): "
                         "dopo averlo incollato si pialla o si carteggia a filo.")
    r = ctx.r * 1.05
    m = W * 0.18 + 10
    cv = ctx.canvas(W + 2 * m, W + 2 * m)
    raw = _inlay_shape(cv, p)
    if not raw.any():
        raise ValueError("La sagoma è vuota.")
    shape = C.shrink(C.grow(raw, r, cv.cell), r, cv.cell)       # angoli interni tondi
    shape = C.grow(C.shrink(shape, r, cv.cell), r, cv.cell)     # angoli esterni tondi
    lost = 1 - shape.sum() / max(1, raw.sum())
    if lost > 0.25 or not shape.any():
        raise ValueError(f"La sagoma ha parti più sottili della fresa da {ctx.tool_d:g} mm: ingrandiscila "
                         "o usa una fresa più piccola.")
    if lost > 0.08:
        ctx.notes.append("Alcuni dettagli sottili della sagoma sono stati arrotondati per stare nella fresa.")
    plug = C.shrink(shape, clear, cv.cell)
    x0, y0, x1, y1 = bbox(shape, cv)
    pad = max(15.0, ctx.tool_d * 3)
    board = cv.rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad, 4)
    base_ops = [Op("pocket", "flat", mask=shape, depth=depth, label="tasca dell'intarsio")]
    if p["cut"] == "si":
        base_ops.append(_cut(board, th, label="ritaglio della tavola"))
    base = Design(cv, th, base_ops, title="1 · tavola chiara con la tasca",
                  part=(board if p["cut"] == "si" else None))
    insert = Design(cv, ith, [_cut(plug, ith, label="tassello")], title="2 · tassello dalla tavola scura",
                    part=plug)
    ctx.notes += [
        f"Due lavori: prima la tasca profonda {depth:g} mm nella tavola chiara, poi il tassello dalla "
        f"tavola scura (spessa almeno {ith:g} mm). Il tassello è {clear:g} mm più piccolo per entrare.",
        "Metti la colla vinilica nella tasca, infila il tassello e stringi con un morsetto. Quando è "
        "asciutto pialla o carteggia finché tassello e tavola sono a filo.",
        "Legni che fanno contrasto: acero o faggio con noce, ciliegio o wengé.",
    ]
    return [base, insert]


INLAY_SHAPES = [("cuore", "Cuore"), ("stella", "Stella"), ("tondo", "Tondo"), ("esagono", "Esagono"),
                ("scudo", "Scudo"), ("scritta", "Scritta")]

KINDS.update({
    "ingranaggi": {"label": "Ingranaggi", "group": "Officina",
                   "desc": "Ruote dentate che ingranano davvero (profilo a evolvente), da sole, a coppia "
                           "o con la cremagliera, in legno, plexiglass o alluminio.",
                   "fields": [
                       _choice("what", "Cosa fare", "coppia", [("ruota", "Una ruota"), ("coppia", "Due ruote"),
                                                              ("cremagliera", "Ruota e cremagliera")]),
                       _f("module", "Modulo (grandezza dei denti, mm)", "number", 4, min=1, max=10, step=0.5),
                       _f("teeth1", "Denti della prima ruota", "number", 12, min=8, max=80, step=1),
                       _f("teeth2", "Denti della seconda ruota", "number", 20, min=8, max=120, step=1,
                          show_if={"what": ["coppia"]}),
                       _f("rack_teeth", "Denti della cremagliera", "number", 10, min=4, max=40, step=1,
                          show_if={"what": ["cremagliera"]}),
                       _f("bore", "Foro centrale (mm, 0 = nessuno)", "number", 8, min=0, max=40, step=0.5),
                       TH(12, 3, 40),
                   ]},
    "orologio": {"label": "Orologio da parete", "group": "Casa",
                 "desc": "Quadrante con numeri o tacche incisi e il foro per il meccanismo al quarzo.",
                 "fields": [
                     _f("size", "Diametro (mm)", "number", 170, min=120, max=500, step=10),
                     _choice("shape", "Forma", "tondo", [("tondo", "Tondo"), ("quadrato", "Quadrato"),
                                                        ("esagono", "Esagono")]),
                     _choice("style", "Numeri", "arabi", [("arabi", "1, 2, 3…"), ("romani", "Romani (XII, III…)"),
                                                         ("tacche", "Solo tacche"), ("punti", "Solo punti")]),
                     _f("text", "Scritta (facoltativa)", "text", "", max=24), FACE, TEXT_MODE,
                     TH(6, 3, 20), CHAMFER,
                 ]},
    "intarsio": {"label": "Intarsio", "group": "Casa",
                 "desc": "Una sagoma di legno scuro incastrata in una tavola chiara: la CNC scava la tasca "
                         "e ritaglia il tassello che ci entra preciso.",
                 "fields": [
                     _choice("shape", "Sagoma", "cuore", INLAY_SHAPES),
                     _f("text", "Scritta", "text", "Ciao", max=10, show_if={"shape": ["scritta"]}),
                     FACE | {"show_if": {"shape": ["scritta"]}},
                     _f("size", "Misura della sagoma (mm)", "number", 80, min=30, max=300, step=1),
                     _f("depth", "Profondità della tasca (mm)", "number", 4, min=1.5, max=12, step=0.5),
                     TH(18, 6, 50),
                     _f("insert_th", "Spessore della tavola scura (mm)", "number", 6, min=2, max=20, step=0.5),
                     _f("clearance", "Gioco del tassello (mm)", "number", 0.1, min=0, max=0.5, step=0.05,
                        advanced=True),
                     _choice("cut", "Ritaglia la tavola chiara", "si", [("si", "Sì"), ("no", "No, scavo su una tavola che ho")]),
                 ]},
})
BUILDERS.update({"ingranaggi": build_ingranaggi_c, "orologio": build_orologio_c, "intarsio": build_intarsio})


def build_mappa_c(p: dict, ctx: Ctx) -> Design:
    from .. import maps
    W, km, th, D = float(p["width"]), float(p["size_km"]), float(p["thickness"]), float(p["depth"])
    if D > th - 1:
        raise ValueError(f"Rilievo di {D:g} mm su un materiale da {th:g} mm: lascia almeno 1 mm di fondo.")
    cv = ctx.canvas(W + 12, W + 12)
    wpx = max(2, int(round(W / cv.cell)))
    n = min(wpx, 500)
    el, name, notes = maps.terrain(p["place"], km, n, n, p.get("center", ""))
    ctx.notes += notes
    from scipy import ndimage as ndi
    hgt = (el - el.min()) / max(1e-6, float(el.max() - el.min()))
    hgt = np.clip(hgt * float(p["exag"]), 0, 1) if p["exag"] > 1 else hgt
    hgt = ndi.zoom(hgt, wpx / n, order=1)[:wpx, :wpx]
    c0, r0 = cv.px(-W / 2, W / 2)
    c0, r0 = int(round(c0)), int(round(r0))
    height = np.zeros((cv.ny, cv.nx), np.float32)
    dep = ((1.0 - hgt) * D).astype(np.float32)
    height[r0:r0 + dep.shape[0], c0:c0 + dep.shape[1]] = dep[:cv.ny - r0, :cv.nx - c0]
    region = cv.rect(-W / 2, -W / 2, W / 2, W / 2, 0) if p["shape"] == "quadrato" else cv.ellipse(0, 0, W / 2)
    finish = {"fine": 0.3, "normale": 0.5, "veloce": 0.9}[p["detail"]]
    ops = [Op("relief", "flat", mask=region, height=height, depth=D, finish=finish, label="rilievo della mappa")]
    if p["cut"] == "si":
        frame = cv.rect(-W / 2 - 4, -W / 2 - 4, W / 2 + 4, W / 2 + 4, 3) if p["shape"] == "quadrato" \
            else cv.ellipse(0, 0, W / 2 + 4)
        ops.append(_cut(frame, th, label="ritaglio della mappa"))
    ctx.notes.append("Le cime restano alla superficie del legno, le valli vengono scavate. Con una fresa a "
                     "punta sferica il rilievo viene più liscio; alla fine carta vetro fine.")
    return Design(cv, th, ops, part=region)


KINDS["mappa"] = {
    "label": "Mappa in rilievo", "group": "Casa",
    "desc": "Scrivi un luogo (una montagna, un'isola, la tua valle): scarico le quote del terreno e la CNC "
            "lo scava nel legno come un plastico. Serve internet.",
    "fields": [
        _f("place", "Luogo (o coordinate)", "text", "Monte Bianco", max=80),
        _f("center", "Centro della zona", "text", "", max=40, hidden=True),
        _f("size_km", "Lato della zona (km)", "number", 15, min=0.5, max=300, step=0.5),
        _f("width", "Lato della mappa (mm)", "number", 150, min=40, max=500, step=5),
        _f("depth", "Profondità del rilievo (mm)", "number", 8, min=1, max=40, step=0.5),
        _f("exag", "Contrasto delle altezze", "number", 1, min=1, max=3, step=0.25, advanced=True),
        _choice("shape", "Forma", "quadrato", [("quadrato", "Quadrata"), ("tondo", "Tonda")]),
        _choice("detail", "Finitura", "normale", [("fine", "Fine (lenta)"), ("normale", "Normale"),
                                                  ("veloce", "Veloce (righe visibili)")]),
        _choice("cut", "Ritaglia la mappa", "si", [("si", "Sì"), ("no", "No")]),
        TH(18, 4, 60),
    ],
}
BUILDERS["mappa"] = build_mappa_c


# ------------------------------------------------------------ quadrante da polso (2026-12-11)


def build_polso_c(p: dict, ctx: Ctx) -> Design:
    """Quadrante in alluminio, ottone o legno sottile: indici con la V,
    motivo dello sfondo a linee con la V (poco profondo), ritaglio con la
    fresa piatta. Foro e finestra solo se la fresa ci entra, altrimenti un
    segno da seguire a mano."""
    from ..fdm import makers3d as MK
    from ..laser.ideas import _img_bytes

    D, th = float(p["size"]), float(p["thickness"])
    cv = ctx.canvas(D + 6, D + 6)
    body, marks, holes, warn = MK.watch_parts(cv, p)
    lines, img = MK.watch_decor(cv, D, p, body, marks, holes, step=0.8, gap=0.4, edge=0.6,
                                img_bytes=_img_bytes)
    disc = body & ~holes
    ops: List[Op] = []
    if (disc & marks).any():
        ops.append(Op("vcarve", "v", mask=disc & marks, depth=float(p["mark_depth"]), label="indici e scritte"))
    if img.any():
        ops.append(Op("vcarve", "v", mask=img, depth=float(p["mark_depth"]) * 0.6, label="immagine dello sfondo"))
    dd = float(p["decor_depth"])
    if lines:
        ops.append(Op("line", "v", paths=lines, depth=dd, label="motivo dello sfondo"))
    # foro e finestra: solo se la fresa piatta ci entra
    hole_d = float(p["hole"])
    part = body.copy()
    guides: List[List[Point]] = []
    if hole_d >= ctx.tool_d + 0.3:
        part &= ~cv.circles([(0.0, 0.0, hole_d / 2)])
    else:
        guides += [[(-0.8, 0.0), (0.8, 0.0)], [(0.0, -0.8), (0.0, 0.8)]]
        ctx.notes.append(f"Il foro centrale da {hole_d:g} mm è più piccolo della fresa da {ctx.tool_d:g} mm: "
                         f"ho inciso una crocetta al centro, foralo dopo con una punta da {hole_d:g} mm.")
    win = holes & ~cv.circles([(0.0, 0.0, hole_d / 2 + 0.05)])
    if win.any():
        if ctx.tool_d <= 1.0:
            part &= ~win
            ctx.notes.append("La finestra della data esce con gli angoli tondi come la fresa: se serve, "
                             "squadrali con una limetta.")
        else:
            lps = C.loops(win, cv)
            guides += [list(lp) for lp in lps]
            ctx.notes.append(f"La finestra della data è troppo piccola per la fresa da {ctx.tool_d:g} mm: "
                             "ho inciso il contorno, aprila con un trapanino e una limetta (o usa una "
                             "fresa da 1 mm).")
    if guides:
        ops.append(Op("line", "v", paths=guides, depth=0.15, label="segni per foro e finestra"))
    ops.append(_cut(part, th, label="ritaglio del quadrante"))
    ctx.notes += [
        "Fissa bene il foglio sottile (nastro biadesivo su un piano spianato): il motivo dello sfondo è "
        f"profondo solo {dd:g} mm, se il foglio non è piano viene a tratti.",
        "Prima di tutto rifai lo zero Z sulla superficie del foglio, vicino al centro del quadrante.",
        "Il quadrante non ha i piedini: si fissa sul movimento con i bollini biadesivi per quadranti "
        "(«dial dots»). Gli indici incisi si possono riempire di vernice o di pasta luminescente.",
        f"Spesso {th:g} mm: un quadrante di metallo vero è circa 0,4 mm. Più è spesso, più si avvicina "
        "alle lancette: controlla prima di chiudere la cassa.",
    ] + warn
    return Design(cv, th, ops, part=part)


KINDS["polso"] = {
    "label": "Quadrante per orologio da polso", "group": "Casa",
    "desc": "Quadrante da 28,5 mm (movimenti NH35/NH36) in alluminio, ottone o legno sottile, con indici "
            "incisi con la fresa a V e uno sfondo a raggi, onde, quadretti o una tua immagine.",
    "fields": None,     # riempiti sotto (servono i campi della stampa 3D)
}


def _polso_cnc_fields() -> List[dict]:
    from ..fdm import makers3d as MK
    return MK.WATCH_BASE_FIELDS + MK.decor_fields() + [
        _f("thickness", "Spessore del foglio (mm)", "number", 1.5, min=0.4, max=6, step=0.1),
        _f("mark_depth", "Profondità degli indici (mm)", "number", 0.3, min=0.05, max=1.5, step=0.05,
           advanced=True),
        _f("decor_depth", "Profondità del motivo (mm)", "number", 0.1, min=0.02, max=0.5, step=0.01,
           advanced=True, show_if={"decor": MK.PATTERNS}),
    ] + MK.WATCH_ADV_FIELDS


KINDS["polso"]["fields"] = _polso_cnc_fields()
BUILDERS["polso"] = build_polso_c


# ------------------------------------------------------------ decorazione di Natale
# (2026-12-11, richiesta dell'utente): stessa sagoma della stampa 3D e del
# laser, nome o disegno incisi, contorno con la fresa piatta.

def build_decorazione_c(p: dict, ctx: Ctx) -> Design:
    from ..fdm import makers3d as MK
    from ..laser.ideas import _img_bytes

    size, th = float(p["size"]), float(p["thickness"])
    cv = ctx.canvas(size + 18 + 2 * ctx.tool_d, size + 18 + 2 * ctx.tool_d)
    shape = MK.ornament_shape(cv, p["shape"], size, int(p["seed"]))
    ring, hole = MK.ornament_hole(cv, shape)
    body = shape | ring
    ink = MK.ornament_ink(cv, p, body & ~hole, size, img_bytes=_img_bytes)
    ops: List[Op] = _text_ops(ink, p["text_mode"], 1.0, min(2.0, th * 0.4), "nome")
    if p["border"] == "si":
        rim = C.loops(MK.erode(body & ~MK.dilate(hole, 2.0, cv.cell), 2.0, cv.cell), cv)
        if rim:
            ops.append(Op("line", "v", paths=[list(lp) for lp in rim], depth=0.4, label="bordino inciso"))
    part = body.copy()
    hole_d = 4.0
    if hole_d >= ctx.tool_d + 0.3:
        part &= ~hole
    else:
        ys, xs = np.nonzero(hole)
        cx = (xs.mean() + 0.5) * cv.cell - cv.w / 2
        cy = cv.h / 2 - (ys.mean() + 0.5) * cv.cell
        ops.append(Op("line", "v", paths=[[(cx - 1, cy), (cx + 1, cy)], [(cx, cy - 1), (cx, cy + 1)]],
                      depth=0.3, label="segno per il foro"))
        ctx.notes.append(f"Il foro per il nastrino (4 mm) è più piccolo della fresa da {ctx.tool_d:g} mm: "
                         "ho inciso una crocetta, foralo dopo con una punta da 4 mm.")
    # la fresa tonda non entra negli spazi stretti (fiocco di neve, punte):
    # il ritaglio li lascia pieni. Si avvisa se la sagoma cambia parecchio.
    r = ctx.tool_d / 2
    closed = C.shrink(C.grow(shape, r, cv.cell), r, cv.cell)
    extra = (closed & ~shape).sum() / max(1, shape.sum())
    if extra > 0.04:
        ctx.notes.append(f"La fresa da {ctx.tool_d:g} mm non entra negli spazi più stretti della sagoma, "
                         "che restano pieni: per un fiocco di neve più traforato fallo più grande o usa una "
                         "fresa da 2 mm o meno.")
    if p["chamfer"] == "si":
        ops.append(_chamfer(part))
    ops.append(_cut(part, th, label="ritaglio della decorazione"))
    ctx.notes += [
        "Usa compensato o legno da 4-6 mm: le decorazioni restano leggere sull'albero.",
        "Alla fine la decorazione resta attaccata al pannello con qualche ponticello: staccala con un "
        "cutter e carteggia il segno.",
        "Le lettere incise si possono riempire di vernice o di colore acrilico, poi si carteggia a filo.",
    ]
    return Design(cv, th, ops, part=part)


def _decorazione_cnc_fields() -> List[dict]:
    from ..fdm import makers3d as MK
    return [
        _choice("shape", "Forma", "stella", MK.ORNAMENT_SHAPES),
        *MK.ornament_content_fields("Giulia", "pieno"),
        _f("size", "Grandezza (mm)", "number", 100, min=50, max=300, step=5),
        FACE | {"show_if": {"shape": MK.NOT_FLAKE, "content": ["nome"]}},
        TEXT_MODE,
        _choice("border", "Bordino inciso", "no", [("si", "Sì"), ("no", "No")]),
        _f("seed", "Variante del fiocco", "number", 1, min=1, max=999, step=1, show_if={"shape": ["fiocco"]}),
        TH(5, 3, 20), CHAMFER,
    ]


KINDS["decorazione"] = {
    "label": "Decorazione di Natale", "group": "Casa",
    "desc": "Pallina, stella, alberello, cuore o fiocco di neve di legno da appendere, con un nome o un "
            "disegno inciso.",
    "fields": _decorazione_cnc_fields(),
}
BUILDERS["decorazione"] = build_decorazione_c


# ------------------------------------------------ oggetto copiato dal video (2026-12-26)

from . import scan_piece as _SCAN  # noqa: E402

KINDS["oggetto"] = _SCAN.KIND
BUILDERS["oggetto"] = _SCAN.build
