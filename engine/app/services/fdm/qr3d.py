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
               x1: float, y1: float, z1: float) -> List[str]:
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
        for a, b, c in tris:
            pa, pb, pc = v[a], v[b], v[c]
            nx, ny, nz = _normal(*pa, *pb, *pc)
            lines.append(f"  facet normal {_fmt(nx)} {_fmt(ny)} {_fmt(nz)}")
            lines.append("    outer loop")
            for pv in (pa, pb, pc):
                lines.append(f"      vertex {_fmt(pv[0])} {_fmt(pv[1])} {_fmt(pv[2])}")
            lines.append("    endloop")
            lines.append("  endfacet")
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
        qr = segno.make(p.text)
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

    # moduli scuri estrusi sopra la piastra, ordine riga per riga
    # (deterministico: nessun dizionario, nessuna randomita')
    for row in range(n):
        r = matrix[row]
        for col in range(n):
            if not r[col]:
                continue
            x0 = (p.quiet + col) * p.cell
            y0 = (p.quiet + row) * p.cell
            x1 = x0 + p.cell
            y1 = y0 + p.cell
            out.extend(_box_lines(x0, y0, p.base, x1, y1, top))

    out.append("endsolid orcaforge_qr")
    return "\n".join(out) + "\n"
