"""Foto dentro un blocco di cristallo K9 (2026-12-06). Codice originale.

Come funziona l'incisione interna (SSLE, "sub-surface laser engraving"):
un laser a impulsi brevi, quasi sempre verde (532 nm) o UV (355 nm),
attraversa il vetro senza segnarlo e solo nel punto di fuoco, dove
l'energia e' concentratissima, crea una microfrattura bianca di circa
0,05-0,1 mm. L'immagine e' fatta di migliaia di questi puntini: chiaro =
tanti puntini vicini, scuro = nessuno (si guarda il blocco su una base a
LED, a sfondo scuro).

Qui: foto -> nuvola di punti (x, y, profondita') in millimetri.
- "2d": la foto su uno o pochi piani (ritratto "piatto").
- "3d": ogni puntino alla profondita' stimata dall'IA (depth.heights):
  il naso piu' vicino a chi guarda delle orecchie.

Regole di sicurezza del materiale, da manuali e guide dei produttori:
- almeno ~3 mm da ogni faccia, se no la microfrattura arriva in
  superficie e il blocco si scheggia;
- puntini mai piu' vicini di ~0,08 mm (si uniscono in crepe): la griglia
  ha passo >= 0,08 mm e gli strati distano >= il passo;
- si incide dal piano piu' lontano dalla lente verso quello piu' vicino:
  i puntini gia' fatti non devono stare fra la lente e il nuovo fuoco.

Rifrazione: il vetro K9 (BK7) ha indice ~1,517 a 532 nm. Spostando il
fuoco di 1 mm in aria, dentro il vetro si sposta di circa n mm
(approssimazione parassiale): per un punto a profondita' d dentro il
blocco la lente (o il piano) si sposta di d / n. Le coordinate dei punti
sono sempre quelle DENTRO il vetro; focus_mm() da' lo spostamento.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image, ImageOps
from scipy.ndimage import gaussian_filter

K9_INDEX = 1.517           # BK7/K9 a ~532 nm (355 nm: ~1,54)
MIN_MARGIN = 3.0           # mm da ogni faccia
MIN_PITCH = 0.08           # mm fra due puntini
MAX_POINTS = 3_000_000
POINTS_PER_S = 3000.0      # stima prudente di una macchina SSLE verde/UV da hobby

# blocchi piu' comuni (larghezza x altezza x spessore, mm)
BLOCKS = {
    "50x80x50": (50.0, 80.0, 50.0),
    "60x60x60": (60.0, 60.0, 60.0),
    "50x50x80": (50.0, 50.0, 80.0),
    "80x50x50": (80.0, 50.0, 50.0),
    "100x60x60": (100.0, 60.0, 60.0),
}


@dataclass
class CrystalJob:
    points: np.ndarray                   # (N, 3) x, y, profondita' dentro il vetro (mm)
    block: Tuple[float, float, float]    # larghezza, altezza, spessore (mm)
    mode: str
    pitch: float
    notes: List[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return int(len(self.points))

    def layers(self) -> List[Tuple[float, np.ndarray]]:
        """Strati (profondita', punti XY) dal piu' profondo al piu' vicino
        alla lente: l'ordine giusto per incidere."""
        if not self.count:
            return []
        z = np.round(self.points[:, 2], 4)
        out = []
        for d in sorted(np.unique(z), reverse=True):
            out.append((float(d), self.points[z == d][:, :2]))
        return out

    def minutes(self) -> float:
        return self.count / POINTS_PER_S / 60.0

    def summary(self) -> dict:
        p = self.points
        lay = self.layers()
        return {
            "points": self.count, "layers": len(lay), "mode": self.mode, "pitch": self.pitch,
            "block": list(self.block), "minutes": round(self.minutes(), 1),
            "x": [float(p[:, 0].min()), float(p[:, 0].max())] if self.count else None,
            "y": [float(p[:, 1].min()), float(p[:, 1].max())] if self.count else None,
            "depth": [float(p[:, 2].min()), float(p[:, 2].max())] if self.count else None,
            "notes": self.notes,
        }


def focus_mm(depth: float, index: float = K9_INDEX) -> float:
    """Di quanto spostare il fuoco (in aria) per un punto a `depth` mm dentro il vetro."""
    return float(depth) / float(index)


def _dither(level: np.ndarray, seed: int) -> np.ndarray:
    """Livelli 0..1 -> puntini (Floyd-Steinberg di PIL), con un filo di
    rumore per non avere i disegnini regolari tipici del retino."""
    rng = np.random.default_rng(seed)
    v = np.where(level > 0, np.clip(level + rng.normal(0, 0.02, level.shape), 0.001, 1), 0.0)
    im = Image.fromarray((v * 255).astype(np.uint8), "L")
    return np.asarray(im.convert("1", dither=Image.Dither.FLOYDSTEINBERG), bool)


def _fit(img_wh: Tuple[int, int], block: Tuple[float, float, float], width: Optional[float],
         margin: float) -> Tuple[float, float]:
    """Misure (mm) dell'immagine dentro la faccia del blocco, margini compresi."""
    bw, bh, _ = block
    aw, ah = bw - 2 * margin, bh - 2 * margin
    if aw <= 1 or ah <= 1:
        raise ValueError("il blocco è troppo piccolo per questi margini")
    r = img_wh[1] / img_wh[0]
    w = min(float(width) if width else aw, aw, ah / r)
    return w, w * r


def build(img: Image.Image, block=(50.0, 80.0, 50.0), mode: str = "2d", width: Optional[float] = None,
          pitch: float = 0.1, layers: int = 2, layer_gap: float = 0.3, relief: float = 12.0,
          margin: float = MIN_MARGIN, subject: bool = True, gamma: float = 1.0,
          seed: int = 1) -> CrystalJob:
    """Foto -> nuvola di punti dentro il blocco.

    block: larghezza, altezza, spessore (mm); si guarda (e si incide) dalla
    faccia larghezza x altezza. mode "2d" o "3d". pitch: distanza fra i
    puntini (>= 0,08). layers / layer_gap: piani della foto piatta
    (2d). relief: profondita' del rilievo (3d)."""
    from .. import depth as D

    notes: List[str] = []
    block = tuple(float(v) for v in block)
    if len(block) != 3 or min(block) <= 0:
        raise ValueError("misure del blocco non valide")
    pitch = float(pitch)
    if pitch < MIN_PITCH:
        raise ValueError(f"puntini troppo vicini: almeno {MIN_PITCH} mm, se no il vetro si crepa")
    margin = max(float(margin), MIN_MARGIN)
    mode = "3d" if mode == "3d" else "2d"
    img = ImageOps.exif_transpose(img).convert("RGB")
    w_mm, h_mm = _fit(img.size, block, width, margin)
    nx, ny = max(2, int(w_mm / pitch)), max(2, int(h_mm / pitch))
    if nx * ny > MAX_POINTS * 4:
        raise ValueError("immagine troppo grande per questo passo: aumenta la distanza fra i puntini")

    lum = np.asarray(ImageOps.autocontrast(img.convert("L"), cutoff=1).resize((nx, ny), Image.LANCZOS),
                     np.float32) / 255.0
    lum = np.power(lum, float(gamma)) if gamma and gamma != 1.0 else lum
    mask = np.ones((ny, nx), bool)
    near = None
    if mode == "3d" or subject:
        near, how, n2 = D.heights(img, nx, ny, source="profondita", subject=subject, detail=0.2, smooth=1.0)
        notes += n2
        if subject:
            mask = near > 0.02
        if mode == "3d" and how != "profondita":
            notes.append("Senza la stima della profondità il rilievo segue la luminosità.")
    level = lum * mask
    # i puntini molto radi nelle zone scure si vedono come "sporco": sotto
    # una soglia niente puntini
    level = np.where(level < 0.08, 0.0, level)

    ys, xs = np.nonzero(_dither(level, seed))
    if len(xs) > MAX_POINTS:
        raise ValueError(f"troppi puntini ({len(xs):,}): aumenta la distanza fra i puntini".replace(",", "."))
    # centro della faccia = (0, 0); y in alto positivo
    x = (xs + 0.5) * pitch - nx * pitch / 2
    y = (ny / 2 - (ys + 0.5)) * pitch
    depth = block[2]
    rng = np.random.default_rng(seed + 7)
    if mode == "2d":
        layers = max(1, int(layers))
        gap = max(float(layer_gap), pitch)
        total = (layers - 1) * gap
        if total > depth - 2 * margin:
            raise ValueError("troppi strati per lo spessore del blocco")
        z0 = depth / 2 - total / 2          # piani al centro dello spessore
        k = rng.integers(0, layers, len(xs))
        z = z0 + k * gap
    else:
        rel = min(float(relief), depth - 2 * margin)
        if rel < float(relief):
            notes.append(f"Rilievo ridotto a {rel:.0f} mm per stare dentro lo spessore del blocco.")
        step = max(pitch, 0.1)
        n = near[ys, xs]
        z = depth / 2 - rel / 2 + (1.0 - n) * rel     # vicino a chi guarda = meno profondo
        z = np.round(z / step) * step
    pts = np.column_stack([x, y, z]).astype(np.float64)
    if len(pts):
        # mai fuori dai margini (arrotondamenti compresi)
        assert pts[:, 2].min() >= margin - 1e-6 and pts[:, 2].max() <= depth - margin + 1e-6
    notes.append("Appoggia il blocco con la faccia da cui lo guarderai rivolta verso la lente.")
    return CrystalJob(points=pts, block=block, mode=mode, pitch=pitch, notes=notes)


def preview_png(job: CrystalJob, view: str = "front", max_px: int = 700) -> bytes:
    """Come apparirà il blocco su una base a LED: puntini bianchi sul nero.
    view "front" (dalla faccia grande) o "side" (di fianco, per vedere la profondità)."""
    bw, bh, bd = job.block
    if view == "side":
        W, H, u, v = bd, bh, job.points[:, 2], job.points[:, 1]
    else:
        W, H, u, v = bw, bh, job.points[:, 0] + bw / 2, job.points[:, 1]
    k = max_px / max(W, H)
    w, h = max(1, int(W * k)), max(1, int(H * k))
    acc = np.zeros((h, w), np.float32)
    if job.count:
        ix = np.clip((u * k).astype(int), 0, w - 1)
        iy = np.clip(((H / 2 - v) * k).astype(int), 0, h - 1)
        np.add.at(acc, (iy, ix), 1.0)
        # luminosita' ~ quanti puntini cadono nel pixel (con un alone)
        acc = gaussian_filter(acc, 0.6)
        acc = 1.0 - np.exp(-acc * (k * job.pitch) ** 2 * 0.9)
    img = (np.clip(acc, 0, 1) * 235 + 12).astype(np.uint8)
    rgb = np.stack([img * 0.92, img * 0.97, img], -1).astype(np.uint8)   # luce un po' fredda
    out = Image.fromarray(rgb, "RGB")
    # bordo del blocco
    a = np.asarray(out).copy()
    a[0, :], a[-1, :], a[:, 0], a[:, -1] = 90, 90, 90, 90
    bio = io.BytesIO()
    Image.fromarray(a).save(bio, "PNG", optimize=True)
    return bio.getvalue()


def to_ply(job: CrystalJob) -> bytes:
    """Nuvola di punti PLY binaria (mm, z = profondità dentro il vetro):
    la leggono i programmi delle macchine per cristalli."""
    head = ("ply\nformat binary_little_endian 1.0\ncomment FabCompass - cristallo, z = profondita' nel vetro (mm)\n"
            f"element vertex {job.count}\nproperty float x\nproperty float y\nproperty float z\nend_header\n")
    return head.encode("ascii") + job.points.astype("<f4").tobytes()


def from_ply(data: bytes) -> np.ndarray:
    """Lettura dei PLY scritti da to_ply (per i test)."""
    end = data.index(b"end_header\n") + len(b"end_header\n")
    n = int([ln for ln in data[:end].decode().splitlines() if ln.startswith("element vertex")][0].split()[-1])
    return np.frombuffer(data[end:end + 12 * n], "<f4").reshape(n, 3)


