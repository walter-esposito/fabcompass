"""Modelli Makera sul protocollo framed TCP (2026-12-06). Codice originale.

Z1, Z1 Pro, Carvera e Carvera Air parlano lo stesso protocollo (frame
0x8668 ... 0x55AA, porta 2222, file 0xB0-0xB6): cambiano il nome nella
riga "model", la corsa degli assi e le uscite. Ogni valore qui e' preso
dal firmware ufficiale:

- Carvera / Carvera Air: MakeraInc/CarveraFirmware v1.0.9 (GPL-3.0, solo
  letto: nessun codice copiato). SimpleShell::model_command scrive
  "model = C1, 1, <FuncSetting>, <probe_addr>" (Carvera) o "model = CA1, 2, ..."
  (Carvera Air); config.default (C1) e config2.default (CA1) danno uscite,
  soft endstop e quota di sgombero; Kernel::get_diagnose_string dice cosa
  c'e' nei campi V e R della risposta "diagnose".
- Z1 / Z1 Pro: MakeraZ1Firmware, configZ1Pro.default (gia' verificati
  sulla Z1 Pro vera).

Corsa: le quote macchina vanno da min (negativo) a 0 (home in alto a
destra/dietro). Come per la Z1 il massimo si tiene 1 mm sotto lo 0, per
non toccare i finecorsa.
"""

from __future__ import annotations

from typing import Dict, Optional

# uscita -> (codice acceso, codice spento)
_Z1_OUTPUTS = {
    "light": ("M821", "M822"),          # luce
    "vacuum": ("M851", "M852"),         # uscita extendout (aspiratore collegato li')
    "air": ("M811", "M812"),            # ventola mandrino = soffio sul pezzo
    "antistatic": ("M331.4", "M332.4"),  # ionizzatore (M331.4, firmware Z1)
    "fan": ("M801", "M802"),            # ventola macchina (powerfan)
}

MODELS: Dict[int, dict] = {
    3: {
        "key": "Z1", "name": "Makera Z1",
        "limits": {"X": (-206.0, -1.0), "Y": (-206.0, -1.0), "Z": (-102.0, -1.0)},
        "safe_z": -2.0,
        "outputs": dict(_Z1_OUTPUTS),
        # diagnose: V = powerfan, F = ventola mandrino, G[3] = extendout
        "diag": {"V": "fan", "F": "air", "G3": "vacuum"},
        "max_rpm": 12000, "atc": False, "camera": True,
    },
    4: {
        "key": "Z1P", "name": "Makera Z1 Pro",
        "limits": {"X": (-206.0, -1.0), "Y": (-206.0, -1.0), "Z": (-102.0, -1.0)},
        "safe_z": -2.0,
        "outputs": dict(_Z1_OUTPUTS),
        "diag": {"V": "fan", "F": "air", "G3": "vacuum"},
        "max_rpm": 12000, "atc": False, "camera": True,
    },
    # Carvera (C1): aspiratore integrato su M801/M802 (switch.vacuum), aria
    # compressa sul pezzo con M7/M9 (switch.air), cambio utensile automatico.
    # soft_endstop x/y/z_min -371/-250/-135, coordinate.clearance_z -3.
    1: {
        "key": "C1", "name": "Makera Carvera",
        "limits": {"X": (-371.0, -1.0), "Y": (-250.0, -1.0), "Z": (-135.0, -1.0)},
        "safe_z": -3.0,
        "outputs": {"light": ("M821", "M822"), "vacuum": ("M801", "M802"),
                    "air": ("M7", "M9")},
        # diagnose: V = vacuum (solo sulla C1), R = aria (switch.air)
        "diag": {"V": "vacuum", "R": "air"},
        "max_rpm": 15000, "atc": True, "camera": False,
    },
    # Carvera Air (CA1): M801/M802 = ventola macchina (powerfan; il pin
    # dell'aspiratore e' "nc"), niente aria (switch.air commentato), cambio
    # utensile manuale. soft_endstop -302/-212/-121, clearance_z -3.
    2: {
        "key": "CA1", "name": "Makera Carvera Air",
        "limits": {"X": (-302.0, -1.0), "Y": (-212.0, -1.0), "Z": (-121.0, -1.0)},
        "safe_z": -3.0,
        "outputs": {"light": ("M821", "M822"), "fan": ("M801", "M802")},
        "diag": {"V": "fan"},
        "max_rpm": 13000, "atc": False, "camera": False,
    },
}

# nome nella riga "model" -> id (il firmware Z1 scrive "Z1 Pro", la Carvera "C1")
_BY_NAME = {"Z1": 3, "Z1 PRO": 4, "Z1P": 4, "C1": 1, "CA1": 2}


def get(model_id: Optional[int], name: Optional[str] = None) -> Optional[dict]:
    """Modello dalla riga "model" (id, o nome se l'id non e' noto)."""
    if model_id in MODELS:
        return MODELS[model_id]
    if name:
        mid = _BY_NAME.get(name.strip().upper())
        if mid is not None:
            return MODELS[mid]
    return None


def by_key(key: Optional[str]) -> Optional[dict]:
    """Modello dalla sigla del profilo ("Z1P", "C1", "CA1")."""
    for m in MODELS.values():
        if key and m["key"] == key:
            return m
    return None


def same_family(a: dict, b: dict) -> bool:
    """Z1 e Z1 Pro condividono corsa e profilo; il resto no."""
    z1 = ("Z1", "Z1P")
    return a["key"] == b["key"] or (a["key"] in z1 and b["key"] in z1)
