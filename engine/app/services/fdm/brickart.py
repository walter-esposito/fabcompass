"""Da una foto a un set di mattoncini da costruire (2026-12-09).

La foto diventa una griglia di bottoncini (passo 8 mm) e poi un set di
piastrine 1xN (N = 1, 2, 3, 4, 6, 8) delle misure dei mattoncini da
costruzione piu' diffusi, da stampare un colore alla volta e montare con le
istruzioni strato per strato.

- «mosaico»: un quadretto piatto. Sotto, uno strato di piastrine per colonne
  (la base, nel colore piu' usato); sopra, la foto con piastrine per righe:
  ogni piastrina di sopra appoggia su piu' piastrine di sotto, che cosi'
  restano unite.
- «rilievo»: come il mosaico, ma ogni bottoncino ha un'altezza presa dalla
  profondita' stimata della foto (stesso modello dei rilievi da foto): gli
  strati si alternano righe/colonne, ognuno tiene quello sotto.

Con «solo il soggetto» lo sfondo si toglie (ritaglio U²-Net come le altre
idee da foto) e il set prende la forma della figura.

I pezzi da stampare sono quelli di bricks3d.brick_solid (piastrina 1xN con
bottoncini e perni, gioco regolabile). Nessun marchio: nell'interfaccia
solo «mattoncini» e «piastrine». Codice originale.
"""

from __future__ import annotations

import io
import math
from typing import Dict, List, Optional, Tuple

import numpy as np
import trimesh
from PIL import Image, ImageDraw, ImageFilter

from . import bricks3d as B
from . import cutout
from .photo_color import rgb_to_lab

RUNS = (8, 6, 4, 3, 2, 1)      # lunghezze delle piastrine 1xN
MIN_W, MAX_W = 8, 192          # bottoncini in larghezza
MAX_H = 256
MAX_LAYERS = 8                 # strati del rilievo sopra la base
MAX_COLORS = 12                # colori al massimo (poi si possono unire)
PX = 8                         # pixel per bottoncino per la foto «a fumetto»
PLATE_H = B.HEIGHTS["piastrina"]
DENSITY = 1.24                 # g/cm3 (PLA)
BED_MARGIN = 8.0
BED_GAP = 2.5


class BrickArtError(ValueError):
    pass


# ------------------------------------------------------------ dalla foto alla griglia

def _grid(data: bytes, width: int, n_colors: int, subject: bool, colors: Optional[List[str]],
          close: bool = False) -> Tuple[np.ndarray, np.ndarray, Image.Image, List[str]]:
    """(indice colore per cella o -1 se vuota, palette RGB, foto usata, note)."""
    notes: List[str] = []
    try:
        im = cutout.load_image(data)
    except Exception as exc:
        raise BrickArtError("Non riesco a leggere la foto: usa un JPG o un PNG.") from exc
    if subject:
        mask, rgb, how = cutout.subject_mask(data, "auto")
        if how == "sfondo":
            notes.append("Ritaglio automatico non disponibile: ho stimato lo sfondo dai bordi della foto.")
        try:
            mask, rgb = cutout.crop_to(mask, rgb)
        except ValueError as exc:
            raise BrickArtError(str(exc)) from exc
    else:
        rgb = cutout.rgb_on_white(im) if cutout.has_alpha(im) else im.convert("RGB")
        mask = np.ones((rgb.height, rgb.width), bool)
    fg0 = _subject(data, rgb.size) if not subject else None
    if fg0 is not None and close:
        # Avvicina al soggetto (2026-12-09): con lo sfondo intero il viso
        # occupava meta' della larghezza, cioe' la meta' dei bottoncini, e
        # perdeva dettaglio; si tiene un bordo di sfondo attorno al soggetto.
        ys, xs = np.nonzero(fg0)
        m = int(0.06 * max(xs.max() - xs.min(), ys.max() - ys.min()))
        x0, x1 = max(0, xs.min() - m), min(rgb.width, xs.max() + 1 + m)
        y0, y1 = max(0, ys.min() - m), min(rgb.height, ys.max() + 1 + m)
        if (x1 - x0) * (y1 - y0) < 0.9 * rgb.width * rgb.height:
            rgb = rgb.crop((int(x0), int(y0), int(x1), int(y1)))
            mask = mask[y0:y1, x0:x1]
            fg0 = fg0[y0:y1, x0:x1]
            notes.append("Ho avvicinato l'inquadratura al soggetto: più bottoncini per il soggetto, meno per lo sfondo.")
    w = int(min(MAX_W, max(MIN_W, width)))
    h = int(max(1, round(w * rgb.height / max(1, rgb.width))))
    if h > MAX_H:
        w = max(MIN_W, int(w * MAX_H / h))
        h = MAX_H
        notes.append(f"La foto è molto alta: l'ho stretta a {w} bottoncini di larghezza.")
    # Prima la foto diventa «a fumetto», poi i bottoncini (2026-12-09, idea
    # dell'utente: con la media dei colori per bottoncino una faccia usciva
    # sbiadita e a puntini). A PX pixel per bottoncino: un filo di contrasto
    # e di colore, un filtro che toglie la grana senza sfumare i bordi, ogni
    # pixel al colore del set piu' vicino (a occhio, in Lab) e poi ogni
    # bottoncino prende il colore che ha piu' pixel nella sua zona.
    hw, hh = w * PX, h * PX
    work = rgb.resize((hw, hh), Image.LANCZOS)
    bm = np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).resize((hw, hh), Image.BILINEAR)) > 127
    # Con lo sfondo tenuto, il soggetto conta di piu' (2026-12-09: lo sfondo
    # sfocato, meta' della foto, si prendeva quasi tutti i colori e il viso
    # si rovinava): il contrasto si misura sul soggetto, lo sfondo si semplifica a poche zone piatte e nella scelta
    # dei colori pesa un quarto.
    fg = fg0
    if fg is not None:
        fg = np.asarray(Image.fromarray(fg.astype(np.uint8) * 255).resize((hw, hh), Image.BILINEAR)) > 127
        soft = np.asarray(work.filter(ImageFilter.MedianFilter(5)), np.float32)
        flat = np.asarray(work.filter(ImageFilter.MedianFilter(11)), np.float32)
        raw = np.where(fg[..., None], soft, flat)
    else:
        raw = np.asarray(work.filter(ImageFilter.MedianFilter(5)), np.float32)
    # la tinta si misura su tutta la foto (misurata sulla pelle, calda,
    # mandava lo sfondo sul turchese), il contrasto sul soggetto
    bal = _balance(raw)
    big = _stretch(bal, ref=bal[fg] if fg is not None else None)
    cover = bm.reshape(h, PX, w, PX).mean(axis=(1, 3))
    m = cover >= 0.5
    if m.sum() < 4:
        raise BrickArtError("Il soggetto è troppo piccolo: scegli più bottoncini o una foto più vicina.")
    # Logo o disegno (2026-12-09: sul logo dell'utente a 96 bottoncini le
    # linee sottili sparivano e l'omino diventava una macchia bianca): colori
    # gia' piatti, niente correzione di luce ne' filtri contro la grana, e
    # ogni bottoncino prende il colore medio della sua zona, cosi' una linea
    # di mezzo bottoncino resta come grigio invece di sparire.
    flat_px = np.asarray(work, np.float32)
    if _is_graphic(flat_px[bm] if bm.any() else flat_px.reshape(-1, 3)):
        if colors:
            pal = cutout.parse_hex(colors[:8])
        else:
            pal = _palette(flat_px[bm] if bm.any() else flat_px.reshape(-1, 3),
                           int(min(MAX_COLORS, max(2, n_colors))))
        wsum = bm.reshape(h, PX, w, PX).sum(axis=(1, 3))[..., None]
        mean = (flat_px * bm[..., None]).reshape(h, PX, w, PX, 3).sum(axis=(1, 3)) / np.maximum(wsum, 1)
        lab_c, lab_p = rgb_to_lab(mean.reshape(-1, 3)), rgb_to_lab(pal)
        idx = ((lab_c[:, None] - lab_p[None]) ** 2).sum(-1).argmin(1).reshape(h, w).astype(int)
        # la media vale solo se quel colore c'e' davvero nella zona: tra un
        # giallo e un blu la media non deve tirare fuori un terzo colore
        lab_x = rgb_to_lab(flat_px.reshape(-1, 3))
        lbl = np.empty(len(lab_x), np.uint8)
        for k in range(0, len(lab_x), 200000):
            lbl[k:k + 200000] = ((lab_x[k:k + 200000, None] - lab_p[None]) ** 2).sum(-1).argmin(1)
        lbl = np.where(bm, lbl.reshape(hh, hw), 255)
        cells = lbl.reshape(h, PX, w, PX).transpose(0, 2, 1, 3).reshape(h, w, PX * PX)
        cnt = np.stack([(cells == c).sum(-1) for c in range(len(pal))], -1)
        seen = np.take_along_axis(cnt, idx[..., None], -1)[..., 0] >= 0.06 * PX * PX
        idx = np.where(seen, idx, cnt.argmax(-1))
        # quasi pari tra due colori (una riga di mezzo bottoncino): vince
        # quello piu' raro nei dintorni, cioe' il dettaglio, non il fondo
        order = np.argsort(-cnt, -1)
        first, second = order[..., 0], order[..., 1]
        tie = np.take_along_axis(cnt, second[..., None], -1)[..., 0] >= 0.45 * PX * PX
        near_n = np.zeros((h, w, len(pal)), int)
        pad = np.pad(first, 1, mode="edge")
        for dy in range(3):
            for dx in range(3):
                near_n += np.eye(len(pal), dtype=int)[pad[dy:dy + h, dx:dx + w]]
        rare = (np.take_along_axis(near_n, second[..., None], -1)[..., 0]
                < np.take_along_axis(near_n, first[..., None], -1)[..., 0])
        idx = np.where(tie & rare & (idx == first), second, idx)
        # linee piu' sottili di un bottoncino (2026-12-09, logo dell'utente a
        # 96: «sfocato»): tanti bottoncini a meta' fra due colori. Logo 15-20%,
        # forme semplici 2-5%
        mixed = (cnt.max(-1) < 0.85 * np.maximum(wsum[..., 0], 1)) & m
        if mixed.sum() > 0.08 * max(1, m.sum()):
            more = "più bottoncini di larghezza, " if w < MAX_W else ""
            notes.append("Questa immagine ha linee più sottili di un bottoncino (8 mm), che diventano grigie o "
                         "a scalini. Per un risultato più nitido: " + more + "2 colori (contorni netti, "
                         "senza grigi) oppure lo strumento «Un colore per pezzo», che stampa le forme piene.")
        return _finish(idx, m, pal, rgb, notes)
    if colors:
        pal = cutout.parse_hex(colors[:8])
    else:
        sample = big[bm] if bm.any() else big.reshape(-1, 3)
        if fg is not None:
            back = big[bm & ~fg]
            keep = max(1, int(fg.sum()) // 3)
            if len(back) > keep:
                back = back[np.random.default_rng(0).choice(len(back), keep, replace=False)]
            sample = np.concatenate([big[bm & fg], back])
        pal = _palette(sample, int(min(MAX_COLORS, max(2, n_colors))))
    lab_px = rgb_to_lab(big.reshape(-1, 3))
    lab_pal = rgb_to_lab(pal)
    lbl = np.empty(len(lab_px), np.uint8)
    for k in range(0, len(lab_px), 200000):
        lbl[k:k + 200000] = ((lab_px[k:k + 200000, None] - lab_pal[None]) ** 2).sum(-1).argmin(1)
    lbl = np.asarray(Image.fromarray(lbl.reshape(hh, hw), "L").filter(ImageFilter.ModeFilter(5)))
    lbl = np.where(bm, lbl, 255)
    cells = lbl.reshape(h, PX, w, PX).transpose(0, 2, 1, 3).reshape(h, w, PX * PX)
    cnt = np.stack([(cells == c).sum(-1) for c in range(len(pal))], -1)
    idx = cnt.argmax(-1).astype(int)
    # puntini isolati e incerti (nessun vicino uguale, voto sotto meta'):
    # prendono il colore dei vicini; un dettaglio netto (un occhio) resta
    pad = np.pad(idx, 1, mode="edge")
    sure = cnt.max(-1) >= 0.5 * PX * PX
    fixed = idx.copy()
    for y in range(h):
        for x in range(w):
            if sure[y, x]:
                continue
            nb = pad[y:y + 3, x:x + 3].ravel().tolist()
            nb.pop(4)
            if idx[y, x] not in nb:
                fixed[y, x] = max(set(nb), key=nb.count)
    return _finish(fixed, m, pal, rgb, notes)


def _is_graphic(px: np.ndarray) -> bool:
    """Un logo o un disegno: quasi tutti i pixel vicini a pochi colori
    (logo dell'utente 97%, una foto 33%)."""
    s = px[:: max(1, len(px) // 40000)]
    if len(s) < 50:
        return False
    lab = rgb_to_lab(s)
    d = ((lab[:, None] - rgb_to_lab(_palette(s, 6))[None]) ** 2).sum(-1).min(1)
    return float((d < 36).mean()) >= 0.85


def _finish(idx: np.ndarray, m: np.ndarray, pal: np.ndarray, rgb: Image.Image, notes: List[str]
            ) -> Tuple[np.ndarray, np.ndarray, Image.Image, List[str]]:
    idx = idx.copy()
    idx[~m] = -1
    # colori che non usa nessuna cella: via (il set ne ha uno in meno)
    used = sorted(set(idx[idx >= 0].tolist()))
    remap = {old: new for new, old in enumerate(used)}
    out = np.full_like(idx, -1)
    for old, new in remap.items():
        out[idx == old] = new
    return out, pal[used], rgb, notes


def _subject(data: bytes, size: Tuple[int, int]) -> Optional[np.ndarray]:
    """Dov'e' il soggetto, solo per pesare i colori (la foto resta intera).
    Solo se il modello di ritaglio e' gia' sul PC: niente download a sorpresa.
    None se non c'e' o se il «soggetto» e' quasi tutta la foto o quasi niente."""
    if not cutout.model_ready("u2netp"):
        return None
    try:
        m, _rgb, how = cutout.subject_mask(data, "oggetto")
    except Exception:
        return None
    if how != "modello" or m.shape[::-1] != tuple(size) or not 0.05 <= m.mean() <= 0.85:
        return None
    return m


def _balance(a: np.ndarray, amount: float = 0.6, ref: Optional[np.ndarray] = None) -> np.ndarray:
    """Toglie in parte la dominante di colore (webcam e luci calde): porta la
    media dei tre canali verso il grigio, al 60% per non spegnere la foto.
    ref: i pixel su cui misurarla (il soggetto), se no tutta la foto."""
    m = (ref if ref is not None and len(ref) else a.reshape(-1, 3)).mean(0)
    g = float(m.mean())
    return (a * (1 + amount * (g / np.maximum(m, 1.0) - 1))).clip(0, 255)


def _stretch(a: np.ndarray, ref: Optional[np.ndarray] = None) -> np.ndarray:
    """Contrasto sulla sola luminosità, uguale sui tre canali: l'autocontrast
    canale per canale spostava la tinta (uno sfondo grigio-verde diventava
    turchese, 2026-12-09)."""
    src = ref if ref is not None and len(ref) else a.reshape(-1, 3)
    lum = src @ np.array([0.299, 0.587, 0.114], np.float32)
    lo, hi = np.percentile(lum, [0.5, 99.5])
    if hi - lo < 1:
        return a
    return ((a - lo) * (255.0 / (hi - lo))).clip(0, 255)


def _palette(a: np.ndarray, k: int, min_share: float = 0.004) -> np.ndarray:
    """k colori della foto, dal più chiaro al più scuro. Parte dai colori più
    lontani fra loro (pesati per quanto ce n'è), non dai quantili: così un
    dettaglio nero piccolo resta nero invece di sparire in un rosa di bordo."""
    a = np.asarray(a, np.float32).reshape(-1, 3)
    q = (a // 16).astype(int)
    key = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    uniq, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    mean = np.zeros((len(uniq), 3))
    np.add.at(mean, inv, a)
    mean /= cnt[:, None]
    # i colori vivi (cuffie arancioni) contano piu' dei grigi dello sfondo:
    # su un ritratto lo sfondo sfocato si prendeva quasi tutti i colori
    sat = (mean.max(1) - mean.min(1)) / 255.0
    boost = 1.0 + 4.0 * sat
    keep = cnt >= max(1, min_share * len(a))
    cand, wt = (mean[keep], (cnt * boost)[keep]) if keep.sum() >= k else (mean, cnt * boost)
    c = [cand[wt.argmax()]]
    while len(c) < min(k, len(cand)):
        d = np.min(((cand[:, None] - np.array(c)[None]) ** 2).sum(-1), 1)
        c.append(cand[(d * np.sqrt(wt)).argmax()])
    c = np.array(c)
    for _ in range(20):
        lab = ((mean[:, None] - c[None]) ** 2).sum(-1).argmin(1)
        for j in range(len(c)):
            sel = lab == j
            if sel.any():
                ww = cnt[sel] * boost[sel]
                c[j] = (mean[sel] * ww[:, None]).sum(0) / ww.sum()
    return c[np.argsort(-(c @ np.array([0.299, 0.587, 0.114])))].astype(np.float32)


def _levels(rgb: Image.Image, cells: np.ndarray, layers: int, subject: bool) -> Tuple[np.ndarray, List[str]]:
    """Strati (1..layers) di ogni cella, dalla profondita' stimata."""
    from .. import depth

    h, w = cells.shape
    hgt, _how, notes = depth.heights(rgb, w, h, "profondita", subject=subject, detail=0.1, smooth=0.6)
    lev = 1 + np.round(hgt * (layers - 1)).astype(int)
    lev[cells < 0] = 0
    return lev, notes


# ------------------------------------------------------------ dalla griglia ai pezzi

def _split_run(n: int, from_end: bool) -> List[int]:
    out = []
    while n > 0:
        k = next(r for r in RUNS if r <= n)
        out.append(k)
        n -= k
    return out[::-1] if from_end else out


def _layer_pieces(fill: np.ndarray, color: np.ndarray, z: int, along: str, from_end: bool) -> List[dict]:
    """Piastrine di uno strato: per righe (along "x") o per colonne ("y"),
    un tratto per colore, spezzato nelle misure che esistono."""
    pieces = []
    h, w = fill.shape
    lines = range(h) if along == "x" else range(w)
    for li in lines:
        row_f = fill[li, :] if along == "x" else fill[:, li]
        row_c = color[li, :] if along == "x" else color[:, li]
        k = 0
        n = len(row_f)
        while k < n:
            if not row_f[k]:
                k += 1
                continue
            j = k
            while j + 1 < n and row_f[j + 1] and row_c[j + 1] == row_c[k]:
                j += 1
            pos = k
            # giunte sfalsate riga per riga, come in un muro di mattoni
            for L in _split_run(j - k + 1, from_end != (li % 2 == 1)):
                x, y = (pos, li) if along == "x" else (li, pos)
                pieces.append({"z": z, "x": int(x), "y": int(y), "len": int(L), "dir": along,
                               "color": int(row_c[k])})
                pos += L
            k = j + 1
    return pieces


def plan(cells: np.ndarray, levels: Optional[np.ndarray], base_color: int) -> List[dict]:
    """Pezzi di tutti gli strati. Strato 0 = base (colonne, un colore),
    poi righe e colonne alternate."""
    filled = cells >= 0
    pieces = _layer_pieces(filled, np.where(filled, base_color, -1), 0, "y", False)
    top = 1 if levels is None else int(levels.max())
    for z in range(1, top + 1):
        fill = filled if levels is None else levels >= z
        along = "x" if z % 2 == 1 else "y"
        pieces += _layer_pieces(fill, cells, z, along, from_end=(z // 2) % 2 == 1)
    return pieces


# ------------------------------------------------------------ geometria

def _preview_mesh(pieces: List[dict], rows: int) -> trimesh.Trimesh:
    """Mattoncini semplificati (scatola + bottoncini a 8 lati) per l'anteprima.
    y del disegno verso l'alto: la riga 0 della foto e' in alto."""
    P, G = B.PITCH, B.GAP
    meshes = []
    stud = trimesh.creation.cylinder(radius=B.STUD_D / 2, height=B.STUD_H, sections=8)
    for p in pieces:
        nx, ny = (p["len"], 1) if p["dir"] == "x" else (1, p["len"])
        x0, y0 = p["x"] * P, (rows - p["y"] - ny) * P
        z0 = p["z"] * PLATE_H
        box = trimesh.creation.box(extents=(nx * P - 2 * G, ny * P - 2 * G, PLATE_H))
        box.apply_translation((x0 + nx * P / 2, y0 + ny * P / 2, z0 + PLATE_H / 2))
        meshes.append(box)
        for i in range(nx):
            for j in range(ny):
                s = stud.copy()
                s.apply_translation((x0 + (i + 0.5) * P, y0 + (j + 0.5) * P, z0 + PLATE_H + B.STUD_H / 2))
                meshes.append(s)
    return trimesh.util.concatenate(meshes)


def _layer_png(pieces: List[dict], below: List[dict], hexes: List[str], shape: Tuple[int, int],
               cell: int = 18) -> bytes:
    """Mappa di uno strato vista dall'alto, come nei libretti: i pezzi da
    mettere colorati e bordati, lo strato sotto in grigio chiaro."""
    h, w = shape
    im = Image.new("RGB", (w * cell + 2, h * cell + 2), (245, 246, 248))
    dr = ImageDraw.Draw(im)
    for p in below:
        nx, ny = (p["len"], 1) if p["dir"] == "x" else (1, p["len"])
        x0, y0 = p["x"] * cell + 1, p["y"] * cell + 1
        dr.rectangle([x0, y0, x0 + nx * cell - 1, y0 + ny * cell - 1], fill=(214, 218, 224), outline=(190, 195, 202))
    for p in pieces:
        nx, ny = (p["len"], 1) if p["dir"] == "x" else (1, p["len"])
        x0, y0 = p["x"] * cell + 1, p["y"] * cell + 1
        c = hexes[p["color"]]
        rgb = tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
        dr.rectangle([x0 + 1, y0 + 1, x0 + nx * cell - 2, y0 + ny * cell - 2], fill=rgb, outline=(25, 25, 25), width=2)
        for i in range(nx):
            for j in range(ny):
                cx, cy = x0 + (i + 0.5) * cell, y0 + (j + 0.5) * cell
                r = cell * 0.28
                lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
                ring = (60, 60, 60) if lum > 140 else (200, 200, 200)
                dr.ellipse([cx - r, cy - r, cx + r, cy + r], outline=ring)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _piece_mesh(length: int, fit: str) -> trimesh.Trimesh:
    from .parametric3d import _from_mf

    v, f = _from_mf(B.brick_solid(1, length, "piastrina", fit, 32))
    return trimesh.Trimesh(vertices=v, faces=f, process=False)


def _pack(counts: Dict[int, int], fit: str, bed: Tuple[float, float]) -> List[trimesh.Trimesh]:
    """Piastrine 1xN di un colore disposte a file sui piatti (in piedi sul
    lato aperto, cioe' bottoncini in alto)."""
    w, d = bed[0] - 2 * BED_MARGIN, bed[1] - 2 * BED_MARGIN
    plates: List[List[trimesh.Trimesh]] = []
    cur: List[trimesh.Trimesh] = []
    x = y = 0.0
    row_h = 0.0
    for L in sorted(counts, reverse=True):
        proto = _piece_mesh(L, fit)
        ex, ey = proto.extents[0], proto.extents[1]
        # i pezzi lunghi stanno di traverso: file corte e piatti pieni
        if ey > ex:
            proto.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, (0, 0, 1)))
            proto.apply_translation(-proto.bounds[0])
            ex, ey = ey, ex
        for _ in range(counts[L]):
            if x + ex > w:
                x = 0.0
                y += row_h + BED_GAP
                row_h = 0.0
            if y + ey > d:
                plates.append(cur)
                cur, x, y, row_h = [], 0.0, 0.0, 0.0
            q = proto.copy()
            q.apply_translation((x - q.bounds[0][0], y - q.bounds[0][1], -q.bounds[0][2]))
            cur.append(q)
            x += ex + BED_GAP
            row_h = max(row_h, ey)
    if cur:
        plates.append(cur)
    out = []
    for group in plates:
        m = trimesh.util.concatenate(group)
        m.apply_translation((-m.bounds[0][0] - m.extents[0] / 2, -m.bounds[0][1] - m.extents[1] / 2, 0))
        out.append(m)
    return out


def _piece_volume(length: int) -> float:
    """mm3 di una piastrina 1xN (stima senza costruirla: scatola meno vuoto + bottoncini)."""
    P, G = B.PITCH, B.GAP
    W, L = P - 2 * G, length * P - 2 * G
    shell = W * L * PLATE_H - (W - 2 * B.WALL) * (L - 2 * B.WALL) * (PLATE_H - B.TOP)
    studs = length * math.pi * (B.STUD_D / 2) ** 2 * B.STUD_H
    pins = max(0, length - 1) * math.pi * (B.PIN_D / 2) ** 2 * (PLATE_H - B.TOP)
    return shell + studs + pins


# ------------------------------------------------------------ tutto insieme

def build(data: bytes, mode: str = "mosaico", width: int = 24, n_colors: int = 4, subject: bool = False,
          layers: int = 4, colors: Optional[List[str]] = None, fit: str = "normale",
          bed: Tuple[float, float] = (180.0, 180.0), with_plates: bool = True,
          close: bool = False) -> Dict[str, object]:
    if mode not in ("mosaico", "rilievo", "nitido"):
        raise BrickArtError("Modo sconosciuto: «mosaico», «rilievo» o «nitido».")
    if fit not in B.FIT:
        raise BrickArtError("Incastro sconosciuto.")
    cells, pal, rgb, notes = _grid(data, width, n_colors, subject, colors, close)
    if mode == "nitido":
        notes = [n for n in notes if "più sottili di un bottoncino" not in n]
        return _build_sharp(cells, pal, rgb, notes, fit, bed, with_plates)
    hexes = [h.upper() for h in cutout.hex_colors(pal)]
    levels = None
    if mode == "rilievo":
        levels, more = _levels(rgb, cells, int(min(MAX_LAYERS, max(2, layers))), subject)
        notes += more
    counts_cells = np.bincount(cells[cells >= 0], minlength=len(hexes))
    base = int(counts_cells.argmax())
    pieces = plan(cells, levels, base)
    rows, cols = cells.shape
    top = max(p["z"] for p in pieces)

    steps = []
    for z in range(top + 1):
        here = [p for p in pieces if p["z"] == z]
        below = [p for p in pieces if p["z"] == z - 1]
        by: Dict[int, Dict[int, int]] = {}
        for p in here:
            by.setdefault(p["color"], {}).setdefault(p["len"], 0)
            by[p["color"]][p["len"]] += 1
        steps.append({
            "layer": z, "count": len(here),
            "parts": [{"color": c, "len": L, "count": n} for c in sorted(by) for L, n in sorted(by[c].items(), reverse=True)],
            "map_png": _layer_png(here, below, hexes, (rows, cols)),
        })

    # anteprima: un STL per colore e per strato (la pagina accende lo strato del passo)
    preview = []
    for z in range(top + 1):
        for c in range(len(hexes)):
            sel = [p for p in pieces if p["z"] == z and p["color"] == c]
            if sel:
                preview.append({"layer": z, "color": c, "stl": _preview_mesh(sel, rows).export(file_type="stl")})

    out_colors = []
    for c, hx in enumerate(hexes):
        counts: Dict[int, int] = {}
        for p in pieces:
            if p["color"] == c:
                counts[p["len"]] = counts.get(p["len"], 0) + 1
        if not counts:
            continue
        grams = sum(_piece_volume(L) * n for L, n in counts.items()) / 1000.0 * DENSITY
        plates = _pack(counts, fit, bed) if with_plates else []
        out_colors.append({
            "color": c, "hex": hx, "name": cutout_name(hx),
            "parts": [{"len": L, "count": n} for L, n in sorted(counts.items(), reverse=True)],
            "pieces": sum(counts.values()), "grams": round(grams, 1),
            "plates": [p.export(file_type="stl") for p in plates],
            "plate_sizes": [[round(float(v), 1) for v in p.extents] for p in plates],
        })
    size = [round(cols * B.PITCH, 1), round(rows * B.PITCH, 1), round((top + 1) * PLATE_H + B.STUD_H, 1)]
    return {"mode": mode, "studs": [cols, rows], "layers": top + 1, "size": size, "colors": hexes,
            "base_color": base, "pieces": len(pieces), "steps": steps, "preview": preview,
            "parts": out_colors, "notes": notes}


def cutout_name(hex_color: str) -> str:
    from .colorsplit import color_name

    return color_name(hex_color)


# ------------------------------------------------------------ «nitido»
# Piastrelle nitide (2026-12-09, idea dell'utente: a 96 bottoncini il suo
# logo usciva sfocato, a 192 si leggeva). L'immagine non diventa bottoncini:
# ogni piastrella porta la figura a colori sulla faccia, a SHARP_PX pixel per
# bottoncino (0,5 mm), e sul retro i fori che si infilano sui bottoncini di
# una base. Si stampa a faccia in giu' (liscia, senza supporti) con una
# stampante a piu' colori: i colori stanno nei primi SHARP_INLAY mm.

SHARP_PX = 16                  # pixel per bottoncino: 8 mm / 16 = 0,5 mm
SHARP_INLAY = 0.6              # profondita' dei colori nella faccia (3 strati da 0,2)
SHARP_HOLE = B.STUD_H + 0.2                # fori sul retro
SHARP_MAX_TILE = 32            # bottoncini per lato di una piastrella, al massimo
SHARP_PREVIEW_PX = 640         # pixel sul lato lungo dell'anteprima (da 4 a 16 per bottoncino)


def _sharp_labels(rgb: Image.Image, pal: np.ndarray, rows: int, cols: int, px: int) -> np.ndarray:
    """Indice di colore per ogni pixel della faccia (rows*px, cols*px)."""
    a = np.asarray(rgb.convert("RGB").resize((cols * px, rows * px), Image.LANCZOS), np.float32)
    if not _is_graphic(a.reshape(-1, 3)):
        a = _stretch(_balance(a))
    lab_px, lab_pal = rgb_to_lab(a.reshape(-1, 3)), rgb_to_lab(pal)
    lbl = np.empty(len(lab_px), np.uint8)
    for k in range(0, len(lab_px), 200000):
        lbl[k:k + 200000] = ((lab_px[k:k + 200000, None] - lab_pal[None]) ** 2).sum(-1).argmin(1)
    lbl = lbl.reshape(rows * px, cols * px)
    if px >= 8:
        lbl = np.asarray(Image.fromarray(lbl, "L").filter(ImageFilter.ModeFilter(3)))
    return lbl


def _spans(n: int, most: int) -> List[Tuple[int, int]]:
    """n bottoncini in pezzi quasi uguali di al massimo `most`."""
    k = max(1, math.ceil(n / most))
    cuts = [round(i * n / k) for i in range(k + 1)]
    return [(cuts[i], cuts[i + 1]) for i in range(k)]


def _tile_body(occ: np.ndarray, fit: str) -> trimesh.Trimesh:
    """Piastrella a faccia in su: spigolo in (0, 0, 0), occ[riga, colonna]
    con la riga 0 in alto (y massima). Fori dei bottoncini da sotto."""
    from .parametric3d import _from_mf, _mf

    mf = _mf()
    P, H = B.PITCH, PLATE_H
    r, c = occ.shape
    runs = []
    for j in range(r):
        i = 0
        while i < c:
            if not occ[j, i]:
                i += 1
                continue
            k = i
            while k < c and occ[j, k]:
                k += 1
            runs.append(mf.Manifold.cube((P * (k - i), P, H)).translate((P * i, P * (r - 1 - j), 0)))
            i = k
    body = mf.Manifold.batch_boolean(runs, mf.OpType.Add) if len(runs) > 1 else runs[0]
    # gioco fra due piastrelle affiancate
    body = body ^ mf.Manifold.cube((P * c - 2 * B.GAP, P * r - 2 * B.GAP, H)).translate((B.GAP, B.GAP, 0))
    d = B.STUD_D + 0.15 - B.FIT[fit]
    holes = [mf.Manifold.cylinder(SHARP_HOLE + 1, d / 2, d / 2, 32).translate((P * (i + 0.5), P * (r - 1 - j + 0.5), -1))
             for j in range(r) for i in range(c) if occ[j, i]]
    body = body - mf.Manifold.batch_boolean(holes, mf.OpType.Add)
    v, f = _from_mf(body)
    return trimesh.Trimesh(vertices=v, faces=f, process=False)


def _inlay(sel: np.ndarray, px_mm: float, z0: float, z1: float) -> Optional[trimesh.Trimesh]:
    """Voxel di un colore sulla faccia: sel[riga, colonna], riga 0 in alto."""
    from .photo3d import voxel_mesh

    if not sel.any():
        return None
    h, w = sel.shape
    xs = np.arange(w + 1) * px_mm
    ys = (h - np.arange(h + 1)) * px_mm
    v, f = voxel_mesh(sel[None], xs, ys, np.array([z0, z1]))
    return trimesh.Trimesh(vertices=v, faces=f, process=False)


def _sharp_map(lbl: np.ndarray, pal: np.ndarray, occ: np.ndarray, tiles: List[dict], px: int) -> bytes:
    """Schema di montaggio: la figura con i bordi e i numeri delle piastrelle."""
    img = pal[lbl].astype(np.uint8)
    cell = max(1, px)
    mask = np.kron(occ, np.ones((cell, cell), bool))
    img = np.where(mask[..., None], img, 255).astype(np.uint8)
    k = max(1, int(round(900 / max(img.shape[:2]))))
    im = Image.fromarray(img).resize((img.shape[1] * k, img.shape[0] * k), Image.NEAREST)
    dr = ImageDraw.Draw(im)
    s = cell * k
    for t in tiles:
        (r0, r1), (c0, c1) = t["rows"], t["cols"]
        box = [c0 * s, r0 * s, c1 * s - 1, r1 * s - 1]
        dr.rectangle(box, outline=(230, 40, 40), width=3)
        tx, ty = (c0 + c1) * s // 2, (r0 + r1) * s // 2
        txt = str(t["n"])
        dr.rectangle([tx - 14, ty - 11, tx + 14, ty + 11], fill=(255, 255, 255), outline=(230, 40, 40))
        dr.text((tx - 4 * len(txt), ty - 6), txt, fill=(0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _build_sharp(cells: np.ndarray, pal: np.ndarray, rgb: Image.Image, notes: List[str], fit: str,
                 bed: Tuple[float, float], with_plates: bool) -> Dict[str, object]:
    from .color_export import write_3mf

    rows, cols = cells.shape
    occ = cells >= 0
    hexes = [h.upper() for h in cutout.hex_colors(pal)]
    lbl = _sharp_labels(rgb, pal, rows, cols, SHARP_PX)
    full = np.kron(occ, np.ones((SHARP_PX, SHARP_PX), bool))
    counts = np.bincount(lbl[full], minlength=len(pal))
    base = int(counts.argmax())
    most = int(max(1, min(SHARP_MAX_TILE, (min(bed) - 2 * BED_MARGIN) // B.PITCH)))
    px_mm = B.PITCH / SHARP_PX
    tiles, grams = [], np.zeros(len(pal))
    n = 0
    for r0, r1 in _spans(rows, most):
        for c0, c1 in _spans(cols, most):
            o = occ[r0:r1, c0:c1]
            if not o.any():
                continue
            n += 1
            t = {"n": n, "rows": (r0, r1), "cols": (c0, c1), "studs": [c1 - c0, r1 - r0]}
            if with_plates:
                body = _tile_body(o, fit)
                lab = lbl[r0 * SHARP_PX:r1 * SHARP_PX, c0 * SHARP_PX:c1 * SHARP_PX]
                face = np.kron(o, np.ones((SHARP_PX, SHARP_PX), bool))
                objs = [(f"piastrella_{n}", base, body)]
                for c in range(len(pal)):
                    if c == base:
                        continue
                    m = _inlay((lab == c) & face, px_mm, PLATE_H - SHARP_INLAY, PLATE_H)
                    if m is not None:
                        objs.append((f"colore_{c + 1}", c, m))
                        grams[c] += abs(m.volume) / 1000.0 * DENSITY
                        grams[base] -= abs(m.volume) / 1000.0 * DENSITY
                grams[base] += abs(body.volume) / 1000.0 * DENSITY
                flipped = [(nm, c, _flip_with(m, body)) for nm, c, m in objs]
                t["3mf"] = write_3mf([(nm, c, m.vertices.tolist(), m.faces.tolist()) for nm, c, m in flipped],
                                     {i: h for i, h in enumerate(hexes)}, assembly_name=f"piastrella_{n}")
                t["size"] = [round(float(v), 1) for v in body.extents]
            else:
                t["size"] = [round((c1 - c0) * B.PITCH - 2 * B.GAP, 1), round((r1 - r0) * B.PITCH - 2 * B.GAP, 1),
                             PLATE_H]
            tiles.append(t)

    # anteprima a faccia in su, leggera: base e un pezzo per colore
    ppx = int(min(SHARP_PX, max(4, SHARP_PREVIEW_PX // max(rows, cols))))
    pv = _sharp_labels(rgb, pal, rows, cols, ppx)
    pv_face = np.kron(occ, np.ones((ppx, ppx), bool))
    preview = []
    base_mesh = _inlay(occ, B.PITCH, 0.0, PLATE_H)
    if base_mesh is not None:
        preview.append({"layer": 0, "color": base, "stl": base_mesh.export(file_type="stl")})
    for c in range(len(pal)):
        if c == base:
            continue
        m = _inlay((pv == c) & pv_face, B.PITCH / ppx, PLATE_H - 0.3, PLATE_H + 0.05)
        if m is not None:
            preview.append({"layer": 0, "color": c, "stl": m.export(file_type="stl")})

    if not with_plates:
        area = (B.PITCH / SHARP_PX) ** 2
        for c in range(len(pal)):
            if c != base:
                grams[c] = counts[c] * area * SHARP_INLAY / 1000.0 * DENSITY
        grams[base] = occ.sum() * B.PITCH ** 2 * PLATE_H / 1000.0 * DENSITY - grams.sum()
    parts = [{"color": c, "hex": hexes[c], "name": cutout_name(hexes[c]), "parts": [],
              "pieces": 0, "grams": round(max(0.0, float(grams[c])), 1), "plates": [], "plate_sizes": []}
             for c in range(len(pal)) if counts[c] > 0]
    steps = [{"layer": 0, "count": len(tiles), "parts": [],
              "map_png": _sharp_map(pv, pal, occ, tiles, ppx)}]
    notes = list(notes) + [
        "Piastrelle nitide: servono una stampante a più colori (o i cambi filamento a mano nei primi "
        "3 strati) e una base con i bottoncini su cui infilarle."]
    size = [round(cols * B.PITCH, 1), round(rows * B.PITCH, 1), PLATE_H]
    return {"mode": "nitido", "studs": [cols, rows], "layers": 1, "size": size, "colors": hexes,
            "base_color": base, "pieces": len(tiles), "steps": steps, "preview": preview,
            "parts": parts, "tiles": tiles, "notes": notes}


def _flip_with(m: trimesh.Trimesh, body: trimesh.Trimesh) -> trimesh.Trimesh:
    """Come _flip, ma tutte le parti con lo stesso spostamento del corpo."""
    rot = trimesh.transformations.rotation_matrix(math.pi, (1, 0, 0))
    b = body.copy()
    b.apply_transform(rot)
    shift = -b.bounds[0]
    out = m.copy()
    out.apply_transform(rot)
    out.apply_translation(shift)
    return out
