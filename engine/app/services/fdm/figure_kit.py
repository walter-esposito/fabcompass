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

from typing import Dict, List, Optional, Tuple

from pathlib import Path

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
# capelli dai modelli di vinish.dev (CC BY 4.0, scripts/import_vinish_hair.py)
HAIR_DIR = Path(__file__).resolve().parent / "hair"
MODEL_HAIR = ("side-part", "short-crop", "buzz-cut", "spiky", "mohawk", "bob-cut", "wavy-shoulder",
              "long-straight", "ponytail", "top-bun", "double-braids", "curly-afro")
# occhiali e cappelli di vinish.dev (CC BY 4.0, scripts/import_vinish_accessories.py)
GLASSES_DIR = Path(__file__).resolve().parent / "glasses"
HATS_DIR = Path(__file__).resolve().parent / "hats"
MODEL_GLASSES = ("round-wire-glasses", "browline-glasses", "half-moon-reading-glasses", "square-sunglasses",
                 "aviator-sunglasses", "cat-eye-sunglasses", "heart-sunglasses", "sport-wrap-sunglasses")
HATS = ("no", "baseball-cap", "beanie", "beret", "bucket-hat", "flat-cap", "fedora", "bowler-hat", "cowboy-hat",
        "straw-sun-hat", "top-hat", "chef-hat", "witch-hat")
HAT_LIFT = 0.028                     # metri del manichino
# vestiti e scarpe di vinish.dev (CC BY 4.0, scripts/import_vinish_clothes.py):
# nuvole di punti in metri, Y in alto, davanti +Z
CLOTHES_DIR = Path(__file__).resolve().parent / "clothes"


def clothes_index() -> dict:
    try:
        import json as _json
        return _json.loads((CLOTHES_DIR / "INDEX.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_MCOL: dict = {}


def model_colors(name: str, k: int):
    """Colori di un capo dei modelli (texture e materiali, salvati punto per
    punto): fino a k gruppi (k-means in Lab), dal più esteso; i gruppi sotto
    il 4% dei punti si uniscono al più vicino. -> (colori RGB (n, 3),
    gruppo di ogni punto). Senza colori nel file: un solo grigio."""
    key = (name, k)
    if key in _MCOL:
        return _MCOL[key]
    d = np.load(CLOTHES_DIR / f"{name}.npz")
    n = len(d["p"])
    if "c" not in d.files:
        res = (np.array([[128, 128, 128]], np.float32), np.zeros(n, np.int8),
               P._lab(np.array([[128, 128, 128]], np.float32)))
        _MCOL[key] = res
        return res
    from scipy.cluster.vq import kmeans2
    c = d["c"].astype(np.float32)
    lab = P._lab(c)
    sub = lab[:: max(1, n // 30000)]
    # tanti gruppi, poi i k più DIVERSI fra loro (non i più grandi): prima
    # uscivano due bianchi quasi uguali e la cravatta rossa spariva
    cent, _ = kmeans2(sub, 10, minit="++", seed=1)

    def near(cn):
        return np.argmin(((lab[:, None, :] - cn[None]) ** 2).sum(-1), axis=1)

    share = np.bincount(near(cent), minlength=len(cent)) / n
    cand = [i for i in range(len(cent)) if share[i] >= 0.003]
    chosen = [max(cand, key=lambda i: share[i])]
    while len(chosen) < k:
        best, bs = None, 0.0
        for i in cand:
            if i in chosen:
                continue
            dmin = min(float(np.sqrt(((cent[i] - cent[j]) ** 2).sum())) for j in chosen)
            if dmin < 10:
                continue
            sc = np.sqrt(share[i]) * min(dmin, 50) / 50
            if sc > bs:
                best, bs = i, sc
        if best is None:
            break
        chosen.append(best)
    cent = cent[chosen]
    lb = near(cent)
    cnt = np.bincount(lb, minlength=len(cent))
    order = np.argsort(-cnt)
    remap = np.empty(len(order), int)
    remap[order] = np.arange(len(order))
    lb = remap[lb].astype(np.int8)
    rgb = np.array([c[lb == j].mean(0) for j in range(len(order))], np.float32)
    labc = P._lab(rgb)
    # colori quasi uguali (ombre della trama a maglia del cardigan) in uno
    # solo: stampati finivano su due filamenti diversi, a macchie (2026-12-03)
    kept = [0]
    for j in range(1, len(rgb)):
        if min(float(np.sqrt(((labc[j] - labc[i]) ** 2).sum())) for i in kept) >= 14:
            kept.append(j)
    if len(kept) < len(rgb):
        to = np.array([kept[int(np.argmin([((labc[j] - labc[i]) ** 2).sum() for i in kept]))]
                       for j in range(len(rgb))])
        newi = {k_: n_ for n_, k_ in enumerate(kept)}
        lb = np.array([newi[int(t_)] for t_ in to])[lb].astype(np.int8)
        rgb = np.array([c[lb == j].mean(0) for j in range(len(kept))], np.float32)
        labc = P._lab(rgb)
    # i colori dei materiali sono "sotto la luce": nella miniatura (e sul
    # pupazzetto stampato) si vedono più chiari e vivi
    lin = (rgb / 255.0) ** 2.2 * 1.45
    rgb = np.clip(255.0 * lin ** (1 / 2.2), 0, 255)
    grey = rgb.mean(1, keepdims=True)
    rgb = np.clip(grey + (rgb - grey) * 1.25, 0, 255).astype(np.float32)
    _MCOL[key] = (rgb, lb, labc)
    return _MCOL[key]


def sleeve_cut(X: np.ndarray, hreal: np.ndarray) -> np.ndarray:
    """Punti del busto (True) e delle maniche (False) di una maglia dei
    modelli (maniche aperte e inclinate verso il basso): a ogni altezza il
    taglio cade nel vuoto fra busto e manica; dove sono attaccate (spalle) a
    25 cm. Col taglio fisso a 23 cm giacche e tute larghe perdevano i fianchi."""
    ax_abs = np.abs(X)
    keep = np.ones_like(X, bool)
    for h0 in np.arange(0.6, 1.7, 0.02):
        sel = (hreal >= h0) & (hreal < h0 + 0.02)
        if sel.sum() < 20:
            continue
        v = np.sort(ax_abs[sel])
        gaps = np.diff(v)
        gaps[v[:-1] < 0.15] = 0
        k = int(gaps.argmax())
        if gaps[k] > 0.015:
            cut_x = (v[k] + v[k + 1]) / 2
        elif h0 >= 1.0:
            cut_x = 0.25
        else:
            continue
        keep &= ~(sel & (ax_abs > cut_x))
    return keep


SLEEVE_PIVOT = (0.19, 1.38)       # attaccatura della manica (m: in fuori, altezza)
ARM_REAL = 0.56                   # dall'attaccatura al polso


# cordino in vita: quello del modello sul pupazzetto era una macchia bianca;
# lo tolgo e ne disegno due uguali che pendono dall'elastico (2026-12-03)
WAIST_CORDS = {"jogger-sweatpants"}

# maglie a righe: nel modello le righe sono colori dei punti e sul pupazzetto
# venivano macchie (righe più sottili di quanto si stampa); le rifaccio a
# fasce orizzontali dritte, non più sottili di 1,6 mm (2026-12-03)
STRIPES = {"striped-long-sleeve-tee", "rugby-shirt"}
STRIPE_MIN_MM = 1.6
# righine verticali (abito chemisier): nel modello sono più sottili di quanto
# si stampa e venivano macchie; le rifaccio dritte -> (passo, larghezza) mm
VSTRIPES = {"shirt-dress": (3.2, 1.3)}
# camicie e polo: colletto, abbottonatura e bottoni disegnati (nel modello
# non si vedevano) -> numero di bottoni
SHIRT_FRONT = {"dress-shirt": 6, "flannel-shirt": 6, "shirt-dress": 5, "polo-shirt": 2}

SLEEVE_BODY = 0.8     # maniche: frazione della scala del busto del capo vero


def sleeve_frame(xr, hr):
    """Asse di una manica (verso il polsino) dall'attaccatura: lunghezza
    lungo l'asse e scostamento di lato di ogni punto."""
    v = np.column_stack([xr - SLEEVE_PIVOT[0], hr - SLEEVE_PIVOT[1]])
    dist = np.hypot(v[:, 0], v[:, 1])
    d = v[dist >= np.quantile(dist, 0.9)].mean(0)
    d = d / max(float(np.linalg.norm(d)), 1e-9)
    return v @ d, v @ np.array([-d[1], d[0]])


def skirt_flare(name: str) -> float:
    """Abiti: quanto la gonna, all'altezza delle mani, è più larga del petto
    (1 = dritta). Con le gonne a ruota le braccia finivano dentro."""
    info = clothes_index().get(name)
    if not info or info["kind"] != "dress":
        return 1.0
    pts = np.load(CLOTHES_DIR / f"{name}.npz")["p"].astype(np.float64)
    X, Y = pts[:, 0], pts[:, 1]
    hreal = Y + (1.44 - info.get("sh", info["top"] - 0.06))
    keep = sleeve_cut(X, hreal)
    ch_ = keep & (hreal > 1.2) & (hreal < 1.38) & (np.abs(X) < 0.23)
    hm_ = keep & (hreal > 0.72) & (hreal < 0.9)
    if ch_.sum() < 50 or hm_.sum() < 50:
        return 1.0
    return float(np.abs(X[hm_]).max() / np.abs(X[ch_]).max())


def model_sleeves(name: str) -> str:
    """«lunghe», «corte» o «no»: quanto del braccio coprono le maniche."""
    info = clothes_index().get(name)
    if not info or info["kind"] == "bottom" or info["kind"] == "shoes":
        return "no"
    pts = np.load(CLOTHES_DIR / f"{name}.npz")["p"].astype(np.float64)
    X, Y = pts[:, 0], pts[:, 1]
    hreal = Y + (1.44 - info.get("sh", info["top"] - 0.06))
    m = ~sleeve_cut(X, hreal) & (hreal > 0.6) & (X > 0)
    if m.sum() < 200:
        return "no"
    t, _n = sleeve_frame(X[m], hreal[m])
    frac = float(np.quantile(t, 0.99)) / ARM_REAL
    return "lunghe" if frac > 0.7 else "corte"


# altezze di un corpo adulto (m da terra) e le stesse sul pupazzetto
REAL_H = (0.0, 0.08, 0.80, 1.00, 1.44, 1.52)
# testa del manichino dei modelli (metri): mezza larghezza, in alto, in basso, mezza profondità
MANNEQUIN = (0.077, 0.118, 0.10, 0.104)
HAIR = ("auto", "rasati", "corti", "ciuffo", "medi", "spettinati", "caschetto", "mossi", "lunghi", "asimmetrico", "coda",
        "raccolti", "ricci", "calvo") + tuple("v_" + n for n in MODEL_HAIR)
BEARD = ("auto", "no", "corta", "lunga", "pizzetto", "baffi")
GLASSES = ("auto", "no", "si", "tondi", "grandi", "ovali", "gatto", "aviatore", "clubmaster") + tuple(
    "m_" + n for n in ("round-wire-glasses", "browline-glasses", "half-moon-reading-glasses", "square-sunglasses",
                       "aviator-sunglasses", "cat-eye-sunglasses", "heart-sunglasses", "sport-wrap-sunglasses"))
# parti del viso e della maglia (2026-12-02): non si leggono bene dalla foto,
# di serie la prima; si scelgono dalle miniature
EYES = ("tondi", "grandi", "sorridenti")
BROWS = ("arco", "dritte", "sottili", "folte")
MOUTH = ("sorriso", "neutra", "aperta")
NOSE = ("normale", "piccolo", "grande", "dritto", "patata", "insu", "punta")
EARS = ("normali", "piccole", "grandi", "sventola", "punta", "attaccate")
CHEEKS = ("media", "alta", "bassa")          # quanto sale la barba sulle guance
NECK = ("auto", "girocollo", "alto", "v", "camicia")
PART_LABELS = {"skin": "Pelle", "hair": "Capelli", "brows": "Sopracciglia", "beard": "Barba",
               "eyes": "Occhi e bocca", "glasses": "Occhiali", "top": "Maglia", "sleeve": "Maniche",
               "bottom": "Pantaloni o gonna", "shoes": "Scarpe", "base": "Basetta", "hat": "Cappello",
               # capi dei modelli: i loro altri colori (quadri, righe, suole...)
               "top2": "Maglia, 2° colore", "top3": "Maglia, 3° colore", "top4": "Maglia, 4° colore",
               "bottom2": "Pantaloni o gonna, 2° colore",
               "shoes2": "Scarpe, 2° colore", "shoes3": "Scarpe, 3° colore"}
# capi dei modelli: parte, campo, quanti colori, peso di ogni colore
# (pesi alti: il motivo del capo resta, si uniscono prima i colori del corpo,
# 2026-12-03 richiesta dell'utente)
MODEL_ROLES = (("top", "maglia_m", 4, (3.5, 2.8, 2.2, 1.8)), ("bottom", "sotto_m", 2, (2.5, 1.8)),
               ("shoes", "scarpe_m", 3, (2.0, 1.6, 1.2)))
FACE_OPTS = {"guance": CHEEKS, "occhi": EYES, "sopracciglia": BROWS, "bocca": MOUTH, "naso": NOSE, "orecchie": EARS}
BOTTOM = ("auto", "pantaloni", "pantaloncini", "gonna", "vestito")
SLEEVES = ("auto", "lunghe", "corte")
HEAD_N = {"tonda": 2.0, "normale": 2.6, "squadrata": 3.4}     # quanto è "squadrata" la testa


def _hat_box(hat: str):
    """Ingombro del cappello in coordinate del manichino: (x, y in alto, z)."""
    if not hat or hat == "no":
        return None
    try:
        v = np.load(HATS_DIR / f"{hat}.npz")["v"].astype(np.float32)
    except OSError:
        return None
    return float(np.abs(v[:, 0]).max()), float(v[:, 1].max()), float(np.abs(v[:, 2]).max())


def _hair_top(hs: str, a: float, c_: float) -> float:
    """Spazio sopra la testa per i capelli (mm): l'afro dei modelli è alto
    quasi metà testa e con lo spazio fisso usciva tagliato piatto."""
    if hs == "ricci":
        return a * 0.75
    if hs.startswith("v_"):
        try:
            y_max = float(np.load(HAIR_DIR / f"{hs[2:]}.npz")["v"][:, 1].max())
        except OSError:
            return a * 1.1
        return max(a * 0.3, c_ * (y_max / MANNEQUIN[1] - 1.0) + 3.0)
    return a * 0.3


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


def cone(g, a, b, ra, rb):
    """Capsula che si stringe (braccio dalla spalla al polso)."""
    a, b = np.asarray(a, np.float32), np.asarray(b, np.float32)
    ab = b - a
    t = ((g.x - a[0]) * ab[0] + (g.y - a[1]) * ab[1] + (g.z - a[2]) * ab[2]) / max(1e-6, float(ab @ ab))
    t = np.clip(t, 0, 1)
    d = np.sqrt((g.x - a[0] - t * ab[0]) ** 2 + (g.y - a[1] - t * ab[1]) ** 2 + (g.z - a[2] - t * ab[2]) ** 2)
    return (ra + (rb - ra) * t - d).astype(np.float32)


def frame(g, c, rx, rz, w, depth, n=3.0):
    """Montatura degli occhiali: anello rettangolare arrotondato nel piano
    x-z, spesso w (nel piano) e profondo depth (lungo y)."""
    q = (np.abs((g.x - c[0]) / rx) ** n + np.abs((g.z - c[2]) / rz) ** n) ** (1.0 / n)
    ring2d = w / 2 - np.abs(q - 1.0) * min(rx, rz)
    return np.minimum(ring2d, depth / 2 - np.abs(g.y - c[1])).astype(np.float32)


def lens_frame(g, c, rx, rz, w, depth, n=3.0, s=1, taper=0.0, top_k=0.0, wing=0.0):
    """Montatura di una lente con le varianti delle forme degli occhiali:
    taper = più larga in alto (aviatore), top_k = bordo di sopra più spesso
    (clubmaster), wing = angolo esterno in alto tirato su (a gatto).
    s = lato (1 destra, -1 sinistra): «esterno» è verso l'orecchio."""
    dx = (g.x - c[0]) * s
    dz = g.z - c[2]
    if wing:
        out_ = np.clip(dx / rx, 0, 1) ** 2
        dz = dz - wing * rz * out_ * np.where(dz > 0, 1.0, 0.3)
    xs = rx * (1 + taper * np.clip(dz / rz, -1, 1))
    q = (np.abs(dx / xs) ** n + np.abs(dz / rz) ** n) ** (1.0 / n)
    wl = w * (1 + top_k * np.clip(dz / rz * 1.5, 0, 1))
    if top_k:
        wl = np.where(dz < 0, np.maximum(0.8, w * 0.8), wl)
    ring2d = wl / 2 - np.abs(q - 1.0) * min(rx, rz)
    return np.minimum(ring2d, depth / 2 - np.abs(g.y - c[1])).astype(np.float32)


# forme degli occhiali: (larghezza, altezza in raggi dell'occhio, n, extra)
GLASS_SHAPES = {
    "si": (1.6, 1.25, 3.0, {}),                       # rettangolari
    "tondi": (1.42, 1.42, 2.0, {}),
    "grandi": (1.78, 1.5, 2.6, {}),
    "ovali": (1.6, 1.12, 2.0, {}),
    "gatto": (1.6, 1.15, 2.4, {"wing": 0.8}),
    "aviatore": (1.62, 1.38, 2.2, {"taper": 0.2}),
    "clubmaster": (1.6, 1.2, 2.6, {"top_k": 1.0}),
}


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
    shown = FS._crop_png(rgb, mask, (r0, r1, c0, c1))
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

    def zone(r_a, r_b, c_a, c_b, sel=None, mode=False):
        ra, rb = int(r["top"] + r_a * (r["bottom"] - r["top"])), int(r["top"] + r_b * (r["bottom"] - r["top"]))
        ca, cb = max(0, int(c_a)), int(c_b)
        msk = m[ra:rb, ca:cb]
        if sel is not None:
            msk = msk & sel[ra:rb, ca:cb]
        px = img[ra:rb, ca:cb][msk]
        if len(px) <= 5:
            return None
        return _mode_color(px) if mode else np.median(px, 0)

    hh = meas["head"]
    hw_px = head_w * H
    cols_ = {
        "hair_top": zone(0.0, 0.04, cx - hw_px * 0.2, cx + hw_px * 0.2),
        "skin": zone(hh * 0.55, hh * 0.68, cx - hw_px * 0.12, cx + hw_px * 0.12),
        "beard": _dark(img, m, int(r["top"] + hh * 0.78 * (r["bottom"] - r["top"])),
                       int(r["top"] + hh * 0.97 * (r["bottom"] - r["top"])), int(cx - hw_px * 0.35),
                       int(cx + hw_px * 0.35)),
        "top": zone(hh + 0.04, hh + 0.24, cx - meas["body_w"] * H * 0.35, cx + meas["body_w"] * H * 0.35, mode=True),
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
    meas["shown_png"] = shown
    meas["hair_feat"] = hair_features(img, m, r, cols_)
    return img, m, part, r, meas, cols_


def hair_features(img, m, r, cols_) -> Optional[dict]:
    """Com'è la chioma nella foto (2026-12-02). Ogni pixel della testa va al
    colore più vicino fra capelli, pelle, maglia e tratti scuri (le immagini
    disegnate dall'IA hanno ombre e riflessi: con una soglia sul colore i
    capelli si perdevano). Misure in altezze della testa (dalla cima al collo)."""
    skin_c, top_c = cols_.get("skin"), cols_.get("top")
    top, neck, cx = int(r["top"]), int(r["neck"]), int(r["cx"])
    hh = max(1, neck - top)
    z0, z1 = top + max(1, int(hh * 0.02)), top + max(2, int(hh * 0.15))
    zone = img[z0:z1, max(0, cx - hh // 5):cx + hh // 5][m[z0:z1, max(0, cx - hh // 5):cx + hh // 5]]
    hair_c = _mode_color(zone)
    if hair_c is None or skin_c is None or _close(hair_c, skin_c, 25):
        return None
    # niente "tratti scuri": le ciocche lunghe in ombra finivano lì e si perdevano
    cen = np.array([hair_c, skin_c, top_c if top_c is not None else (128, 128, 128)], np.float32)
    r1 = min(m.shape[0], neck + int(hh * 1.6))
    reg = img[top:r1].astype(np.float32)
    from scipy import ndimage
    # senza il bordo della sagoma: è scuro, sembra capelli e li collegava a
    # spalle e braccia
    mk = ndimage.binary_erosion(m[top:r1], iterations=2)
    lab = P.nearest(reg.reshape(-1, 3), cen).reshape(mk.shape)
    hm = (lab == 0) & mk
    sk = (lab == 1) & mk
    from scipy import ndimage
    lbl, n = ndimage.label(hm)
    if n == 0:
        return None
    # la chioma: le parti grandi che toccano la testa (anche le ciocche lunghe
    # dietro le spalle, che nell'immagine si staccano dal resto)
    sizes = ndimage.sum(np.ones_like(lbl), lbl, index=np.arange(1, n + 1))
    keep = np.zeros(n + 1, bool)
    for k in np.unique(lbl[:hh]):
        if k > 0 and sizes[k - 1] > hh * hh * 0.004:
            keep[k] = True
    hm = ndimage.binary_fill_holes(keep[lbl])                  # riflessi e occhiali dentro: pieni
    if hm.sum() < hh * hh * 0.03:
        return None
    face_w = float(max(sk[i].sum() for i in range(hh))) if sk[:hh].any() else hh * 0.6
    cols = np.arange(hm.shape[1])
    outer = np.abs(cols - cx) > face_w * 0.55              # oltre il viso (la barba no)
    # quanto scende: solo la chioma attaccata alla cima della testa (le
    # ombre di spalle e braccia hanno il colore dei capelli scuri)
    l2, n2 = ndimage.label(hm)
    top_ids = [k for k in np.unique(l2[: max(2, hh // 6)]) if k > 0]
    crown = np.isin(l2, top_ids) if top_ids else hm
    rows_out = np.flatnonzero((crown & outer[None, :]).any(1))
    rows_all = np.flatnonzero(crown.any(1))
    if not len(rows_all):
        return None
    bottom = (rows_out[-1] if len(rows_out) else min(rows_all[-1], hh * 0.7)) / hh
    # capelli lunghi dietro le spalle: sotto il mento, ai lati del collo
    # (nell'immagine sono staccati dalla testa e più stretti del viso); i
    # pantaloni partono più in basso e restano fuori
    side_col = (np.abs(cols - cx) > face_w * 0.3) & (np.abs(cols - cx) < face_w * 1.1)
    lo_r, hi_r = int(hh * 1.05), min(hm.shape[0], int(hh * 1.6))
    for k in range(1, n2 + 1):
        comp = l2 == k
        rws = np.flatnonzero(comp.any(1))
        if not len(rws) or rws[0] > hh * 1.3 or comp.sum() < hh * hh * 0.008:
            continue
        low = comp[lo_r:hi_r] & side_col[None, :]
        if low.sum() > hh * hh * 0.004:
            bottom = max(bottom, (lo_r + np.flatnonzero(low.any(1))[-1]) / hh)
    hair_top = rows_all[0]
    strip = sk[:hh, max(0, cx - 3):cx + 4].mean(1)
    skin_c_rows = [i for i in range(hair_top + 2, hh) if strip[i] > 0.6]
    face_top = skin_c_rows[0] if skin_c_rows else hh // 3
    band = hm[face_top:face_top + max(2, hh // 5)]
    half = max(2, int(face_w * 0.35))
    left = float(band[:, max(0, cx - half):cx].mean()) if band.size else 0.0
    right = float(band[:, cx:cx + half].mean()) if band.size else 0.0
    # contorno irregolare (ricci, onde): bordo vero contro bordo levigato
    def edge(b):
        return float((b & ~ndimage.binary_erosion(b)).sum())
    smooth = ndimage.gaussian_filter(hm.astype(np.float32), max(1.0, hh / 30)) > 0.5
    rough = edge(hm) / max(1.0, edge(smooth)) - 1.0
    widths = hm.sum(1)
    top_rows = widths[hair_top:hair_top + max(2, hh // 8)]
    return {
        "bottom": float(bottom),                                  # 1 = al collo
        "width": float(widths.max()) / max(1.0, face_w),
        "top_h": float(face_top - hair_top) / hh,                 # capelli sopra la fronte
        "fringe": (left + right) / 2, "side": right - left,
        "rough": float(rough),
        "bun": float(top_rows.max()) / max(1.0, float(widths.max())) if top_rows.size else 1.0,
    }


def auto_hair(f: Optional[dict], has_hair: bool) -> str:
    """L'acconciatura più vicina alla chioma della foto, fra tutte (anche i
    modelli di vinish.dev). Si usano le misure affidabili sulle immagini
    disegnate: quanto scende, quanto è larga, la frangia. Ricci, chignon e
    trecce dalla foto non si riconoscono bene: si scelgono a mano."""
    if not has_hair:
        return "calvo"
    if f is None:
        return "corti"
    if f["bottom"] >= 1.15:
        return "v_long-straight"
    if f["bottom"] >= 0.85 and f["width"] >= 1.08:
        return "v_bob-cut"
    if f["bottom"] >= 0.85:
        return "spettinati"
    if abs(f["side"]) > 0.2 or f["top_h"] > 0.3:
        return "v_side-part"
    return "v_short-crop"


def _mode_color(px):
    """Il colore che copre più superficie (k-means a 4): su una camicia a
    quadri la mediana mescolava rosso, bianco e azzurro in un grigio."""
    if px is None or len(px) < 10:
        return None
    px = np.asarray(px, np.float32)
    if len(px) > 20000:
        px = px[np.random.default_rng(0).choice(len(px), 20000, replace=False)]
    cen = cutout.palette_of(px, min(4, len(px))).astype(np.float32)
    lab = P.nearest(px, cen)
    j = int(np.bincount(lab, minlength=len(cen)).argmax())
    return np.median(px[lab == j], 0)


def _dark(img, m, r_a, r_b, c_a, c_b):
    """Colore della parte più scura di una zona (barba: la mediana prendeva
    anche la pelle e la bocca, usciva marrone)."""
    msk = m[max(0, r_a):r_b, max(0, c_a):c_b]
    px = img[max(0, r_a):r_b, max(0, c_a):c_b][msk]
    if len(px) < 10:
        return None
    lum = px @ np.array([0.299, 0.587, 0.114], np.float32)
    return np.median(px[lum <= np.percentile(lum, 35)], 0)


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
        hair = auto_hair(meas.get("hair_feat"), has_hair)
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
        # braccia più simili alla pelle che alla maglia = maniche corte (la
        # pelle delle braccia è più chiara del viso: col confronto stretto
        # usciva sempre «lunghe», 2026-12-02)
        al, sk, tp = c["arm_low"], c["skin"], c["top"]
        if al is None or sk is None:
            sl = "lunghe"
        elif tp is None:
            sl = "corte" if _close(al, sk, 40) else "lunghe"
        else:
            def _d(x, y):
                return float(np.sqrt(((P._lab(np.asarray(x, np.float32)) - P._lab(np.asarray(y, np.float32))) ** 2).sum()))
            sl = "corte" if _d(al, sk) < _d(al, tp) else "lunghe"
    out["maniche"] = sl
    for k, opts in FACE_OPTS.items():
        v = p.get(k, opts[0])
        out[k] = v if v in opts else opts[0]
    idx_ = clothes_index()
    for key, kinds in (("maglia_m", ("top", "dress", "suit")), ("sotto_m", ("bottom",)), ("scarpe_m", ("shoes",))):
        v = p.get(key, "no")
        out[key] = v if v in idx_ and idx_[v]["kind"] in kinds else "no"
    if out["maglia_m"] != "no" and idx_[out["maglia_m"]]["kind"] in ("dress", "suit"):
        # abiti e divise hanno già la loro parte sotto: i pantaloni del
        # modello spuntavano sotto il tubino (2026-12-03)
        out["sotto_m"] = "no"
    if out["maglia_m"] != "no":
        # le maniche le decide il capo (la flanella ha le maniche lunghe
        # anche se nella foto erano corte)
        ms = model_sleeves(out["maglia_m"])
        out["maniche"] = "lunghe" if ms == "lunghe" else "corte"
    hat = p.get("cappello", "no")
    out["cappello"] = hat if hat in HATS else "no"
    nk = p.get("collo", "auto")
    out["collo"] = "girocollo" if nk not in NECK or nk == "auto" else nk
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
    arm_r = float(np.clip(0.095 * np.clip(meas["body_w"] or 0.27, 0.18, 0.4), 0.019, 0.034)) * H
    leg_r = float(np.clip(meas["leg_w"] or 0.045, 0.03, 0.07)) * H
    # le due gambe insieme non più larghe del busto (con gambe più larghe
    # del busto maglie e vestiti venivano bucati ai fianchi)
    leg_r = min(leg_r, max(tw * 0.25, 0.03 * H))
    kd = FS.HEAD_K.get(str(p.get("testa") or "normale"), 0.88)
    n_head = HEAD_N.get(str(p.get("forma_testa") or "normale"), 2.6)
    body_k = FS.BODY_K.get(str(p.get("corpo") or "normale"), 0.62)

    z_shoe = shoe_h
    z_crotch = shoe_h + legs_h
    z_neck = z_crotch + body_h
    a, c_ = hw / 2, head_h / 2 * 1.02
    b = a * kd
    # un pezzetto di collo fra la maglia e la testa (col collo alto no:
    # la maglia arriva sotto il mento)
    neck_vis = 0.0 if ch["collo"] == "alto" else max(1.6, 0.035 * H)
    hz = z_neck + head_h / 2 + neck_vis
    td = tw * body_k * 0.9
    W = max(hw, tw + 4 * arm_r) / 2 + 6
    D = max(b, td / 2 + 2, leg_r * 2.2) + 6
    top_room = _hair_top(ch["capelli"], a, c_)
    if ch["capelli"].startswith("v_"):
        # capelli dei modelli larghi (afro): prima uscivano tagliati piatti ai
        # lati, sembravano due buchi (2026-12-03)
        try:
            v_ = np.load(HAIR_DIR / f"{ch['capelli'][2:]}.npz")["v"]
            W = max(W, a * float(np.abs(v_[:, 0]).max()) / MANNEQUIN[0] + 4)
            D = max(D, b * float(np.abs(v_[:, 2]).max()) / MANNEQUIN[3] + 4)
        except OSError:
            pass
    if ch["maglia_m"] != "no":
        W += arm_r * 4.5 * (skirt_flare(ch["maglia_m"]) > 1.2)     # braccia aperte sopra la gonna
    hb = _hat_box(ch["cappello"])
    if hb is not None:
        # cappello: tesa larga e cupola alta (in proporzione alla nostra testa)
        W = max(W, a * hb[0] / MANNEQUIN[0] + 4)
        D = max(D, b * hb[2] / MANNEQUIN[3] + 4)
        top_room = max(top_room, c_ * ((hb[1] + HAT_LIFT) / MANNEQUIN[1] - 1.0) + 4)
    g = Grid((-W, -D - 4, 0.0), (W, D + 4, H + 4 + neck_vis + top_room), step)   # spazio per capelli e ricci

    # ---- colori: quelli delle PARTI (pelle, capelli, maglia...), uniti fino
    # al numero di filamenti cominciando dai meno importanti (con la tavolozza
    # dell'immagine intera i capelli castani della donna diventavano grigi)
    ncol = 1 if p.get("_one_color") else int(p["ncolors"])
    auto = p.get("palette", "foto") == "foto"
    want = {"skin": (zc["skin"], 3.0), "top": (zc["top"], 3.0), "bottom": (zc["bottom_up"], 2.0),
            "hair": (zc["hair_top"] if ch["capelli"] != "calvo" else None, 2.0),
            "shoes": (zc["shoes"], 1.0),
            "sleeve": (zc["arm_low"] if (ch["maniche"] == "lunghe" and zc["arm_low"] is not None
                                         and not _close(zc["arm_low"], zc["top"], 25)
                                         and not _close(zc["arm_low"], zc["skin"], 25)) else None, 1.0),
            "beard": (zc["beard"] if ch["barba"] != "no" else None, 1.0)}
    # capi dei modelli: i LORO colori (come nella miniatura), non quelli
    # della foto (2026-12-03: la flanella usciva viola a tinta unita)
    mc = {}
    for role, key_m, k_, w_ in MODEL_ROLES:
        if ch[key_m] != "no":
            cents, lbs, _c = model_colors(ch[key_m], 2 if ch[key_m] in STRIPES else k_)
            mc[role] = len(cents)
            shares = np.bincount(lbs, minlength=len(cents)) / max(1, len(lbs))
            for j, cc in enumerate(cents):
                # un dettaglio piccolo (cravatta) pesa meno: non deve
                # ricolorare i capelli quando i filamenti non bastano
                wj = w_[j] if j == 0 else w_[j] * float(np.clip(np.sqrt(shares[j]) * 2.5, 0.3, 1.0))
                want[role if j == 0 else f"{role}{j + 1}"] = (cc, wj)
    if "top" in mc:
        want["sleeve"] = (None, 1.0)
    if want["beard"][0] is not None:
        for other in ("hair", "top", "shoes"):
            oc = want[other][0]
            if oc is not None and _close(want["beard"][0], oc, 30) and float(np.mean(oc)) < 90:
                # barba quasi nera come la maglia: un filamento in meno, barba nera
                want["beard"] = (oc, want["beard"][1])
                break
    pal, C = part_palette(want, ncol, None if auto else cutout.parse_hex(colors[:ncol]).astype(np.float32))
    # occhi e occhiali: il colore più scuro fra quelli scelti (un colore tutto
    # loro faceva sparire il grigio dei capelli)
    C["eyes"] = int(np.argmin(pal @ np.array([0.299, 0.587, 0.114], np.float32)))
    if ch["capelli"] == "calvo":
        C["hair"] = C["skin"]
    C.setdefault("sleeve", C["top"])
    if C.get("beard") is None:
        C["beard"] = C["hair"] if ch["capelli"] != "calvo" else C["eyes"]
    C["glasses"] = C["eyes"]
    C["hat"] = C["top"]                          # di serie come la maglia; si cambia in «Colore di ogni parte»
    C["brows"] = C["hair"] if ch["capelli"] != "calvo" else C["beard"]
    # colore di ogni parte scelto dall'utente (2026-12-02): "pelle:0,..."
    # (indice del filamento); vince su quello deciso dalla foto
    base_over = None
    for item in str(p.get("parti") or "").split(","):
        k, _, v = item.partition(":")
        k = k.strip()
        try:
            i = int(v)
        except ValueError:
            continue
        if not 0 <= i < ncol:
            continue
        if k == "base":
            base_over = i
        elif k in C:
            C[k] = i
    present = ["skin", "eyes", "top", "bottom", "shoes"]
    if ch["capelli"] != "calvo":
        present.insert(1, "hair")
    present.insert(present.index("eyes"), "brows")
    if ch["barba"] != "no":
        present.insert(present.index("eyes"), "beard")
    if ch["occhiali"] not in ("no", "auto"):
        present.insert(present.index("eyes") + 1, "glasses")
    if ch["maniche"] == "lunghe":
        present.insert(present.index("top") + 1, "sleeve")
    if ch["cappello"] != "no":
        present.insert(1, "hat")
    for role, n_ in mc.items():
        for j in range(n_ - 1, 0, -1):
            present.insert(present.index(role) + 1, f"{role}{j + 1}")
    if "top" in mc and "sleeve" in present:
        present.remove("sleeve")

    box = (g.lo, step, g.shape)
    comps: List[Tuple[object, int]] = []      # (solido, colore) dal meno al più importante

    def add(f, col):
        """Ogni parte diventa subito un solido NITIDO (campo appena sfumato:
        niente gradini). I colori poi si tagliano con le booleane: la parte
        più importante vince, e il confine è il bordo della parte (prima,
        con un campo unico sfumato, occhi, montatura e sopracciglia si
        fondevano e le maniche avevano i bordi frastagliati)."""
        q = P._level_set(gaussian_filter(np.asarray(f, np.float32), 0.5), out=-2.0, box=box)
        if not q.is_empty():
            comps.append((q, col))

    # ---- gambe, scarpe, sotto
    lx = max(leg_r * 1.05, tw * 0.22)
    hands_q = []                                  # le mani tornano sopra i vestiti dei modelli
    cidx = clothes_index()
    m_bottom = ch["sotto_m"] if ch["sotto_m"] != "no" else None
    m_top = ch["maglia_m"] if ch["maglia_m"] != "no" else None
    m_sleeves = model_sleeves(m_top) if m_top is not None else "no"
    # gonne a ruota: le braccia si aprono quanto basta per restare fuori
    # dalla gonna (prendisole, abito a pois: le braccia sparivano) (2026-12-03)
    arm_out = 0.0
    if m_top is not None and cidx.get(m_top, {}).get("kind") == "dress":
        arm_out = float(np.clip((tw / 2 + 0.9) * skirt_flare(m_top) + arm_r * 0.9 - (tw / 2 + arm_r * 1.6),
                                0.0, arm_r * 4.5))
    bare_legs = (m_bottom is not None and any(w in m_bottom for w in ("skirt", "shorts"))) or (
        m_top is not None and cidx.get(m_top, {}).get("kind") == "dress")
    if m_top is not None and cidx.get(m_top, {}).get("kind") == "suit":
        bare_legs = False
    for s in (-1, 1):
        x = s * lx
        if bare_legs:
            add(capsule(g, (x, 0, z_shoe), (x, 0, z_crotch + leg_r * 0.5), leg_r * 0.85), C["skin"])
        elif m_bottom is not None or (m_top is not None and cidx.get(m_top, {}).get("kind") == "suit"):
            # sotto un completo le gambe sono del colore del completo
            # gamba sottile: la forma la dà il capo (con la gamba piena tutti
            # i pantaloni sembravano uguali)
            leg_c = C["top"] if m_bottom is None else C["bottom"]
            add(capsule(g, (x, 0, z_shoe), (x, 0, z_crotch + leg_r * 0.5), leg_r * 0.6), leg_c)
        elif ch["sotto"] == "pantaloncini":
            zk = z_shoe + legs_h * 0.55
            add(capsule(g, (x, 0, z_shoe), (x, 0, zk), leg_r * 0.92), C["skin"])
            add(capsule(g, (x, 0, zk), (x, 0, z_crotch + leg_r * 0.5), leg_r), C["bottom"])
        elif ch["sotto"] in ("gonna", "vestito"):
            add(capsule(g, (x, 0, z_shoe), (x, 0, z_crotch + leg_r * 0.5), leg_r * 0.85), C["skin"])
        else:
            add(capsule(g, (x, 0, z_shoe), (x, 0, z_crotch + leg_r * 0.5), leg_r), C["bottom"])
        if ch["scarpe_m"] == "no":
            add(rbox(g, (x, -leg_r * 0.35, z_shoe * 0.55), (leg_r * 1.15, leg_r * 1.6, z_shoe * 0.55 + 0.6),
                     min(leg_r * 0.6, z_shoe * 0.5)), C["shoes"])
    # ---- busto
    add(rbox(g, (0, 0, (z_crotch + z_neck) / 2), (tw / 2, td / 2, body_h / 2), min(tw, td) * 0.35), C["top"])
    if ch["sotto"] in ("gonna", "vestito") and m_bottom is None and m_top is None:
        z0, z1 = z_crotch - legs_h * 0.45, z_crotch + body_h * 0.25
        t = np.clip((z1 - g.z) / max(1e-6, z1 - z0), 0, 1)
        rr = tw / 2 * (1.0 + 0.45 * t)
        skirt = np.minimum(rr - np.sqrt(g.x ** 2 + (g.y / 0.75) ** 2), np.minimum(g.z - z0, z1 - g.z))
        add(skirt.astype(np.float32), C["top"] if ch["sotto"] == "vestito" else C["bottom"])
    else:
        # cintura dei pantaloni: la parte bassa del busto col colore di sotto
        # (sotto un capo dei modelli la cintura resta dentro: gli spigoli
        # bucavano la maglia vicino alle mani)
        bw_ = 0.0 if m_top is not None else 0.6
        # sotto un abito niente cintura: dove l'abito stringe in vita gli
        # spigoli bucavano i fianchi (macchie nere o marroni) (2026-12-03)
        if m_top is None or cidx.get(m_top, {}).get("kind") != "dress":
            add(cut(rbox(g, (0, 0, (z_crotch + z_neck) / 2), (tw / 2 + bw_, td / 2 + bw_, body_h / 2),
                         min(tw, td) * 0.35), z_crotch + body_h * 0.12 - g.z), C["bottom"])
    neck_r = tw * 0.17
    add(capsule(g, (0, 0, z_neck - 2), (0, 0, hz - c_ * 0.6), neck_r), C["skin"])
    # sotto un capo dei modelli il colletto è quello del capo: lo scollo a V
    # di pelle bucava il maglione (macchie sul petto) (2026-12-03)
    collo_ = ch["collo"] if m_top is None else "no"
    if collo_ == "alto":
        # collo alto: un tubo della maglia fino sotto il mento
        add(cone(g, (0, 0, z_neck - 1), (0, 0, hz - c_ * 0.82), neck_r + 1.4, neck_r + 1.0), C["top"])
    elif collo_ == "v":
        # scollo a V: un triangolo di pelle sul petto
        zv = z_neck - body_h * 0.3
        vee = np.minimum(np.minimum((g.z - zv) * 0.55 - np.abs(g.x), -(g.y + td / 2 - 1.2)),
                         rbox(g, (0, 0, (z_crotch + z_neck) / 2), (tw / 2 + 0.3, td / 2 + 0.3, body_h / 2),
                              min(tw, td) * 0.35))
        add(vee.astype(np.float32), C["skin"])
    elif collo_ == "camicia":
        # colletto: due punte che scendono sul petto
        for s in (-1, 1):
            add(cone(g, (s * neck_r * 1.05, -neck_r * 0.3, z_neck + 0.8),
                     (s * neck_r * 0.35, -td / 2 - 0.2, z_neck - body_h * 0.13), 1.5, 0.8), C["top"])
            add(cone(g, (s * neck_r * 1.05, neck_r * 0.2, z_neck + 0.8),
                     (s * neck_r * 1.05, -neck_r * 0.3, z_neck + 0.8), 1.5, 1.5), C["top"])
    # ---- braccia e mani: lungo i fianchi fino al cavallo, appena aperte;
    # avambraccio che si stringe al polso, mano piccola e piatta col pollice
    for s in (-1, 1):
        sh = (s * (tw / 2 + arm_r * 0.2), 0, z_neck - arm_r * 1.3)
        wr = (s * (tw / 2 + arm_r * 1.6 + arm_out), -arm_r * 0.1, z_crotch + arm_r * 0.6)
        el = (sh[0] + 0.48 * (wr[0] - sh[0]) + s * arm_r * 0.15, 0, sh[2] + 0.48 * (wr[2] - sh[2]))
        if m_top is not None:
            # spalla un po' più dentro e più bassa: sporgeva dal capo (puntini
            # di pelle sulle spalle)
            sh_in = (sh[0] - s * arm_r * 0.5, sh[1], sh[2] - arm_r * 0.6)
            # sotto le maniche lunghe del modello il braccio è del colore del
            # capo: dove la manica non copre (dietro le spalle) non spunta la
            # pelle (2026-12-03)
            if m_sleeves == "lunghe":
                add(cone(g, sh_in, el, arm_r * 0.95, arm_r * 0.9), C["top"])
                add(cone(g, el, wr, arm_r * 0.95, arm_r * 0.75), C["top"])
            else:
                add(cone(g, el, wr, arm_r * 0.95, arm_r * 0.72), C["skin"])
                add(cone(g, sh_in, el, arm_r * 0.9, arm_r * 0.88), C["skin"])
        elif ch["maniche"] == "lunghe":
            add(cone(g, sh, el, arm_r * 1.12, arm_r * 1.0), C["top"])
            add(cone(g, el, wr, arm_r * 1.0, arm_r * 0.8), C["sleeve"])
        else:
            add(cone(g, el, wr, arm_r * 0.95, arm_r * 0.72), C["skin"])
            add(cone(g, sh, el, arm_r * 0.98, arm_r * 0.92), C["skin"])
            # manica corta: più larga del braccio, finisce a metà fra spalla e gomito
            mid = (sh[0] + 0.75 * (el[0] - sh[0]), 0, sh[2] + 0.75 * (el[2] - sh[2]))
            add(cone(g, sh, mid, arm_r * 1.28, arm_r * 1.18), C["top"])
        # mano: palmo piatto (sottile verso il corpo), dita unite arrotondate,
        # pollice staccato in avanti
        hc_ = (wr[0] + s * arm_r * 0.05, wr[1], wr[2] - arm_r * 1.15)
        # da davanti si vede il fianco della mano: abbastanza piena da leggersi
        palm = rbox(g, hc_, (arm_r * 0.72, arm_r * 0.85, arm_r * 1.2), arm_r * 0.55)
        thumb = capsule(g, (hc_[0] - s * arm_r * 0.2, hc_[1] - arm_r * 0.6, hc_[2] + arm_r * 0.55),
                        (hc_[0] - s * arm_r * 0.55, hc_[1] - arm_r * 1.25, hc_[2] - arm_r * 0.05), arm_r * 0.36)
        add(np.maximum(palm, thumb), C["skin"])
        hands_q.append(comps[-1])
    # ---- testa: superellissoide che si stringe verso il mento (prima era
    # uguale in alto e in basso: sembrava un cubo arrotondato)
    hc = (0.0, 0.0, hz)
    JAW = 0.16                                   # quanto si stringe la mascella

    def wz(z):
        t = np.clip((hz - z) / c_, 0, 1)
        return 1 - JAW * t * t

    def head_f(x, y, z):
        """Campo della testa (circa la distanza in mm, positivo dentro)."""
        q = (np.abs(x / (a * wz(z))) ** n_head + np.abs(y / b) ** n_head
             + np.abs((z - hz) / c_) ** n_head) ** (1.0 / n_head)
        return ((1.0 - q) * min(a, b, c_)).astype(np.float32)

    def surf(phi, z, s=1, out=0.0):
        """Punto sulla pelle all'altezza z e all'angolo phi (gradi: -90 davanti
        al centro, 0 sul fianco, +90 dietro), spostato di `out` mm in fuori."""
        ph = np.radians(phi)
        cx, cy = np.cos(ph), np.sin(ph)
        k = max(1e-4, 1 - abs((z - hz) / c_) ** n_head) ** (1.0 / n_head)
        r = k * (abs(cx / (a * wz(z))) ** n_head + abs(cy / b) ** n_head) ** (-1.0 / n_head)
        return (s * (r + out) * cx, (r + out) * cy, z)

    def face_y(x, z):
        """y della superficie davanti della testa in (x, z) (verso -y)."""
        v = 1 - abs(x / (a * wz(z))) ** n_head - abs((z - hz) / c_) ** n_head
        return -b * max(v, 0.05) ** (1.0 / n_head)

    def ear_field(ec, s, ek, ru, ang_deg, pointy):
        """Orecchio nel suo piano: u in alto, v verso la nuca, w in fuori.
        L'orecchio gira attorno al suo bordo davanti di ang_deg (in fuori)."""
        rv = b * 0.17 * ek
        A = np.radians(ang_deg)
        pv = -rv * 0.7                                  # perno: bordo davanti
        X, Y, Z = s * (g.x - ec[0]), g.y - ec[1], g.z - ec[2]
        vr = Y - pv
        V = np.cos(A) * vr + np.sin(A) * X + pv     # il bordo dietro va in fuori di A
        W = -np.sin(A) * vr + np.cos(A) * X
        U = Z

        def ell(c, r):
            q = np.sqrt(((W - c[0]) / r[0]) ** 2 + ((V - c[1]) / r[1]) ** 2 + ((U - c[2]) / r[2]) ** 2)
            return (1 - q) * min(r)

        def seg(p0, p1, r0, r1):
            p0, p1 = np.asarray(p0, np.float32), np.asarray(p1, np.float32)
            d = p1 - p0
            t = np.clip(((W - p0[0]) * d[0] + (V - p0[1]) * d[1] + (U - p0[2]) * d[2]) / max(1e-6, float(d @ d)), 0, 1)
            dist = np.sqrt((W - p0[0] - t * d[0]) ** 2 + (V - p0[1] - t * d[1]) ** 2 + (U - p0[2] - t * d[2]) ** 2)
            return r0 + (r1 - r0) * t - dist

        base = ell((a * 0.03, 0, 0), (a * 0.08 * ek, rv, ru))
        # elice: bordo che parte davanti in alto, gira dietro e scende al lobo
        rh = max(0.6, a * 0.03 * ek)
        pts = []
        for th in np.radians(np.linspace(125, -70, 14)):
            uu = ru * 0.9 * np.sin(th)
            if pointy:
                uu *= 1 + 0.55 * np.exp(-((np.degrees(th) - 55) / 22) ** 2)   # punta da elfo
            pts.append((a * 0.075 * ek, rv * 0.88 * np.cos(th), uu))
        rim = None
        for p0, p1 in zip(pts[:-1], pts[1:]):
            sg = seg(p0, p1, rh, rh)
            rim = sg if rim is None else np.maximum(rim, sg)
        f = np.maximum(base, rim)
        if pointy:
            f = np.maximum(f, seg((a * 0.03, 0, ru * 0.3), pts[4], rv * 0.45, rh))
        # conca scavata nel lato di fuori, un po' verso davanti
        f = np.minimum(f, -ell((a * 0.105 * ek, -rv * 0.12, -ru * 0.05), (a * 0.05 * ek, rv * 0.6, ru * 0.58)))
        # lobo
        f = np.maximum(f, ell((a * 0.045 * ek, rv * 0.12, -ru * 0.82), (a * 0.05 * ek, rv * 0.42, ru * 0.3)))
        return f.astype(np.float32)

    def tube(pts, rads):
        """Catena di capsule che si assottigliano (sopracciglia, baffi, stanghette)."""
        f = None
        for (p0, p1), (r0, r1) in zip(zip(pts[:-1], pts[1:]), zip(rads[:-1], rads[1:])):
            seg = cone(g, p0, p1, r0, r1)
            f = seg if f is None else np.maximum(f, seg)
        return f

    phi_g = np.degrees(np.arctan2(g.y, np.abs(g.x) + 1e-6))          # angolo di ogni punto
    add(head_f(g.x, g.y, g.z), C["skin"])

    ex, ez, er = a * 0.37, hz - c_ * 0.06, a * 0.15
    brow = C["brows"]
    glasses = ch["occhiali"] not in ("no", "auto")
    _gk = GLASS_SHAPES.get(ch["occhiali"], GLASS_SHAPES["si"])
    frx, frz, fn, gx = er * _gk[0], er * _gk[1], _gk[2], _gk[3]
    gm = None
    if ch["occhiali"].startswith("m_"):
        # occhiali di un modello: stessa larghezza della nostra montatura
        dat_ = np.load(GLASSES_DIR / f"{ch['occhiali'][2:]}.npz")
        v_ = dat_["v"].astype(np.float64)
        w0 = float(np.abs(v_[:, 0]).max())
        sg = (ex + er * 1.6) / w0
        ymid = float((v_[:, 1].min() + v_[:, 1].max()) / 2)
        frx = w0 * sg - ex
        frz = float(v_[:, 1].max() - v_[:, 1].min()) / 2 * sg
        gm = (dat_, sg, ymid)
    fw = max(1.0, a * 0.07)                  # spessore della montatura (si stampa)
    zt = ez + frz * 0.35                     # altezza delle stanghette

    # ---- orecchie: appena sotto le stanghette (gli occhiali ci si appoggiano)
    # orecchio vero (2026-12-02): base, conca scavata, bordo che gira attorno
    # (elice) e lobo; a sventola e attaccate = orecchio ruotato rispetto
    # alla testa, a punta = elice tirata su dietro
    style = ch["orecchie"]
    ek = {"piccole": 0.75, "grandi": 1.3}.get(style, 1.0)
    ear_rz = c_ * 0.17 * ek
    z_ear = zt - fw * 0.45 - 0.35 - ear_rz
    ang = {"sventola": 32.0, "attaccate": -8.0}.get(style, 8.0)
    ear_cs = []
    for s in (-1, 1):
        ec_ = surf(2, z_ear, s, out=-a * 0.03 * ek)
        ear_cs.append(ec_)
        add(ear_field(ec_, s, ek, ear_rz, ang, style == "punta"), C["skin"])

    # ---- naso: un pallino (normale, piccolo, grande) o un naso con la
    # forma: canna fra gli occhi, punta e alette ai lati delle narici
    if ch["naso"] in ("normale", "piccolo", "grande"):
        nk_ = {"piccolo": 0.72, "normale": 1.0, "grande": 1.35}[ch["naso"]]
        zn = hz - c_ * (0.18 + 0.02 * (nk_ - 1))
        add(ellipsoid(g, (0, face_y(0, zn) + 0.5, zn), (a * 0.09 * nk_, b * 0.12 * nk_, c_ * 0.08 * nk_)), C["skin"])
    else:
        # (alto della canna, punta: altezza, sporgenza, raggio; raggio della
        # canna in alto e in basso; alette: raggio e distanza dal centro)
        z_top, z_tip, out_tip, r_tip, r0, r1, r_w, x_w = {
            "dritto": (0.0, 0.22, 0.1, 0.085, 0.055, 0.08, 0.06, 0.08),
            "patata": (0.06, 0.22, 0.09, 0.13, 0.05, 0.09, 0.08, 0.1),
            "insu": (0.1, 0.19, 0.08, 0.08, 0.045, 0.07, 0.055, 0.075),
            "punta": (0.0, 0.24, 0.13, 0.06, 0.055, 0.07, 0.05, 0.07),
        }[ch["naso"]]
        zt0, zt1 = ez - c_ * z_top, hz - c_ * z_tip
        tip = (0, face_y(0, zt1) - b * out_tip + a * r_tip * 0.3, zt1)
        if ch["naso"] == "insu":
            tip = (tip[0], tip[1], tip[2] + c_ * 0.03)          # punta che sale
        # la canna parte DENTRO il viso: larga e attaccata, non un bastoncino
        top = (0, face_y(0, zt0) + a * r0 * 0.9, zt0)
        nose = cone(g, top, tip, a * r0, a * r1)
        nose = np.maximum(nose, ellipsoid(g, tip, (a * r_tip, a * r_tip * 0.9, a * r_tip * 0.85)))
        for s in (-1, 1):
            zw = zt1 - c_ * 0.02
            xw = a * x_w
            nose = np.maximum(nose, ellipsoid(g, (s * xw, face_y(xw, zw) + 0.2, zw), (a * r_w, a * r_w * 0.8, a * r_w * 0.8)))
        add(nose, C["skin"])

    # ---- occhi e sopracciglia (ad arco, più spesse verso il naso)
    br = max(0.7, c_ * 0.042) * {"sottili": 0.7, "folte": 1.4}.get(ch["sopracciglia"], 1.0)
    br = max(0.6, br)
    for s in (-1, 1):
        y = face_y(s * ex, ez)
        eo = min(er * 0.62, frz - fw / 2 - 0.9) if glasses else er * 0.8
        if ch["occhi"] == "grandi":
            eo = min(eo * 1.3, frz - fw / 2 - 0.9) if glasses else eo * 1.3
        if ch["occhi"] == "sorridenti":
            # occhi chiusi che sorridono: un archetto ^
            arc = []
            for t in np.linspace(-1, 1, 7):
                xv, zv = ex + t * eo, ez + eo * 0.55 * (1 - t * t) - eo * 0.2
                arc.append((s * xv, face_y(xv, zv) + 0.1, zv))
            add(tube(arc, [max(0.6, eo * 0.22)] * len(arc)), C["eyes"])
        else:
            add(cut(ellipsoid(g, (s * ex, y, ez), (eo, 1.2, eo * 1.18)), g.y - (y - 0.45)), C["eyes"])
        zb = (ez + frz + fw / 2 + 1.0 + br) if glasses else (ez + er * 1.25 + c_ * 0.06)
        n_pt = 6
        pts, rads = [], []
        arch = 0.0 if ch["sopracciglia"] == "dritte" else c_ * 0.035
        for i in range(n_pt):
            t = i / (n_pt - 1)
            xv = ex - er * 1.05 + t * er * 2.2
            zv = zb + arch * np.sin(np.pi * min(1.0, t * 1.25)) - c_ * 0.015 * t
            pts.append((s * xv, face_y(xv, zv) + 0.2, zv))
            rads.append(br * ((1.0 - 0.15 * t) if ch["sopracciglia"] == "dritte" else (1.15 - 0.5 * t)))
        add(tube(pts, rads), brow)

    # ---- bocca: labbro sotto i baffi (o un sorriso se non c'è la barba)
    zmo = hz - c_ * 0.33                     # baffi
    zlip = zmo - c_ * 0.11
    lip_w, lip_h = a * 0.17, max(0.9, c_ * 0.045)
    beard_on = ch["barba"] in ("corta", "lunga", "pizzetto")
    if beard_on:
        add(ellipsoid(g, (0, face_y(0, zlip) + 0.15, zlip), (lip_w, 1.4, lip_h)), C["skin"])
    else:
        # sotto i baffi, se ci sono, la bocca scende un po'
        zb0 = zlip + (-c_ * 0.025 if ch["barba"] == "baffi" else c_ * 0.02)
        if ch["bocca"] == "aperta":
            # sorriso aperto: mezzaluna scura
            mo = ellipsoid(g, (0, face_y(0, zb0) + 0.1, zb0), (lip_w * 0.95, 1.3, c_ * 0.1))
            add(cut(mo, zb0 + c_ * 0.01 - g.z), C["eyes"])
        else:
            curve = 0.0 if ch["bocca"] == "neutra" else c_ * 0.04
            wk = 0.7 if ch["bocca"] == "neutra" else 1.0
            sm = []
            for t in (-1.0, -0.5, 0.0, 0.5, 1.0):
                x_ = lip_w * wk * t
                z_ = zb0 + curve * t * t
                sm.append((x_, face_y(x_, z_) + 0.15, z_))
            add(tube(sm, [max(0.55, c_ * 0.022)] * len(sm)), C["eyes"])

    # ---- barba: dalle basette (davanti all'orecchio) lungo la mascella fino
    # al mento; dietro l'orecchio scende e lascia libera la nuca
    if beard_on:
        # bordo alto: sotto il labbro al centro (pizzetto), agli angoli della
        # bocca, poi sale sulle guance fino alla basetta DAVANTI all'orecchio;
        # dietro l'orecchio riparte sotto il lobo e scende lungo la mascella
        if ch["barba"] == "pizzetto":
            # pizzetto: solo attorno alla bocca e sul mento
            ang = [-90, -70, -58, -50, 90]
            top = [zlip - lip_h - 0.9, zlip + lip_h, zmo - c_ * 0.03, hz - c_ * 2, hz - c_ * 2]
        else:
            ang = [-90, -72, -52, -30, -14, -7, -3, 12, 28, 45, 90]
            # quanto sale sulle guance (2026-12-02: «alta» sembrava una mascherina)
            cheek = {
                "alta": (zmo - c_ * 0.03, hz - c_ * 0.24, z_ear + ear_rz * 0.85),
                "media": (zlip + lip_h, hz - c_ * 0.4, z_ear + ear_rz * 0.4),
                "bassa": (zlip - lip_h, hz - c_ * 0.58, z_ear - ear_rz * 0.4),
            }[ch["guance"]]
            top = [zlip - lip_h - 0.9, zlip + lip_h, cheek[0], cheek[1],
                   cheek[2], cheek[2], z_ear - ear_rz * 1.05,
                   z_ear - ear_rz * 1.6, hz - c_ * 0.8, hz - c_ * 1.2, hz - c_ * 1.5]
        z_top = np.interp(phi_g, ang, top).astype(np.float32)
        # più folta in basso (mento), sottile sulle guance, e sempre più
        # sottile dietro la mascella: nessun gradino sotto l'orecchio
        th = 0.9 + 1.3 * np.clip((hz - c_ * 0.5 - g.z) / (c_ * 0.45), 0, 1)
        th = th * np.clip((40 - phi_g) / 40, 0.2, 1)
        bf = cut(head_f(g.x, g.y, g.z) + th, z_top - g.z)
        bf = cut(bf, b * 0.45 - g.y)             # niente barba sulla nuca
        chin_z = hz - c_ * (1.05 if ch["barba"] == "lunga" else 0.88)
        cw = 0.28 if ch["barba"] == "pizzetto" else 0.42
        bf = np.maximum(bf, ellipsoid(g, (0, -b * 0.5, chin_z),
                                      (a * cw, b * 0.42, c_ * (0.4 if ch["barba"] == "lunga" else 0.2))))
        # bocca libera attorno al labbro (margine 0,8 mm)
        bf = cut(bf, -(ellipsoid(g, (0, face_y(0, zlip) - 1.0, zlip), (lip_w + 0.8, 4.0, lip_h + 0.8))))
        add(bf, C["beard"])
    if ch["barba"] in ("corta", "lunga", "baffi", "pizzetto"):
        # baffi: due ciuffi che scendono verso gli angoli della bocca
        rm = max(0.9, c_ * 0.07)
        for s in (-1, 1):
            xs_ = [0.0, a * 0.1, a * 0.2, a * 0.27]
            zs_ = [zmo, zmo - c_ * 0.005, zmo - c_ * 0.04, zmo - c_ * 0.11]
            pts = [(s * x_, face_y(x_, z_) + 0.1, z_) for x_, z_ in zip(xs_, zs_)]
            add(tube(pts, [rm, rm * 0.95, rm * 0.75, rm * 0.5]), C["beard"])

    def curls(hair, z_line):
        """Riccioli: sfere fitte (spirale di Fibonacci) appoggiate sopra la
        calotta, solo dove ci sono i capelli. Ogni sfera si calcola solo nel
        suo pezzetto di griglia (centinaia di sfere sull'intera griglia
        erano troppo lente)."""
        rng = np.random.default_rng(7)
        rc = a * 0.155
        n_pts = 400
        idx = np.arange(n_pts) + 0.5
        uz = 1 - 2 * idx / n_pts
        rr_ = np.sqrt(1 - uz * uz)
        th_ = np.pi * (1 + 5 ** 0.5) * idx
        # un po' di disordine: la spirale regolare si vedeva (maglia di lana)
        th_ = th_ + rng.uniform(-0.35, 0.35, n_pts)
        uz = np.clip(uz + rng.uniform(-0.03, 0.03, n_pts), -1, 1)
        rr_ = np.sqrt(1 - uz * uz)
        ux, uy = rr_ * np.cos(th_), rr_ * np.sin(th_)
        zl = np.asarray(z_line, np.float32)
        out = hair.copy()
        for layer, (lift, kr) in enumerate(((0.07, 1.0), (0.18, 0.95))):
            for x_, y_, z_ in zip(ux, uy, uz):
                if layer == 1 and z_ < 0.15:
                    continue                                   # secondo strato solo in cima
                # punto della testa in quella direzione
                q = (abs(x_ / a) ** n_head + abs(y_ / b) ** n_head + abs(z_ / c_) ** n_head) ** (-1.0 / n_head)
                px_, py_, pz_ = x_ * q, y_ * q, hz + z_ * q
                # è nella zona dei capelli? (sopra l'attaccatura in quel punto)
                ix = int(round((px_ - g.lo[0]) / g.step))
                iy = int(round((py_ - g.lo[1]) / g.step))
                if not (0 <= ix < g.shape[0] and 0 <= iy < g.shape[1]):
                    continue
                zl_here = float(zl[ix, iy, 0]) if zl.shape[2] == 1 else float(np.interp(pz_, g.z[0, 0], zl[ix, iy]))
                if pz_ < zl_here - rc * 0.3:
                    continue
                k = 1 + lift * (1 + 0.6 * max(0.0, z_))           # più volume in cima
                cx_, cy_, cz_ = px_ * k, py_ * k, hz + (pz_ - hz) * k
                r = rc * kr * rng.uniform(0.85, 1.15)
                lo_ = np.floor((np.array([cx_, cy_, cz_]) - r - g.lo) / g.step).astype(int)
                hi_ = np.ceil((np.array([cx_, cy_, cz_]) + r - g.lo) / g.step).astype(int) + 1
                lo_ = np.maximum(lo_, 0)
                hi_ = np.minimum(hi_, np.array(g.shape))
                if (hi_ <= lo_).any():
                    continue
                sx = g.x[lo_[0]:hi_[0]]
                sy = g.y[:, lo_[1]:hi_[1]]
                sz = g.z[:, :, lo_[2]:hi_[2]]
                f = r - np.sqrt((sx - cx_) ** 2 + (sy - cy_) ** 2 + (sz - cz_) ** 2)
                sl = out[lo_[0]:hi_[0], lo_[1]:hi_[1], lo_[2]:hi_[2]]
                np.maximum(sl, f, out=sl)
        # riccioli un po' fusi fra loro (a ciuffi, non acini d'uva)
        return gaussian_filter(out, 0.45 / max(g.step, 1e-6))

    def local_cone(out, p0, p1, r0, r1):
        """Capsula che si stringe, calcolata solo nel suo pezzetto di griglia."""
        p0, p1 = np.asarray(p0, np.float64), np.asarray(p1, np.float64)
        r = max(r0, r1)
        lo_ = np.floor((np.minimum(p0, p1) - r - g.lo) / g.step).astype(int)
        hi_ = np.ceil((np.maximum(p0, p1) + r - g.lo) / g.step).astype(int) + 1
        lo_ = np.maximum(lo_, 0)
        hi_ = np.minimum(hi_, np.array(g.shape))
        if (hi_ <= lo_).any():
            return
        sx, sy, sz = g.x[lo_[0]:hi_[0]], g.y[:, lo_[1]:hi_[1]], g.z[:, :, lo_[2]:hi_[2]]
        d = p1 - p0
        t = np.clip(((sx - p0[0]) * d[0] + (sy - p0[1]) * d[1] + (sz - p0[2]) * d[2]) / max(1e-9, float(d @ d)), 0, 1)
        dist = np.sqrt((sx - p0[0] - t * d[0]) ** 2 + (sy - p0[1] - t * d[1]) ** 2 + (sz - p0[2] - t * d[2]) ** 2)
        f = (r0 + (r1 - r0) * t - dist).astype(np.float32)
        sl = out[lo_[0]:hi_[0], lo_[1]:hi_[1], lo_[2]:hi_[2]]
        np.maximum(sl, f, out=sl)

    def head_pt(phi, el, out_):
        """Punto sopra la testa nella direzione (phi: -90 davanti, 0 fianco
        destro, 90 dietro; el: 90 in cima), spostato di out_ mm in fuori."""
        ph, e = np.radians(phi), np.radians(el)
        dx, dy, dz = np.cos(e) * np.cos(ph), np.cos(e) * np.sin(ph), np.sin(e)
        r = (abs(dx / a) ** n_head + abs(dy / b) ** n_head + abs(dz / c_) ** n_head) ** (-1.0 / n_head)
        return (dx * (r + out_), dy * (r + out_), hz + dz * (r + out_))

    def locks(hair, hs, z_end):
        """Ciocche (2026-12-02, richiesta dell'utente: i capelli medi erano un
        casco liscio): ciuffi che partono dalla corona, più spessi alla radice
        e a punta, con la frangia spostata di lato; nei capelli medi e lunghi
        le ciocche dei lati e di dietro continuano lungo la chioma e in fondo
        si aprono un po' in fuori."""
        rng = np.random.default_rng(11)
        out = hair.copy()
        long_ = hs in ("medi", "lunghi")
        th = a * 0.07                                     # spessore della calotta
        r0, r1 = a * (0.19 if long_ else 0.16), a * (0.085 if long_ else 0.07)
        crown = (8.0, 80.0)                               # corona, un po' a destra
        specs = []
        # frangia: ciocche davanti spostate verso destra (pettinate di lato)
        for pe in (-128, -106, -84, -62):
            specs.append((pe - 40, 74, pe, 34 if long_ else 40, False))
        # tempie e lati, dietro (nei corti i lati si fermano sopra l'orecchio)
        for pe in (-45, -152, -20, -172, 10, 170, 40, 140, 65, 115, 90):
            back = 50 <= pe <= 130
            e1 = -12 if long_ else (-10 if back else 14)
            specs.append((pe + rng.uniform(-8, 8), 74, pe, e1, long_))
        for p0_, e0, p1_, e1, drape_ in specs:
            pts, rads = [], []
            n_ = 7
            for i in range(n_):
                t = i / (n_ - 1)
                ph = p0_ + (p1_ - p0_) * t
                el = e0 + (e1 - e0) * t
                pts.append(head_pt(ph, el, th * 0.55))
                rads.append(r0 + (r1 * 1.4 - r0) * t if drape_ else r0 + (r1 - r0) * t)
            if drape_ and z_end is not None:
                # giù lungo la chioma fino in fondo, punta un po' in fuori
                ph = np.radians(p1_)
                ra, rb_ = a * 1.08, b * 1.1
                rr = (abs(np.cos(ph) / ra) ** 2.4 + abs(np.sin(ph) / rb_) ** 2.4) ** (-1 / 2.4)
                z0 = pts[-1][2]
                for k, t in enumerate((0.35, 0.7, 1.0)):
                    zz = z0 + (z_end - z0) * t
                    kk = 1.0 + (0.05 if t == 1.0 else 0.0)
                    pts.append((np.cos(ph) * rr * kk, np.sin(ph) * rr * kk, zz))
                    rads.append(r1 * 1.4 * (1 - t) + r1 * t)
            for p0, p1, ra0, ra1 in zip(pts[:-1], pts[1:], rads[:-1], rads[1:]):
                local_cone(out, p0, p1, ra0, ra1)
        return out

    def styled(hair, hs, z_end):
        """Acconciature con più movimento (2026-12-02, sull'esempio
        dell'utente): caschetto, mossi, ciuffo, asimmetrico. Ogni ciocca è
        una catena di capsule che si stringono, appoggiata sopra la calotta;
        nelle ciocche lunghe la parte che scende segue la chioma."""
        out = hair.copy()
        th = a * 0.07
        rng = np.random.default_rng(5)

        def chain(pts, rads):
            for p0, p1, ra0, ra1 in zip(pts[:-1], pts[1:], rads[:-1], rads[1:]):
                local_cone(out, p0, p1, ra0, ra1)

        def on_head(p0_, e0, p1_, e1, r0, r1, n_=7, lift=0.0, lift_end=0.0):
            pts, rads = [], []
            for i in range(n_):
                t = i / (n_ - 1)
                pts.append(head_pt(p0_ + (p1_ - p0_) * t, e0 + (e1 - e0) * t,
                                   th * 0.55 + lift + (lift_end - lift) * t))
                rads.append(r0 + (r1 - r0) * t)
            return pts, rads

        def down(pts, rads, phi, z_end_, ra, rb_, r_end, wave=0.0, curl=1.0, n_=4):
            """Continua la ciocca lungo la chioma fino a z_end_ (onde, punta
            curvata dentro (curl<1) o aperta (curl>1))."""
            z0, r_0 = pts[-1][2], rads[-1]
            for k in range(1, n_ + 1):
                t = k / n_
                ph = np.radians(phi + wave * np.sin(np.pi * 3 * t))
                rr = (abs(np.cos(ph) / ra) ** 2.4 + abs(np.sin(ph) / rb_) ** 2.4) ** (-1 / 2.4)
                rr *= 1 + (curl - 1) * t ** 3 + (0.06 * np.sin(np.pi * 3 * t + 1) if wave else 0.0)
                pts.append((np.cos(ph) * rr, np.sin(ph) * rr, z0 + (z_end_ - z0) * t))
                rads.append(r_0 + (r_end - r_0) * t)
            return pts, rads

        if hs == "caschetto":
            # riga a destra, frangia lunga che scende di traverso verso sinistra
            for p0_, p1_, e1 in ((-58, -150, 40), (-50, -130, 38), (-42, -110, 42), (-34, -90, 48)):
                chain(*on_head(p0_, 80, p1_, e1, a * 0.22, a * 0.12))
            for pe in (-30, -150, 0, 180, 30, 150, 60, 120, 90):
                pts, rads = on_head(pe, 84, pe, -5, a * 0.21, a * 0.16)
                chain(*down(pts, rads, pe, z_end, a * 1.12, b * 1.13, a * 0.14, curl=0.93))
        elif hs == "mossi":
            for p0_, p1_, e1 in ((-60, -140, 30), (-50, -118, 32), (-40, -96, 38)):
                chain(*on_head(p0_, 80, p1_, e1, a * 0.2, a * 0.1))
            for pe in (-32, -150, -8, -175, 18, 162, 45, 135, 70, 110, 90):
                pts, rads = on_head(pe * 0.3 + rng.uniform(-6, 6), 82, pe, -8, a * 0.2, a * 0.16)
                chain(*down(pts, rads, pe, z_end, a * 1.16, b * 1.16, a * 0.1, wave=9.0, curl=1.12, n_=7))
        elif hs == "ciuffo":
            # ciuffo alto pettinato di lato e indietro; lati corti
            # volume pieno sopra la fronte, poi ciocche pettinate sopra
            qc = head_pt(-75, 58, a * 0.1)
            blob = ellipsoid(g, qc, (a * 0.62, b * 0.5, c_ * 0.3))
            np.maximum(out, blob, out=out)
            for i, (p1_, e1) in enumerate(((-125, 50), (-105, 48), (-85, 50), (-65, 54), (-45, 58))):
                pts, rads = on_head(95 + (i - 2) * 14, 70, p1_, e1, a * 0.13, a * 0.15, n_=8,
                                    lift=0.0, lift_end=a * 0.27)
                chain(pts, rads)
            for pe in (-20, -165, 15, 165, 50, 130, 90):
                chain(*on_head(pe, 60, pe, 10 if abs(abs(pe) - 90) > 40 else -5, a * 0.1, a * 0.06))
        elif hs == "spettinati":
            # mossi spettinati (2026-12-02, dall'immagine dell'utente): frangia
            # folta pettinata di lato, volume in cima, ciocche ondulate che
            # coprono le orecchie e arrivano alla nuca con le punte aperte
            for p0_, p1_, e1 in ((-35, -150, 34), (-45, -130, 30), (-55, -110, 30), (-62, -92, 34), (-50, -72, 42)):
                pts, rads = on_head(p0_, 84, p1_, e1, a * 0.22, a * 0.13, n_=8, lift=a * 0.05, lift_end=a * 0.03)
                # un'onda di lato lungo la ciocca
                pts = [(x_ + a * 0.04 * np.sin(np.pi * 2 * i / (len(pts) - 1)), y_, z_)
                       for i, (x_, y_, z_) in enumerate(pts)]
                chain(pts, rads)
            for pe in (-28, -158, -5, -178, 20, 160, 45, 135, 70, 110, 90):
                pts, rads = on_head(pe * 0.5 + rng.uniform(-8, 8), 84, pe, 0, a * 0.22, a * 0.18,
                                    lift=a * 0.05, lift_end=a * 0.02)
                chain(*down(pts, rads, pe, z_end, a * 1.13, b * 1.14, a * 0.12, wave=5.0, curl=1.14, n_=4))
        elif hs == "asimmetrico":
            # lato sinistro rasato; frangia lunga che attraversa la fronte e
            # scende sul lato destro fino al mento
            for i, e0 in enumerate((84, 76, 68)):
                pts, rads = on_head(-160 + i * 8, e0, -35 + i * 6, 5 - i * 4, a * 0.2, a * 0.17)
                chain(*down(pts, rads, -30 + i * 10, z_end, a * 1.1, b * 1.12, a * 0.1, curl=1.0))
            for pe in (0, 25, 55, 85):
                pts, rads = on_head(150, 80, pe, -5, a * 0.19, a * 0.15)
                chain(*down(pts, rads, pe, z_end, a * 1.1, b * 1.12, a * 0.1))
        return out

    def points_field(px_, py_, pz_, rv_mm=0.8, fill=True, slices=False, open_mm=0.0, hull=False, hull_z=None,
                     smooth_mm=0.0):
        """Punti di una superficie (mm) -> solido pieno: le celle toccate,
        ingrossate di rv_mm, riempite dentro; solo nel loro riquadro."""
        from scipy import ndimage
        ix = np.round((px_ - g.lo[0]) / g.step).astype(int)
        iy = np.round((py_ - g.lo[1]) / g.step).astype(int)
        iz = np.round((pz_ - g.lo[2]) / g.step).astype(int)
        ok = (ix >= 0) & (iy >= 0) & (iz >= 0) & (ix < g.shape[0]) & (iy < g.shape[1]) & (iz < g.shape[2])
        ix, iy, iz = ix[ok], iy[ok], iz[ok]
        f = np.full(g.shape, -5.0, np.float32)
        if not len(ix):
            return f
        m_ = 6
        lo_ = np.maximum([ix.min() - m_, iy.min() - m_, iz.min() - m_], 0)
        hi_ = np.minimum([ix.max() + m_ + 1, iy.max() + m_ + 1, iz.max() + m_ + 1], g.shape)
        occ = np.zeros(tuple(int(v) for v in hi_ - lo_), bool)
        occ[ix - lo_[0], iy - lo_[1], iz - lo_[2]] = True
        rv = max(1, int(round(rv_mm / g.step)))
        occ = ndimage.binary_dilation(occ, iterations=rv)
        if slices:
            # capi: ogni fetta orizzontale è un anello (gonna, gambe, busto) da
            # riempire; in 3D un guscio aperto sotto restava un disco sottile
            for kz in range(occ.shape[2]):
                if occ[:, :, kz].any():
                    sl = ndimage.binary_fill_holes(occ[:, :, kz])
                    if hull and (hull_z is None or g.lo[2] + (lo_[2] + kz) * g.step > hull_z):
                        # gonne: la fetta diventa (quasi) convessa, gambe
                        # comprese: un tubo unico, non due gambe che bucano
                        for ax_ in (1, 0, 1):
                            fw_ = np.maximum.accumulate(sl, axis=ax_)
                            bw_ = np.flip(np.maximum.accumulate(np.flip(sl, ax_), axis=ax_), ax_)
                            sl = fw_ & bw_
                    occ[:, :, kz] = sl
        if fill:
            occ = ndimage.binary_fill_holes(occ)
        if open_mm > 0:
            # via i pezzetti più sottili di open_mm (lacci, fibbie): non si
            # stampano e sembrano sporco
            occ = ndimage.binary_opening(occ, iterations=max(1, int(round(open_mm / g.step))))
        inside = ndimage.distance_transform_edt(occ)
        outside = ndimage.distance_transform_edt(~occ)
        # smooth_mm: i capi si lisciano (le pieghe dei modelli, a questa scala,
        # sembravano bozzi: «spiegazzati», 2026-12-03)
        f[lo_[0]:hi_[0], lo_[1]:hi_[1], lo_[2]:hi_[2]] = gaussian_filter(
            ((inside - outside) * g.step).astype(np.float32), max(1.0, smooth_mm / g.step))
        return f

    def mannequin_field(path, dy=0.0):
        """Un pezzo pensato per la testa del manichino (capelli, cappelli)
        sulla nostra testa: ogni punto tiene la sua distanza dalla testa."""
        import trimesh
        dat = np.load(path)
        mesh = trimesh.Trimesh(dat["v"].astype(np.float64), dat["f"], process=False)
        k_m = a / MANNEQUIN[0]
        n_pts = int(min(700_000, float(mesh.area) * (k_m / (step * 0.6)) ** 2))
        pts, _ = trimesh.sample.sample_surface(mesh, max(n_pts, 20000), seed=1)
        X, Y, Z = pts[:, 0], pts[:, 1] + dy, pts[:, 2]
        nx_ = X / MANNEQUIN[0]
        nz_ = np.where(Y >= 0, Y / MANNEQUIN[1], Y / MANNEQUIN[2])
        ny_ = -Z / MANNEQUIN[3]
        d = np.sqrt(nx_ ** 2 + ny_ ** 2 + nz_ ** 2) + 1e-9
        ux, uy, uz = nx_ / d, ny_ / d, nz_ / d
        sr = (np.abs(ux) ** n_head + np.abs(uy) ** n_head + np.abs(uz) ** n_head) ** (-1.0 / n_head)
        rr = sr + (d - 1.0)
        px_, py_, pz_ = ux * rr * a, uy * rr * b, hz + uz * rr * c_
        px_ = px_ * np.where(pz_ < hz, 1 - JAW * np.clip((hz - pz_) / c_, 0, 1) ** 2, 1.0)
        return points_field(px_, py_, pz_)

    def model_glasses(y_back):
        """Montatura (e lenti colorate) di un modello, davanti agli occhi:
        ingrossata ad almeno ~1 mm, altrimenti non si stampa."""
        import trimesh
        dat_, sg, ymid = gm
        out_f = None
        for vk, fk in (("v", "f"), ("lv", "lf")):
            if not len(dat_[fk]):
                continue
            mesh = trimesh.Trimesh(dat_[vk].astype(np.float64), dat_[fk], process=False)
            n_pts = int(min(400_000, float(mesh.area) * (sg / (step * 0.5)) ** 2))
            pts, _ = trimesh.sample.sample_surface(mesh, max(n_pts, 5000), seed=1)
            zmin = float(dat_["v"][:, 2].min())
            f_ = points_field(pts[:, 0] * sg, y_back - (pts[:, 2] - zmin) * sg, ez + (pts[:, 1] - ymid) * sg,
                              rv_mm=0.5, fill=False)
            out_f = f_ if out_f is None else np.maximum(out_f, f_)
        return out_f

    def model_hair(name):
        """Capelli da un modello di vinish.dev (CC BY 4.0, cartella hair/)."""
        return mannequin_field(HAIR_DIR / f"{name}.npz")

    # ---- capelli (stessa forma della testa, appena più grande)
    hs = ch["capelli"]
    hat_f = (mannequin_field(HATS_DIR / f"{ch['cappello']}.npz", dy=HAT_LIFT)
             if ch["cappello"] != "no" else None)

    def under_hat(hf_):
        """Col cappello i capelli restano sotto la tesa (le punte bucavano
        la cupola) (2026-12-03)."""
        if hat_f is None:
            return hf_
        zi = np.nonzero((hat_f > 0).any(axis=(0, 1)))[0]
        if not len(zi):
            return hf_
        z_b = float(g.lo[2] + zi[0] * g.step) + 1.0
        return np.minimum(hf_, z_b - g.z).astype(np.float32)

    if hs.startswith("v_"):
        add(under_hat(model_hair(hs[2:])), C["hair"])
    elif hs != "calvo":
        shell = head_f(g.x, g.y, g.z) + {"ricci": a * 0.12, "rasati": max(0.6, a * 0.025),
                                         "ciuffo": max(0.6, a * 0.035)}.get(hs, a * 0.07)
        if hs == "asimmetrico":
            # lato sinistro rasato, destro pieno
            shell = np.where(g.x < 0, head_f(g.x, g.y, g.z) + max(0.6, a * 0.025), shell).astype(np.float32)
        back_lo = {"rasati": 0.3, "corti": 0.3, "ciuffo": 0.3, "medi": -0.1, "lunghi": -0.1, "caschetto": 0.0,
                   "mossi": -0.1, "spettinati": 0.0, "asimmetrico": 0.3, "coda": 0.1, "raccolti": 0.1, "ricci": 0.6}[hs]
        ax = np.clip(np.abs(g.x) / a, 0, 1)
        z_front = hz + c_ * (0.5 - 0.28 * ax ** 2.5)
        z_back = hz - c_ * back_lo
        wb = np.clip((g.y + b * 0.35) / (b * 0.7), 0, 1)          # 0 davanti -> 1 dietro
        wb = wb * wb * (3 - 2 * wb)
        z_line = z_front * (1 - wb) + z_back * wb
        hair = cut(shell, g.z - z_line)
        z_end = None
        if hs in ("medi", "lunghi", "caschetto", "mossi", "asimmetrico", "spettinati"):
            # chioma: scende dalla calotta (stessa sezione della testa, un po'
            # più larga) fino a z_end, aperta solo davanti al viso; fondo tondo
            z_end = {"medi": hz - c_ * 0.75, "lunghi": hz - c_ - body_h * 0.35, "caschetto": hz - c_ * 0.62,
                     "mossi": hz - c_ - body_h * 0.12, "asimmetrico": hz - c_ * 0.7,
                     "spettinati": hz - c_ * 0.72}[hs]
            ra, rb_ = {"caschetto": (a * 1.12, b * 1.13), "mossi": (a * 1.16, b * 1.16),
                       "spettinati": (a * 1.13, b * 1.14)}.get(hs, (a * 1.08, b * 1.1))
            q = (np.abs(g.x / ra) ** 2.4 + np.abs(g.y / rb_) ** 2.4) ** (1 / 2.4)
            r_end = a * 0.25
            drape = np.minimum((1 - q) * min(ra, rb_), g.z - z_end - r_end * (1 - np.clip(q, 0, 1)))
            drape = np.minimum(drape, hz + c_ * 0.2 - g.z)
            # il viso resta libero: davanti si tiene solo ai lati (ciocche)
            open_face = np.minimum(-(g.y + b * 0.1), a * 0.78 - np.abs(g.x))
            drape = cut(drape, -open_face)
            if hs == "asimmetrico":
                drape = cut(drape, g.x + a * 0.1)            # solo dal lato destro
            hair = np.maximum(hair, drape.astype(np.float32))
        elif hs == "coda":
            hair = np.maximum(hair, capsule(g, (0, b * 0.95, hz + c_ * 0.15), (0, b * 1.25, hz - c_ * 0.85), a * 0.24))
        elif hs == "raccolti":
            hair = np.maximum(hair, ellipsoid(g, (0, b * 0.55, hz + c_ * 0.85), (a * 0.36, a * 0.36, a * 0.32)))
        elif hs == "ricci":
            # chioma riccia piena (2026-12-02: prima pochi pallini sparsi su una
            # calotta liscia): tanti riccioli fitti su tutta la zona dei capelli,
            # in due strati, più alti in cima; il viso resta libero
            hair = curls(hair, z_line)
        if hs in ("corti", "medi", "lunghi", "coda", "raccolti"):
            hair = locks(hair, hs, z_end)
        elif hs in ("caschetto", "mossi", "ciuffo", "asimmetrico", "spettinati"):
            hair = styled(hair, hs, z_end)
        if hs in ("rasati", "corti", "coda", "raccolti", "ciuffo"):
            # i capelli corti girano attorno all'orecchio (prima lo coprivano in alto)
            for ec_ in ear_cs:
                hair = cut(hair, -ellipsoid(g, ec_, (a * 0.3, b * 0.24 * ek, ear_rz * (1.75 if style == "punta" else 1.3))))
        add(under_hat(hair), C["hair"])

    # ---- cappello (modello di vinish.dev), sopra i capelli
    if ch["cappello"] != "no":
        # più in alto che sulla testa vera: sul pupazzetto gli occhi sono più
        # in alto e la tesa li copriva
        add(hat_f, C["hat"])

    # ---- vestiti e scarpe dei modelli (vinish.dev, CC BY 4.0): ogni altezza
    # del corpo vero va alla stessa altezza del pupazzetto (gambe corte, busto
    # tozzo); larghezza e profondità come busto e fianchi; le maniche delle
    # maglie (aperte a T nei modelli) si tolgono: restano le nostre braccia
    z_waist = z_crotch + body_h * 0.15
    z_sh = z_neck - arm_r * 1.0
    our_h = (0.0, z_shoe, z_crotch, z_waist, z_sh, z_neck)

    def leg_rings(z0, z1, r):
        """Punti di due tubi attorno alle gambe fra z0 e z1: uniti al capo
        (fette convesse) lo fanno girare attorno alle gambe del pupazzetto,
        che possono essere più larghe di quelle del modello."""
        zl = np.arange(z0, z1, g.step)
        if not len(zl):
            e = np.zeros(0)
            return e, e, e
        A, ZL = np.meshgrid(np.linspace(0, 2 * np.pi, 24, endpoint=False), zl)
        xs = np.concatenate([(sd * lx + r * np.cos(A)).ravel() for sd in (-1, 1)])
        ys = np.concatenate([(r * np.sin(A)).ravel()] * 2)
        return xs, ys, np.concatenate([ZL.ravel()] * 2)

    def paint_pattern(name, k, lab, pat, px_, py_, pz_, s_h):
        """Tessuti a motivo (quadri, pois, scozzese, fiori): la texture si
        proietta sul capo del pupazzetto (attorno al corpo e in altezza), un
        quadro grande quanto sul capo vero in proporzione: quadri dritti.
        Seguendo le pieghe del modello venivano macchie (2026-12-03)."""
        d = np.load(CLOTHES_DIR / f"{name}.npz")
        if "tex" not in d.files or not pat.any():
            return lab
        tex = d["tex"]
        tile_f = max(float(d["tile"]) * s_h, 6.0)
        r_ = float(np.median(np.hypot(px_[pat], py_[pat])))
        cen = model_colors(name, k)[2]
        th_, tw_ = tex.shape[:2]

        def proj(x_, y_, z_):
            u = np.arctan2(x_, -y_) * r_ / tile_f
            v = z_ / tile_f
            col = tex[(np.floor(np.mod(-v, 1.0) * th_).astype(int)) % th_,
                      (np.floor(np.mod(u, 1.0) * tw_).astype(int)) % tw_]
            return np.argmin(((P._lab(col.astype(np.float32))[:, None, :] - cen[None]) ** 2).sum(-1), axis=1)

        # le celle del motivo hanno il gruppo + 16: add_model le ricolora
        # dalla loro posizione (quadri dritti, non dai punti del modello)
        PROJ[name] = proj
        out = lab.astype(np.int16).copy()
        out[pat] = 16
        return out

    PROJ: dict = {}

    def load_pat(name, n):
        d = np.load(CLOTHES_DIR / f"{name}.npz")
        return d["pat"].astype(bool) if "pat" in d.files else np.zeros(n, bool)

    def bottom_garment(name):
        """Pantaloni e gonne: UNA sola scala orizzontale per tutto il capo
        (vita del modello = vita del pupazzetto), così la sagoma resta quella
        del modello: jeans dritti, palazzo larghi, joggers stretti alla
        caviglia, gonne svasate. Prima la scala cambiava con l'altezza e
        tutti i pantaloni venivano uguali, con una gobba sui fianchi
        (2026-12-03). In altezza: vita -> vita, cavallo -> cavallo e l'orlo
        sopra le scarpe (si vedono)."""
        pts = np.load(CLOTHES_DIR / f"{name}.npz")["p"].astype(np.float64)
        X, Y, Z = pts[:, 0], pts[:, 1], pts[:, 2]
        lab = model_colors(name, 2)[1]
        pat = load_pat(name, len(X))
        cords_ = name in WAIST_CORDS and int(lab.max()) >= 1
        if cords_:
            keep_ = lab == 0
            X, Y, Z, pat, lab = X[keep_], Y[keep_], Z[keep_], pat[keep_], lab[keep_]
        top_ = float(Y.max())
        waist = Y > top_ - 0.04
        wx_ = float(np.abs(X[waist]).max())
        zf, zb = float(Z[waist].max()), float(Z[waist].min())
        # la parte più larga fra busto e gambe (con le gambe più larghe del
        # busto la gonna finiva DENTRO le gambe)
        s_x = (max(tw / 2, lx + leg_r * 0.85) + 0.5) / wx_
        s_y = (max(td / 2, leg_r * 0.85) + 0.5) / max((zf - zb) / 2, 1e-3)
        hreal = Y + (1.0 - top_)
        z_hem = z_shoe + 0.4
        zz = np.interp(hreal, (0.0, 0.08, 0.80, 1.0), (z_hem - 0.3, z_hem, z_crotch, z_waist))
        px_, py_ = X * s_x, -(Z - (zf + zb) / 2) * s_y
        lab_pts = (px_, py_, zz, paint_pattern(name, 2, lab, pat, px_, py_, zz, s_x))
        skirt_ = "skirt" in name
        if skirt_:
            # le gambe dentro la gonna (anelli appena più larghi): la gonna le
            # avvolge invece di farsi bucare
            rx_, ry_, rz_ = leg_rings(float(zz.min()), z_crotch, leg_r * 0.85 + 0.4)
            px_, py_, zz = np.concatenate([px_, rx_]), np.concatenate([py_, ry_]), np.concatenate([zz, rz_])
        f = points_field(px_, py_, zz, rv_mm=0.6, slices=True, hull=skirt_, smooth_mm=1.0)
        if cords_:
            f, lab_pts = front_cords(f, lab_pts, 1, tw * 0.08, z_waist - 0.6, z_crotch - leg_r * 1.4, knot=True)
        return f, lab_pts

    def front_pts(f, dx, z_top, z_bot, out=0.25):
        """Punti appena davanti alla stoffa (campo f) lungo x = dx."""
        cx_l, cy_l, cz_l = [], [], []
        ix = int(round((dx - g.lo[0]) / g.step))
        for zc_ in np.arange(z_bot, z_top, g.step * 0.5):
            iz = int(round((zc_ - g.lo[2]) / g.step))
            if not (0 <= ix < g.shape[0] and 0 <= iz < g.shape[2]):
                continue
            col_ = np.nonzero(f[ix, :, iz] > 0)[0]
            if len(col_):
                cx_l.append(dx)
                cy_l.append(g.lo[1] + col_[0] * g.step - out)
                cz_l.append(zc_)
        return np.array(cx_l), np.array(cy_l), np.array(cz_l)

    def shirt_front(f, n_btn, z_hem_):
        """Camicia: colletto a due punte, abbottonatura in rilievo al centro
        e i bottoni."""
        for s_ in (-1, 1):
            f = np.maximum(f, cone(g, (s_ * neck_r * 1.1, -neck_r * 0.2, z_neck + 0.6),
                                   (s_ * neck_r * 0.3, -td / 2 - 0.5, z_neck - body_h * 0.14), 1.3, 0.7))
            f = np.maximum(f, cone(g, (s_ * neck_r * 1.1, neck_r * 0.5, z_neck + 0.6),
                                   (s_ * neck_r * 1.1, -neck_r * 0.2, z_neck + 0.6), 1.3, 1.3))
        z_top_ = z_neck - body_h * 0.10
        z_bot_ = z_hem_ + 1.0 if n_btn > 3 else z_neck - body_h * 0.32
        px, py, pz = front_pts(f, 0.0, z_top_, z_bot_, out=0.1)
        if len(px):
            # abbottonatura: una striscia appena in rilievo
            for dx_ in (-0.6, 0.0, 0.6):
                f = np.maximum(f, points_field(px + dx_, py, pz, rv_mm=0.4, fill=False))
            for zb_ in np.linspace(z_top_ - 0.8, z_bot_ + 0.6, n_btn):
                k_ = int(np.argmin(np.abs(pz - zb_)))
                f = np.maximum(f, cone(g, (0.0, py[k_] - 0.2, pz[k_]), (0.0, py[k_] - 0.45, pz[k_]), 0.65, 0.6))
        return f

    def vstripes(name, lab_pts):
        """Righine verticali dritte fra il primo colore e quello più blu: le
        celle dei due colori si ricolorano dalla posizione attorno al busto."""
        rgb_ = model_colors(name, 4)[0]
        if len(rgb_) < 2:
            return lab_pts
        jb = 1 + int(np.argmax(rgb_[1:, 2] - rgb_[1:, 0]))
        per, wid = VSTRIPES[name]
        px_, py_, pz_, lb_ = lab_pts
        r_ = float(np.median(np.hypot(px_, py_)))

        def proj(x_, y_, z_):
            u = np.arctan2(x_, -y_) * r_
            return np.where(np.mod(u + wid / 2, per) < wid, jb, 0)

        PROJ[name] = proj
        lb_ = np.asarray(lb_).astype(np.int16).copy()
        # tutto tranne la cintura (il colore più "cuoio")
        warm = rgb_[:, 0] - rgb_[:, 2]
        jw = int(np.argmax(warm)) if warm.max() > 40 else -1
        lb_[(lb_ != jw) & (lb_ < 16)] = 16
        return (px_, py_, pz_, lb_)

    def stripe_bands(lab2, hreal_, X_, zz_):
        """Fasce delle righe: (z0, z1, colore) dal fondo alla cima del capo
        (lab2: gruppo di colore, su 2, di ogni punto)."""
        tor = np.abs(X_) < 0.15
        tor &= (hreal_ > 0.95) & (hreal_ < 1.40)
        b_ = np.floor(hreal_[tor] / 0.005).astype(int)
        L_ = lab2[tor]
        seq = [int(np.bincount(L_[b_ == k]).argmax()) for k in np.unique(b_)]
        runs, cur = [], 1
        for a_, c_ in zip(seq, seq[1:]):
            if a_ == c_:
                cur += 1
            else:
                runs.append(cur)
                cur = 1
        run_m = float(np.median(runs)) * 0.005 if runs else 0.05
        half = max(run_m * (z_sh - z_waist) / 0.44, STRIPE_MIN_MM)
        z0_, z1_ = float(zz_.min()) - 1.0, z_neck + 3.0
        j0 = seq[0] if seq else 0
        out, k_ = [], 0
        z_ = z0_
        while z_ < z1_:
            out.append((z_ if k_ else -1e9, z_ + half if z_ + half < z1_ else 1e9, j0 if k_ % 2 == 0 else 1 - j0))
            z_ += half
            k_ += 1
        return out

    def front_cords(f, lab_pts, j, dx, z_top, z_bot, knot=False):
        """Due cordini uguali sul davanti (felpa, pantaloni della tuta), a
        x = +-dx, appoggiati alla stoffa, dal più alto al più basso; col
        nodino in fondo se knot."""
        sides = [front_pts(f, sd * dx, z_top, z_bot) for sd in (-1, 1)]
        cx_a, cy_a, cz_a = (np.concatenate([c[i] for c in sides]) for i in range(3))
        if not len(cx_a):
            return f, lab_pts
        f = np.maximum(f, points_field(cx_a, cy_a, cz_a, rv_mm=0.45, fill=False))
        if knot:
            for sd in (-1, 1):
                m_ = cx_a * sd > 0
                if m_.any():
                    k_ = int(np.argmin(np.where(m_, cz_a, np.inf)))
                    f = np.maximum(f, cone(g, (cx_a[k_], cy_a[k_], cz_a[k_]),
                                           (cx_a[k_], cy_a[k_], cz_a[k_] - 0.2), 0.6, 0.6))
                    cx_a = np.append(cx_a, [cx_a[k_]] * 2)
                    cy_a = np.append(cy_a, [cy_a[k_] - 0.5, cy_a[k_]])
                    cz_a = np.append(cz_a, [cz_a[k_] - 0.1, cz_a[k_] - 0.7])
        lab_pts = tuple(np.concatenate([a, b]) for a, b in
                        zip(lab_pts, (cx_a, cy_a, cz_a, np.full(len(cx_a), j, lab_pts[3].dtype))))
        return f, lab_pts

    def garment(name):
        info = cidx[name]
        if info["kind"] == "bottom":
            return bottom_garment(name)
        # maglie, vestiti, divise (2026-12-03): UNA scala per il busto, presa
        # sul petto (spalle -> spalle), e per le gambe delle divise una presa
        # sui fianchi; niente più compressioni diverse a ogni altezza (gobbe
        # sui fianchi, orli a campana, capi tutti uguali). L'orlo di maglie e
        # vestiti avvolge le gambe (fette convesse con le gambe dentro).
        pts = np.load(CLOTHES_DIR / f"{name}.npz")["p"].astype(np.float64)
        X, Y, Z = pts[:, 0], pts[:, 1], pts[:, 2]
        lab = model_colors(name, 2 if name in STRIPES else 4)[1]
        pat = load_pat(name, len(X))
        kind = info["kind"]
        top_ = info["top"]
        hreal = Y + (1.44 - info.get("sh", top_ - 0.06))
        cord_j = None
        if "hoodie" in name:
            # felpa (2026-12-03): il cappuccio del modello è alzato e sulla
            # testa grande del pupazzetto finiva schiacciato sul collo: lo
            # abbasso sulla schiena (ribaltato all'indietro dalla nuca). I
            # cordini del modello (pochi punti, storti) li tolgo: li disegno
            # io, uguali e simmetrici
            rgb_ = model_colors(name, 4)[0]
            if len(rgb_) > 1:
                cord_j = 1 + int(np.argmax(rgb_[1:].sum(1)))
                drop = lab == cord_j
                X, Y, Z, hreal, lab, pat = X[~drop], Y[~drop], Z[~drop], hreal[~drop], lab[~drop], pat[~drop]
            nb = (hreal > 1.42) & (hreal < 1.50)
            z0 = float(Z[nb].min()) if nb.any() else float(Z.min())
            hood = hreal > 1.50
            th = np.radians(165)
            dz, dh = Z[hood] - z0, hreal[hood] - 1.50
            Z = Z.copy()
            hreal = hreal.copy()
            Z[hood] = z0 + (dz * np.cos(th) - dh * np.sin(th)) * 0.8
            hreal[hood] = 1.50 + dz * np.sin(th) + dh * np.cos(th)
        keep = sleeve_cut(X, hreal)
        # maniche del modello lungo le NOSTRE braccia (dritte lungo i
        # fianchi): ogni punto tiene la distanza dall'attaccatura e lo
        # scostamento dall'asse della manica, così restano polsini, quadri e
        # righe (prima le maniche si buttavano: braccia a tinta unita)
        sl_x, sl_y, sl_z, sl_l, sl_p = [], [], [], [], []
        sl_fill = []
        # scala del busto (come sotto): le maniche spesse in proporzione al
        # capo vero, non solo un po' più del braccio; la felpa sembrava un
        # busto gonfio con le braccine (2026-12-03)
        ch_ = keep & (hreal > 1.2) & (hreal < 1.38) & (np.abs(X) < 0.23)
        s_t0 = (tw / 2 + 0.9) / float(np.abs(X[ch_ if ch_.sum() >= 50 else keep]).max())
        for sd in (-1, 1):
            m_ = ~keep & (hreal > 0.6) & (np.sign(X) == sd)
            if m_.sum() < 200:
                continue
            t_, n_ = sleeve_frame(X[m_] * sd, hreal[m_])
            n_ = n_ - np.median(n_)
            zr = Z[m_] - np.median(Z[m_])
            r_real = max(float(np.median(np.hypot(n_, zr))), 0.02)
            sh_ = np.array([sd * (tw / 2 + arm_r * 0.2), 0.0, z_neck - arm_r * 1.3])
            wr_ = np.array([sd * (tw / 2 + arm_r * 1.6 + arm_out), -arm_r * 0.1, z_crotch + arm_r * 0.6])
            la = float(np.linalg.norm(wr_ - sh_))
            da = (wr_ - sh_) / la
            pa = np.array([-da[2], 0.0, da[0]])
            if pa[0] * sd < 0:
                pa = -pa
            k_r = max(arm_r * 1.22 / r_real, s_t0 * SLEEVE_BODY)
            ok = (t_ > -0.03) & (t_ < ARM_REAL * 1.02)
            tt = np.clip(t_[ok], 0, None) * la / ARM_REAL
            pos = sh_[None] + da[None] * tt[:, None] + pa[None] * (n_[ok] * k_r)[:, None]
            sl_x.append(pos[:, 0])
            sl_y.append(pos[:, 1] - zr[ok] * k_r)
            sl_z.append(pos[:, 2])
            sl_l.append(lab[m_][ok])
            # parte alta della manica piena come a metà braccio: dalla spalla
            # al centro della manica, raggio della manica (in alto il modello
            # la lascia sottile e si vedeva una fessura) (2026-12-03)
            mid_ = (tt > la * 0.3) & (tt < la * 0.6)
            if mid_.sum() > 50:
                q_ = np.stack([pos[mid_, 0], pos[mid_, 1] - zr[ok][mid_] * k_r, pos[mid_, 2]], 1)
                c_ = q_.mean(0)
                d_ = q_ - c_
                d_ = d_ - np.outer(d_ @ da, da)
                r_s = float(np.quantile(np.linalg.norm(d_, axis=1), 0.6))
                sl_fill.append((sh_ + (c_ - sh_ - da * ((c_ - sh_) @ da)), c_, r_s))
            sl_p.append(pat[m_][ok])
        X, Y, Z, hreal, lab, pat = X[keep], Y[keep], Z[keep], hreal[keep], lab[keep], pat[keep]

        def span(sel, fallback):
            if sel.sum() < 50:
                sel = fallback
            return float(np.abs(X[sel]).max()), float(Z[sel].max()), float(Z[sel].min())

        allp = np.ones_like(X, bool)
        cx_, cf_, cb_ = span((hreal > 1.2) & (hreal < 1.38) & (np.abs(X) < 0.23), allp)
        if kind == "top":
            # polsini del modello rimasti accanto ai fianchi: allargavano l'orlo
            # in due alette (dolcevita) (2026-12-03)
            ok_ = ~((hreal < 1.2) & (np.abs(X) > cx_ * 1.12))
            X, Y, Z, hreal, lab, pat = X[ok_], Y[ok_], Z[ok_], hreal[ok_], lab[ok_], pat[ok_]
            allp = np.ones_like(X, bool)
        s_t = (tw / 2 + 0.9) / cx_
        d_t = (td / 2 + 0.9) / max((cf_ - cb_) / 2, 1e-3)
        c_t = (cf_ + cb_) / 2
        if kind == "suit":
            hx_, hf_, hb_ = span((hreal > 0.82) & (hreal < 0.92), allp)
            s_l = (max(tw / 2, lx + leg_r * 0.85) + 0.6) / hx_
            d_l = (max(td / 2, leg_r * 0.85) + 0.6) / max((hf_ - hb_) / 2, 1e-3)
            c_l = (hf_ + hb_) / 2
        else:
            s_l, d_l, c_l = s_t, d_t, c_t
        t = np.clip((hreal - 0.80) / 0.15, 0, 1)                     # 0 gambe -> 1 busto
        sx = s_l * (1 - t) + s_t * t
        sy = d_l * (1 - t) + d_t * t
        cz = c_l * (1 - t) + c_t * t
        z_hem = z_shoe + 0.4
        zz = np.interp(hreal, REAL_H, (z_hem - 0.3, z_hem) + our_h[2:])
        over = hreal > REAL_H[-1]                                    # colletti, cappucci
        zz[over] = z_neck + (hreal[over] - REAL_H[-1]) * (z_neck - z_sh) / (REAL_H[-1] - REAL_H[-2])
        px_, py_ = X * sx, -(Z - cz) * sy
        ax_, ay_, az_ = np.concatenate([px_] + sl_x), np.concatenate([py_] + sl_y), np.concatenate([zz] + sl_z)
        lab_pts = (ax_, ay_, az_, paint_pattern(name, 4, np.concatenate([lab] + sl_l),
                                                np.concatenate([pat] + sl_p), ax_, ay_, az_, s_t))
        z_leg_top = z_crotch + leg_r * 0.5
        if kind == "suit":
            # le gambe dei pantaloni restano due; sopra il cavallo fette piene
            f = points_field(px_, py_, zz, rv_mm=0.6, slices=True, hull=True, hull_z=z_leg_top, smooth_mm=1.1)
            if "coveralls" not in name:
                # giacca e pantaloni dello stesso colore sembravano una tuta
                # unica: la giacca un po' più in fuori, col suo orlo a gradino
                # (2026-12-03)
                z_j = float(np.interp(0.76, REAL_H, (z_hem - 0.3, z_hem) + our_h[2:]))
                f = np.where(g.z > z_j, f + 0.5, f)
                # e un solco all'orlo: si legge anche sul blu scuro
                f = np.where(np.abs(g.z - z_j - 0.2) < 0.45, f - 0.6, f).astype(np.float32)
        else:
            # con i pantaloni del modello sotto niente anelli sulle gambe: stavano
            # appena sotto la stoffa dei pantaloni e i quadri della maglia ci
            # spuntavano sopra (taglio maglia/pantaloni sporco) (2026-12-03)
            if zz.min() < z_leg_top and (m_bottom is None or kind == "dress"):
                r_ = leg_r * 0.85 + 0.4 if kind == "dress" else leg_r + 0.6
                rx_, ry_, rz_ = leg_rings(max(float(zz.min()), z_shoe), z_leg_top, r_)
                px_, py_, zz = np.concatenate([px_, rx_]), np.concatenate([py_, ry_]), np.concatenate([zz, rz_])
            f = points_field(px_, py_, zz, rv_mm=0.6, slices=True, hull=True, smooth_mm=1.1)
        if sl_x:
            # manica: un tubo attorno al braccio (aperto ai polsini)
            f = np.maximum(f, points_field(np.concatenate(sl_x), np.concatenate(sl_y), np.concatenate(sl_z),
                                           rv_mm=0.55, slices=True, smooth_mm=0.8))
            for a_, b_, r_s in sl_fill:
                f = np.maximum(f, cone(g, a_, b_, r_s, r_s))
        if cord_j is not None:
            # cordini: due, uguali, dal collo giù sul petto; ben separati e
            # sotto la scollatura (più in alto si univano sotto il collo)
            f, lab_pts = front_cords(f, lab_pts, cord_j, tw * 0.15, z_neck - body_h * 0.10,
                                     z_neck - body_h * 0.40)
        if name in SHIRT_FRONT:
            f = shirt_front(f, SHIRT_FRONT[name], float(zz.min()))
        if name in VSTRIPES:
            lab_pts = vstripes(name, lab_pts)
        if name in STRIPES:
            return f, ("bands", stripe_bands(lab, hreal, X, zz))
        return f, lab_pts

    def shoes(name):
        pts = np.load(CLOTHES_DIR / f"{name}.npz")["p"].astype(np.float64)
        X, Y, Z = pts[:, 0], pts[:, 1], pts[:, 2]
        lab = model_colors(name, 3)[1]
        # scarpe da pupazzetto: grosse e larghe, ma l'altezza segue la
        # lunghezza (prima era fissa a 3,6 mm: alte, basse e ballerine
        # uguali). Il tallone sotto la gamba, la punta che sporge davanti.
        side = np.where(X >= 0, 1.0, -1.0)
        xc = np.where(side > 0, X[side > 0].mean(), X[side < 0].mean())
        z_heel, z_len = float(Z.min()), float(np.ptp(Z))
        ky = leg_r * 4.4 / z_len
        kx = leg_r * 2.6 / (2 * float(np.abs(X - xc).max()))
        kz = ky * 1.15
        sx_, sy_, sz_ = side * lx + (X - xc) * kx, -(Z - (z_heel + 0.3 * z_len)) * ky, Y * kz
        # il collo della scarpa (alte, da basket) attorno alla caviglia: la
        # gamba del pupazzetto è più grossa, lo spingo fuori o resta dentro
        dx_, rr_ = sx_ - side * lx, np.hypot(sx_ - side * lx, sy_)
        rl = leg_r * 0.9 + 0.4
        up = (sz_ > z_shoe * 0.7) & (rr_ < rl)
        k_ = np.where(up, rl / np.maximum(rr_, 1e-6), 1.0)
        sx_, sy_ = side * lx + dx_ * k_, sy_ * k_
        f = points_field(sx_, sy_, sz_, rv_mm=0.4, slices=True,      # vuote dentro: ogni fetta piena
                         open_mm=0.0 if name in ("flip-flops", "leather-sandal") else 0.8)
        return f, ("bands", shoe_bands(Y, lab, kz))

    def shoe_bands(Y, lab, kz):
        """Colori della scarpa a FASCE orizzontali (2026-12-03): battistrada,
        bordo della suola, tomaia, letti dal modello dal basso in alto. A
        macchie (lacci, strisce) la suola veniva confusa; a fasce ogni strato
        della stampa ha un solo colore della scarpa. -> [(z0, z1, gruppo)]"""
        bw = 0.005
        dom = []
        for b0 in np.arange(0.0, float(Y.max()) + bw, bw):
            sel = (Y >= b0) & (Y < b0 + bw)
            dom.append(int(np.bincount(lab[sel]).argmax()) if sel.sum() >= 20 else (dom[-1] if dom else 0))
        segs = []                                    # fasce della suola (sotto 6 cm)
        for i, d_ in enumerate(dom):
            y0 = i * bw
            if y0 >= 0.06:
                break
            if segs and segs[-1][2] == d_:
                segs[-1][1] = y0 + bw
            else:
                segs.append([y0, y0 + bw, d_])
        # fasce troppo sottili (meno di 8 mm veri) unite alla vicina
        merged = []
        for sg in segs:
            if merged and (sg[1] - sg[0] < 0.008 or merged[-1][1] - merged[-1][0] < 0.008):
                if sg[1] - sg[0] > merged[-1][1] - merged[-1][0]:
                    merged[-1][2] = sg[2]
                merged[-1][1] = sg[1]
            else:
                merged.append(list(sg))
        merged = merged[:2]
        top_y = merged[-1][1] if merged else 0.0
        above = lab[Y >= top_y]
        upper = int(np.bincount(above).argmax()) if len(above) else (merged[-1][2] if merged else 0)
        if merged and merged[-1][2] == upper:
            merged.pop()
            top_y = merged[-1][1] if merged else 0.0
        bands = [(z0 * kz, z1 * kz, d_) for z0, z1, d_ in merged]
        bands.append((top_y * kz, 1e9, upper))
        return [((-1e9 if i == 0 else b[0]), b[1], b[2]) for i, b in enumerate(bands)]

    def label_volume(px_, py_, pz_, lab):
        """Gruppo di colore del punto del capo più vicino, cella per cella
        (-1 fuori dal riquadro del capo)."""
        from scipy import ndimage
        ix = np.round((px_ - g.lo[0]) / g.step).astype(int)
        iy = np.round((py_ - g.lo[1]) / g.step).astype(int)
        iz = np.round((pz_ - g.lo[2]) / g.step).astype(int)
        ok = (ix >= 0) & (iy >= 0) & (iz >= 0) & (ix < g.shape[0]) & (iy < g.shape[1]) & (iz < g.shape[2])
        ix, iy, iz, lab = ix[ok], iy[ok], iz[ok], lab[ok]
        out = np.full(g.shape, -1, np.int8)
        if not len(ix):
            return out
        lo_ = np.maximum([ix.min() - 6, iy.min() - 6, iz.min() - 6], 0)
        hi_ = np.minimum([ix.max() + 7, iy.max() + 7, iz.max() + 7], g.shape)
        L = np.full(tuple(int(v) for v in hi_ - lo_), -1, np.int8)
        lab = np.asarray(lab).astype(np.int8)
        L[ix - lo_[0], iy - lo_[1], iz - lo_[2]] = lab
        idx = ndimage.distance_transform_edt(L < 0, return_distances=False, return_indices=True)
        # bordi fra i colori più puliti (righe e quadri meno sfrangiati)
        out[lo_[0]:hi_[0], lo_[1]:hi_[1], lo_[2]:hi_[2]] = ndimage.median_filter(L[tuple(idx)], size=3)
        return out

    def add_model(res, role):
        """Il capo col suo primo colore; gli altri colori (quadri, righe,
        suole, lacci) come una pelle di 1 mm sopra, dove i punti del modello
        hanno quel colore."""
        f, lp = res
        if isinstance(lp[0], str) and lp[0] == "bands":
            # scarpe: ogni fascia di altezza tutta di un colore
            for z0, z1, j in lp[1]:
                key = role if j == 0 else f"{role}{j + 1}"
                fb = np.minimum(f, np.minimum(g.z - z0, z1 - g.z)).astype(np.float32)
                add(fb, C.get(key, C[role]))
            return
        add(f, C[role])
        F_IN[role] = f
        n_ = mc.get(role, 1)
        if n_ < 2:
            return
        lv = label_volume(*lp)
        proj = PROJ.get(MODEL_NAME[role])
        even = ("even" in np.load(CLOTHES_DIR / f"{MODEL_NAME[role]}.npz").files
                or MODEL_NAME[role] in VSTRIPES)
        if proj is not None:
            sel = (lv == 16) & (f > -1.5) & (f < 1.5)
            ii = np.nonzero(sel)
            lv[ii] = proj(g.x[ii[0], 0, 0], g.y[0, ii[1], 0], g.z[0, 0, ii[2]]).astype(np.int8)
        for j in range(1, n_):
            key = f"{role}{j + 1}"
            if C.get(key, C[role]) == C[role]:
                continue
            # appena SOPRA la superficie del capo (0,25 mm): alla stessa
            # altezza restava coperto da una pellicola del primo colore
            # (fuori dalla zona un valore appena negativo: con -5 lo
            # sfumato di add() cancellava quasi tutto lo strato sottile)
            shell = np.minimum(f + 0.3, 1.5 - f)
            # zona allargata di una cella: fra due colori non resta una fessura
            # del primo colore (righe nere fra due bianchi)
            from scipy.ndimage import binary_dilation
            # scacchi a quadri uguali (flanella): senza allargare, se no i
            # quadri sopra mangiano quelli sotto
            zone = (lv == j) if even else binary_dilation(lv == j)
            if role == "top" and "bottom" in F_IN:
                # dove la maglia sta sotto i pantaloni i suoi colori non
                # spuntano dalla stoffa dei pantaloni (macchie sotto l'orlo)
                zone = zone & (F_IN["bottom"] < f)
            fj = np.where(zone, shell, np.minimum(shell, -0.6)).astype(np.float32)
            add(fj, C[key])

    F_IN: dict = {}
    MODEL_NAME = {"top": m_top, "bottom": m_bottom, "shoes": ch["scarpe_m"]}
    if m_bottom is not None:
        add_model(garment(m_bottom), "bottom")
    if m_top is not None:
        add_model(garment(m_top), "top")
    if ch["scarpe_m"] != "no":
        if ch["scarpe_m"] in ("flip-flops", "leather-sandal"):
            # sandali: il piede nudo fra le strisce
            for s in (-1, 1):
                add(rbox(g, (s * lx, -leg_r * 0.8, 1.4 + leg_r * 0.25), (leg_r * 0.9, leg_r * 1.7, leg_r * 0.25),
                         leg_r * 0.22), C["skin"])
        add_model(shoes(ch["scarpe_m"]), "shoes")
    if m_bottom is not None or m_top is not None:
        comps.extend(hands_q)

    # ---- occhiali: montatura davanti agli occhi; stanghette lungo il fianco
    # della testa, SOPRA l'orecchio, e giù dietro l'orecchio
    if glasses:
        rx, rz, w = frx, frz, fw
        # stanghetta larga almeno 1,5 mm: più sottile si spezzava in puntini
        # nell'anteprima (griglia da 0,6 mm) e da un lato spariva (2026-12-02)
        rt = max(0.75, w * 0.5)
        # con i capelli lisci la stanghetta passa SOPRA la chioma (dentro non
        # si vedeva); coi ricci passa sotto, come nella realtà
        hair_t = {"calvo": 0.0, "ricci": 0.0, "rasati": max(0.6, a * 0.025),
                  "ciuffo": max(0.6, a * 0.035)}.get(hs, a * 0.07) + (
            0.0 if hs in ("calvo", "ricci") else 0.3)
        gl = None
        for s in (-1, 1):
            y = min(face_y(s * (ex - rx * 0.6), ez), face_y(s * (ex + rx * 0.6), ez)) - 0.3
            fr = lens_frame(g, (s * ex, y, ez), rx, rz, w, 1.5, fn, s, **gx) if gm is None else model_glasses(y)
            x_end = ex + rx * 0.9
            # angolo del bordo esterno della lente sulla testa
            phi0 = float(np.degrees(np.arctan2(face_y(x_end, zt), x_end)))
            out = rt + 0.3
            pts = [(s * x_end, y + 0.2, zt)]
            for i, ph in enumerate(np.linspace(phi0 + 8, 12, 9)):
                pts.append(surf(float(ph), zt, s, out=out + hair_t * i / 8))
            # gancio dietro l'orecchio
            pts.append(surf(20, zt - ear_rz * 0.5, s, out=out * 0.8 + hair_t))
            pts.append(surf(24, zt - ear_rz * 1.1, s, out=out * 0.6 + hair_t))
            arm = tube(pts, [rt] * len(pts))
            gl = np.maximum(fr, arm) if gl is None else np.maximum(gl, np.maximum(fr, arm))
        yb = face_y(0, ez + rz * 0.3) - 0.3
        gl = np.maximum(gl, capsule(g, (-(ex - rx), yb, ez + rz * 0.3), (ex - rx, yb, ez + rz * 0.3), w * 0.5))
        if ch["occhiali"] == "aviatore":
            # aviatore: secondo ponte sopra, da lente a lente
            zb2 = ez + rz * 0.92
            yb2 = face_y(0, zb2) - 0.3
            gl = np.maximum(gl, capsule(g, (-ex, yb2, zb2), (ex, yb2, zb2), w * 0.42))
        add(gl, C["glasses"])

    # ---- unione e colori: dalla parte più importante alla meno importante,
    # ognuna prende quello che non è già preso
    by_col: Dict[int, list] = {}
    taken = None
    for q, col in reversed(comps):
        piece = q - taken if taken is not None else q
        if not piece.is_empty():
            by_col.setdefault(col, []).append(piece)
        taken = q if taken is None else taken + q
    del comps
    if taken is None or taken.is_empty():
        raise ValueError("Non riesco a costruire il pupazzetto con queste scelte.")
    solid = taken
    pieces = []
    for col, lst in by_col.items():
        u = m3.Manifold.batch_boolean(lst, m3.OpType.Add) if len(lst) > 1 else lst[0]
        keep = [q for q in u.decompose() if q.volume() >= P.MIN_PIECE_MM3]
        if keep:
            pieces.append((col, m3.Manifold.batch_boolean(keep, m3.OpType.Add) if len(keep) > 1 else keep[0]))
    base_c = max(pieces, key=lambda cp: cp[1].volume())[0] if base_over is None else base_over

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
    names = ("capelli", "barba", "occhiali", "sotto", "maniche")
    chosen = ", ".join(f"{k} {ch[k]}" for k in names)
    ctx.notes.append(f"Pupazzetto a kit: {chosen}. Ogni scelta si cambia in «Forma e misure».")
    ctx.notes.append("Si stampa con i supporti attivi (li accendo io) e strati da 0,12-0,16 mm.")
    process_set = {"enable_support": "1"}
    if ncol > 1:
        process_set["support_filament"] = str(base_c + 1)
        process_set["support_interface_filament"] = str(base_c + 1)
    return _model(out, cols_out, [l for l, _c in P.FIGURE_COLORS], ctx.notes,
                  image_png=meas["shown_png"], process_set=process_set,
                  auto_colors=auto and ncol > 1, sizes={"kit": 1.0},
                  extra={"parts": [{"key": k, "label": PART_LABELS[k], "filament": int(C[k])} for k in present]
                         + ([{"key": "base", "label": PART_LABELS["base"], "filament": int(base_c)}]
                            if p.get("base") == "basetta" else [])})
