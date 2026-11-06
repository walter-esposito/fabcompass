"""Generatore G-code FDM nativo per forme semplici (cubo e cilindro).

Modulo OrcaForge 100% originale che orchestra la libreria terza
FullControl (import fullcontrol as fc) come generatore G-code nativo:
nessun OrcaSlicer, nessun processo esterno. La sequenza e' una lista
piana di punti toolpath (fc.Point) mista a stati (Printer, Extruder,
Hotend, Buildplate, GcodeComment, ManualGcode), trasformata in G-code
con fc.transform(steps, "gcode", GcodeControls(...), show_tips=False).

Struttura del file generato:
- header: commento OrcaForge, Printer (velocita'), Hotend (attesa),
  Buildplate (attesa), Extruder (estrusione relativa, travel G0);
- uno strato alla volta (z = layer, 2*layer, ... fino a <= z):
  contorno (rectangleXY per il cubo, circleXY per il cilindro) +
  riempimento a quadra (squarewaveXYpolar) + hop di salita;
- footer: estrusore off + G91/G28 Z0/M84 (fine sicura).

Geometria del riempimento: un "tappeto" di linee a quadra, centrato
nella sezione della forma, di lato span (lungo la direzione di
avanzata, dir_polar) e amp (lunghezza della linea, trasversale). I
quattro angoli del tappeto vengono ridotti (fit loop moltiplicativo
0.98, deterministico) finche' restano dentro il contorno: quadrato
interno [inset, x-inset] x [inset, y-inset] per il cubo, cerchio di
raggio x/2-inset per il cilindro.

Nota FullControl: ogni periodo della squarewave avanza di
2 * line_spacing (riga su, passo, riga giu', passo), quindi periodi =
span / (2 * line_spacing), arrotondato per difetto cosi' l'avanzata
reale non eccede mai quella verificata dal fit. Con
extra_half_period=True l'ultima mezza riga chiude il tappeto.

Deterministico: stesso GenParams -> G-code byte-identico
(include_date=False, nessun timestamp, ordine delle operazioni fisso).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import fullcontrol as fc

# Forme supportate dal generatore nativo.
FORME_PERMESSE = ("cubo", "cilindro")

# Costanti di fitting (mm e fattori).
# - BORDO: margine interno iniziale (le linee non devono sfiorare il
#   perimetro; per il cubo 20mm/inset 1/spazio 0.4 da amplitude 17.6).
# - FIT_PASSI: numero massimo di iterazioni del fit loop.
# - FIT_SCALE: fattore di riduzione per iterazione (deterministico).
# - FIT_TOL: tolleranza (mm) nel controllo "angolo dentro il contorno".
# - CILINDRO_MARGIN: margine (mm) sul lato massimo del quadrato
#   inscritto nel cerchio (evita la tangenza esatta col contorno).
BORDO = 0.4
FIT_PASSI = 200
FIT_SCALE = 0.98
FIT_TOL = 0.005
CILINDRO_MARGIN = 0.05


@dataclass
class GenParams:
    """Parametri del generatore (misure in mm, angoli in gradi).

    shape: "cubo" o "cilindro" (cilindro: x = y = diametro, viene
    usata x); x/y: lati della base; z: altezza; layer: altezza
    layer; inset: offset del perimetro dal bordo (> 0 e < x/2);
    infill_spacing: passo delle linee di riempimento; infill_angle:
    angolo del riempimento in gradi (convertito in radiani per
    dir_polar); print_speed/travel_speed: mm/min; hotend/bed: gradi.
    """

    shape: str = "cubo"
    x: float = 20.0
    y: float = 20.0
    z: float = 20.0
    layer: float = 0.2
    inset: float = 1.0
    infill_spacing: float = 0.4
    infill_angle: float = 45.0
    print_speed: float = 1000.0
    travel_speed: float = 3000.0
    hotend: float = 210.0
    bed: float = 60.0


def _valida(p: GenParams) -> None:
    """Controllo parametri: ValueError se fuori dai limiti di stampa."""
    if p.shape not in FORME_PERMESSE:
        raise ValueError(
            "shape non supportata: {!r} (permessi: {})".format(
                p.shape, ", ".join(FORME_PERMESSE))
        )
    misure = (("x", p.x), ("y", p.y), ("z", p.z), ("layer", p.layer),
              ("inset", p.inset), ("infill_spacing", p.infill_spacing))
    for nome, val in misure:
        if val <= 0:
            raise ValueError("{} deve essere > 0 (ricevuto {})".format(nome, val))
    if p.inset >= min(p.x, p.y) / 2.0:
        raise ValueError("inset ({}) deve essere < x/2 ({})".format(p.inset, p.x / 2.0))
    if p.layer > p.z:
        raise ValueError("layer ({}) non puo' essere > z ({})".format(p.layer, p.z))
    altri = (("print_speed", p.print_speed), ("travel_speed", p.travel_speed),
             ("hotend", p.hotend), ("bed", p.bed))
    for nome, val in altri:
        if val <= 0:
            raise ValueError("{} deve essere > 0 (ricevuto {})".format(nome, val))


def _num_layer(p: GenParams) -> int:
    """Numero di layer: z/layer se (quasi) intero, altrimenti floor."""
    rapporto = p.z / p.layer
    intero = round(rapporto)
    if abs(rapporto - intero) < 1e-6:
        return int(intero)
    return int(math.floor(rapporto + 1e-9))


def _quadranti(span: float, amp: float, ux: float, uy: float,
               vx: float, vy: float, ox: float, oy: float):
    """Quattro angoli del tappeto: start, +span*u, +amp*v, +span*u+amp*v."""
    angoli = []
    for fs in (0.0, 1.0):
        for fa in (0.0, 1.0):
            angoli.append((ox + fs * span * ux + fa * amp * vx,
                           oy + fs * span * uy + fa * amp * vy))
    return angoli


def _tappeto(p: GenParams, zk: float, span: float, amp: float, dentro):
    """Riempimento a quadra: centra il tappeto span x amp (direzione
    u = dir_polar, trasversale v) nel centro della forma e lo riduce
    (fit loop moltiplicativo) finche' tutti e quattro gli angoli
    stanno dentro il contorno (predicato dentro). Restituisce i punti
    squarewave (lista di fc.Point) a quota zk."""
    th = math.radians(p.infill_angle)
    ux, uy = math.cos(th), math.sin(th)
    vx, vy = -uy, ux  # u ruotato di +90 gradi: direzione delle linee
    if p.shape == "cubo":
        mx, my = p.x / 2.0, p.y / 2.0
    else:
        mx, my = p.x / 2.0, p.x / 2.0
    s, a = span, amp
    for _ in range(FIT_PASSI):
        ox = mx - (s / 2.0) * ux - (a / 2.0) * vx
        oy = my - (s / 2.0) * uy - (a / 2.0) * vy
        if all(dentro(px, py) for px, py in
               _quadranti(s, a, ux, uy, vx, vy, ox, oy)):
            break
        s *= FIT_SCALE
        a *= FIT_SCALE
    ox = mx - (s / 2.0) * ux - (a / 2.0) * vx
    oy = my - (s / 2.0) * uy - (a / 2.0) * vy
    # Avanzata reale = 2 * periodi * line_spacing <= span verificata.
    periodi = max(1, int(math.floor(s / (2.0 * p.infill_spacing) + 1e-6)))
    return fc.squarewaveXYpolar(fc.Point(x=ox, y=oy, z=zk), th, a,
                                p.infill_spacing, periodi,
                                extra_half_period=True)


def _contorno(p: GenParams, zk: float):
    """Perimetro del layer, a quota zk (lista di fc.Point)."""
    if p.shape == "cubo":
        return fc.rectangleXY(fc.Point(x=p.inset, y=p.inset, z=zk),
                              p.x - 2.0 * p.inset, p.y - 2.0 * p.inset,
                              cw=True)
    return fc.circleXY(fc.Point(x=p.x / 2.0, y=p.x / 2.0, z=zk),
                       p.x / 2.0 - p.inset, start_angle=0.0,
                       segments=72, cw=True)


def _riempimento(p: GenParams, zk: float):
    """Riempimento del layer: dimensioni iniziali del tappeto e
    controllo di appartenenza al contorno, poi _tappeto()."""
    th = math.radians(p.infill_angle)
    ux, uy = math.cos(th), math.sin(th)
    vx, vy = -uy, ux
    if p.shape == "cubo":
        sx, sy = p.x - 2.0 * p.inset, p.y - 2.0 * p.inset
        # Proiezione del quadrato interno sulle direzioni u e v:
        # span (avanzata) lungo u, amp (linee) lungo v.
        span = sx * abs(ux) + sy * abs(uy) - BORDO
        amp = sx * abs(vx) + sy * abs(vy) - BORDO

        def dentro(px, py):
            return (p.inset - FIT_TOL <= px <= p.x - p.inset + FIT_TOL and
                    p.inset - FIT_TOL <= py <= p.y - p.inset + FIT_TOL)
    else:
        r = p.x / 2.0 - p.inset
        # Lato del quadrato inscritto = r*sqrt(2). L'ampiezza iniziale
        # (formula di progetto: sqrt(2)*r - 2*inset - BORDO) e' limitata
        # al quadrato inscritto meno un margine; il fit loop in _tappeto
        # garantisce comunque che le linee restino dentro il cerchio.
        amp = min(math.sqrt(2.0) * r - 2.0 * p.inset - BORDO,
                  math.sqrt(2.0) * r - CILINDRO_MARGIN)
        span = amp
        cx = p.x / 2.0

        def dentro(px, py):
            return math.hypot(px - cx, py - cx) <= r - FIT_TOL
    if span <= 0.01 or amp <= 0.01:
        return []  # sezione troppo piccola: solo contorno
    return _tappeto(p, zk, span, amp, dentro)


def build_gcode(p: GenParams) -> str:
    """G-code completo (header + strati + footer) come stringa.

    Deterministico: stesso GenParams -> byte identici."""
    _valida(p)
    n = _num_layer(p)
    steps: list = []
    # --- header ---
    steps.append(fc.GcodeComment(text="OrcaForge gcode nativo (FullControl)"))
    steps.append(fc.Printer(print_speed=p.print_speed,
                             travel_speed=p.travel_speed))
    steps.append(fc.Hotend(temp=p.hotend, wait=True, tool=0))
    steps.append(fc.Buildplate(temp=p.bed, wait=True))
    steps.append(fc.Extruder(on=True, relative_gcode=True, travel_format="G0"))
    # --- strati: contorno + riempimento, hop di salita tra strati ---
    for i in range(1, n + 1):
        zk = round(i * p.layer, 6)
        if i > 1:
            # riattiva l'estrusore dopo l'hop di salita (altrimenti il
            # layer successivo verrebbe emesso come travel G0)
            steps.append(fc.Extruder(on=True, relative_gcode=True,
                                     travel_format="G0"))
        steps.extend(_contorno(p, zk))
        steps.extend(_riempimento(p, zk))
        if i < n:
            # l'hop sale al layer successivo con estrusore spento
            steps.append(fc.Extruder(on=False))
            steps.append(fc.Point(x=p.inset, y=p.inset,
                                  z=round((i + 1) * p.layer, 6)))
    # --- footer: fine sicura (estrusore off, Z a zero, assi liberi) ---
    steps.append(fc.Extruder(on=False))
    steps.append(fc.ManualGcode(text="G91\nG28 Z0\nM84\n; fine"))
    return fc.transform(steps, "gcode",
                        fc.GcodeControls(printer_name="generic",
                                         include_date=False),
                        show_tips=False)