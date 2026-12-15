"""Più colori che testine (2026-12-02, richiesta dell'utente): due colori che
non stanno mai alla stessa altezza usano la stessa testina, e quando finisce
il primo la stampa si ferma per cambiare il filamento.

Esempio sul pupazzetto: le scarpe (in basso) e i capelli (in alto) possono
stare sulla stessa testina; a metà stampa, finite le scarpe, si cambia il
filamento delle scarpe con quello dei capelli.

OrcaSlicer ignora le pause per strato nei progetti a più filamenti (provato
il 2026-12-01): la pausa si inserisce nel G-code dopo lo slicing, con il
comando di pausa del profilo della stampante (machine_pause_gcode).
"""

from typing import Dict, List, Optional, Tuple

GAP_MM = 0.6          # fra la fine di un colore e l'inizio del successivo sulla stessa testina


def z_ranges(parts) -> Dict[int, Tuple[float, float]]:
    """Altezza minima e massima di ogni colore (parti = [(colore, vertici)])."""
    out: Dict[int, Tuple[float, float]] = {}
    for col, verts in parts:
        if len(verts) == 0:
            continue
        z0, z1 = float(min(v[2] for v in verts)), float(max(v[2] for v in verts))
        if col in out:
            z0, z1 = min(z0, out[col][0]), max(z1, out[col][1])
        out[col] = (z0, z1)
    return out


def plan(ranges: Dict[int, Tuple[float, float]], slots: int, gap: float = GAP_MM
         ) -> Tuple[Dict[int, int], List[dict]]:
    """Colore -> testina (da 0) e cambi da fare [{slot, z, color_from, color_to}].
    I colori più importanti (che partono più in basso) vengono messi per
    primi; un colore va su una testina libera da quell'altezza in su.
    ValueError se non bastano le testine."""
    if len(ranges) <= slots:
        return {c: i for i, c in enumerate(sorted(ranges))}, []
    order = sorted(ranges, key=lambda c: (ranges[c][0], c))
    last: List[Tuple[float, int]] = []          # per testina: (altezza dove finisce, ultimo colore)
    slot_of: Dict[int, int] = {}
    swaps: List[dict] = []
    for c in order:
        z0, z1 = ranges[c]
        free = [i for i, (zend, _c) in enumerate(last) if zend + gap <= z0]
        if len(last) < slots:
            # finché ci sono testine nuove, niente cambi di filamento
            slot_of[c] = len(last)
            last.append((z1, c))
            continue
        if not free:
            raise ValueError(
                f"Con {len(ranges)} colori e {slots} testine troppi colori stanno alla stessa altezza: "
                f"scegli {slots} colori, oppure dai lo stesso colore a più parti.")
        # la testina che si è liberata più di recente (spreca meno altezza)
        i = max(free, key=lambda k: last[k][0])
        swaps.append({"slot": i, "z": round(z0, 2), "color_from": last[i][1], "color_to": c})
        slot_of[c] = i
        last[i] = (z1, c)
    swaps.sort(key=lambda s: s["z"])
    return slot_of, swaps


LIFT_MM = 10.0        # pausa per stendere qualcosa sul piatto (tulle): l'ugello si alza


def _layer_z(ln: str) -> Optional[float]:
    """Altezza del nuovo strato: «;Z:0.6» (OrcaSlicer) o «; Z_HEIGHT: 0.6»
    (profili Bambu, che non scrivono «;Z:»)."""
    if ln.startswith(";Z:"):
        s = ln[3:]
    elif ln.startswith("; Z_HEIGHT:"):
        s = ln[11:]
    else:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def insert_pauses(gcode_path: str, swaps: List[dict], pause_cmd: str, messages: List[str]) -> int:
    """Mette la pausa all'inizio del primo strato che arriva sopra l'altezza
    di ogni cambio. Ritorna quante pause ha inserito. Le pause di tipo
    «pausa» (stampa sul tulle) alzano l'ugello di LIFT_MM prima di fermarsi
    e lo riportano giù alla ripresa (Z assoluta, come nel G-code dello slicer)."""
    import re
    from pathlib import Path
    p = Path(gcode_path)
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    todo = sorted(zip(swaps, messages), key=lambda sm: sm[0]["z"])
    retract = re.compile(r"^G1 E-[\d.]+( F[\d.]+)?\s*$")
    out: List[str] = []
    k, done, i = 0, 0, 0
    while i < len(lines):
        ln = lines[i]
        out.append(ln)
        i += 1
        z = _layer_z(ln) if k < len(todo) else None
        if z is None:
            continue
        block: List[str] = []
        lift = False
        while k < len(todo) and z > todo[k][0]["z"] + 1e-3:
            sw, msg = todo[k]
            lift = lift or sw.get("kind") == "pausa"
            block.append("; ORCAFORGE PAUSA\n" if sw.get("kind") == "pausa" else "; ORCAFORGE CAMBIO FILAMENTO\n")
            block.append(f"M117 {msg[:60]}\n")
            if sw.get("kind") == "pausa":
                block.append(f"G1 Z{sw['z'] + LIFT_MM:.2f} F600\n")
            for c in (pause_cmd or "M600").replace("\\n", "\n").splitlines():
                if c.strip():
                    block.append(c.strip() + "\n")
            if sw.get("kind") == "pausa":
                block.append(f"G1 Z{sw['z']:.2f} F600\n")
            k += 1
            done += 1
        if lift:
            # l'ugello resta fermo a lungo: prima il ritiro del filamento che lo
            # slicer fa al cambio di strato (se arriva entro poche righe)
            for j in range(i, min(i + 12, len(lines))):
                if retract.match(lines[j]):
                    out.extend(lines[i:j + 1])
                    i = j + 1
                    break
                if lines[j].startswith(("G0 X", "G1 X", "G2", "G3")) or _layer_z(lines[j]) is not None:
                    break
        out.extend(block)
    p.write_text("".join(out), encoding="utf-8")
    return done


def swap_messages(swaps: List[dict], labels: Optional[Dict[int, str]] = None) -> List[str]:
    """Testo per ogni cambio (filamento da 1)."""
    labels = labels or {}
    out = []
    for s in swaps:
        to = labels.get(s["color_to"], f"colore {s['color_to'] + 1}")
        out.append(f"Cambia filamento {s['slot'] + 1}: {to}")
    return out
