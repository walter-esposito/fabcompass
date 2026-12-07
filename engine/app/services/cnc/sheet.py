"""Pannello CNC con più oggetti (2026-12-07), come il piatto FDM e il foglio
laser: idee CNC diverse (portachiavi, sottobicchieri, insegne, scatole...)
sullo stesso pannello. Ogni idea si prepara da sola (ideas.build: un elenco
di mosse per fresa, zero nell'angolo del suo grezzo); qui i grezzi si
dispongono come rettangoli sul pannello (girati di 90 gradi se serve) e le
mosse si spostano e si uniscono per fresa: la V una volta sola per tutti i
pezzi, poi la fresa piatta. Quello che non ci sta va su un altro pannello.

Un pannello = un materiale e uno spessore: lo spessore del pannello
sostituisce quello di ogni idea, altrimenti i ritagli non arriverebbero in
fondo (o andrebbero nel piano)."""

from __future__ import annotations

import io
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PIL import Image

from ..fdm.plate import _maxrects
from . import cam as C
from . import ideas as I
from .postprocessor import Move

MAX_SHEETS = 12


def place_moves(moves: Sequence[Move], rot: bool, dx: float, dy: float, h: float) -> List[Move]:
    """Mosse di un pezzo (zero nell'angolo del suo grezzo w x h) spostate in
    (dx, dy); rot = girate di 90 gradi in senso antiorario (il grezzo
    diventa h x w). Le mosse con solo X o solo Y si completano con la
    posizione corrente, perche' girando X e Y si scambiano."""
    out: List[Move] = []
    cx = cy = 0.0
    for m in moves:
        if m.x is None and m.y is None:
            out.append(m)
            continue
        x = cx if m.x is None else float(m.x)
        y = cy if m.y is None else float(m.y)
        cx, cy = x, y
        if rot:
            nx, ny = h - y, x
            i, j = (None, None) if m.i is None else (-float(m.j or 0.0), float(m.i))
        else:
            nx, ny = x, y
            i, j = m.i, m.j
        out.append(Move(**{**m.__dict__, "x": round(nx + dx, 4), "y": round(ny + dy, 4), "i": i, "j": j}))
    return out


def _without_start(moves: Sequence[Move]) -> List[Move]:
    """Mosse di un pezzo dopo il primo: il mandrino e' gia' acceso."""
    return [m for m in moves if not (m.m in ("M3", "M4") or m.dwell_ms)]


def build_piece(kind: str, params: dict, machine: dict, material: str, tool_d: float,
                v_angle: float, flutes: int, thickness: float) -> dict:
    """Un'idea pronta: {"pieces": [{stock, steps: {tool: step}, png, title}], notes}.
    Le scatole danno piu' pezzi (un grezzo per pannello della scatola)."""
    p = dict(params)
    fields = {f["key"] for f in I.KINDS[kind]["fields"]} if kind in I.KINDS else set()
    if "thickness" in fields:
        p["thickness"] = thickness
    res = I.build(kind, p, machine, material, tool_d, v_angle, flutes)
    pieces: Dict[int, dict] = {}
    for s in res["steps"]:
        pc = pieces.setdefault(s["sheet"], {"stock": tuple(float(v) for v in s["stock"]), "steps": {},
                                            "png": res["pngs"][s["sheet"]], "title": s["title"]})
        pc["steps"][s["tool"]] = s
    return {"pieces": [pieces[k] for k in sorted(pieces)], "notes": res["notes"]}


def layout(sizes: Sequence[Tuple[float, float]], board: Tuple[float, float], spacing: float,
           margin: float) -> Tuple[List[List[Tuple[int, float, float, bool]]], List[int]]:
    """Grezzi (w, h) sui pannelli: ([[(indice, x, y, girato)]], troppo grandi)."""
    W, H = board[0] - 2 * margin, board[1] - 2 * margin
    too_big = [k for k, (w, h) in enumerate(sizes)
               if not ((w <= W and h <= H) or (h <= W and w <= H))]
    todo = sorted((k for k in range(len(sizes)) if k not in too_big),
                  key=lambda k: (-(sizes[k][0] * sizes[k][1]), -max(sizes[k])))
    sheets: List[List[Tuple[int, float, float, bool]]] = []
    while todo and len(sheets) < MAX_SHEETS:
        got = _maxrects([(sizes[k][0] + spacing, sizes[k][1] + spacing) for k in todo],
                        W + spacing, H + spacing)
        sheet, rest = [], []
        for k, g in zip(todo, got):
            if g is None:
                rest.append(k)
            else:
                sheet.append((k, margin + g[0], margin + g[1], bool(g[2])))
        if not sheet:
            break
        # in ordine di lavoro: a righe dal basso, poi da sinistra
        sheet.sort(key=lambda r: (round(r[2] / 20), r[1]))
        sheets.append(sheet)
        todo = rest
    return sheets, too_big


def sheet_png(placed: Sequence[Tuple[dict, float, float, bool]], board: Tuple[float, float],
              max_px: int = 760) -> bytes:
    """Il pannello visto dall'alto con i pezzi (anteprime delle idee) al loro posto."""
    k = max_px / max(board)
    W, H = max(1, int(board[0] * k)), max(1, int(board[1] * k))
    img = Image.new("RGB", (W, H), (226, 204, 168))
    for pc, x, y, rot in placed:
        w, h = pc["stock"]
        pw, ph = (h, w) if rot else (w, h)
        im = Image.open(io.BytesIO(pc["png"])).convert("RGB")
        if rot:
            im = im.transpose(Image.Transpose.ROTATE_90)
        im = im.resize((max(1, int(pw * k)), max(1, int(ph * k))), Image.LANCZOS)
        img.paste(im, (int(x * k), int(H - (y + ph) * k)))
    border = Image.new("RGB", (W + 4, H + 4), (120, 120, 120))
    border.paste(img, (2, 2))
    buf = io.BytesIO()
    border.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def combine(placed: Sequence[Tuple[dict, float, float, bool]], post, rapid: float,
            board: Tuple[float, float]) -> List[dict]:
    """Un passo per fresa (prima la V) con le mosse di tutti i pezzi del pannello."""
    steps = []
    for tool in ("v", "flat"):
        moves: List[Move] = []
        what: List[str] = []
        first = None
        n = 0
        for pc, x, y, rot in placed:
            st = pc["steps"].get(tool)
            if not st:
                continue
            first = first or st
            mv = place_moves(st["moves"], rot, x, y, pc["stock"][1])
            moves += mv if not moves else _without_start(mv)
            what += st["what"]
            n += 1
        if not moves:
            continue
        what = list(dict.fromkeys(what))
        if len(what) > 6:
            what = what[:6] + ["…"]
        steps.append({"tool": tool, "tool_name": first["tool_name"], "rec": first["rec"], "moves": moves,
                      "what": [f"{n} pezzi" if n != 1 else "1 pezzo"] + what,
                      "est_time_min": C.estimate_minutes(moves, rapid), "gcode": post.to_gcode(moves),
                      "stock": (round(board[0], 1), round(board[1], 1))})
    return steps


def build_sheets(items: Sequence[Tuple[dict, int]], board: Tuple[float, float], machine: dict,
                 spacing: float = 2.0, margin: float = 5.0) -> dict:
    """items: (risultato di build_piece, copie). -> pannelli con i passi."""
    from .pipeline import _select_postprocessor
    post = _select_postprocessor(machine)
    rapid = float((machine.get("limits") or {}).get("max_rapid") or 3000)
    inst: List[Tuple[int, dict]] = []
    for i, (res, copies) in enumerate(items):
        for _c in range(copies):
            for pc in res["pieces"]:
                inst.append((i, pc))
    sheets, too_big = layout([pc["stock"] for _i, pc in inst], board, spacing, margin)
    big_items = sorted({inst[k][0] for k in too_big})
    out = []
    for sh in sheets:
        placed = [(inst[k][1], x, y, rot) for k, x, y, rot in sh]
        counts: Dict[int, int] = {}
        for k, *_r in sh:
            counts[inst[k][0]] = counts.get(inst[k][0], 0) + 1
        out.append({"steps": combine(placed, post, rapid, board), "png": sheet_png(placed, board),
                    "counts": counts, "pieces": len(sh)})
    placed_n = sum(s["pieces"] for s in out)
    wanted = sum(1 for i, _pc in inst if i not in big_items)
    return {"sheets": out, "too_big": big_items, "left": wanted - placed_n}
