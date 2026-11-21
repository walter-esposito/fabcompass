"""Generatore di scatole per laser: layout piano dei pannelli (SVG in mm).

Questa versione emette 5 pannelli chiusi (fondo + 4 pareti) su un unico
telaio, oppure 6 se `lid=True` (coperchio piatto, stesse misure del
fondo). Ciascun pannello e' ridotto del kerf in modo che le giunzioni
tagliate dal laser combinino. Le quattro pareti hanno spalle di
giunzione angolari (finger) e intagli (notch) sul bordo inferiore: il
bordo inferiore piatto della parete diventa la base della scatola. Il
fondo ha le sedi di giunzione (slot) sui bordi; il coperchio resta un
rettangolo piatto.

Geometria degli angoli (layout piano, bordi laterali della parete
verticali):
- NOTCH: intaglio nel bordo laterale, profondita' = finger_size
  (orizzontale, dentro il pannello), altezza = finger_size
  (verticale), allineato al bordo inferiore del pannello.
- FINGER: linguetta sporgente dal bordo laterale, profondita' =
  finger_size - kerf, altezza = finger_size - kerf, allineata al
  bordo inferiore del pannello. Con kerf=0 la spalla combacia
  esatta con l'intaglio abbinate; con kerf>0 resta un giunto di
  kerf in cima.

Giunzione parete-fondo (layout piano, solo poligoni a lineerette):
- TAB: linguetta sul bordo inferiore della parete, sporgente verso il
  basso (fuori dal pannello): larghezza = finger_size - kerf
  (orizzontale), altezza = thickness (verticale). Due linguette per
  parete, centrate a 1/4 e 3/4 del bordo inferiore; una linguetta e'
  omessa se la sua spanna tocca la zona angolare (i primi/ultimi
  finger_size del bordo, dove siedono spalla/intaglio).
- SLOT: sede incisa nel bordo del fondo, centrata alla stessa
  posizione relativa (1/4 e 3/4 di quel bordo) della linguetta della
  parete abbinata: larghezza = finger_size (orizzontale), profondita'
  = thickness + kerf (taglio verso l'interno dal bordo). Mappatura
  dei bordi: fondo (bordo basso) <-> parete_fronte, bordo alto <->
  parete_retro, bordo sinistro <-> parete_sx, bordo destro <->
  parete_dx. Con kerf=0 la linguetta combacia a filo con la sede;
  con kerf>0 resta un giunto di kerf.

Assegnazione (ogni angolo ha una spalla + un intaglio): pareti
fronte, sx, dx -> spalla sul bordo SINISTRO, intaglio sul bordo DESTRO.
Parete retro -> spalla sul bordo DESTRO, intaglio sul bordo SINISTRO.

Divisori interni (dividers > 0): N pannelli aggiuntivi che attraversano
la depth (fronte-retro) e dividono la width in N+1 scomparti uguali
affiancati (spessore del divisore = thickness). Posizione di
assemblaggio: la larghezza di ogni scomparto e'
c = (width - 2*thickness - N*thickness) / (N+1) e il centro del
divisore i (i = 1..N) sta in
x = thickness + c + thickness/2 + (i-1)*(c + thickness). Ogni
divisore e' ridotto del kerf come tutti gli altri pannelli; e'
leggermente piu' basso dell'altezza interna (gioco _DIV_CLEARANCE)
per poterlo pressare dall'alto a filo del fondo: incastro semplice
(v1), senza sedi aggiuntive sul fondo. Sul telaio i divisori sono
pannelli singoli in una colonna propria, a destra delle pareti,
impilati in righe separate. Con dividers_horiz > 0 ci sono anche M
divisori ORIZZONTALI (divh_1..divh_M) che attraversano la width e
dividono la depth in M+1 scomparti. Se entrambi i contatori sono > 0
i divisori sono INCROCIATI con giunto a incastro a croce (cross-lap):
ogni pannello resta singolo (niente segmentazione) e ogni incrocio e'
risolto da incavi di meta' altezza (profondita' = (height - kerf -
_DIV_CLEARANCE)/2, larghezza = thickness + kerf) ritagliati dai
bordi: n_h incavi dal bordo BASSO di ogni verticale (div_*),
centrati sulle posizioni degli orizzontali, e n_v incavi dal bordo
ALTO di ogni orizzontale (divh_*), centrati sulle posizioni dei
verticali: la verticale mantiene la meta' superiore, l'orizzontale
la meta' inferiore e le pareti si incastrano a '+' senza
sovrapposizioni. La bounding box di un pannello incavato e'
invariata rispetto al rettangolo pieno (gli incavi sono ritagliati
dai bordi).

Convenzioni SVG come in academy.py:
- root <svg> con width/height in mm + viewBox 1:1 (unita' = mm);
- ogni pannello e' un <path> chiuso (M/L/Z) con stroke di taglio (CUT)
  e fill="none"; il pipeline lo rilegge con svgpathtools.svg2paths.

Deterministico: stesso input -> output byte-identico (nessun
timestamp, niente casualita', ordine dei pannelli fisso).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

# Stessa costante di taglio di academy.py (rosso = ritaglio, convenzione
# LightBurn): e' il colore che il pipeline riconosce come "cut".
CUT = "#ff0000"

# Marge standard dal bordo del telaio e spazio tra righe/pannelli (mm).
# Il margine sinistro, il gap tra colonne e il gap tra righe vengono
# calcolati in modo dinamico in _panels() per assorbire la sporgenza
# delle pareti (spalle laterali e linguette inferiori).
_MARGIN = 5.0
_GAP = 5.0

# Gioco di inserimento dei divisori (mm): il divisore e' alto
# (height - kerf - _DIV_CLEARANCE), leggermente piu' basso
# dell'altezza interna della scatola, per poterlo pressare dall'alto
# sul fondo senza forzare (incastro semplice, v1).
_DIV_CLEARANCE = 0.5


@dataclass
class BoxParams:
    """Misure dello scatolo, in mm.

    width/depth: impronta della base (X/Y); height: altezza delle
    pareti; thickness: spessore del pannello; kerf: larghezza del
    taglio laser (compensata su ogni pannello); finger_size: misura
    delle spalle di giunzione angolari (intaglio e linguetta);
    lid: True -> coperchio piatto aggiuntivo; dividers: numero di
    pannelli interni (divisori) che attraversano la depth e dividono
    la width in dividers+1 scomparti (0 = nessuno);
    dividers_horiz: pannelli interni (divisori) che attraversano la
    width e dividono la depth in dividers_horiz+1 scomparti (0 =
    nessuno). Se entrambi i contatori sono > 0 i divisori sono
    INCROCIATI con giunto a incastro a croce (cross-lap): ogni
    pannello resta singolo e gli incavi di meta' altezza (n_h sul
    bordo basso di ogni verticale, n_v sul bordo alto di ogni
    orizzontale, larghezza = thickness + kerf) risolvono gli
    incroci senza sovrapposizioni; la bounding box resta invariata.
    """

    width: float
    depth: float
    height: float
    thickness: float
    kerf: float = 0.2
    finger_size: float = 10.0
    lid: bool = False
    dividers: int = 0
    dividers_horiz: int = 0


def _validate(p: BoxParams) -> None:
    """Valida le misure e solleva ValueError sui vincoli violati."""
    if not (p.width > 0.0 and p.depth > 0.0 and p.height > 0.0 and p.thickness > 0.0):
        raise ValueError(
            "misure non valide: width, depth, height e thickness devono essere > 0"
        )
    if not (p.width > 2.0 * p.thickness and p.depth > 2.0 * p.thickness):
        raise ValueError(
            "misure non valide: width e depth devono superare 2*thickness"
        )
    if not (0.0 < p.finger_size < p.height):
        raise ValueError("misure non valide: finger_size deve stare tra 0 e height")
    if p.kerf < 0.0:
        raise ValueError("misure non valide: kerf non puo' essere negativo")
    if isinstance(p.dividers, bool) or not isinstance(p.dividers, int):
        raise ValueError(
            "misure non valide: dividers deve essere un intero"
        )
    if p.dividers < 0:
        raise ValueError(
            "misure non valide: dividers non puo' essere negativo"
        )
    if p.dividers > 0:
        n = p.dividers
        # La width deve contenere i N pannelli divisori oltre alle
        # pareti laterali: scomparto utile > 0 (width - 2*thickness -
        # N*thickness > 0); la depth e la height devono lasciar
        # spazio al pannello del divisore (ridotto del kerf).
        if not (p.width - 2.0 * p.thickness > n * p.thickness):
            plur = "divisore" if n == 1 else "divisori"
            raise ValueError(
                f"misure non valide: width insufficiente per {n} {plur}"
            )
        if not (p.depth - 2.0 * p.thickness > p.kerf):
            raise ValueError(
                "misure non valide: depth insufficiente per i divisori"
            )
        if not (p.height - p.kerf - _DIV_CLEARANCE > 0.0):
            raise ValueError(
                "misure non valide: height insufficiente per i divisori"
            )
    if isinstance(p.dividers_horiz, bool) or not isinstance(p.dividers_horiz, int):
        raise ValueError(
            "misure non valide: dividers_horiz deve essere un intero"
        )
    if p.dividers_horiz < 0:
        raise ValueError(
            "misure non valide: dividers_horiz non puo' essere negativo"
        )
    if p.dividers_horiz > 0:
        n_h = p.dividers_horiz
        if not (p.width - 2.0 * p.thickness > p.kerf):
            raise ValueError(
                "misure non valide: width insufficiente per i divisori orizzontali"
            )
        if not (p.depth - 2.0 * p.thickness > n_h * p.thickness):
            plur = (
                "divisore orizzontale" if n_h == 1 else "divisori orizzontali"
            )
            raise ValueError(
                f"misure non valide: depth insufficiente per {n_h} {plur}"
            )
        if not (p.height - p.kerf - _DIV_CLEARANCE > 0.0):
            raise ValueError(
                "misure non valide: height insufficiente per i divisori"
            )
    if p.dividers > 0 and p.dividers_horiz > 0:
        # Incrociati: lo scomparto orizzontale utile c_h (distanza
        # tra i bordi dei divisori orizzontali) deve superare il
        # kerf: gli incavi a croce (larghezza = thickness + kerf)
        # centrati sugli orizzontali restano dentro i verticali.
        n_h = p.dividers_horiz
        c_h = (
            p.depth - 2.0 * p.thickness - n_h * p.thickness
        ) / (n_h + 1)
        if not (c_h > p.kerf):
            raise ValueError(
                "misure non valide: spaziatura insufficiente tra i divisori incrociati"
            )


def _fmt(v: float) -> str:
    """Formatta una misura in mm con 3 decimali (output deterministico)."""
    return f"{v:.3f}"


def _rect(x: float, y: float, w: float, h: float) -> str:
    """Path chiuso di un rettangolo (4 vertici + chiusura Z)."""
    return (
        f"M {_fmt(x)} {_fmt(y)} L {_fmt(x + w)} {_fmt(y)} "
        f"L {_fmt(x + w)} {_fmt(y + h)} L {_fmt(x)} {_fmt(y + h)} Z"
    )


def _notched_rect(
    x: float, y: float, pw: float, ph: float,
    notches: List[Tuple[float, float, float, str]],
) -> str:
    """Rettangolo con incavi rettangolari ritagliati dal bordo BASSO o
    ALTO (cross-lap dei divisori incrociati). notches: lista di
    (centro_x_locale, larghezza, profondita', bordo) con bordo in
    {'basso','alto'}; centro_x in coordinate locali 0..pw. I bordi
    laterali restano dritti e la bounding box e' invariata (le tacche
    sono ritagliate dai bordi). Con notches vuota il path e' byte-
    identico a _rect."""
    basso = sorted((n for n in notches if n[3] == "basso"), key=lambda n: n[0])
    alto = sorted((n for n in notches if n[3] == "alto"), key=lambda n: -n[0])
    pts: List[Tuple[float, float]] = [(x, y)]
    for c, w, d, _b in basso:
        a = x + c - w / 2.0
        b = x + c + w / 2.0
        pts += [(a, y), (a, y + d), (b, y + d), (b, y)]
    pts += [(x + pw, y), (x + pw, y + ph)]
    for c, w, d, _b in alto:
        a = x + c - w / 2.0
        b = x + c + w / 2.0
        pts += [(b, y + ph), (b, y + ph - d), (a, y + ph - d), (a, y + ph)]
    pts += [(x, y + ph)]
    return "M " + " L ".join(f"{_fmt(px)} {_fmt(py)}" for px, py in pts) + " Z"


def _divider_notches(
    name: str, p: BoxParams
) -> List[Tuple[float, float, float, str]]:
    """Incavi (cross-lap) di un divisore INCROCIATO, in coordinate locali
    0..pw del pannello; [] se non e' incrociato (una sola famiglia).
    Verticali (div_*): n_h incavi dal bordo 'basso' ai centri degli
    orizzontali (box-y -> locale). Orizzontali (divh_*): n_v incavi dal
    bordo 'alto' ai centri dei verticali (box-x -> locale). Larghezza
    incavo = thickness + kerf (gioco), profondita' = meta' altezza (dh/2)."""
    n_v, n_h = p.dividers, p.dividers_horiz
    if not (n_v > 0 and n_h > 0):
        return []
    t, k = p.thickness, p.kerf
    dh = p.height - k - _DIV_CLEARANCE
    w = t + k
    d = dh / 2.0
    if name.startswith("div_"):
        c_h = (p.depth - 2.0 * t - n_h * t) / (n_h + 1)
        out: List[Tuple[float, float, float, str]] = []
        for j in range(n_h):
            yj = t + c_h + t / 2.0 + j * (c_h + t)
            out.append((yj - t - k / 2.0, w, d, "basso"))
        return out
    if name.startswith("divh_"):
        c_v = (p.width - 2.0 * t - n_v * t) / (n_v + 1)
        out = []
        for i in range(n_v):
            xi = t + c_v + t / 2.0 + i * (c_v + t)
            out.append((xi - t - k / 2.0, w, d, "alto"))
        return out
    return []


def _joint_marks(L: float, f: float, k: float) -> List[float]:
    """Posizioni (1/4 e 3/4) di linguette (pareti) e sedi (fondo) lungo
    un bordo di lunghezza L. Una posizione e' scartata se la spanna
    della linguetta (finger_size - kerf) tocca le zone angolari: i
    primi/ultimi finger_size del bordo, dove siedono spalla/intaglio.
    La stessa lista vale per le sedi sul fondo (bordi di pari
    lunghezza): se la spanna della linguetta e' libera, la sede (piu'
    larga, finger_size) sta interamente dentro il bordo."""
    tw = f - k  # spanna della linguetta (compensata del kerf)
    marks: List[float] = []
    for c in (0.25 * L, 0.75 * L):
        if c - tw / 2.0 < f or c + tw / 2.0 > L - f:
            continue  # spanna che tocca la zona angolare: si omette
        marks.append(c)
    return marks


def _wall_path(
    x: float,
    y: float,
    w: float,
    h: float,
    f: float,
    k: float,
    finger_left: bool,
    tabs: List[float],
    th: float,
) -> str:
    """Path chiuso di una parete con spalla angolare + intaglio (M/L/Z).

    finger_left=True: spalla sul bordo sinistro (sporgente verso
    sinistra) e intaglio sul bordo destro; False: speculare (spalla a
    destra, intaglio a sinistra). Spalla e intaglio sono allineati al
    bordo inferiore del pannello, che diventa la base della scatola.
    Sul bordo inferiore ci sono anche le linguette di giunzione
    (TAB) centrate alle posizioni date (1/4, 3/4): sporgono verso il
    basso (fuori dal pannello), larghezza = finger_size - kerf,
    altezza = thickness (th). Vertici in senso orario dall'angolo in
    alto a sinistra.
    """
    fd = f - k  # sporgenza effettiva della spalla (compensata del kerf)
    tw = f - k  # larghezza della linguetta (compensata del kerf)
    # Bordo inferiore percorso da destra a sinistra; le linguette si
    # incontrano in ordine decrescente di posizione e sporgono in giu'.
    bottom: List[Tuple[float, float]] = []
    for s in sorted(tabs, reverse=True):
        bottom += [
            (x + s + tw / 2.0, y + h),       # linguetta: base, lato destro
            (x + s + tw / 2.0, y + h + th),  # linguetta: esterno, lato destro
            (x + s - tw / 2.0, y + h + th),  # linguetta: esterno, lato sinistro
            (x + s - tw / 2.0, y + h),       # linguetta: base, lato sinistro
        ]
    if finger_left:
        pts: List[Tuple[float, float]] = [
            (x, y),
            (x + w, y),
            (x + w, y + h - f),      # intaglio: bordo destro in giu' fino al suo alto
            (x + w - f, y + h - f),  # intaglio: dentro il pannello di finger_size
            (x + w - f, y + h),      # intaglio: in giu' fino alla base
        ]
        pts += bottom
        pts += [
            (x, y + h),              # bordo inferiore
            (x - fd, y + h),         # spalla: base esterna
            (x - fd, y + h - fd),    # spalla: lato esterno
            (x, y + h - fd),         # spalla: alto, ritorno al bordo
        ]
    else:
        pts = [
            (x, y),
            (x + w, y),
            (x + w, y + h - fd),     # spalla: bordo destro in giu' fino al suo alto
            (x + w + fd, y + h - fd),  # spalla: alto esterno
            (x + w + fd, y + h),     # spalla: lato esterno
            (x + w, y + h),          # spalla: base, ritorno al pannello
        ]
        pts += bottom
        pts += [
            (x + f, y + h),          # bordo inferiore, fino all'intaglio
            (x + f, y + h - f),      # intaglio: in su fino al suo alto
            (x, y + h - f),          # intaglio: ritorno al bordo sinistro
        ]
    return "M " + " L ".join(f"{_fmt(px)} {_fmt(py)}" for px, py in pts) + " Z"


def _bottom_path(
    x: float,
    y: float,
    w: float,
    h: float,
    dep: float,
    sw: float,
    top: List[float],
    bottom: List[float],
    left: List[float],
    right: List[float],
) -> str:
    """Path chiuso del fondo con le sedi di giunzione (SLOT) (M/L/Z).

    Ogni sede e' una tacca rettangolare di profondita' `dep`
    (spessore + kerf) incisa dal bordo verso l'interno, centrata alla
    posizione data (distanza lungo il bordo dal suo inizio, stesse
    posizioni delle linguette della parete abbinata); `sw` e' la
    semi-larghezza della sede (finger_size / 2). Vertici in senso
    orario dall'angolo in alto a sinistra.
    """
    pts: List[Tuple[float, float]] = [(x, y)]
    # Bordo alto (sinistra -> destra), sedi verso il basso
    for s in sorted(top):
        pts += [
            (x + s - sw, y),
            (x + s - sw, y + dep),
            (x + s + sw, y + dep),
            (x + s + sw, y),
        ]
    pts.append((x + w, y))
    # Bordo destro (alto -> basso), sedi verso sinistra
    for s in sorted(right):
        pts += [
            (x + w, y + s - sw),
            (x + w - dep, y + s - sw),
            (x + w - dep, y + s + sw),
            (x + w, y + s + sw),
        ]
    pts.append((x + w, y + h))
    # Bordo basso (destra -> sinistra), sedi verso l'alto
    for s in sorted(bottom, reverse=True):
        pts += [
            (x + s + sw, y + h),
            (x + s + sw, y + h - dep),
            (x + s - sw, y + h - dep),
            (x + s - sw, y + h),
        ]
    pts.append((x, y + h))
    # Bordo sinistro (basso -> alto), sedi verso destra
    for s in sorted(left, reverse=True):
        pts += [
            (x, y + s + sw),
            (x + dep, y + s + sw),
            (x + dep, y + s - sw),
            (x, y + s - sw),
        ]
    return "M " + " L ".join(f"{_fmt(px)} {_fmt(py)}" for px, py in pts) + " Z"


# (nome, x, y, larghezza, altezza) di un pannello; l'ordine e' fisso
# (fondo, [coperchio], pareti) per mantenere l'output deterministico.
_Panel = Tuple[str, float, float, float, float]

# Pareti con spalla sul bordo sinistro (e intaglio a destra); la
# parete retro e' speculare (spalla a destra, intaglio a sinistra).
# Il fondo ha le sedi che combaciano con le linguette delle pareti;
# il coperchio resta un rettangolo piatto.
_WALL_FINGER_LEFT = ("parete_fronte", "parete_sx", "parete_dx")


def _panels(p: BoxParams) -> List[_Panel]:
    """Posizione e misura di ogni pannello sul telaio.

    Ogni pannello e' ridotto del kerf su ogni asse (kerf/2 per lato):
    la larghezza di taglio del laser e' cosi' compensata e i bordi
    combaciano all'assemblaggio. Layout a due colonne e righe
    separate: fondo e coperchio sono rettangoli (il fondo con le sedi
    di giunzione), le pareti hanno le spalle angolari e le linguette
    inferiori. Il margine sinistro, il gap tra colonne e il gap tra
    righe sono dinamici, perche' le pareti sporgono oltre il bordo
    del pannello: il margine assorbe la sporgenza della prima
    colonna, il gap tra colonne tiene separate le spalle frontali
    (parete retro / parete dx) e il gap tra righe tiene le linguette
    inferiori (altezza = thickness) lontane dalla riga sotto, cosi'
    le bounding box (sporgenze incluse) restano disgiunte a due a due
    e ogni pannello sta dentro il telaio. Con dividers o
    dividers_horiz > 0 i divisori (pannelli singoli, larghezza =
    depth - 2*thickness - kerf per i verticali e width -
    2*thickness - kerf per gli orizzontali, altezza = height - kerf -
    _DIV_CLEARANCE) stanno in una colonna propria a destra delle
    pareti, impilati in righe separate sotto la riga delle pareti:
    essendo senza sporgenze (gli incavi cross-lap sono ritagliati
    dai bordi, bounding box invariata) il gioco con la colonna
    adiacente e' il solo _GAP.
    """
    wk = p.width - p.kerf     # lato lungo: fondo/coperchio e pareti fronte/retro
    dk = p.depth - p.kerf     # lato corto: fondo/coperchio e pareti laterali
    hk = p.height - p.kerf    # altezza delle pareti

    f = p.finger_size
    fd = f - p.kerf           # sporgenza della spalla (compensata del kerf)
    m = max(_MARGIN, f)       # margine sinistro: assorbe la sporgenza
    gap = 2.0 * fd + _GAP     # gap colonne: tiene separate le spalle frontali
    rgap = max(_GAP, p.thickness + 1.0)  # gap righe: assorbe le linguette

    x1 = m
    x2 = x1 + wk + gap        # colonna destra
    y1 = _MARGIN
    y2 = y1 + dk + rgap       # riga pareti (1a)
    y3 = y2 + hk + rgap       # riga pareti (2a)

    panels: List[_Panel] = [("fondo", x1, y1, wk, dk)]
    if p.lid:
        panels.append(("coperchio", x2, y1, wk, dk))
    panels.append(("parete_fronte", x1, y2, wk, hk))
    panels.append(("parete_retro", x1, y3, wk, hk))
    panels.append(("parete_sx", x2, y2, dk, hk))
    panels.append(("parete_dx", x2, y3, dk, hk))
    # Divisori interni (senza sporgenze): colonna a destra
    # dell'estensione delle pareti (x3), impilati in righe separate
    # sotto la riga delle pareti. Tutti ridotti del kerf e alti
    # height - kerf - _DIV_CLEARANCE (gioco di inserimento dall'alto).
    # - dividers (verticali, attraversano la depth): n_v pannelli
    #   singoli a piena depth; INCROCIATI se anche dividers_horiz > 0
    #   (in _path_d gli incavi a croce di meta' altezza sono
    #   ritagliati dal bordo BASSO, centrati sugli orizzontali).
    # - dividers_horiz (orizzontali, attraversano la width): n_h
    #   pannelli singoli a piena width; incrociati, incavi dal bordo
    #   ALTO in _path_d. Bounding box invariata (incavi dai bordi).
    n_v = p.dividers
    n_h = p.dividers_horiz
    if n_v > 0 or n_h > 0:
        dh = p.height - p.kerf - _DIV_CLEARANCE
        x3 = x2 + dk + fd + _GAP
        div_panels: List[Tuple[str, float]] = []
        if n_v > 0:
            dw = p.depth - 2.0 * p.thickness - p.kerf
            for i in range(n_v):
                div_panels.append((f"div_{i + 1}", dw))
        if n_h > 0:
            dw_h = p.width - 2.0 * p.thickness - p.kerf
            for i in range(n_h):
                div_panels.append((f"divh_{i + 1}", dw_h))
        for j, (name, w) in enumerate(div_panels):
            y4 = y3 + hk + rgap + j * (dh + rgap)
            panels.append((name, x3, y4, w, dh))
    return panels


def _path_d(name: str, x: float, y: float, pw: float, ph: float, p: BoxParams) -> str:
    """Path d= di un pannello: pareti con spalla + intaglio e
    linguette inferiori, fondo con sedi di giunzione; coperchio e
    divisori non incrociati come rettangoli piatti (fallthrough su
    _rect), divisori incrociati con incavi a croce di meta' altezza
    (_notched_rect)."""
    f, k = p.finger_size, p.kerf
    if name in _WALL_FINGER_LEFT:
        tabs = _joint_marks(pw, f, k)
        return _wall_path(x, y, pw, ph, f, k, True, tabs, p.thickness)
    if name == "parete_retro":
        tabs = _joint_marks(pw, f, k)
        return _wall_path(x, y, pw, ph, f, k, False, tabs, p.thickness)
    if name == "fondo":
        # Mappatura dei bordi: basso <-> fronte, alto <-> retro,
        # sinistro <-> parete sx, destro <-> parete dx
        marks_long = _joint_marks(pw, f, k)  # 1/4 e 3/4 dei lati lunghi
        marks_short = _joint_marks(ph, f, k)  # 1/4 e 3/4 dei lati corti
        return _bottom_path(
            x, y, pw, ph, p.thickness + k, f / 2.0,
            marks_long, marks_long, marks_short, marks_short,
        )
    notches = _divider_notches(name, p)
    if notches:
        return _notched_rect(x, y, pw, ph, notches)
    return _rect(x, y, pw, ph)


def _extent(
    name: str, x: float, y: float, pw: float, ph: float, p: BoxParams
) -> Tuple[float, float, float, float]:
    """(minx, maxx, miny, maxy) reali del percorso disegnato, incluse
    le sporgenze (spalle laterali e linguette inferiori delle
    pareti; l'intaglio e le sedi restano dentro il pannello; i
    divisori sono piatti, senza sporgenze)."""
    fd = p.finger_size - p.kerf
    if name in _WALL_FINGER_LEFT:
        return (x - fd, x + pw, y, y + ph + p.thickness)
    if name == "parete_retro":
        return (x, x + pw + fd, y, y + ph + p.thickness)
    return (x, x + pw, y, y + ph)


def build_box(p: BoxParams) -> str:
    """Genera l'SVG completo (unita' mm) dello scatolo da ritagliare.

    5 pannelli chiusi in rosso di taglio (fondo con sedi + 4 pareti
    con spalle angolari e linguette inferiori), 6 se lid=True
    (coperchio piatto) e, se dividers o dividers_horiz > 0, i
    pannelli di divisore aggiuntivi (pannelli singoli in una colonna
    propria; se INCROCIATI gli incavi a croce di meta' altezza sono
    ritagliati dal bordo e la bounding box resta invariata). I
    pannelli stanno su un unico telaio, disposti
    senza sovrapposizioni e ridotti del kerf. Deterministico: stesso
    input, output byte-identico. Solleva ValueError se le misure
    violano i vincoli (vedi _validate).
    """
    _validate(p)
    panels = _panels(p)
    boxes = [_extent(n, x, y, pw, ph, p) for n, x, y, pw, ph in panels]
    w_mm = max(mx for _mnx, mx, _mny, _mxy in boxes) + _MARGIN
    h_mm = max(mxy for _mnx, _mxx, _mny, mxy in boxes) + _MARGIN
    body = "\n".join(
        f'  <path d="{_path_d(n, x, y, pw, ph, p)}" fill="none" '
        f'stroke="{CUT}" stroke-width="0.2"/>'
        for n, x, y, pw, ph in panels
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_fmt(w_mm)}mm" '
        f'height="{_fmt(h_mm)}mm" viewBox="0 0 {_fmt(w_mm)} {_fmt(h_mm)}">\n'
        f"{body}\n</svg>\n"
    )


# ================================================== pezzi sul piano laser
#
# build_box mette i pannelli a colonne fisse: con coperchio e divisori la
# piattina cresce (378 x 427 mm per 120x90x50) e non entra nel piano di un
# laser piccolo (Makera 200 x 200) pur lasciando grandi vuoti. layout_sheets
# incastra i pannelli sul piano della macchina (anche girati di 90 gradi) e,
# se non ci stanno tutti, li divide in piu' fogli.

_SHEET_MARGIN = 3.0
_SHEET_GAP = 3.0


def _panel_points(d: str) -> List[Tuple[float, float]]:
    nums = [float(v) for v in d.replace("M", " ").replace("L", " ").replace("Z", " ").split()]
    return list(zip(nums[0::2], nums[1::2]))


def _points_d(pts: List[Tuple[float, float]]) -> str:
    head = f"M {_fmt(pts[0][0])} {_fmt(pts[0][1])}"
    rest = " ".join(f"L {_fmt(x)} {_fmt(y)}" for x, y in pts[1:])
    return f"{head} {rest} Z"


def _skyline_place(sky: List[List[float]], w: float, h: float, W: float, H: float):
    """Posto piu' in basso (poi piu' a sinistra) per un rettangolo w x h
    sulla linea d'orizzonte sky = [[x, y, larghezza], ...]."""
    best = None
    for i in range(len(sky)):
        x = sky[i][0]
        if x + w > W + 1e-9:
            break
        y, rem, j = 0.0, w, i
        while rem > 1e-9 and j < len(sky):
            y = max(y, sky[j][1])
            rem -= sky[j][2]
            j += 1
        if rem > 1e-9 or y + h > H + 1e-9:
            continue
        if best is None or (y, x) < (best[1], best[0]):
            best = (x, y)
    return best


def _skyline_add(sky: List[List[float]], x: float, y: float, w: float) -> None:
    new: List[List[float]] = []
    for sx, sy, sw in sky:
        e = sx + sw
        if e <= x + 1e-9 or sx >= x + w - 1e-9:
            new.append([sx, sy, sw])
            continue
        if sx < x:
            new.append([sx, sy, x - sx])
        if e > x + w:
            new.append([x + w, sy, e - (x + w)])
    new.append([x, y, w])
    new.sort(key=lambda s: s[0])
    merged: List[List[float]] = []
    for s in new:
        if merged and abs(merged[-1][1] - s[1]) < 1e-9 and abs(merged[-1][0] + merged[-1][2] - s[0]) < 1e-9:
            merged[-1][2] += s[2]
        else:
            merged.append(s)
    sky[:] = merged


_PANEL_LABELS = {"fondo": "fondo", "coperchio": "coperchio", "parete_fronte": "parete davanti",
                 "parete_retro": "parete dietro", "parete_sx": "parete sinistra",
                 "parete_dx": "parete destra"}


def panel_label(name: str) -> str:
    if name.startswith("divh_"):
        return "divisore orizzontale " + name[5:]
    if name.startswith("div_"):
        return "divisore " + name[4:]
    return _PANEL_LABELS.get(name, name)


def layout_sheets(p: BoxParams, sheet_w: float, sheet_h: float,
                  gap: float = _SHEET_GAP, margin: float = _SHEET_MARGIN) -> List[dict]:
    """Pannelli incastrati su fogli grandi al massimo sheet_w x sheet_h mm.
    Ogni foglio: {"svg", "width_mm", "height_mm", "panels": [nomi]}. Il
    foglio e' tagliato su misura dei pezzi (+ margine): il riquadro sul
    piano e' la sua misura. ValueError se un pannello non entra neanche
    da solo (anche girato)."""
    _validate(p)
    items = []
    for name, _x, _y, pw, ph in _panels(p):
        pts = _panel_points(_path_d(name, 0.0, 0.0, pw, ph, p))
        mx, my = min(x for x, _ in pts), min(y for _, y in pts)
        pts = [(x - mx, y - my) for x, y in pts]
        w, h = max(x for x, _ in pts), max(y for _, y in pts)
        items.append((name, pts, w, h))
    W = sheet_w - 2 * margin + gap
    H = sheet_h - 2 * margin + gap
    for name, _pts, w, h in items:
        if not ((w + gap <= W + 1e-9 and h + gap <= H + 1e-9)
                or (h + gap <= W + 1e-9 and w + gap <= H + 1e-9)):
            raise ValueError(
                f"Il pezzo «{panel_label(name)}» ({w:.0f} × {h:.0f} mm) non sta sul piano del "
                f"laser ({sheet_w:g} × {sheet_h:g} mm): riduci le misure della cassa.")
    # si provano piu' ordini (prima i pezzi piu' lunghi / piu' alti / piu'
    # grandi) e si tiene quello con meno fogli; stesso input -> stesso esito
    keys = [lambda i: (-max(items[i][2], items[i][3]), -items[i][2] * items[i][3], i),
            lambda i: (-items[i][3], -items[i][2], i),
            lambda i: (-items[i][2], -items[i][3], i),
            lambda i: (-items[i][2] * items[i][3], i)]
    best_sheets = None
    for key in keys:
        sheets = _pack(items, sorted(range(len(items)), key=key), W, H, gap)
        score = (len(sheets), _used_height(sheets[-1]))
        if best_sheets is None or score < best_sheets[0]:
            best_sheets = (score, sheets)
    return _sheets_svg(best_sheets[1], margin)


def _used_height(sh: dict) -> float:
    return max(s[1] for s in sh["sky"])


def _pack(items, order, W: float, H: float, gap: float = _SHEET_GAP) -> List[dict]:
    sheets: List[dict] = []
    for i in order:
        name, pts, w, h = items[i]
        placed = False
        for sh in sheets:
            best = None
            for rot in (False, True):
                ww, hh = (h, w) if rot else (w, h)
                pos = _skyline_place(sh["sky"], ww + gap, hh + gap, W, H)
                if pos and (best is None or (pos[1] + hh, pos[0]) < (best[1] + best[3], best[0])):
                    best = (pos[0], pos[1], ww, hh, rot)
            if best:
                x, y, ww, hh, rot = best
                _skyline_add(sh["sky"], x, y + hh + gap, ww + gap)
                sh["items"].append((name, pts, x, y, rot, w))
                placed = True
                break
        if not placed:
            sheets.append({"sky": [[0.0, 0.0, W]], "items": []})
            sh = sheets[-1]
            rot = not (w + gap <= W + 1e-9 and h + gap <= H + 1e-9)
            ww, hh = (h, w) if rot else (w, h)
            _skyline_add(sh["sky"], 0.0, hh + gap, ww + gap)
            sh["items"].append((name, pts, 0.0, 0.0, rot, w))
    return sheets


def _sheets_svg(sheets: List[dict], margin: float = _SHEET_MARGIN) -> List[dict]:
    out: List[dict] = []
    for sh in sheets:
        paths, names = [], []
        mx = my = 0.0
        for name, pts, x, y, rot, w in sh["items"]:
            # girato di 90 gradi: (u, v) -> (v, w - u)
            q = [(v, w - u) for u, v in pts] if rot else pts
            q = [(margin + x + a, margin + y + b) for a, b in q]
            mx = max(mx, max(a for a, _ in q))
            my = max(my, max(b for _, b in q))
            paths.append(f'  <path d="{_points_d(q)}" fill="none" stroke="{CUT}" stroke-width="0.2"/>')
            names.append(name)
        w_mm, h_mm = mx + margin, my + margin
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{_fmt(w_mm)}mm" '
               f'height="{_fmt(h_mm)}mm" viewBox="0 0 {_fmt(w_mm)} {_fmt(h_mm)}">\n'
               + "\n".join(paths) + "\n</svg>\n")
        out.append({"svg": svg, "width_mm": round(w_mm, 3), "height_mm": round(h_mm, 3),
                    "panels": names})
    return out
