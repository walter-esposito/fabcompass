"""Pupazzetto «a sezioni» (2026-12-01, idea dell'utente): il 3D senza IA.

L'immagine del pupazzetto (di fronte, in piedi, su fondo chiaro: la fa
FLUX in imagegen.figurine) si divide in parti guardando la sagoma:
testa (fino al collo, dove la sagoma si stringe), capelli che scendono ai
lati, busto, braccia (staccate dal busto o oltre la sua larghezza), gambe
(sotto il cavallo, dove la sagoma si divide in due). Ogni parte si
costruisce a SEZIONI: ogni tratto pieno di ogni riga è un'ellisse larga
quanto il tratto e profonda K volte tanto (testa quasi tonda, busto più
piatto, braccia e gambe tonde). Sul davanti un leggero rilievo dalla
profondità stimata (naso, barba), poi unione morbida e levigatura.

Colori: a colonne, presi dall'immagine (zone uniformi, righe scure nette
solo davanti). Dietro: sulla testa i capelli se ci sono (in cima alla
testa c'è un colore diverso dal viso), altrove le stesse zone senza le
righe. Dentro tutto del colore principale (guscio colorato).

Il retro non si vede nella foto: è una scelta, non una ricostruzione.
Provato prima della scelta: sagoma gonfiata "a cuscino" (di profilo usciva
una lente appuntita), retro col colore del punto visto più vicino (dietro
la testa usciva il viso).
"""

from __future__ import annotations

from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageFilter
from scipy.ndimage import (binary_dilation, binary_fill_holes, distance_transform_edt,
                           gaussian_filter, label as cc_label)

from . import cutout
from . import photo_object as P
from . import signs3d as S
from .signs3d import Part, _Ctx

STEP_PREVIEW = 0.6      # mm per punto della griglia (anteprima)
STEP_FINAL = 0.35       # mm (modello da stampare)
HEAD_K = {"tonda": 1.0, "normale": 0.88, "schiacciata": 0.72}
BODY_K = {"snello": 0.5, "normale": 0.62, "robusto": 0.78}
ARM_K = 0.95
LEG_K = 0.95
HAIR_K = 0.75
RELIEF_HEAD_MM = 1.2    # rilievo del davanti dalla profondità (naso, barba)
RELIEF_BODY_MM = 0.5
SHELL_MM = 1.2          # guscio colorato: dentro il colore principale
MARGIN = 6              # punti vuoti attorno alla figura
REGION_MM = 0.7         # confini fra i colori (le zone arrivano già pulite dall'immagine)
HEAD_SMOOTH_MM = 2.5    # ammorbidimento delle sezioni (testa senza gradini)
BODY_SMOOTH_MM = 0.8
NONE, HEAD, HAIR, BODY, ARM, LEG = 0, 1, 2, 3, 4, 5


def _runs(row: np.ndarray) -> List[Tuple[int, int]]:
    e = np.diff(np.concatenate([[0], row.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(e == 1), np.flatnonzero(e == -1)))


def segment(m: np.ndarray) -> Tuple[np.ndarray, Dict[str, int]]:
    """Parti dalla sagoma (righe dall'alto). Torna la mappa delle parti e le
    righe di collo e cavallo."""
    rows = np.flatnonzero(m.any(1))
    r0, r1 = int(rows[0]), int(rows[-1]) + 1
    hrows = r1 - r0
    cols = np.flatnonzero(m[r0:r0 + max(2, hrows // 6)].any(0))
    cx = float(cols.mean()) if cols.size else m.shape[1] / 2

    def central(r):
        for a, b in _runs(m[r]):
            if a <= cx < b:
                return a, b
        rr = _runs(m[r])
        return min(rr, key=lambda ab: abs((ab[0] + ab[1]) / 2 - cx)) if rr else None

    cw = np.array([(lambda ab: (ab[1] - ab[0]) if ab else 0)(central(r)) for r in range(r0, r1)], float)
    # collo: dove la sagoma centrale si stringe sotto la testa
    lo, hi = int(0.15 * hrows), int(0.65 * hrows)
    sm = gaussian_filter(cw, max(1.0, hrows / 150))
    head_max = sm[:max(lo + 1, int(0.3 * hrows))].max()
    neck = None
    if hi > lo:
        i = lo + int(np.argmin(sm[lo:hi]))
        if sm[i] < 0.8 * sm[:i + 1].max():
            neck = i
    if neck is None:
        neck = int(0.45 * hrows)          # capelli sulle spalle: proporzione tipica
    neck_r = r0 + neck
    # cavallo: dal basso, righe con due tratti vicino al centro (le gambe)
    crotch_r = r1
    for r in range(r1 - 1, neck_r, -1):
        rr = [ab for ab in _runs(m[r]) if abs((ab[0] + ab[1]) / 2 - cx) < 0.35 * m.shape[1]]
        if len(rr) >= 2:
            crotch_r = r
        else:
            break
    if crotch_r >= r1 - 1:
        crotch_r = r1                      # niente gambe staccate (gonna lunga, base)
    # larghezza del busto: dove le braccia sono staccate (3+ tratti), se no il 70% della riga
    tw = []
    for r in range(neck_r, crotch_r):
        rr = _runs(m[r])
        c = central(r)
        if len(rr) >= 3 and c:
            tw.append(c[1] - c[0])
    half_t = (np.median(tw) / 2 if tw else 0.36 * max(1, int(m[neck_r:crotch_r].sum(1).max()) if crotch_r > neck_r else 1)) * 1.06

    part = np.zeros(m.shape, np.int8)
    for r in range(r0, r1):
        for a, b in _runs(m[r]):
            mid = (a + b) / 2
            if r < neck_r:
                part[r, a:b] = HEAD if a <= cx < b or abs(mid - cx) < (b - a) else HAIR
            elif r < crotch_r:
                if a <= cx < b:
                    lo_c, hi_c = int(round(cx - half_t)), int(round(cx + half_t))
                    part[r, a:b] = ARM
                    part[r, max(a, lo_c):min(b, hi_c)] = BODY
                else:
                    part[r, a:b] = ARM
            else:
                part[r, a:b] = LEG
    return part, {"top": r0, "neck": neck_r, "crotch": crotch_r, "bottom": r1, "cx": cx}


def _sections(mask: np.ndarray, k: float, step: float) -> np.ndarray:
    """Mezza profondità (mm) a ellisse per ogni tratto di ogni riga."""
    t = np.zeros(mask.shape, np.float32)
    for r in np.flatnonzero(mask.any(1)):
        for a, b in _runs(mask[r]):
            w = (b - a) / 2.0
            x = np.arange(a, b) + 0.5 - (a + w)
            t[r, a:b] = k * np.sqrt(np.clip(w * w - x * x, 0, None)) * step
    return t


def _hair_color(front: np.ndarray, part: np.ndarray, rows: Dict[str, int], line: int) -> Tuple[int, int]:
    """(colore dei capelli o -1, colore del viso) guardando la testa."""
    head = part == HEAD
    r0, neck = rows["top"], rows["neck"]
    hh = max(1, neck - r0)
    top = front[r0:r0 + max(1, hh // 5)][head[r0:r0 + max(1, hh // 5)]]
    face_band = front[r0 + int(0.5 * hh):r0 + int(0.75 * hh)]
    fb_mask = head[r0 + int(0.5 * hh):r0 + int(0.75 * hh)]
    cx = int(rows["cx"])
    w = max(1, hh // 6)
    fb = face_band[:, max(0, cx - w):cx + w][fb_mask[:, max(0, cx - w):cx + w]]
    fb = fb[(fb >= 0) & (fb != line)]
    face = int(np.bincount(fb).argmax()) if fb.size else -1
    top = top[top >= 0]
    if not top.size:
        return -1, face
    # le righe scure (ciuffi, sopracciglia) non decidono il colore dei
    # capelli, a meno che i capelli siano proprio di quel colore (neri):
    # castani davanti e neri dietro, sulla donna di prova
    no_line = top[top != line]
    if no_line.size >= 0.3 * top.size:
        top = no_line
    hair = int(np.bincount(top).argmax())
    # capelli = in cima alla testa c'è un colore diverso dal viso (testa
    # rasata: in cima è pelle, il retro resta pelle)
    return (hair if hair != face else -1), face


def build(p: dict, colors: List[str], preview: bool) -> "S.Model":
    import manifold3d as m3
    from .ideas3d import _img, _model
    ctx = _Ctx(0)
    data = _img(p)
    mask, rgb, how = cutout.subject_mask(data, "oggetto")
    if how == "sfondo":
        ctx.notes.append("Ritaglio automatico non disponibile: ho stimato lo sfondo dai bordi.")
    rows = np.flatnonzero(mask.any(1))
    cols = np.flatnonzero(mask.any(0))
    if rows.size == 0:
        raise ValueError("Non trovo la figura nell'immagine: usa un'immagine con lo sfondo uniforme.")
    r0, r1, c0, c1 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    H = float(p["height"])
    frac = float(p.get("flat") or 0) / 100.0
    step = STEP_PREVIEW if preview else STEP_FINAL
    mm_px = H / (r1 - r0)
    nz = int(round(H / step))
    nx = max(4, int(round((c1 - c0) * mm_px / step)))
    im = rgb.convert("RGB").crop((c0, r0, c1, r1))
    img = np.asarray(im.resize((nx, nz), Image.LANCZOS), np.float32)
    mk = Image.fromarray((mask[r0:r1, c0:c1] * 255).astype(np.uint8)).resize((nx, nz), Image.BILINEAR)
    m = binary_fill_holes(np.asarray(mk) > 127)
    lab_cc, n = cc_label(m)
    if n > 1:
        m = lab_cc == (np.bincount(lab_cc.ravel())[1:].argmax() + 1)
    # margine attorno: senza, la calotta della testa toccava il bordo della
    # griglia e restava un puntino del colore dell'interno in cima
    pad = MARGIN
    m = np.pad(m, pad)
    img = np.pad(img, ((pad, pad), (pad, pad), (0, 0)), mode="edge")
    nz, nx = m.shape
    part, rinfo = segment(m)

    # ---- spessori a sezioni, parte per parte
    kh = HEAD_K.get(str(p.get("testa") or "normale"), 0.88)
    kb = BODY_K.get(str(p.get("corpo") or "normale"), 0.62)
    spec = [(HEAD, kh, 0.0), (HAIR, HAIR_K, None), (BODY, kb, 0.0), (ARM, ARM_K, 0.0), (LEG, LEG_K, 0.0)]
    head_t = _sections(part == HEAD, kh, step)
    head_depth = float(head_t.max()) if head_t.any() else 5.0
    near = None
    try:
        from .. import depth as D
        near = np.pad(D._resize(D.estimate(im), nx - 2 * MARGIN, nz - 2 * MARGIN), MARGIN)
        near = near - gaussian_filter(near, 6)
        near = near / max(1e-6, float(np.abs(near[m]).max()))
    except Exception:
        ctx.notes.append("Senza il modello della profondità il davanti è liscio (naso e barba piatti).")
    ylo = -1.2 * head_depth - 2.0
    yhi = 1.3 * head_depth + 3.0
    ny = int(np.ceil((yhi - ylo) / step)) + 1
    yv = (ylo + np.arange(ny) * step).astype(np.float32)
    f = np.full((nx, ny, nz), -2.0, np.float32)
    owner = np.zeros((nx, nz), np.int8)
    yc_map = np.zeros((nx, nz), np.float32)
    for pid, k, yc in spec:
        pm = part == pid
        if not pm.any():
            continue
        t = _sections(pm, k, step)
        # sezioni riga per riga = gradini (testa "a anelli"): ammorbidite di
        # SMOOTH_MM (molto sulla testa, che deve venire tonda)
        sig = (HEAD_SMOOTH_MM if pid in (HEAD, HAIR) else BODY_SMOOTH_MM) / step
        t = gaussian_filter(t, sig) / np.maximum(gaussian_filter(pm.astype(np.float32), sig), 0.3) * pm
        if yc is None:
            yc = -0.35 * head_depth            # capelli ai lati: un po' indietro
        relief = 0.0
        if near is not None and pid in (HEAD, BODY):
            relief = (RELIEF_HEAD_MM if pid == HEAD else RELIEF_BODY_MM) * near * pm
        tf = (t + relief)[::-1].T            # (nx, nz), z verso l'alto
        tb = t[::-1].T
        sel = pm[::-1].T
        y = yv[None, :, None] - yc
        fp = np.minimum(tf[:, None, :] - y, tb[:, None, :] + y)
        fp = np.where(sel[:, None, :], fp, -2.0)
        f = np.maximum(f, fp)
        owner[sel] = pid
        yc_map[sel] = yc
    f = gaussian_filter(f, max(0.8, 0.6 / step))   # raccordi morbidi fra le parti
    box = (np.array([0.0, ylo, 0.0]), step, f.shape)
    solid = P._level_set(f, out=-2.0, box=box)
    pieces_all = solid.decompose()
    if not pieces_all:
        raise ValueError("Non riesco a costruire la figura: prova un'immagine con il pupazzetto intero e di fronte.")
    solid = max(pieces_all, key=lambda q: q.volume())
    solid = P._taubin(solid, 12)

    # ---- colori
    ncol = 1 if p.get("_one_color") else int(p["ncolors"])
    auto = p.get("palette", "foto") == "foto"
    cols_out = list(colors)
    pieces: List[Tuple[int, object]] = [(0, solid)]
    base_c = 0
    if ncol > 1:
        px = img[m]
        pal = P.distinct_palette(px, ncol) if auto else cutout.parse_hex(colors[:ncol]).astype(np.float32)
        lab = np.full(m.shape, 255, np.uint8)
        lab[m] = P.assign(px, pal).astype(np.uint8)
        lab = np.asarray(Image.fromarray(lab, "L").filter(ImageFilter.ModeFilter(3))).astype(np.int16)
        lab[(~m) | (lab == 255)] = -1
        line = P._line_color(lab, pal)
        front = P._uniform_zones(lab, pal, P._t("ZONE_MM") / step if P._t("ZONE_MM") > 0 else 3.0 / step)
        if line >= 0:
            # righe scure nette solo sulla testa (occhi, occhiali, bocca, barba):
            # sul corpo le righe scure del tartan diventavano puntini neri
            face_parts = np.isin(part, (HEAD, HAIR))
            # sul corpo si tolgono solo le righe SOTTILI: un maglione nero è una
            # zona e resta (toglierlo tutto lasciava il petto color pelle)
            from scipy.ndimage import binary_opening
            r = max(1, int(round(1.5 / step)))
            yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
            body_line = (front == line) & ~face_parts
            thick = binary_opening(body_line, structure=xx * xx + yy * yy <= r * r)
            front[body_line & ~thick] = -1
            ln = front == line
            front[binary_dilation(ln) & m & ~ln & (np.asarray(lab) == line) & face_parts] = line
        # dietro: zone senza le righe (il colore attorno)
        back = np.where(front == line, -1, front) if line >= 0 else front.copy()
        back[~m] = -1
        hair, face = _hair_color(front, part, rinfo, line)
        if hair >= 0:
            back[part == HEAD] = hair
        back[part == HAIR] = hair if hair >= 0 else back[part == HAIR]
        # buchi (righe tolte) riempiti con i colori della STESSA parte: dietro
        # la testa la barba tolta prendeva il blu della camicia sotto
        for arr in (front, back):
            for pid in (HEAD, HAIR, BODY, ARM, LEG):
                reg = part == pid
                hole = reg & (arr < 0)
                if not hole.any():
                    continue
                src = np.where(reg, arr, -1)
                if (src >= 0).any():
                    ii = distance_transform_edt(src < 0, return_distances=False, return_indices=True)
                    arr[hole] = src[tuple(ii)][hole]
            ii = distance_transform_edt(arr < 0, return_distances=False, return_indices=True)
            arr[...] = arr[tuple(ii)]
        fr3 = front[::-1].T
        bk3 = back[::-1].T
        ycm = np.where(owner > 0, yc_map, 0.0)
        ii = distance_transform_edt(owner == 0, return_distances=False, return_indices=True)
        ycm = ycm[tuple(ii)]
        is_front = yv[None, :, None] >= ycm[:, None, :]
        lab3 = np.where(is_front, fr3[:, None, :], bk3[:, None, :]).astype(np.int16)
        counts = [int(((front == j) & m).sum()) for j in range(len(pal))]
        base_c = int(np.argmax(counts))
        pieces, base_c = color_pieces(solid, f, lab3, box, len(pal), line, step, base_c, counts)
        if auto:
            show = np.array([img[m & (lab == j)].mean(0) if (m & (lab == j)).any() else pal[j]
                             for j in range(len(pal))], np.float32)
            cols_out = cutout.hex_colors(P.snap_filaments(show)) + list(colors[ncol:])

    # ---- in piedi sul piatto, centrato, taglio piano sotto
    bb = solid.bounding_box()
    cut = (bb[5] - bb[2]) * frac
    lift = 2.0 - 0.3 if p.get("base") == "basetta" else 0.0

    def place(q):
        q = q.translate((-(bb[0] + bb[3]) / 2, -(bb[1] + bb[4]) / 2, -bb[2]))
        # davanti verso -y, come TripoSR: l'anteprima si apre sul viso
        q = q.rotate((0, 0, 180))
        if cut > 0:
            q = q.trim_by_plane((0, 0, 1), cut).translate((0, 0, -cut))
        return q.translate((0, 0, lift)) if lift else q

    out: List[Part] = []
    for c, q in pieces:
        q = place(q)
        if not q.is_empty():
            out.append(Part(f"Colore {c + 1}", c, P._mesh(q)))
    if p.get("base") == "basetta":
        b = place(solid).bounding_box()
        rad = max(b[3] - b[0], b[4] - b[1]) / 2 + 3
        disc = m3.Manifold.cylinder(2.0, rad, rad, 96)
        disc = disc - m3.Manifold.batch_boolean([place(q) for _c, q in pieces], m3.OpType.Add)
        out.append(Part("Basetta", base_c, P._mesh(disc)))
    ctx.notes.append("Forma a sezioni: davanti come l'immagine, il retro è completato con forme "
                     "semplici (testa tonda, capelli dietro se ci sono, vestiti uguali al davanti).")
    ctx.notes.append("Si stampa con i supporti attivi (li accendo io) e strati da 0,12-0,16 mm.")
    process_set = {"enable_support": "1"}
    if ncol > 1:
        process_set["support_filament"] = str(base_c + 1)
        process_set["support_interface_filament"] = str(base_c + 1)
    shown = _crop_png(rgb, mask, (r0, r1, c0, c1))
    return _model(out, cols_out, [l for l, _c in P.DEFAULT_COLORS], ctx.notes,
                  image_png=shown, process_set=process_set, auto_colors=auto and ncol > 1)


def color_pieces(solid, f, lab3, box, k: int, line: int, step: float, base_c: "int | None" = None,
                 counts: "List[int] | None" = None):
    """Divide il pezzo nei colori (lab3 = colore di ogni punto della griglia).
    Dentro il colore della superficie più vicina (col colore principale
    dentro, dove il guscio è sottile affiorava: puntino blu in cima alla
    testa); confini sfumati poco (REGION_MM), le righe (line) nette.
    Torna ([(colore, pezzo)], colore principale)."""
    import manifold3d as m3
    surf = (f > -1.0) & (f <= SHELL_MM)
    if counts is None:
        counts = [int((lab3[surf] == j).sum()) for j in range(k)]
    if base_c is None:
        base_c = int(np.argmax(counts))
    deep = f > SHELL_MM
    if deep.any():
        ii = distance_transform_edt(deep, return_distances=False, return_indices=True)
        lab3 = lab3[tuple(ii)]
        del ii
    reg_sig = max(0.5, REGION_MM / step)
    ind = np.stack([gaussian_filter((lab3 == j).astype(np.float32), 0.6 if j == line else reg_sig)
                    for j in range(k)])
    pieces = []
    taken = None
    for j in range(k):
        if j == base_c or counts[j] == 0:
            continue
        others = np.delete(ind, j, axis=0).max(0)
        w = np.where(f > -1.0, ind[j] - others, -1.0).astype(np.float32)
        if (w > 0).sum() < 8:
            continue
        reg = solid ^ P._level_set(w, out=-1.0, box=box)
        if taken is not None:
            reg = reg - taken
        keep = [q for q in reg.decompose() if q.volume() >= P.MIN_PIECE_MM3]
        if not keep:
            continue
        reg = m3.Manifold.batch_boolean(keep, m3.OpType.Add) if len(keep) > 1 else keep[0]
        pieces.append((j, reg))
        taken = reg if taken is None else taken + reg
    pieces.insert(0, (base_c, solid - taken if taken is not None else solid))
    return pieces, base_c


def _crop_png(rgb, mask, box, max_side: int = 1024) -> bytes:
    """L'immagine ORIGINALE ritagliata attorno alla figura, su grigio (la
    versione della griglia era a bassa risoluzione: sembrava sgranata)."""
    import io
    r0, r1, c0, c1 = (int(v) for v in box)
    a = np.asarray(rgb.convert("RGB"), np.float32)[r0:r1, c0:c1]
    mk = mask[r0:r1, c0:c1].astype(np.float32)[..., None]
    a = a * mk + 128 * (1 - mk)
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    k = max_side / max(im.size)
    if k < 1:
        im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


PART_TINT = {HEAD: (255, 170, 60), HAIR: (160, 90, 255), BODY: (60, 160, 255), ARM: (60, 220, 120),
             LEG: (255, 80, 120)}


def _parts_png(img: np.ndarray, m: np.ndarray, part: np.ndarray, tint: bool = True) -> bytes:
    """L'immagine usata (tint: ogni parte con una tinta leggera, per le prove;
    nella pagina senza tinte: pantaloni viola e mani rosa confondevano)."""
    import io
    a = img.copy()
    for pid, tint_c in (PART_TINT.items() if tint else ()):
        sel = part == pid
        a[sel] = 0.65 * a[sel] + 0.35 * np.array(tint_c, np.float32)
    a[~m] = 128
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    k = 512 / max(im.size)
    im = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.NEAREST)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()
