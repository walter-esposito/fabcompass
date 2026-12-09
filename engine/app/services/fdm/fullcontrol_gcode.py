"""Generatore G-code FDM nativo per forme semplici (cubo e cilindro).

Modulo FabCompass 100% originale che orchestra la libreria terza
FullControl (import fullcontrol as fc) come generatore G-code nativo:
nessun OrcaSlicer, nessun processo esterno. La sequenza e' una lista
piana di punti toolpath (fc.Point) mista a stati (Printer, Extruder,
Hotend, Buildplate, GcodeComment, ManualGcode), trasformata in G-code
con fc.transform(steps, "gcode", GcodeControls(...), show_tips=False).

Struttura del file generato:
- header: commento FabCompass, Printer (velocita'), Hotend (attesa),
  Buildplate (attesa), Extruder (estrusione relativa, travel G0);
- uno strato alla volta (z = layer, 2*layer, ... fino a <= z):
  contorno (rectangleXY per il cubo, circleXY per il cilindro) +
  riempimento a quadra (squarewaveXYpolar) + hop di salita;
- avvio sicuro (2026-11-14): G90/M83, riscaldamento, G28 (homing)
  PRIMA di ogni movimento, attesa temperature, linea di spurgo davanti
  al pezzo; pezzo centrato sul piatto della stampante scelta
  (bed_x/bed_y) e rifiutato se non ci sta;
- fine sicura: riscaldatori e ventola spenti, ugello ALZATO di 10 mm
  (mai G28 Z: riporterebbe l'ugello giu' sul pezzo), motori liberi.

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
    # piatto della stampante (mm): se dati, pezzo al centro + controllo
    # ingombro; assenti = pezzo all'origine (0,0), senza linea di spurgo
    bed_x: float | None = None
    bed_y: float | None = None
    bed_z: float | None = None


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
    if p.hotend > 300 or p.bed > 120:
        raise ValueError("temperature troppo alte (ugello max 300, piatto max 120 gradi)")
    lato_y = p.x if p.shape == "cilindro" else p.y
    if p.bed_x and p.bed_y:
        if p.x > p.bed_x - 20 or lato_y > p.bed_y - 20:
            raise ValueError(
                "il pezzo ({:g} x {:g} mm) non sta sul piatto ({:g} x {:g} mm, "
                "serve 1 cm di margine per lato)".format(
                    p.x, lato_y, p.bed_x, p.bed_y))
    if p.bed_z and p.z > p.bed_z - 10:
        raise ValueError("il pezzo e' troppo alto per la stampante "
                         "(max {:g} mm)".format(p.bed_z - 10))


def origine(p: GenParams) -> tuple:
    """Angolo del pezzo sul piatto: centrato se il piatto e' noto."""
    if p.bed_x and p.bed_y:
        lato_y = p.x if p.shape == "cilindro" else p.y
        return (round((p.bed_x - p.x) / 2.0, 3),
                round((p.bed_y - lato_y) / 2.0, 3))
    return 0.0, 0.0


def _inizio(p: GenParams, ox: float, oy: float) -> str:
    """Avvio sicuro: homing prima di muoversi, poi temperature e linea di
    spurgo 4 mm davanti al pezzo (solo col piatto noto)."""
    righe = [
        "; FabCompass: avvio",
        "G90 ; coordinate assolute",
        "M83 ; estrusione relativa",
        "M140 S{:g} ; piatto".format(p.bed),
        "M104 S150 ; ugello tiepido durante l'homing (non cola)",
        "G28 ; homing di tutti gli assi PRIMA di ogni movimento",
        "M190 S{:g} ; attendi il piatto".format(p.bed),
        "M109 S{:g} ; attendi l'ugello".format(p.hotend),
    ]
    if p.bed_x and p.bed_y and oy >= 6:
        lun = min(p.x, 60.0)
        righe += [
            "G0 Z5 F600",
            "G0 X{:g} Y{:g} F{:g}".format(ox, round(oy - 4.0, 3), p.travel_speed),
            "G0 Z0.3 F600",
            "G1 X{:g} E{:g} F{:g} ; linea di spurgo".format(
                round(ox + lun, 3), round(lun * 0.06, 4), min(p.print_speed, 1200)),
            "G1 E-0.8 F2400 ; ritrazione",
            "G0 Z1 F600",
            "G1 E0.8 F2400",
        ]
    return "\n".join(righe)


def _fine(p: GenParams) -> str:
    """Fine sicura: tutto spento, ugello ALZATO (mai G28 Z: scenderebbe
    sul pezzo appena stampato), motori liberi."""
    alza = 10.0
    if p.bed_z:
        alza = max(0.0, min(10.0, p.bed_z - p.z - 1.0))
    return "\n".join([
        "; FabCompass: fine",
        "M104 S0 ; ugello spento",
        "M140 S0 ; piatto spento",
        "M106 S0 ; ventola spenta",
        "G91",
        "G1 E-1 F2400 ; ritrazione",
        "G0 Z{:g} F600 ; alza l'ugello dal pezzo".format(alza),
        "G90",
        "M84 ; motori liberi",
        "; fine",
    ])


def _sposta(steps: list, ox: float, oy: float) -> list:
    """Trasla i punti del percorso di (ox, oy)."""
    if not ox and not oy:
        return steps
    out = []
    for st in steps:
        if isinstance(st, fc.Point):
            st = fc.Point(x=None if st.x is None else st.x + ox,
                          y=None if st.y is None else st.y + oy, z=st.z)
        out.append(st)
    return out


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
    ox, oy = origine(p)
    steps: list = []
    # --- header: avvio sicuro (homing prima di muoversi) ---
    steps.append(fc.GcodeComment(text="FabCompass gcode nativo (FullControl)"))
    steps.append(fc.ManualGcode(text=_inizio(p, ox, oy)))
    steps.append(fc.Printer(print_speed=p.print_speed,
                             travel_speed=p.travel_speed))
    steps.append(fc.Extruder(on=False))
    # primo punto raggiunto a vuoto (niente strisciata dallo spurgo)
    steps.append(fc.Point(x=p.inset, y=p.inset, z=round(p.layer, 6)))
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
    # --- footer: fine sicura (spento tutto, ugello alzato, motori liberi)
    steps.append(fc.Extruder(on=False))
    steps.append(fc.ManualGcode(text=_fine(p)))
    steps = _sposta(steps, ox, oy)
    # "Custom": nessun avvio/primer di FullControl (l'avvio e' il nostro)
    return fc.transform(steps, "gcode",
                        fc.GcodeControls(printer_name="custom",
                                         initialization_data={"relative_e": True},
                                         include_date=False),
                        show_tips=False)