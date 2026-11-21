"""Velocita' e avanzamenti CNC per chi comincia (2026-11-21).

Formula classica: avanzamento = giri x taglienti x carico per dente.
Il carico per dente cresce col diametro (k x D) e dipende dal materiale;
la profondita' per passata e' una frazione del diametro. Valori PRUDENTI
per CNC da hobby (Makera Z1, 3018): meglio una passata in piu' che una
fresa rotta. Le macchine poco rigide (3018) hanno un fattore < 1.
Valori di partenza da verificare con una prova sul proprio materiale.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

# k = carico per dente / diametro; doc = profondita' per passata / diametro
# (fresatura a piena larghezza, il caso peggiore); rpm_frac = giri rispetto
# al massimo del mandrino; cut_extra = mm oltre lo spessore per staccare.
MATERIALS: Dict[str, dict] = {
    "legno_tenero": {"name": "Legno tenero (abete, pino, tiglio)", "k": 0.012, "doc": 0.5, "rpm_frac": 1.0},
    "legno_duro": {"name": "Legno duro (faggio, rovere, noce)", "k": 0.009, "doc": 0.35, "rpm_frac": 1.0},
    "compensato": {"name": "Compensato (pioppo, betulla)", "k": 0.010, "doc": 0.4, "rpm_frac": 1.0},
    "mdf": {"name": "MDF", "k": 0.011, "doc": 0.45, "rpm_frac": 1.0},
    "acrilico": {"name": "Plexiglass (acrilico colato)", "k": 0.010, "doc": 0.3, "rpm_frac": 0.85,
                 "note": "Usa una fresa a un tagliente se ce l'hai e aria per i trucioli: se il "
                         "plexiglass fonde, aumenta l'avanzamento o abbassa i giri."},
    "hdpe": {"name": "Plastica HDPE / polietilene", "k": 0.014, "doc": 0.5, "rpm_frac": 0.9},
    "eva": {"name": "Gommapiuma EVA / spugna rigida", "k": 0.020, "doc": 1.0, "rpm_frac": 0.8},
    "sughero": {"name": "Sughero", "k": 0.016, "doc": 0.8, "rpm_frac": 0.9},
    "alluminio": {"name": "Alluminio (6061)", "k": 0.004, "doc": 0.08, "rpm_frac": 1.0,
                  "note": "Alluminio: passate sottili, aria o una goccia di lubrificante, e "
                          "togli spesso i trucioli. Prima prova su un ritaglio."},
    "ottone": {"name": "Ottone", "k": 0.003, "doc": 0.06, "rpm_frac": 1.0},
}

# rigidita' (moltiplica avanzamento e profondita'): profili senza il campo
# -> 1 se il mandrino arriva ad almeno 10000 giri, altrimenti 0,7
RIGIDITY_DEFAULT = {"makera_z1pro": 1.0, "genmitsu_3018_rex": 0.6}


def materials() -> List[dict]:
    return [{"id": k, "name": v["name"], "note": v.get("note", "")} for k, v in MATERIALS.items()]


def _rigidity(machine: dict) -> float:
    if machine.get("rigidity"):
        return float(machine["rigidity"])
    if machine.get("id") in RIGIDITY_DEFAULT:
        return RIGIDITY_DEFAULT[machine["id"]]
    return 1.0 if float((machine.get("spindle") or {}).get("max_rpm") or 0) >= 10000 else 0.7


def recommend(machine: dict, material: str, tool_d: float, flutes: int = 2,
              tool_type: str = "endmill", v_angle: float = 60.0) -> dict:
    """Giri, avanzamento, discesa, profondita' per passata e passo laterale.
    Con la spiegazione per l'interfaccia."""
    if material not in MATERIALS:
        raise ValueError("materiale non valido")
    if not 0.2 <= tool_d <= 25:
        raise ValueError("Diametro della fresa fra 0,2 e 25 mm.")
    m = MATERIALS[material]
    rig = _rigidity(machine)
    max_rpm = float((machine.get("spindle") or {}).get("max_rpm") or 10000)
    max_feed = float((machine.get("limits") or {}).get("max_feed") or 3000)
    flutes = max(1, int(flutes or 2))
    rpm = int(max_rpm * m["rpm_frac"] // 100 * 100)
    d_eff = tool_d
    if tool_type == "vbit":
        # la punta a V lavora con la parte vicina alla punta: diametro
        # efficace piccolo, avanzamento prudente
        d_eff = min(tool_d, 3.175)
        flutes = min(flutes, 2)
    chip = m["k"] * d_eff
    feed = rpm * flutes * chip * rig
    feed = max(60.0, min(feed, max_feed))
    doc = m["doc"] * d_eff * rig
    if tool_type == "vbit":
        doc = max(doc, 0.5) * 2          # la V taglia di lato: passate piu' alte
    doc = round(max(0.05, min(doc, 6.0)), 2)
    plunge = round(max(30.0, feed * 0.3), 0)
    stepover = round(tool_d * (0.4 if tool_type != "vbit" else 0.2), 2)
    feed = int(round(feed / 10) * 10)
    why = (f"{rpm} giri x {flutes} taglienti x {chip:.3f} mm per dente"
           + (f" x {rig:g} (macchina leggera)" if rig < 1 else "")
           + f" = {feed} mm/min. Passate da {doc:g} mm: "
           + ("poco, perché il metallo è duro." if m["doc"] < 0.2 else
              "circa metà del diametro, prudente per frese piccole." if m["doc"] >= 0.45 else
              "circa un terzo del diametro."))
    return {"rpm": rpm, "feed": feed, "plunge": int(plunge), "stepdown": doc,
            "stepover": stepover, "chipload": round(chip, 4), "why": why,
            "note": m.get("note", ""), "material": material, "name": m["name"]}
