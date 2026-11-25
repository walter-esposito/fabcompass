"""QR code 3D stampabile: piastra base + moduli QR estrusi sopra -> STL ASCII.

Integrazione nativa di segno (Apache-2.0, puro Python) per la generazione
del QR: qui non c'e' nessun encoder proprietario, solo geometria originale.
Il pezzo risultante (in mm) e':

- piastra base solida: spessore = p.base, impronta = (n + 2*quiet) celle,
  dove n e' il lato della matrice QR (versione scelta da segno);
- sopra la piastra, ogni modulo scuro del QR e' un box solido di lato
  p.cell (senza kerf) e altezza (p.height - p.base).

L'STL e' scritto da un writer interno (helper originale): ogni box e'
discretizzato in 12 triangoli con "facet normal" + "outer loop" + 3
vertici, in formato ASCII con numeri a 3 decimali.
Deterministico: stesso input -> stesso testo byte per byte.
"""

from __future__ import annotations

import functools
import math
from dataclasses import dataclass
from typing import List, Tuple

import segno


@dataclass
class QrParams:
    """Parametri del pezzo QR 3D (misure in mm, quiet in moduli)."""

    text: str
    height: float = 12.0   # altezza totale del pezzo
    cell: float = 2.0      # lato del modulo QR
    quiet: int = 4         # quiet zone in moduli
    base: float = 2.0      # spessore della piastra base
    # moduli "a filo": dentro la piastra (ultimi min(height-base,
    # base-0.6) mm), faccia sopra liscia; solo a 2 colori. Serve alla
    # stampa con la faccia del QR sul piatto.
    inlay: bool = False


def make_qr(text: str) -> "segno.QRCode":
    """QR code "normale" (mai Micro QR) per il testo dato.

    segno.make sceglie da solo un Micro QR quando il testo e' corto (es.
    "ciao", "12345"): e' un formato diverso che le fotocamere dei telefoni
    (iPhone, Android, Google Lens) NON leggono. Qui si forza sempre il QR
    standard; versione minima e correzione d'errore aumentata quando lo
    spazio lo consente (boost_error di segno).
    Il risultato e' in cache (i generatori provano molte misure di fila).
    """
    return _make_qr_cached(text)


@functools.lru_cache(maxsize=64)
def _make_qr_cached(text: str) -> "segno.QRCode":
    return segno.make(text, micro=False)


def _fmt(v: float) -> str:
    """Formattazione STL: 3 decimali, deterministica."""
    return f"{v:.3f}"


def _normal(ax: float, ay: float, az: float,
            bx: float, by: float, bz: float,
            cx: float, cy: float, cz: float) -> Tuple[float, float, float]:
    """Normale unitaria outward di un triangolo dai 3 vertici."""
    ux, uy, uz = bx - ax, by - ay, bz - az
    vx, vy, vz = cx - ax, cy - ay, cz - az
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    m = math.sqrt(nx * nx + ny * ny + nz * nz)
    return nx / m, ny / m, nz / m


def _box_lines(x0: float, y0: float, z0: float,
               x1: float, y1: float, z1: float,
               shear: float = 0.0, z_ref: float = 0.0) -> List[str]:
    """12 triangoli (6 facce x 2) di un parallelepipedo assi-parallelo.

    Vertici numerati 0..7 (z0: 0..3 in senso anti-orario, z1: 4..7 in
    sopra); l'ordine dei vertici di ogni triangolo da normali outward.
    """
    v = [
        (x0, y0, z0),  # 0
        (x1, y0, z0),  # 1
        (x1, y1, z0),  # 2
        (x0, y1, z0),  # 3
        (x0, y0, z1),  # 4
        (x1, y0, z1),  # 5
        (x1, y1, z1),  # 6
        (x0, y1, z1),  # 7
    ]
    if shear:
        # parete inclinata: y si sposta con la quota (z_ref resta ferma)
        v = [(x, y + (z - z_ref) * shear, z) for x, y, z in v]
    faces = [
        [(0, 3, 2), (0, 2, 1)],   # sotto (-z)
        [(4, 5, 6), (4, 6, 7)],   # sopra (+z)
        [(0, 4, 7), (0, 7, 3)],   # faccia -x
        [(1, 2, 6), (1, 6, 5)],   # faccia +x
        [(0, 1, 5), (0, 5, 4)],   # faccia -y
        [(3, 7, 6), (3, 6, 2)],   # faccia +y
    ]
    lines: List[str] = []
    for tris in faces:
        _face_lines(lines, v, tris)
    return lines


def _face_lines(lines: List[str], v, tris) -> None:
    """Appende a lines i facet STL dei triangoli tris (indici in v)."""
    for a, b, c in tris:
        pa, pb, pc = v[a], v[b], v[c]
        nx, ny, nz = _normal(*pa, *pb, *pc)
        lines.append(f"  facet normal {_fmt(nx)} {_fmt(ny)} {_fmt(nz)}")
        lines.append("    outer loop")
        for pv in (pa, pb, pc):
            lines.append(f"      vertex {_fmt(pv[0])} {_fmt(pv[1])} {_fmt(pv[2])}")
        lines.append("    endloop")
        lines.append("  endfacet")


INLAY_FLOOR = 0.6   # base piena minima sotto le scritte a filo (mm)


def relief_z(base: float, emboss: float, inlay: bool = False,
             anchor: float = 0.0, split: bool = True) -> Tuple[float, float]:
    """Quote (z0, z1) dei rilievi dei generatori sopra una base di
    spessore base:
    - a filo (inlay): DENTRO la base, negli ultimi
      min(emboss, base - INLAY_FLOOR) mm: faccia sopra liscia, i due
      colori affiancati sugli stessi strati (solo a 2 colori);
    - in rilievo: da base a base + emboss; con split (parte del 3MF a 2
      colori) anche anchor mm dentro la base, per ancorarli."""
    if inlay:
        d = min(emboss, base - INLAY_FLOOR)
        return base - d, base
    a = min(anchor, base / 2.0) if split else 0.0
    return base - a, base + emboss


def check_inlay(base: float, inlay: bool, anchor: float = 0.0) -> None:
    """ValueError se la base e' troppo sottile per le scritte a filo o
    anchor e' negativo."""
    if inlay and base < INLAY_FLOOR + 0.4 - 1e-6:
        raise ValueError("base troppo sottile per le scritte a filo: "
                         f"serve uno spessore base di almeno "
                         f"{INLAY_FLOOR + 0.4:g} mm")
    if anchor < 0:
        raise ValueError("anchor non puo' essere negativo")


def union_boxes_lines(boxes, z0: float, z1: float) -> List[str]:
    """Facet STL dell'UNIONE di rettangoli assi-paralleli estrusi da z0 a z1,
    come un solido unico chiuso: celle di una griglia compressa (tutte le
    coordinate dei rettangoli), facce sopra/sotto per cella e pareti solo
    dove la cella vicina e' vuota.

    Serve per la parte "rilievi" dei 3MF a 2 colori: centinaia di box che
    si toccano (facce coincidenti, non-manifold) come parte di un 3MF
    venivano quasi del tutto scartati da OrcaSlicer (scritte mancanti);
    l'STL a un colore li tollera e resta invariato."""
    def k(v: float) -> float:
        return round(v, 4)

    boxes = list(boxes)
    if not boxes:
        return []
    xs = sorted({k(b[0]) for b in boxes} | {k(b[2]) for b in boxes})
    ys = sorted({k(b[1]) for b in boxes} | {k(b[3]) for b in boxes})
    xi = {x: i for i, x in enumerate(xs)}
    yi = {y: j for j, y in enumerate(ys)}
    occ = set()
    for x0, y0, x1, y1 in boxes:
        for i in range(xi[k(x0)], xi[k(x1)]):
            for j in range(yi[k(y0)], yi[k(y1)]):
                occ.add((i, j))
    lines: List[str] = []
    for i, j in sorted(occ):
        v = [(xs[i], ys[j], z0), (xs[i + 1], ys[j], z0),
             (xs[i + 1], ys[j + 1], z0), (xs[i], ys[j + 1], z0),
             (xs[i], ys[j], z1), (xs[i + 1], ys[j], z1),
             (xs[i + 1], ys[j + 1], z1), (xs[i], ys[j + 1], z1)]
        tris = [(0, 3, 2), (0, 2, 1), (4, 5, 6), (4, 6, 7)]
        if (i - 1, j) not in occ:
            tris += [(0, 4, 7), (0, 7, 3)]
        if (i + 1, j) not in occ:
            tris += [(1, 2, 6), (1, 6, 5)]
        if (i, j - 1) not in occ:
            tris += [(0, 1, 5), (0, 5, 4)]
        if (i, j + 1) not in occ:
            tris += [(3, 7, 6), (3, 6, 2)]
        _face_lines(lines, v, tris)
    return lines


def box_lines(x0: float, y0: float, z0: float,
              x1: float, y1: float, z1: float) -> List[str]:
    """Helper pubblico del writer STL (stesso output di _box_lines).

    Esposizione minimale dell'API di qr3d (aggiunta, senza cambiare i nomi
    esistenti): permette agli altri moduli FDM (es. card3d) di riusare lo
    scrittore originale dei 12 triangoli di un box assi-parallelo.
    """
    return _box_lines(x0, y0, z0, x1, y1, z1)


def build_qr_stl(p: QrParams) -> str:
    """Costruisce l'STL ASCII del pezzo QR 3D dai parametri."""
    # --- validazione parametri ---
    if p.text is None or not p.text.strip():
        raise ValueError("testo vuoto: serve il contenuto del QR")
    if p.height <= 0:
        raise ValueError("height deve essere > 0")
    if p.height <= p.base:
        raise ValueError("height deve essere maggiore di base")
    if p.cell <= 0:
        raise ValueError("cell deve essere > 0")
    if p.base <= 0:
        raise ValueError("base deve essere > 0")
    if p.quiet < 0:
        raise ValueError("quiet non puo' essere negativo")

    # --- matrice QR via segno (Apache-2.0) ---
    try:
        qr = make_qr(p.text)
    except Exception as e:
        # segno.DataOverflowError (sotto-classe di ValueError) se il testo
        # supera la capacita' massima: ri-lanciato come ValueError nostro.
        raise ValueError(f"testo troppo lungo per un QR code: {e}") from e

    matrix = qr.matrix  # righe bytearray 0/1, lato n x n
    n = len(matrix)
    span = n + 2 * p.quiet          # lato totale in moduli
    w = span * p.cell               # impronta della piastra (mm)
    top = p.height                  # quota massima del pezzo (mm)

    out: List[str] = ["solid orcaforge_qr"]

    # piastra base solida: da quota 0 a p.base, impronta (n + 2*quiet) celle
    out.extend(_box_lines(0.0, 0.0, 0.0, w, w, p.base))
    if p.inlay:
        # moduli a filo: dentro la piastra, il pezzo unico e' la piastra
        check_inlay(p.base, True)
        out.append("endsolid orcaforge_qr")
        return "\n".join(out) + "\n"

    # moduli scuri estrusi sopra la piastra, ordine riga per riga
    # (deterministico: nessun dizionario, nessuna randomita')
    for row in range(n):
        r = matrix[row]
        for col in range(n):
            if not r[col]:
                continue
            x0 = (p.quiet + col) * p.cell
            # riga 0 in ALTO (y massima): visto da sopra il QR e' dritto,
            # non a specchio (i telefoni non leggono i QR a specchio)
            y0 = (p.quiet + n - 1 - row) * p.cell
            x1 = x0 + p.cell
            y1 = y0 + p.cell
            out.extend(_box_lines(x0, y0, p.base, x1, y1, top))

    out.append("endsolid orcaforge_qr")
    return "\n".join(out) + "\n"

def build_qr_split(p: QrParams) -> Tuple[str, str]:
    """Stesso pezzo di build_qr_stl, diviso in due soli per l'export 3MF.

    Ritorna (base_stl, features_stl): base = solo la piastra base (z da 0 a
    p.base), features = solo i box estrusi dei moduli scuri (z da p.base a
    p.height). Stessa geometria e stesso ordine del pezzo unico: la somma
    delle facet delle due stringhe e' uguale alle facet di build_qr_stl.
    """
    if p.text is None or not p.text.strip():
        raise ValueError("testo vuoto: serve il contenuto del QR")
    if p.height <= 0:
        raise ValueError("height deve essere > 0")
    if p.height <= p.base:
        raise ValueError("height deve essere maggiore di base")
    if p.cell <= 0:
        raise ValueError("cell deve essere > 0")
    if p.base <= 0:
        raise ValueError("base deve essere > 0")
    if p.quiet < 0:
        raise ValueError("quiet non puo' essere negativo")

    try:
        qr = make_qr(p.text)
    except Exception as e:
        raise ValueError(f"testo troppo lungo per un QR code: {e}") from e

    matrix = qr.matrix
    n = len(matrix)
    span = n + 2 * p.quiet
    w = span * p.cell
    top = p.height

    base: List[str] = ["solid orcaforge_qr_base"]
    base.extend(_box_lines(0.0, 0.0, 0.0, w, w, p.base))
    base.append("endsolid orcaforge_qr_base")

    feats: List[str] = ["solid orcaforge_qr_features"]
    if p.inlay:
        check_inlay(p.base, True)
        z0, z1 = relief_z(p.base, p.height - p.base, inlay=True)
        boxes = []
        for row in range(n):
            for col in range(n):
                if matrix[row][col]:
                    x0 = (p.quiet + col) * p.cell
                    y0 = (p.quiet + n - 1 - row) * p.cell
                    boxes.append((x0, y0, x0 + p.cell, y0 + p.cell))
        feats.extend(union_boxes_lines(boxes, z0, z1))
        feats.append("endsolid orcaforge_qr_features")
        return "\n".join(base) + "\n", "\n".join(feats) + "\n"
    for row in range(n):
        r = matrix[row]
        for col in range(n):
            if not r[col]:
                continue
            x0 = (p.quiet + col) * p.cell
            # riga 0 in ALTO (y massima): visto da sopra il QR e' dritto,
            # non a specchio (i telefoni non leggono i QR a specchio)
            y0 = (p.quiet + n - 1 - row) * p.cell
            feats.extend(_box_lines(x0, y0, p.base,
                                    x0 + p.cell, y0 + p.cell, top))
    feats.append("endsolid orcaforge_qr_features")

    return "\n".join(base) + "\n", "\n".join(feats) + "\n"


def raster_qr(p: QrParams, base_color: Tuple[int, int, int],
              feature_color: Tuple[int, int, int],
              px_per_mm: int = 4) -> Tuple[List[List[Tuple[int, int, int]]],
                                           int, int]:
    """Canvas 2D a colori del QR (modalita' flat, per esportazione PNG).

    Quadro di (n + 2*quiet) celle di lato p.cell, a px_per_mm pixel/mm: quiet
    zone e moduli chiari = base_color, moduli scuri = feature_color. Ritorna
    (pixels, width_px, height_px) con pixels in riga-major (alto->basso),
    pronti da passare a color_export.write_png.
    """
    if p.text is None or not p.text.strip():
        raise ValueError("testo vuoto: serve il contenuto del QR")
    if p.cell <= 0:
        raise ValueError("cell deve essere > 0")
    if p.base <= 0:
        raise ValueError("base deve essere > 0")
    if p.quiet < 0:
        raise ValueError("quiet non puo' essere negativo")
    if (not isinstance(px_per_mm, int) or isinstance(px_per_mm, bool)
            or px_per_mm < 1):
        raise ValueError("px_per_mm deve essere int >= 1")

    try:
        qr = make_qr(p.text)
    except Exception as e:
        raise ValueError(f"testo troppo lungo per un QR code: {e}") from e

    matrix = qr.matrix
    n = len(matrix)
    size = int(round((n + 2 * p.quiet) * p.cell * px_per_mm))
    cell_px = max(1, int(round(p.cell * px_per_mm)))
    quiet_px = int(round(p.quiet * p.cell * px_per_mm))

    pixels: List[List[Tuple[int, int, int]]] = [
        [base_color] * size for _ in range(size)
    ]
    for row in range(n):
        mrow = matrix[row]
        y0 = quiet_px + int(round(row * p.cell * px_per_mm))
        for col in range(n):
            if not mrow[col]:
                continue
            x0 = quiet_px + int(round(col * p.cell * px_per_mm))
            x_end = min(x0 + cell_px, size)
            for yy in range(y0, min(y0 + cell_px, size)):
                pixels[yy][x0:x_end] = [feature_color] * (x_end - x0)
    return pixels, size, size


# ---------------------------------------------------------------- supporto

STAND_TILT_DEG = 12.0   # la targhetta pende un po' all'indietro: si legge meglio
STAND_CLEAR = 0.4       # gioco della fessura (mm), oltre allo spessore del bordo
STAND_SLAB = 3.0        # spessore della base del supporto (mm)


def stand_size(p: QrParams, face_down: bool = False) -> Tuple[float, float]:
    """(spessore da infilare, profondita' della fessura) in mm. La fessura
    prende solo il bordo bianco (quiet zone): li' il pezzo e' spesso quanto
    la base; con un bordo troppo stretto serve lo spessore intero."""
    border = p.quiet * p.cell
    depth = max(4.0, min(10.0, border - 0.5)) if border >= 4.5 else 6.0
    thick = p.base if border >= depth + 0.5 or p.inlay or face_down else p.height
    return thick, depth


def build_stand_stl(p: QrParams, face_down: bool = False) -> str:
    """Supporto facoltativo (2026-11-25, richiesta dell'utente): una base
    con due pareti inclinate di STAND_TILT_DEG gradi; la targhetta QR si
    infila in piedi nella fessura. Sta sul piatto accanto alla targhetta
    (davanti, y < 0), si stampa senza supporti (pareti inclinate di 12
    gradi, ben sotto i 45)."""
    n = len(make_qr(p.text).matrix)
    w = (n + 2 * p.quiet) * p.cell
    thick, depth = stand_size(p, face_down)
    t = math.tan(math.radians(STAND_TILT_DEG))
    gap = (thick + STAND_CLEAR) / math.cos(math.radians(STAND_TILT_DEG))
    wall = 3.0
    length = w + 12.0
    d = max(34.0, 2 * wall + gap + 26.0)
    x0 = (w - length) / 2
    y1 = -8.0                     # 8 mm davanti alla targhetta
    y0 = y1 - d
    zs = STAND_SLAB
    top_front = zs + depth
    top_back = zs + depth + 6.0   # parete dietro piu' alta: regge la targhetta
    yf = y0 + d * 0.38            # fessura un po' davanti al centro (pende indietro)
    lines: List[str] = ["solid orcaforge_qr_stand"]
    lines.extend(_box_lines(x0, y0, 0.0, x0 + length, y1, zs))
    lines.extend(_box_lines(x0, yf - wall, zs - 0.5, x0 + length, yf, top_front, shear=t, z_ref=zs))
    lines.extend(_box_lines(x0, yf + gap, zs - 0.5, x0 + length, yf + gap + wall, top_back, shear=t, z_ref=zs))
    lines.append("endsolid orcaforge_qr_stand")
    return "\n".join(lines) + "\n"
