"""Tipi di laser e materiali (2026-12-06). Codice originale.

Ogni laser lavora bene solo i materiali che assorbono la sua luce: il blu
dei diodi passa attraverso il plexiglass trasparente e il vetro, l'infrarosso
delle fibre rimbalza sul legno chiaro, il CO2 e' assorbito da vetro e
acrilico ma non dai metalli nudi. Qui le famiglie di laser (dalla lunghezza
d'onda del profilo macchina) e, per ogni materiale delle preimpostazioni,
se funziona, se serve un trucco o se non si fa.
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

# id -> (nome, lunghezza d'onda tipica in nm, colore/visibilita')
FAMILIES: Dict[str, Tuple[str, str, str]] = {
    "diodo_blu": ("Laser a diodo blu", "445-455", "luce blu, visibile"),
    "infrarosso": ("Laser a fibra, MOPA o diodo infrarosso", "1064", "infrarosso, invisibile"),
    "co2": ("Laser CO2", "10600", "infrarosso lontano, invisibile"),
    "uv": ("Laser UV", "355", "ultravioletto, quasi invisibile"),
    "verde": ("Laser verde", "532", "luce verde, visibile"),
}

_SOURCES = {"diode": "diodo_blu", "fiber": "infrarosso", "mopa": "infrarosso", "ir": "infrarosso",
            "co2": "co2", "uv": "uv", "green": "verde"}


def family(machine: dict) -> str:
    """Famiglia del laser della macchina; senza dati si assume il diodo blu,
    il laser piu' diffuso (e l'unico tipo nei profili di oggi)."""
    laser = machine.get("laser") or {}
    src = str(laser.get("source") or "").lower()
    if src in _SOURCES:
        return _SOURCES[src]
    nm = laser.get("wavelength_nm")
    try:
        nm = float(nm)
    except (TypeError, ValueError):
        return "diodo_blu"
    if nm < 420:
        return "uv"
    if nm < 500:
        return "diodo_blu"
    if nm < 600:
        return "verde"
    if nm < 2000:
        return "infrarosso"
    return "co2"


OK, TRICK, NO = "ok", "trucco", "no"

# materiale -> famiglia -> (esito, spiegazione); le famiglie che mancano: OK
COMPAT: Dict[str, Dict[str, Tuple[str, str]]] = {
    **{m: {"infrarosso": (TRICK, "La luce infrarossa delle fibre viene poco assorbita dal legno e dalla "
                                 "carta: incide poco e non taglia. Per questi materiali va meglio un diodo "
                                 "blu o un CO2."),
           "uv": (TRICK, "Il laser UV incide la superficie in modo leggero ma non taglia: è adatto alle "
                         "marcature fini.")}
       for m in ("compensato_3", "mdf_3", "legno", "cartone", "cartoncino", "sughero", "pelle")},
    "acrilico_trasparente": {
        "diodo_blu": (NO, "Il plexiglass trasparente non si lavora con il diodo blu: la luce blu lo "
                          "attraversa senza scaldarlo e può bruciare il piano sotto. Usa il plexiglass "
                          "nero o colorato scuro, oppure un laser CO2."),
        "infrarosso": (NO, "La luce infrarossa delle fibre attraversa il plexiglass trasparente: non "
                           "incide e non taglia."),
        "verde": (NO, "La luce verde attraversa il plexiglass trasparente."),
    },
    "vetro": {
        "diodo_blu": (TRICK, "Il vetro lascia passare la luce blu. Trucco: coprilo con tempera nera o "
                             "nastro di carta bagnato, incidi e poi lava via: resta una leggera "
                             "satinatura. Non si taglia."),
        "infrarosso": (NO, "La luce infrarossa della fibra attraversa il vetro senza segnarlo."),
        "co2": (OK, "Il CO2 è assorbito dal vetro: lo satina in superficie (con un foglio di carta "
                    "bagnata sopra il segno viene più uniforme). Non si taglia."),
        "uv": (OK, "Il laser UV marca il vetro senza crepe; dentro i blocchi di cristallo K9 può "
                   "disegnare in 3D a puntini."),
        "verde": (OK, "Il laser verde è il classico per incidere dentro i blocchi di cristallo K9."),
    },
    "acciaio_inox": {
        "diodo_blu": (TRICK, "Il metallo nudo riflette la luce blu: serve uno spray per marcatura "
                             "laser (si incide sopra e poi si lava). Senza spray si scalda e basta."),
        "co2": (TRICK, "Anche il CO2 sul metallo nudo serve lo spray per marcatura."),
        "infrarosso": (OK, "È il materiale delle fibre: incisione scura o profonda; con un MOPA, "
                           "cambiando durata degli impulsi e frequenza, anche i colori."),
        "uv": (OK, "Il laser UV marca l'acciaio in modo leggero e fine."),
    },
    "ardesia": {},
    "alluminio_anod": {
        "infrarosso": (OK, "Con la fibra il colore dell'anodizzato salta via e resta il metallo "
                           "chiaro; con un MOPA si può ottenere anche il nero."),
    },
    "acrilico_nero": {
        "infrarosso": (TRICK, "La fibra incide il plexiglass nero in superficie ma non lo taglia."),
        "uv": (TRICK, "Il laser UV marca il plexiglass nero in superficie ma non lo taglia."),
    },
}


def check(material: str, machine: dict) -> Tuple[str, Optional[str]]:
    """(esito, spiegazione) del materiale sul laser della macchina."""
    fam = family(machine)
    verdict = COMPAT.get(material, {}).get(fam)
    if verdict is None:
        return OK, None
    return verdict


def describe(machine: dict) -> dict:
    fam = family(machine)
    name, nm, light = FAMILIES[fam]
    laser = machine.get("laser") or {}
    return {"family": fam, "name": name, "nm": laser.get("wavelength_nm") or nm, "light": light,
            "assumed": not (laser.get("wavelength_nm") or laser.get("source"))}
