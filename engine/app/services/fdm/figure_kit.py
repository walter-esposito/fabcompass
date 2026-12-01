"""Pupazzetto «a kit» (2026-12-01, richiesta dell'utente): parti già pronte
scelte dalla foto, come i kit dei pupazzetti in vinile, tutte GENERATE qui
con forme geometriche (nessun modello preso da altri).

Parti: testa (ellissoide un po' squadrato) con occhi, orecchie, naso e
sopracciglia; capelli (corti, medi, lunghi, coda, raccolti, ricci, calvo);
barba (corta, lunga, baffi); occhiali; busto (blocco arrotondato) con
maniche lunghe o corte; braccia e mani; sotto (pantaloni, pantaloncini,
gonna, vestito); scarpe.

Scelte automatiche: i dettagli detti al passo 2 (pulsanti «com'è la
persona») arrivano negli stessi campi; con «Dalla foto» si guardano
l'immagine (capelli in cima alla testa, gambe staccate, braccia color
pelle). Proporzioni (testa, busto, gambe, larghezze) e colori di ogni
parte si misurano sull'immagine del pupazzetto (figure_sections.segment).

Ogni parte è un campo "distanza dalla superficie" (mm, > 0 dentro) sulla
stessa griglia: il pezzo è l'unione, il colore di ogni punto è quello
della parte più importante che lo contiene (gli occhi sopra la testa, i
capelli sopra la testa...). Davanti = verso -y, come TripoSR.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

import numpy as np
from PIL import Image
from scipy.ndimage import binary_fill_holes, gaussian_filter, label as cc_label

from . import cutout
from . import figure_sections as FS
from . import photo_object as P
from .signs3d import Part, _Ctx

STEP_PREVIEW = 0.6
STEP_FINAL = 0.35
# chiave del campo -> valori (il primo, "auto" = dalla foto)
HAIR = ("auto", "corti", "medi", "lunghi", "coda", "raccolti", "ricci", "calvo")
BEARD = ("auto", "no", "corta", "lunga", "baffi")
GLASSES = ("auto", "no", "si")
BOTTOM = ("auto", "pantaloni", "pantaloncini", "gonna", "vestito")
SLEEVES = ("auto", "lunghe", "corte")
HEAD_N = {"tonda": 2.0, "normale": 2.6, "squadrata": 3.4}     # quanto è "squadrata" la testa


# ------------------------------------------------------------ forme (mm)
class Grid:
    def __init__(self, lo, hi, step):
        self.step = step
        self.lo = np.asarray(lo, np.float64)
        n = np.ceil((np.asarray(hi) - self.lo) / step).astype(int) + 1
        self.shape = tuple(int(v) for v in n)
        self.x = (self.lo[0] + np.arange(n[0]) * step).astype(np.float32)[:, None, None]
        self.y = (self.lo[1] + np.arange(n[1]) * step).astype(np.float32)[None, :, None]
        self.z = (self.lo[2] + np.arange(n[2]) * step).astype(np.float32)[None, None, :]


def ellipsoid(g, c, r, n=2.0):
    """Superellissoide (n=2 ellissoide, di più = più squadrato)."""
    q = (np.abs((g.x - c[0]) / r[0]) ** n + np.abs((g.y - c[1]) / r[1]) ** n
         + np.abs((g.z - c[2]) / r[2]) ** n) ** (1.0 / n)
    return ((1.0 - q) * min(r)).astype(np.float32)


def capsule(g, a, b, r):
    a, b = np.asarray(a, np.float32), np.asarray(b, np.float32)
    ab = b - a
    t = ((g.x - a[0]) * ab[0] + (g.y - a[1]) * ab[1] + (g.z - a[2]) * ab[2]) / max(1e-6, float(ab @ ab))
    t = np.clip(t, 0, 1)
    d = np.sqrt((g.x - a[0] - t * ab[0]) ** 2 + (g.y - a[1] - t * ab[1]) ** 2 + (g.z - a[2] - t * ab[2]) ** 2)
    return (r - d).astype(np.float32)


def rbox(g, c, h, rr):
    """Blocco arrotondato: centro, mezze misure, raggio degli spigoli."""
    qx = np.abs(g.x - c[0]) - (h[0] - rr)
    qy = np.abs(g.y - c[1]) - (h[1] - rr)
    qz = np.abs(g.z - c[2]) - (h[2] - rr)
    out = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2 + np.maximum(qz, 0) ** 2)
    ins = np.minimum(np.maximum(np.maximum(qx, qy), qz), 0)
    return (rr - out - ins).astype(np.float32)


def ring(g, c, R, r):
    """Anello nel piano x-z (guarda verso -y): montatura degli occhiali."""
    qx = np.sqrt((g.x - c[0]) ** 2 + (g.z - c[2]) ** 2) - R
    return (r - np.sqrt(qx ** 2 + (g.y - c[1]) ** 2)).astype(np.float32)


def cyl_y(g, c, rad, y0, y1):
    """Disco/cilindro lungo y (occhi)."""
    d = rad - np.sqrt((g.x - c[0]) ** 2 + (g.z - c[2]) ** 2)
    return np.minimum(d, np.minimum(g.y - y0, y1 - g.y)).astype(np.float32)


def cut(f, plane):
    return np.minimum(f, plane).astype(np.float32)


# ------------------------------------------------------------ misure dalla foto
def measure(png: bytes):
    """Sagoma e immagine del pupazzetto, parti, proporzioni (frazioni
    dell'altezza) e colori medi di ogni zona."""
    mask, rgb, _how = cutout.subject_mask(png, "oggetto")
    rows, cols = np.flatnonzero(mask.any(1)), np.flatnonzero(mask.any(0))
    if rows.size == 0:
        raise ValueError("Non trovo la figura nell'immagine: usa un'immagine con lo sfondo uniforme.")
    r0, r1, c0, c1 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    hpx = r1 - r0
    k = 300.0 / hpx
    nx, nz = max(4, int(round((c1 - c0) * k))), 300
    img = np.asarray(rgb.convert("RGB").crop((c0, r0, c1, r1)).resize((nx, nz), Image.LANCZOS), np.float32)
    m = np.asarray(Image.fromarray((mask[r0:r1, c0:c1] * 255).astype(np.uint8)).resize((nx, nz), Image.BILINEAR)) > 127
    m = binary_fill_holes(m)
    lab, n = cc_label(m)
    if n > 1:
        m = lab == (np.bincount(lab.ravel())[1:].argmax() + 1)
    part, r = FS.segment(m)
    H = float(nz)
    cx = r["cx"]

    def width(sel_rows, pid):
        w = [(part[i] == pid).sum() for i in sel_rows if (part[i] == pid).any()]
        return float(np.median(w)) / H if w else 0.0

    head_rows = range(r["top"], r["neck"])
    body_rows = range(r["neck"], r["crotch"])
    leg_rows = range(r["crotch"], r["bottom"])
    head_w = max(((part[i] == FS.HEAD).sum() for i in head_rows), default=0) / H
    meas = {
        "head": (r["neck"] - r["top"]) / H, "legs": (r["bottom"] - r["crotch"]) / H,
        "head_w": head_w, "body_w": width(body_rows, FS.BODY),
        "arm_w": width(body_rows, FS.ARM) / 2 if width(body_rows, FS.ARM) else 0.0,
        "leg_w": width(leg_rows, FS.LEG) / 2 if width(leg_rows, FS.LEG) else 0.0,
        "has_legs": r["crotch"] < r["bottom"], "aspect": nx / H,
    }

    def zone(r_a, r_b, c_a, c_b, sel=None):
        ra, rb = int(r["top"] + r_a * (r["bottom"] - r["top"])), int(r["top"] + r_b * (r["bottom"] - r["top"]))
        ca, cb = int(c_a), int(c_b)
        msk = m[ra:rb, ca:cb]
        if sel is not None:
            msk = msk & sel[ra:rb, ca:cb]
        px = img[ra:rb, ca:cb][msk]
        return np.median(px, 0) if len(px) > 5 else None

    hh = meas["head"]
    hw_px = head_w * H
    cols_ = {
        "hair_top": zone(0.0, 0.04, cx - hw_px * 0.2, cx + hw_px * 0.2),
        "skin": zone(hh * 0.55, hh * 0.68, cx - hw_px * 0.12, cx + hw_px * 0.12),
        "beard": zone(hh * 0.82, hh * 0.95, cx - hw_px * 0.15, cx + hw_px * 0.15),
        "top": zone(hh + 0.06, hh + 0.2, cx - meas["body_w"] * H * 0.25, cx + meas["body_w"] * H * 0.25),
        "bottom_up": zone(1 - meas["legs"] + 0.03, 1 - meas["legs"] * 0.6, 0, nx, part == FS.LEG)
        if meas["has_legs"] else zone(0.72, 0.85, cx - 10, cx + 10),
        "bottom_low": zone(1 - meas["legs"] * 0.45, 0.93, 0, nx, part == FS.LEG) if meas["has_legs"] else None,
        "shoes": zone(0.95, 1.0, 0, nx),
        # avambracci: i pixel più ESTERNI della sagoma a quell'altezza (sempre
        # braccia, anche quando nell'immagine toccano il busto)
        "arm_low": _outer(img, m, int(r["top"] + (hh + 0.18) * (r["bottom"] - r["top"])),
                          int(r["top"] + (hh + 0.28) * (r["bottom"] - r["top"]))),
        "hair_side": zone(hh * 0.5, hh * 0.95, 0, nx, part == FS.HAIR),
    }
    return img, m, part, r, meas, cols_


def _outer(img, m, r_a, r_b, k=3):
    px = []
    for r in range(max(0, r_a), min(m.shape[0], r_b)):
        c = np.flatnonzero(m[r])
        if len(c) > 4 * k:
            px += list(img[r, c[:k]]) + list(img[r, c[-k:]])
    return np.median(np.array(px), 0) if len(px) > 5 else None


def _close(a, b, de=22.0) -> bool:
    if a is None or b is None:
        return False
    # luminosità piena: con quella "pesata poco" (pensata per le ombre delle
    # foto) capelli castani e pelle risultavano uguali
    tok = P._TUNE.set({**(P._TUNE.get() or {}), "L_WEIGHT": 1.0})
    try:
        la, lb = P._lab(np.asarray(a, np.float32)), P._lab(np.asarray(b, np.float32))
    finally:
        P._TUNE.reset(tok)
    return float(np.sqrt(((la - lb) ** 2).sum())) < de


def auto_choices(p: dict, meas: dict, c: dict) -> Dict[str, str]:
    """Le scelte «Dalla foto»: quello che dice l'immagine."""
    out = {}
    has_hair = c["hair_top"] is not None and not _close(c["hair_top"], c["skin"])
    hair = p.get("capelli", "auto")
    if hair == "auto":
        if not has_hair:
            hair = "calvo"
        elif c["hair_side"] is not None:
            hair = "lunghi"
        else:
            hair = "corti"
    out["capelli"] = hair
    beard = p.get("barba", "auto")
    if beard == "auto":
        beard = "corta" if (c["beard"] is not None and not _close(c["beard"], c["skin"], 30)) else "no"
    out["barba"] = beard
    gl = p.get("occhiali", "auto")
    out["occhiali"] = "no" if gl == "auto" else gl          # dalla foto non si vedono bene: si dicono al passo 2
    bottom = p.get("sotto", "auto")
    if bottom == "auto":
        if not meas["has_legs"] and p.get("chi") in ("donna", "ragazza", "bambina"):
            bottom = "vestito" if _close(c["bottom_up"], c["top"]) else "gonna"
        elif not meas["has_legs"]:
            bottom = "pantaloni"          # gambe unite nell'immagine (ritaglio piccolo)
        elif _close(c["bottom_low"], c["skin"]) and _close(c["bottom_up"], c["skin"]):
            # gambe nude: sotto la maglia lunga c'è un vestito (o i pantaloncini)
            bottom = "vestito" if p.get("chi") in ("donna", "ragazza", "bambina") else "pantaloncini"
        elif _close(c["bottom_low"], c["skin"]) and not _close(c["bottom_up"], c["skin"]):
            bottom = "pantaloncini"
        else:
            bottom = "pantaloni"
    out["sotto"] = bottom
    sl = p.get("maniche", "auto")
    if sl == "auto":
        sl = "corte" if _close(c["arm_low"], c["skin"]) else "lunghe"
    out["maniche"] = sl
    return out


def part_palette(want: dict, k: int, fixed=None):
    """Colori delle parti -> k colori (unendo per primi i più vicini e meno
    importanti, alla Ward) e colore di ogni parte. fixed: colori scelti
    dall'utente (ogni parte al più vicino)."""
    items = [(n, np.asarray(c, np.float32), w) for n, (c, w) in want.items() if c is not None]
    if fixed is not None:
        pal = np.asarray(fixed, np.float32)
        return pal, {n: int(P.nearest(c[None], pal)[0]) for n, c, _w in items}
    groups = [([n], c, w) for n, c, w in items]
    while len(groups) > max(1, k):
        best = None
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                d = float(((P._lab(groups[i][1]) - P._lab(groups[j][1])) ** 2).sum())
                cost = d * groups[i][2] * groups[j][2] / (groups[i][2] + groups[j][2])
                if best is None or cost < best[0]:
                    best = (cost, i, j)
        _c, i, j = best
        gi, gj = groups[i], groups[j]
        # resta il colore della parte più importante (niente medie fangose)
        col = gi[1] if gi[2] >= gj[2] else gj[1]
        groups[i] = (gi[0] + gj[0], col, gi[2] + gj[2])
        groups.pop(j)
    pal = np.array([g[1] for g in groups], np.float32)
    C = {n: idx for idx, g in enumerate(groups) for n in g[0]}
    while len(pal) < k:
        pal = np.vstack([pal, pal[-1:]])
    return pal, C


# ------------------------------------------------------------ il pupazzetto
def build(p: dict, colors: List[str], preview: bool):
    import manifold3d as m3
    from .ideas3d import _img, _model
    ctx = _Ctx(0)
    img, m, part, rinfo, meas, zc = measure(_img(p))
    ch = auto_choices(p, meas, zc)
    H = float(p["height"])
    step = STEP_PREVIEW if preview else STEP_FINAL

    # proporzioni (frazioni dell'altezza) con limiti da pupazzetto
    head_h = float(np.clip(meas["head"], 0.33, 0.5)) * H
    legs_h = float(np.clip(meas["legs"] if meas["has_legs"] else 0.3, 0.18, 0.36)) * H
    shoe_h = 0.045 * H
    body_h = H - head_h - legs_h
    hw = float(np.clip(meas["head_w"], 0.28, 0.5)) * H
    tw = float(np.clip(meas["body_w"] or 0.27, 0.18, 0.4)) * H
    arm_r = float(np.clip(meas["arm_w"] or 0.035, 0.025, 0.055)) * H
    leg_r = float(np.clip(meas["leg_w"] or 0.045, 0.03, 0.07)) * H
    kd = FS.HEAD_K.get(str(p.get("testa") or "normale"), 0.88)
    n_head = HEAD_N.get(str(p.get("forma_testa") or "normale"), 2.6)
    body_k = FS.BODY_K.get(str(p.get("corpo") or "normale"), 0.62)

    z_shoe = shoe_h
    z_crotch = shoe_h + legs_h
    z_neck = z_crotch + body_h
    a, c_ = hw / 2, head_h / 2 * 1.02
    b = a * kd
    hz = z_neck + head_h / 2
    td = tw * body_k * 0.9
    W = max(hw, tw + 4 * arm_r) / 2 + 6
    D = max(b, td / 2 + 2, leg_r * 2.2) + 6
    g = Grid((-W, -D - 4, 0.0), (W, D + 4, H + 4), step)

    # ---- colori: quelli delle PARTI (pelle, capelli, maglia...), uniti fino
    # al numero di filamenti cominciando dai meno importanti (con la tavolozza
    # dell'immagine intera i capelli castani della donna diventavano grigi)
    ncol = 1 if p.get("_one_color") else int(p["ncolors"])
    auto = p.get("palette", "foto") == "foto"
    want = {"skin": (zc["skin"], 3.0), "top": (zc["top"], 3.0), "bottom": (zc["bottom_up"], 2.0),
            "hair": (zc["hair_top"] if ch["capelli"] != "calvo" else None, 2.0),
            "shoes": (zc["shoes"], 1.0),
            "beard": (zc["beard"] if ch["barba"] != "no" else None, 1.0)}
    pal, C = part_palette(want, ncol, None if auto else cutout.parse_hex(colors[:ncol]).astype(np.float32))
    # occhi e occhiali: il colore più scuro fra quelli scelti (un colore tutto
    # loro faceva sparire il grigio dei capelli)
    C["eyes"] = int(np.argmin(pal @ np.array([0.299, 0.587, 0.114], np.float32)))
    if ch["capelli"] == "calvo":
        C["hair"] = C["skin"]
    if C.get("beard") is None:
        C["beard"] = C["hair"] if ch["capelli"] != "calvo" else C["eyes"]

    comps: List[Tuple[np.ndarray, int]] = []      # (campo, colore) dal meno al più importante

    def add(f, col):
        comps.append((f, col))

    # ---- gambe, scarpe, sotto
    lx = max(leg_r * 1.05, tw * 0.22)
    for s in (-1, 1):
        x = s * lx
        if ch["sotto"] == "pantaloncini":
            zk = z_shoe + legs_h * 0.55
            add(capsule(g, (x, 0, z_shoe), (x, 0, zk), leg_r * 0.92), C["skin"])
            add(capsule(g, (x, 0, zk), (x, 0, z_crotch + leg_r * 0.5), leg_r), C["bottom"])
        elif ch["sotto"] in ("gonna", "vestito"):
            add(capsule(g, (x, 0, z_shoe), (x, 0, z_crotch + leg_r * 0.5), leg_r * 0.85), C["skin"])
        else:
            add(capsule(g, (x, 0, z_shoe), (x, 0, z_crotch + leg_r * 0.5), leg_r), C["bottom"])
        add(rbox(g, (x, -leg_r * 0.35, z_shoe * 0.55), (leg_r * 1.15, leg_r * 1.6, z_shoe * 0.55 + 0.6),
                 min(leg_r * 0.6, z_shoe * 0.5)), C["shoes"])
    # ---- busto
    add(rbox(g, (0, 0, (z_crotch + z_neck) / 2), (tw / 2, td / 2, body_h / 2), min(tw, td) * 0.35), C["top"])
    if ch["sotto"] in ("gonna", "vestito"):
        z0, z1 = z_crotch - legs_h * 0.45, z_crotch + body_h * 0.25
        t = np.clip((z1 - g.z) / max(1e-6, z1 - z0), 0, 1)
        rr = tw / 2 * (1.0 + 0.45 * t)
        skirt = np.minimum(rr - np.sqrt(g.x ** 2 + (g.y / 0.75) ** 2), np.minimum(g.z - z0, z1 - g.z))
        add(skirt.astype(np.float32), C["top"] if ch["sotto"] == "vestito" else C["bottom"])
    else:
        # cintura dei pantaloni: la parte bassa del busto col colore di sotto
        add(cut(rbox(g, (0, 0, (z_crotch + z_neck) / 2), (tw / 2 + 0.3, td / 2 + 0.3, body_h / 2),
                     min(tw, td) * 0.35), z_crotch + body_h * 0.12 - g.z), C["bottom"])
    add(capsule(g, (0, 0, z_neck - 2), (0, 0, z_neck + head_h * 0.15), tw * 0.17), C["skin"])
    # ---- braccia e mani (un po' aperte, come nell'immagine)
    for s in (-1, 1):
        sh = (s * (tw / 2 + arm_r * 0.3), 0, z_neck - arm_r * 1.4)
        hd = (s * (tw / 2 + arm_r * 1.3), -arm_r * 0.2, z_crotch + body_h * 0.08)
        el = (sh[0] + 0.45 * (hd[0] - sh[0]), 0, sh[2] + 0.45 * (hd[2] - sh[2]))
        add(capsule(g, sh, el, arm_r), C["top"])
        add(capsule(g, el, hd, arm_r * 0.95), C["top"] if ch["maniche"] == "lunghe" else C["skin"])
        add(ellipsoid(g, (hd[0], hd[1], hd[2] - arm_r * 0.6), (arm_r * 1.15, arm_r * 1.0, arm_r * 1.35)), C["skin"])
    # ---- testa
    hc = (0.0, 0.0, hz)
    add(ellipsoid(g, hc, (a, b, c_), n_head), C["skin"])
    for s in (-1, 1):
        add(ellipsoid(g, (s * a * 0.97, b * 0.05, hz - c_ * 0.05), (a * 0.13, b * 0.2, c_ * 0.2)), C["skin"])

    def face_y(x, z):
        """y della superficie davanti della testa in (x, z) (verso -y)."""
        v = 1 - abs(x / a) ** n_head - abs((z - hz) / c_) ** n_head
        return -b * max(v, 0.05) ** (1.0 / n_head)

    add(ellipsoid(g, (0, face_y(0, hz - c_ * 0.18) + 0.5, hz - c_ * 0.18), (a * 0.09, b * 0.12, c_ * 0.08)), C["skin"])
    ex, ez, er = a * 0.36, hz - c_ * 0.06, a * 0.165
    for s in (-1, 1):
        y = face_y(s * ex, ez)
        add(cut(ellipsoid(g, (s * ex, y, ez), (er, 1.2, er * 1.15)), g.y - (y - 0.45)), C["eyes"])
        # sopracciglia
        zb = ez + er * 1.15 + c_ * 0.09
        yb = face_y(s * ex, zb)
        add(rbox(g, (s * ex, yb + 0.15, zb), (er * 0.95, 0.8, max(0.45, c_ * 0.022)), 0.4),
            C["hair"] if ch["capelli"] != "calvo" else C["beard"])
    # ---- barba
    if ch["barba"] in ("corta", "lunga"):
        bf = cut(ellipsoid(g, hc, (a * 1.04, b * 1.06, c_ * 1.03), n_head), (hz - c_ * 0.3) - g.z)
        bf = cut(bf, -(g.y - b * 0.25))
        # bocca libera (si vede la pelle)
        zm = hz - c_ * 0.5
        bf = cut(bf, -ellipsoid(g, (0, face_y(0, zm), zm), (a * 0.24, b * 0.3, c_ * 0.06)))
        if ch["barba"] == "lunga":
            bf = np.maximum(bf, ellipsoid(g, (0, -b * 0.55, hz - c_ * 0.95), (a * 0.55, b * 0.45, c_ * 0.4)))
        add(bf, C["beard"])
    elif ch["barba"] == "baffi":
        y = face_y(0, hz - c_ * 0.3)
        add(capsule(g, (-a * 0.22, y + 0.3, hz - c_ * 0.3), (a * 0.22, y + 0.3, hz - c_ * 0.3), c_ * 0.06), C["beard"])
    # ---- capelli
    hs = ch["capelli"]
    if hs != "calvo":
        shell = ellipsoid(g, hc, (a * 1.07, b * 1.08, c_ * 1.07), n_head)
        if hs == "ricci":
            shell = ellipsoid(g, hc, (a * 1.12, b * 1.12, c_ * 1.1), n_head)
        top = cut(shell, g.z - (hz + c_ * 0.42))
        back_lo = {"corti": 0.3, "medi": -0.1, "lunghi": -0.1, "coda": 0.1, "raccolti": 0.1, "ricci": 0.0}[hs]
        back = cut(cut(shell, g.y - (-b * 0.15)), g.z - (hz - c_ * back_lo))
        # frangia/lati: davanti fino alla fronte, sui lati fino alle tempie
        sides = cut(cut(shell, g.z - (hz + c_ * 0.05)), np.abs(g.x) - a * 0.72)
        hair = np.maximum(np.maximum(top, back), sides)
        if hs in ("medi", "lunghi"):
            z_end = hz - c_ * (0.75 if hs == "medi" else 1.0) - (0 if hs == "medi" else body_h * 0.35)
            curtain = rbox(g, (0, b * 0.45, (hz + z_end) / 2), (a * 1.02, b * 0.62, (hz - z_end) / 2), a * 0.3)
            locks = np.maximum(
                rbox(g, (-a * 0.9, b * 0.1, (hz + z_end) / 2), (a * 0.2, b * 0.75, (hz - z_end) / 2), a * 0.15),
                rbox(g, (a * 0.9, b * 0.1, (hz + z_end) / 2), (a * 0.2, b * 0.75, (hz - z_end) / 2), a * 0.15))
            hair = np.maximum(hair, np.maximum(curtain, locks))
        elif hs == "coda":
            hair = np.maximum(hair, capsule(g, (0, b * 0.95, hz + c_ * 0.15), (0, b * 1.25, hz - c_ * 0.85), a * 0.24))
        elif hs == "raccolti":
            hair = np.maximum(hair, ellipsoid(g, (0, b * 0.55, hz + c_ * 0.85), (a * 0.36, a * 0.36, a * 0.32)))
        elif hs == "ricci":
            rng = np.random.default_rng(1)
            for _ in range(36):
                th, ph = rng.uniform(0, 2 * np.pi), rng.uniform(-0.2, 1.1)
                px_, py_ = a * 1.08 * np.cos(ph) * np.cos(th), b * 1.08 * np.cos(ph) * np.sin(th)
                pz_ = hz + c_ * 1.05 * np.sin(ph)
                if py_ < -b * 0.2 and pz_ < hz + c_ * 0.45:
                    continue                                  # il viso resta libero
                hair = np.maximum(hair, ellipsoid(g, (px_, py_, pz_), (a * 0.2,) * 3))
        add(hair, C["hair"])
    # ---- occhiali (davanti agli occhi, appoggiati al viso)
    if ch["occhiali"] == "si":
        R, rt = er * 1.55, max(0.6, a * 0.035)
        gl = None
        for s in (-1, 1):
            y = face_y(s * ex, ez) - 0.6
            rg = ring(g, (s * ex, y, ez), R, rt)
            arm = capsule(g, (s * (ex + R), y, ez), (s * a * 0.98, b * 0.1, ez + c_ * 0.05), rt * 0.9)
            gl = np.maximum(rg, arm) if gl is None else np.maximum(gl, np.maximum(rg, arm))
        yb = face_y(0, ez) - 0.6
        gl = np.maximum(gl, capsule(g, (-(ex - R), yb, ez + R * 0.2), (ex - R, yb, ez + R * 0.2), rt))
        add(gl, C["eyes"])

    # ---- unione e colori
    f = comps[0][0].copy()
    for fc, _c in comps[1:]:
        np.maximum(f, fc, out=f)
    lab3 = np.full(g.shape, comps[0][1], np.int16)
    for fc, col in comps:
        lab3[fc > -0.4] = col                 # la parte più importante (aggiunta dopo) vince
    del comps
    box = (g.lo, step, g.shape)
    solid = P._level_set(f, out=-2.0, box=box)
    parts_s = solid.decompose()
    if not parts_s:
        raise ValueError("Non riesco a costruire il pupazzetto con queste scelte.")
    solid = max(parts_s, key=lambda q: q.volume())
    pieces, base_c = FS.color_pieces(solid, f, lab3, box, len(pal), line=C["eyes"], step=step)

    # colori proposti: il colore medio dell'immagine per ogni colore della tavolozza
    cols_out = list(colors)
    if auto and ncol > 1:
        cols_out = cutout.hex_colors(P.snap_filaments(pal)) + list(colors[ncol:])

    lift = 2.0 - 0.3 if p.get("base") == "basetta" else 0.0
    bb = solid.bounding_box()
    # alta esattamente quanto chiesto (capelli e coda sporgono sopra la testa)
    ks = H / max(1e-6, bb[5] - bb[2])

    def place(q):
        q = q.translate((-(bb[0] + bb[3]) / 2, -(bb[1] + bb[4]) / 2, -bb[2])).scale((ks, ks, ks))
        return q.translate((0, 0, lift)) if lift else q

    out: List[Part] = []
    for col, q in pieces:
        q = place(q)
        if not q.is_empty():
            out.append(Part(f"Colore {col + 1}", col, P._mesh(q)))
    if p.get("base") == "basetta":
        bq = place(solid).bounding_box()
        rad = max(bq[3] - bq[0], bq[4] - bq[1]) / 2 + 3
        disc = m3.Manifold.cylinder(2.0, rad, rad, 96)
        disc = disc - m3.Manifold.batch_boolean([place(q) for _c, q in pieces], m3.OpType.Add)
        out.append(Part("Basetta", base_c, P._mesh(disc)))
    names = {"capelli": "capelli", "barba": "barba", "occhiali": "occhiali", "sotto": "sotto", "maniche": "maniche"}
    chosen = ", ".join(f"{names[k]} {v}" for k, v in ch.items())
    ctx.notes.append(f"Pupazzetto a kit: {chosen}. Ogni scelta si cambia in «Forma e misure».")
    ctx.notes.append("Si stampa con i supporti attivi (li accendo io) e strati da 0,12-0,16 mm.")
    process_set = {"enable_support": "1"}
    if ncol > 1:
        process_set["support_filament"] = str(base_c + 1)
        process_set["support_interface_filament"] = str(base_c + 1)
    return _model(out, cols_out, [l for l, _c in P.DEFAULT_COLORS], ctx.notes,
                  image_png=FS._parts_png(img, m, part, tint=False), process_set=process_set,
                  auto_colors=auto and ncol > 1, sizes={"kit": 1.0})
