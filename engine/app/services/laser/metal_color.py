"""Immagini a colori sul metallo con un laser a fibra MOPA (2026-12-11).

Richiesta dell'utente: per i laser che colorano i metalli (MOPA, come il
ComMarker B4) poter incidere immagini a colori. Il colore sull'acciaio inox
(e sul titanio) e' uno strato sottile di ossido: lo decidono insieme
frequenza, durata dell'impulso, velocita', potenza e distanza fra le
righe, e cambia con la sorgente, la lente, la messa a fuoco e l'acciaio.
Tabelle affidabili non ce ne sono (le poche pubblicate sono per altre
potenze), quindi il flusso e' quello che si usa in officina:

1. griglia di prova: quadretti con parametri diversi (righe: velocita' o
   durata dell'impulso; colonne: frequenza), ognuno un livello;
2. l'utente guarda la piastrina e dice quali quadretti hanno dato quali
   colori: diventano la SUA tavolozza, salvata per quella macchina;
3. l'immagine si riduce ai colori della tavolozza (piu' il metallo non
   inciso) e diventa un livello per colore, con i suoi parametri.

File: ZIP con l'SVG a livelli (LightBurn), un'immagine per colore (EZCAD)
e la tabella dei parametri. Invio diretto (stesso giorno, richiesta
dell'utente): sui galvo JCZ (B4) righe marcate con i parametri MOPA dopo la
verifica della lente con la luce rossa (galvo/session.run_hatch_job); sui
laser a diodo un lavoro G-code normale.

Teste (stesso giorno): con un diodo potente (dai 20 W ottici) l'acciaio
inox si colora per ricottura, piu' lento e con meno colori (Snapmaker, Ray
40 W). Le macchine che cambiano modulo (Mecpow X5 Pro: modulo originale o
B40W; Makera: testa laser da 5 W) dicono quale testa e' montata: tavolozza
e griglia sono di quella testa. Diodo: griglia velocita' x potenza.
"""

from __future__ import annotations

import base64
import io
import json
import math
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from ... import config
from ..fdm.signs3d import Canvas
from .raster import mask_contours

CELL = 0.05                 # mm per pixel delle maschere
METAL = "#B9BCC0"           # acciaio non inciso, per l'anteprima
MAX_LAYERS = 29             # LightBurn ha 30 colori di livello (uno per le scritte)
MAX_COLORS = 12

# colori dei livelli di LightBurn: importato l'SVG, ogni colore va nel suo
# livello (il colore vero e' nel nome del gruppo e nella tabella)
LB_COLORS = ["#000000", "#0000FF", "#FF0000", "#00E000", "#D0D000", "#FF8000", "#00E0E0", "#FF00FF",
             "#B4B4B4", "#0000A0", "#A00000", "#00A000", "#A0A000", "#C08000", "#00A0FF", "#A000A0",
             "#808080", "#7D87B9", "#BB7784", "#4A6FE3", "#D33F6A", "#8CD78C", "#F0B98D", "#F6C4E1",
             "#FA9ED4", "#500A78", "#B45A00", "#004754", "#86FA88", "#FFDB66"]

LIMITS = {"power": (1, 100), "speed": (0.5, 5000), "freq": (1, 4000), "pulse": (2, 500),
          "interval": (0.001, 0.3), "passes": (1, 10)}
MIN_DIODE_W = 20.0          # sotto, l'acciaio non si scalda abbastanza per colorarsi

DEFAULT_GRID: Dict[str, Any] = {
    "rows": "speed",                       # cosa cambia da una riga all'altra
    "row_values": [150, 300, 500, 800, 1200],
    "col_values": [40, 100, 200, 350, 600],  # frequenza (kHz)
    "power": 40, "speed": 500, "pulse": 200, "interval": 0.01, "passes": 1,
    "material": "inox",
}

# diodo (ricottura): righe = velocita' (mm/s), colonne = potenza (%)
DEFAULT_DIODE_GRID: Dict[str, Any] = {
    "kind": "diodo", "rows": "speed",
    "row_values": [2, 4, 7, 10, 15],
    "col_values": [30, 50, 70, 85, 100],
    "power": 100, "speed": 5, "pulse": 0, "interval": 0.08, "passes": 1,
    "material": "inox",
}

MATERIALS = {"inox": "Acciaio inox", "titanio": "Titanio"}


# ---------------------------------------------------------------- teste

def heads(m: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Teste che la macchina puo' montare (profilo «heads»), o quella sola
    del profilo. Ognuna: id, name, source, power_w e se colora il metallo."""
    las = m.get("laser") or {}
    hs = m.get("heads") or [{"id": "base", "name": f"{las.get('max_power_w', '?')} W",
                             "source": las.get("source") or "diode",
                             "power_w": las.get("max_power_w") or 0}]
    out = []
    for h in hs:
        h = dict(h)
        src, w = h.get("source") or "diode", float(h.get("power_w") or 0)
        if src == "mopa":
            h["kind"], h["why"] = "mopa", None
        elif src == "diode" and w >= MIN_DIODE_W:
            h["kind"], h["why"] = "diodo", None
        elif src == "diode":
            h["kind"], h["why"] = None, (f"Con {w:g} W l'acciaio non si scalda abbastanza per colorarsi: "
                                         f"serve un laser MOPA o una testa a diodo da almeno {MIN_DIODE_W:g} W.")
        else:
            h["kind"], h["why"] = None, ("Questa sorgente sul metallo fa solo grigio o nero: per i colori "
                                         "serve un laser MOPA o un diodo potente.")
        out.append(h)
    return out


def head_of(m: Dict[str, Any], head_id: Optional[str]) -> Dict[str, Any]:
    hs = heads(m)
    for h in hs:
        if h["id"] == (head_id or hs[0]["id"]):
            return h
    raise ValueError("Testa sconosciuta per questa macchina.")


def key(m: Dict[str, Any], head_id: Optional[str]) -> str:
    """Dove si salvano tavolozza e griglia: per testa, se la macchina ne
    puo' montare piu' d'una."""
    return m["id"] if len(heads(m)) < 2 else f"{m['id']}:{head_of(m, head_id)['id']}"


def _num(v: Any, key: str) -> float:
    lo, hi = LIMITS[key]
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"valore non valido: {key}") from None
    if not lo <= f <= hi:
        names = {"power": "Potenza (%)", "speed": "Velocità (mm/s)", "freq": "Frequenza (kHz)",
                 "pulse": "Durata dell'impulso (ns)", "interval": "Distanza fra le righe (mm)",
                 "passes": "Passate"}
        raise ValueError(f"{names[key]}: da {lo:g} a {hi:g}.")
    return f


def params(p: Dict[str, Any], kind: str = "mopa") -> Dict[str, float]:
    """Parametri di un livello, controllati. Col diodo frequenza e impulso
    non esistono (restano 0)."""
    mopa = kind == "mopa"
    return {"power": _num(p.get("power"), "power"), "speed": _num(p.get("speed"), "speed"),
            "freq": _num(p.get("freq"), "freq") if mopa else 0.0,
            "pulse": _num(p.get("pulse"), "pulse") if mopa else 0.0,
            "interval": _num(p.get("interval"), "interval"),
            "passes": int(_num(p.get("passes", 1), "passes"))}


def default_grid(kind: str) -> Dict[str, Any]:
    return dict(DEFAULT_DIODE_GRID if kind == "diodo" else {**DEFAULT_GRID, "kind": "mopa"})


def check_grid(g: Dict[str, Any], kind: str = "mopa") -> Dict[str, Any]:
    g = {**default_grid(kind), **(g or {}), "kind": kind}
    if kind == "diodo":
        g["rows"] = "speed"
    if g["rows"] not in ("speed", "pulse"):
        raise ValueError("Le righe cambiano la velocità o la durata dell'impulso.")
    rows = [_num(v, g["rows"]) for v in g["row_values"]]
    cols = [_num(v, "freq" if kind == "mopa" else "power") for v in g["col_values"]]
    if not (2 <= len(rows) <= 8 and 2 <= len(cols) <= 8):
        raise ValueError("Da 2 a 8 righe e da 2 a 8 colonne.")
    if len(rows) * len(cols) > MAX_LAYERS:
        raise ValueError(f"Al massimo {MAX_LAYERS} quadretti (LightBurn ha 30 livelli): togli una riga o "
                         "una colonna.")
    if g.get("material") not in MATERIALS:
        raise ValueError("Materiale non valido.")
    base = params({**g, "freq": cols[0]}, kind)
    return {**g, "row_values": rows, "col_values": cols, **{k: base[k] for k in
            ("power", "speed", "pulse", "interval", "passes")}}


def col_key(g: Dict[str, Any]) -> str:
    return "power" if g.get("kind") == "diodo" else "freq"


def grid_cells(g: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Un quadretto per riga x colonna: id «B3» = riga B, colonna 3."""
    out = []
    for r, rv in enumerate(g["row_values"]):
        for c, fv in enumerate(g["col_values"]):
            p = {k: g[k] for k in ("power", "speed", "pulse", "interval", "passes")}
            p["freq"] = 0
            p[g["rows"]] = rv
            p[col_key(g)] = fv
            out.append({"id": f"{chr(65 + r)}{c + 1}", "row": r, "col": c, **params(p, g.get("kind", "mopa"))})
    return out


# ---------------------------------------------------------------- disegni

Layer = Tuple[str, str, Dict[str, float], np.ndarray]     # nome, colore, parametri, maschera


def grid_layers(g: Dict[str, Any], size: float = 5.0, gap: float = 2.0) -> Tuple[Canvas, List[Layer]]:
    cells = grid_cells(g)
    nr, nc = len(g["row_values"]), len(g["col_values"])
    lab = 4.0                                   # spazio per lettere e numeri
    W, H = lab + nc * (size + gap), lab + nr * (size + gap)
    cv = Canvas(W, H, CELL, margin=1.0)
    x0, y0 = -W / 2 + lab, H / 2 - lab
    layers: List[Layer] = []
    text = cv.blank()
    for c in range(nc):
        text |= cv.text(str(c + 1), "pieno", 2.2, x0 + c * (size + gap) + size / 2, y0 + lab / 2)
    for r in range(nr):
        text |= cv.text(chr(65 + r), "pieno", 2.2, -W / 2 + lab / 2, y0 - r * (size + gap) - size / 2)
    for cell in cells:
        x = x0 + cell["col"] * (size + gap)
        y = y0 - cell["row"] * (size + gap)
        p = {k: cell[k] for k in ("power", "speed", "freq", "pulse", "interval", "passes")}
        layers.append((cell["id"], LB_COLORS[(len(layers) + 1) % len(LB_COLORS)], p,
                       cv.rect(x, y - size, x + size, y)))
    # lettere e numeri: segno scuro sottile (MOPA: bassa frequenza)
    lab_p = ({"power": 30.0, "speed": 800.0, "freq": 40.0, "pulse": 200.0, "interval": 0.03, "passes": 1}
             if g.get("kind", "mopa") == "mopa" else
             {"power": 100.0, "speed": 3.0, "freq": 0.0, "pulse": 0.0, "interval": 0.08, "passes": 1})
    layers.insert(0, ("scritte", LB_COLORS[0], lab_p, text))
    return cv, layers


def _lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB (0-255) -> CIELAB, per scegliere il colore piu' vicino a occhio."""
    c = rgb.astype(np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ M.T / np.array([0.9505, 1.0, 1.089])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def _hex_rgb(h: str) -> Tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def image_layers(data: bytes, width: float, colors: Sequence[Dict[str, Any]], metal: str = METAL,
                 clean: float = 0.3, kind: str = "mopa") -> Tuple[Canvas, List[Layer], np.ndarray]:
    """Immagine -> un livello per colore della tavolozza (piu' il metallo
    non inciso, dove l'immagine e' trasparente o del colore del metallo).
    clean: le macchioline piu' piccole di questi mm prendono il colore
    attorno (il colore sull'acciaio non fa dettagli minuscoli)."""
    from ..fdm.cutout import load_image
    from scipy import ndimage

    if not 1 <= len(colors) <= MAX_COLORS:
        raise ValueError(f"Scegli da 1 a {MAX_COLORS} colori della tua tavolozza.")
    if not 5 <= width <= 300:
        raise ValueError("Larghezza: da 5 a 300 mm.")
    im = load_image(data).convert("RGBA")
    k = width / im.width
    H = im.height * k
    if H > 300:
        raise ValueError("L'immagine verrebbe più alta di 300 mm: riduci la larghezza.")
    nx, ny = max(1, int(round(width / CELL))), max(1, int(round(H / CELL)))
    arr = np.asarray(im.resize((nx, ny), Image.LANCZOS))
    rgb, alpha = arr[..., :3], arr[..., 3] > 127
    pal = [_hex_rgb(metal)] + [_hex_rgb(c["color"]) for c in colors]
    lab = _lab(rgb).astype(np.float32)
    plab = _lab(np.array(pal, dtype=np.float64)).astype(np.float32)
    # un colore alla volta: con tutti insieme la memoria esplode sulle foto grandi
    best = np.full(lab.shape[:2], np.inf, np.float32)
    idx = np.zeros(lab.shape[:2], np.int16)
    for i, pc in enumerate(plab):
        d = ((lab - pc) ** 2).sum(-1)
        better = d < best
        best[better] = d[better]
        idx[better] = i
    del lab, best
    idx[~alpha] = 0
    n = max(1, int(round(clean / CELL)))
    if n > 1:
        top = np.full(idx.shape, -1.0, np.float32)
        out = np.zeros_like(idx)
        for i in range(len(pal)):
            v = ndimage.uniform_filter((idx == i).astype(np.float32), size=n)
            better = v > top
            top[better] = v[better]
            out[better] = i
        idx = out
        idx[~alpha] = 0
    cv = Canvas(width, H, CELL, margin=0.0)
    # la tela puo' avere un pixel in piu': si mette l'immagine in alto a sinistra
    full = np.zeros((cv.ny, cv.nx), dtype=idx.dtype)
    full[:ny, :nx] = idx[:cv.ny, :cv.nx]
    layers: List[Layer] = []
    for i, c in enumerate(colors, start=1):
        m = full == i
        if m.any():
            layers.append((str(c.get("name") or f"colore {i}"), c["color"].upper(), params(c, kind), m))
    if not layers:
        raise ValueError("L'immagine resta tutta del colore del metallo: scegli altri colori.")
    preview = np.array(pal, dtype=np.uint8)[full]
    return cv, layers, preview


# ---------------------------------------------------------------- file

def _png(mask: np.ndarray) -> bytes:
    """Maschera in bianco e nero (nero = da incidere), con i DPI giusti."""
    im = Image.fromarray(np.where(mask, 0, 255).astype(np.uint8), "L").convert("1")
    buf = io.BytesIO()
    dpi = 25.4 / CELL
    im.save(buf, "PNG", dpi=(dpi, dpi), optimize=True)
    return buf.getvalue()


def svg(cv: Canvas, layers: Sequence[Layer]) -> str:
    from xml.sax.saxutils import escape
    W, H = cv.w, cv.h
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.3f}mm" height="{H:.3f}mm" '
           f'viewBox="0 0 {W:.3f} {H:.3f}">',
           '  <title>FabCompass - colori sul metallo</title>']
    for i, (name, color, p, m) in enumerate(layers):
        loops = mask_contours(m, cv.cell, 0.0, H)
        if not loops:
            continue
        d = " ".join("M " + " L ".join(f"{x:.3f} {H - y:.3f}" for x, y in lp[:-1]) + " Z" for lp in loops)
        lc = LB_COLORS[i % len(LB_COLORS)]
        out.append(f'  <g id="{escape(_layer_name(i, name))}">')
        out.append(f'    <desc>{escape(color)} {escape(_ptext(p))}</desc>')
        out.append(f'    <path fill="{lc}" fill-rule="evenodd" stroke="none" d="{d}"/>')
        out.append('  </g>')
    out.append('</svg>')
    return "\n".join(out) + "\n"


def _layer_name(i: int, name: str) -> str:
    return f"{i:02d} {name}"


def _ptext(p: Dict[str, float]) -> str:
    mopa = f", frequenza {p['freq']:g} kHz, impulso {p['pulse']:g} ns" if p.get("freq") else ""
    return (f"potenza {p['power']:g}%, velocità {p['speed']:g} mm/s{mopa}, "
            f"righe ogni {p['interval']:g} mm, passate {int(p['passes'])}")


def seconds(layers: Sequence[Layer], cell: float = CELL) -> float:
    """Stima del tempo di marcatura (righe piene, senza i salti)."""
    t = 0.0
    for _n, _c, p, m in layers:
        area = float(m.sum()) * cell * cell
        t += area / (p["speed"] * p["interval"]) * p["passes"]
    return t


def table(layers: Sequence[Layer], cell: float = CELL) -> List[Dict[str, Any]]:
    return [{"layer": _layer_name(i, n), "name": n, "color": c, "lightburn": LB_COLORS[i % len(LB_COLORS)],
             "area_mm2": round(float(m.sum()) * cell * cell, 1), **p}
            for i, (n, c, p, m) in enumerate(layers)]


README = """FabCompass - colori sul metallo con il laser (MOPA o diodo potente)

Contenuto:
- disegno.svg: tutti i livelli già allineati. In LightBurn: Importa, ogni
  colore finisce in un suo livello (il nome del gruppo dice quale).
- livelli/NN_nome.png: un'immagine per colore, tutte della stessa misura
  ({w} x {h} mm, {dpi} DPI). In EZCAD importale una per volta e allineale
  al centro: ognuna ha la sua penna.
- parametri.csv: per ogni livello potenza, velocità, frequenza e durata
  dell'impulso (solo MOPA), distanza fra le righe e passate.
- anteprima.png: come dovrebbe venire.

Riempimento: righe parallele alla distanza indicata. Se il programma lo
permette, alterna l'angolo delle righe fra le passate.

Prima di tutto:
- metti a fuoco con cura: il colore cambia molto con la distanza;
- pulisci il metallo (alcool), senza impronte;
- occhiali di protezione per la lunghezza d'onda del TUO laser (1064 nm
  il MOPA, 445-455 nm i diodi blu), sempre;
- col diodo: piastrine spesse almeno 1 mm (quelle sottili si imbarcano).

I parametri vengono dalla TUA griglia di prova: valgono per questa
macchina, questa lente e questo metallo. Se cambi qualcosa rifai la prova.
"""


def build_zip(cv: Canvas, layers: Sequence[Layer], preview: Optional[np.ndarray] = None,
              title: str = "lavoro") -> bytes:
    import csv
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("disegno.svg", svg(cv, layers))
        for i, (name, _c, _p, m) in enumerate(layers):
            safe = "".join(ch if ch.isalnum() else "_" for ch in name)[:30]
            z.writestr(f"livelli/{i:02d}_{safe}.png", _png(m))
        s = io.StringIO()
        w = csv.writer(s, delimiter=";")
        w.writerow(["livello", "colore", "colore del livello LightBurn", "potenza %", "velocità mm/s",
                    "frequenza kHz", "impulso ns", "righe ogni mm", "passate", "area mm2"])
        for r in table(layers, cv.cell):
            w.writerow([r["layer"], r["color"], r["lightburn"], f"{r['power']:g}", f"{r['speed']:g}",
                        f"{r['freq']:g}", f"{r['pulse']:g}", f"{r['interval']:g}", r["passes"], r["area_mm2"]])
        z.writestr("parametri.csv", "﻿" + s.getvalue())
        z.writestr("LEGGIMI.txt", README.format(w=f"{cv.w:.1f}", h=f"{cv.h:.1f}", dpi=round(25.4 / CELL)))
        if preview is not None:
            b = io.BytesIO()
            Image.fromarray(preview).save(b, "PNG")
            z.writestr("anteprima.png", b.getvalue())
        z.writestr("info.json", json.dumps({"title": title, "layers": table(layers, cv.cell)},
                                           ensure_ascii=False, indent=1))
    return buf.getvalue()


def grid_preview(cv: Canvas, layers: Sequence[Layer]) -> np.ndarray:
    """Griglia come la vede l'utente in FabCompass: grigio metallo, quadretti
    e scritte scuri (i colori veri li dara' il metallo)."""
    out = np.empty((cv.ny, cv.nx, 3), np.uint8)
    out[:] = _hex_rgb(METAL)
    for name, _c, _p, m in layers:
        out[m] = (60, 60, 70) if name == "scritte" else (120, 124, 132)
    return out


def png_b64(rgb: np.ndarray, max_px: int = 900) -> str:
    im = Image.fromarray(rgb)
    if max(im.size) > max_px:
        k = max_px / max(im.size)
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.NEAREST)
    b = io.BytesIO()
    im.save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


# ---------------------------------------------------------------- tavolozza salvata

def _load() -> Dict[str, Any]:
    try:
        d = json.loads(config.LASER_COLORS_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def get_palette(k: str, kind: str = "mopa") -> Dict[str, Any]:
    e = _load().get(k) or {}
    return {"grid": e.get("grid") or default_grid(kind), "colors": e.get("colors") or []}


def _save(d: Dict[str, Any]) -> None:
    p = config.LASER_COLORS_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def get_lens(machine_id: str) -> Dict[str, Any]:
    e = _load().get(machine_id) or {}
    return {"lens_mm": e.get("lens_mm"), "lens_checked": e.get("lens_checked")}


def set_lens(k: str, lens_mm: float, checked: Optional[str]) -> None:
    d = _load()
    e = d.setdefault(k, {})
    e["lens_mm"], e["lens_checked"] = float(lens_mm), checked
    _save(d)


def save_palette(k: str, grid: Optional[Dict[str, Any]], colors: List[Dict[str, Any]],
                 kind: str = "mopa") -> Dict[str, Any]:
    import re
    if len(colors) > 40:
        raise ValueError("Al massimo 40 colori nella tavolozza.")
    clean = []
    for c in colors:
        if not re.match(r"^#[0-9a-fA-F]{6}$", str(c.get("color", ""))):
            raise ValueError("Colore non valido.")
        name = str(c.get("name") or "").strip()[:30] or "colore"
        clean.append({"name": name, "color": c["color"].upper(), "cell": str(c.get("cell") or "")[:4],
                      "material": c.get("material") if c.get("material") in MATERIALS else "inox",
                      **params(c, kind)})
    d = _load()
    e = d.setdefault(k, {})
    e["grid"] = check_grid(grid, kind) if grid else e.get("grid")
    e["colors"] = clean
    _save(d)
    return get_palette(k, kind)


def mopa_machine(m: Dict[str, Any]) -> bool:
    return ((m.get("laser") or {}).get("source") == "mopa")


def can_color(m: Dict[str, Any]) -> bool:
    return any(h["kind"] for h in heads(m))


# ---------------------------------------------------------------- invio

def hatch(mask: np.ndarray, cell: float, interval: float, x_left: float, y_top: float
          ) -> List[Tuple[float, float, float, float]]:
    """Righe orizzontali ogni `interval` mm dentro la maschera, a zig-zag."""
    out: List[Tuple[float, float, float, float]] = []
    ny = mask.shape[0]
    n = int(ny * cell / interval)
    flip = False
    for k in range(n):
        y = y_top - (k + 0.5) * interval
        r = int((y_top - y) / cell)
        if not 0 <= r < ny:
            continue
        row = mask[r]
        if not row.any():
            continue
        d = np.diff(np.concatenate([[0], row.astype(np.int8), [0]]))
        starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
        segs = [(x_left + a * cell, y, x_left + b * cell, y) for a, b in zip(starts, ends)]
        if flip:
            segs = [(x1, yy, x0, yy) for x0, yy, x1, _ in reversed(segs)]
        out += segs
        flip = not flip
    return out


def galvo_layers(cv: Canvas, layers: Sequence[Layer]) -> List[Tuple[str, Dict[str, float], list]]:
    """Livelli -> righe in mm col centro del disegno al centro della lente."""
    out = []
    for name, _c, p, m in layers:
        segs = hatch(m, cv.cell, p["interval"], -cv.w / 2, cv.h / 2)
        if segs:
            out.append((name, p, segs))
    return out


def diode_program(cv: Canvas, layers: Sequence[Layer]):
    """Livelli -> programma G-code del laser a diodo (una incisione per
    colore, con la sua potenza e velocita'; le righe alla distanza scelta)."""
    from PIL import Image as _I
    from . import raster as R
    ops = []
    for name, _c, p, m in layers:
        step = float(p["interval"])
        k = cv.cell / step
        nx, ny = max(1, int(round(m.shape[1] * k))), max(1, int(round(m.shape[0] * k)))
        mm = np.asarray(_I.fromarray(m.astype(np.uint8) * 255).resize((nx, ny), _I.BILINEAR)) > 127
        rows = R.mask_to_rows(mm, step, -cv.w / 2, cv.h / 2, float(p["power"]), float(p["speed"]) * 60.0)
        if rows:
            for _ in range(int(p["passes"])):
                ops.append(R.RasterOp(R.merge_rows(rows), name))
    if not ops:
        raise ValueError("Non c'è niente da incidere.")
    return R.Program(ops, []).moved_to_origin()


# ---------------------------------------------------------------- prova del fuoco

def focus_ramp(length: float, kind: str) -> Tuple[Canvas, List[Layer]]:
    """Prova del fuoco «a rampa»: una riga lunga con una tacca e un numero
    ogni 10 mm. Si incide su un ritaglio inclinato (un capo sul piano,
    l'altro rialzato): dove la riga e' piu' sottile e netta c'e' il fuoco."""
    if not 30 <= length <= 300:
        raise ValueError("Lunghezza della rampa: da 30 a 300 mm.")
    cv = Canvas(length + 6, 14, CELL, margin=1.0)
    x0 = -length / 2
    m = cv.rect(x0, 1.6, x0 + length, 1.9)
    for i in range(int(length // 10) + 1):
        x = x0 + i * 10
        m |= cv.rect(x - 0.15, 1.9, x + 0.15, 4.5)
        m |= cv.text(str(i * 10), "pieno", 2.2, x, -1.5)
    p = ({"power": 30.0, "speed": 300.0, "freq": 40.0, "pulse": 200.0, "interval": 0.03, "passes": 1}
         if kind == "mopa" else
         {"power": 40.0, "speed": 30.0, "freq": 0.0, "pulse": 0.0, "interval": 0.1, "passes": 1})
    return cv, [("prova del fuoco", "#000000", p, m)]


def focus_offset(pos: float, length: float, rise: float) -> float:
    """Rampa da 0 (sul piano) a `rise` mm (all'altro capo), con il fuoco
    messo a meta' altezza: + = il fuoco vero e' piu' in alto, abbassa la
    testa di tanto; - = alzala."""
    if not (0 <= pos <= length and rise > 0):
        raise ValueError("Posizione fra 0 e la lunghezza della rampa, rialzo maggiore di 0.")
    return rise * pos / length - rise / 2


def fmt_time(s: float) -> str:
    m = int(math.ceil(s / 60))
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60:02d} min"
