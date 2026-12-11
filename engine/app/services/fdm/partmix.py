"""Colore misto o sfumato per OGNI pezzo dei generatori (2026-12-11).

Richiesta dell'utente: in tutte le scelte di colore della stampa 3D poter
avere, oltre al colore pieno, il misto di due filamenti (ne esce un terzo
colore) o una sfumatura, solo sulle stampanti a piu' testine (con l'AMS
ogni strato sarebbe un cambio filamento con lo spurgo: tanto scarto).

Si parte dal 3MF a colori che il generatore ha gia' scritto (un filamento
per colore, color_export.write_3mf) e lo si riscrive:
- i filamenti VERI diventano quelli da caricare nelle testine (tools);
- ogni colore misto/sfumato diventa uno slot VIRTUALE di OrcaSlicer 2.5
  (stessi campi di mixcolor.py, uno per slot misto) dopo quelli veri;
- l'estrusore di ogni pezzo (model_settings.config) passa al nuovo slot.

spec = {"tools": ["#rrggbb", ...]           colori nelle testine 1..N
        "slots": [src, ...]}                uno per filamento del 3MF
src = {"tool": i}                           colore pieno (testina i, 1-based)
    | {"mix": [i, j], "ratio": r}           r = quota della testina i
    | {"gradient": [i, j], "range": [a, b]} quota di i in basso e in cima
Un file STL (generatori a un colore) diventa un 3MF col pezzo sul suo slot.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Any, Dict, List, Tuple

from . import mixcolor

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def validate(spec: Any, max_tools: int) -> Dict[str, Any]:
    if not isinstance(spec, dict):
        raise ValueError("colori misti: richiesta non valida")
    tools = spec.get("tools")
    if not isinstance(tools, list) or not tools or not all(isinstance(c, str) and _HEX.match(c) for c in tools):
        raise ValueError("colori misti: servono i colori delle testine (#rrggbb)")
    if len(tools) > max_tools:
        raise ValueError(f"Servono {len(tools)} filamenti diversi ma la stampante ha {max_tools} testine: "
                         "usa meno colori o metti lo stesso colore a più pezzi.")
    n = len(tools)
    slots = spec.get("slots")
    if not isinstance(slots, list) or not slots:
        raise ValueError("colori misti: manca il colore dei pezzi")
    out: List[Dict[str, Any]] = []

    def tool(i: Any) -> int:
        if not isinstance(i, int) or not 1 <= i <= n:
            raise ValueError("colori misti: testina inesistente")
        return i

    for s in slots:
        if not isinstance(s, dict):
            raise ValueError("colori misti: colore del pezzo non valido")
        if "tool" in s:
            out.append({"tool": tool(s["tool"])})
        elif "mix" in s or "gradient" in s:
            grad = "gradient" in s
            pair = s["gradient" if grad else "mix"]
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("colori misti: servono due testine")
            a, b = tool(pair[0]), tool(pair[1])
            if a == b:
                raise ValueError("Per un colore misto o una sfumatura scegli due colori diversi.")
            if grad:
                rng = s.get("range") or [0.9, 0.1]
                if (not isinstance(rng, list) or len(rng) != 2
                        or not all(isinstance(r, (int, float)) and 0 <= r <= 1 for r in rng)
                        or abs(rng[0] - rng[1]) < 0.05):
                    raise ValueError("sfumatura: due quote fra 0 e 1 diverse")
                out.append({"gradient": [a, b], "range": [float(rng[0]), float(rng[1])]})
            else:
                r = s.get("ratio", 0.5)
                if not isinstance(r, (int, float)) or not 0.05 <= r <= 0.95:
                    raise ValueError("colore misto: la quota va dal 5% al 95%")
                out.append({"mix": [a, b], "ratio": float(r)})
        else:
            raise ValueError("colori misti: colore del pezzo non valido")
    return {"tools": [c.upper() for c in tools], "slots": out}


def used(spec: Dict[str, Any]) -> bool:
    """Almeno un pezzo misto o sfumato (altrimenti non serve riscrivere)."""
    return any("tool" not in s for s in spec["slots"])


def _plan(spec: Dict[str, Any]) -> Tuple[List[int], Dict[str, List[str]], List[str]]:
    """(nuovo slot 1-based per ogni slot del file, campi del progetto,
    colori di tutti gli slot: veri poi virtuali)."""
    tools = spec["tools"]
    n = len(tools)
    virt: List[Dict[str, Any]] = []
    keys: List[str] = []
    new: List[int] = []
    for s in spec["slots"]:
        if "tool" in s:
            new.append(s["tool"])
            continue
        k = json.dumps(s, sort_keys=True)
        if k not in keys:
            keys.append(k)
            virt.append(s)
        new.append(n + 1 + keys.index(k))
    colors = list(tools)
    extra: Dict[str, List[str]] = {k: [] for k in (
        "filament_is_mixed", "filament_mixed_components", "filament_mixed_sublayer_ratios",
        "filament_mixed_gradient", "filament_mixed_gradient_range", "filament_mixed_gradient_curve",
        "filament_mixed_gradient_per_part")}
    for _ in range(n):
        for k in extra:
            extra[k].append("0" if k in ("filament_is_mixed", "filament_mixed_gradient",
                                         "filament_mixed_gradient_per_part") else "")
    for v in virt:
        grad = "gradient" in v
        a, b = v["gradient" if grad else "mix"]
        ratio = 0.5 if grad else v["ratio"]
        mid = (sum(v["range"]) / 2) if grad else ratio
        colors.append(mixcolor.mix_hex([tools[a - 1], tools[b - 1]], [mid, 1 - mid]))
        extra["filament_is_mixed"].append("1")
        extra["filament_mixed_components"].append(f"{a},{b}")
        extra["filament_mixed_sublayer_ratios"].append(f"{ratio:.3f},{1 - ratio:.3f}")
        extra["filament_mixed_gradient"].append("1" if grad else "0")
        extra["filament_mixed_gradient_range"].append(f"{v['range'][0]:.2f},{v['range'][1]:.2f}" if grad else "")
        extra["filament_mixed_gradient_curve"].append("")
        extra["filament_mixed_gradient_per_part"].append("0")
    return new, extra, colors


def rewrite_3mf(data: bytes, spec: Dict[str, Any]) -> bytes:
    """3MF a colori di FabCompass -> stesso progetto con gli slot misti."""
    zin = zipfile.ZipFile(io.BytesIO(data))
    names = zin.namelist()
    if "Metadata/custom_gcode_per_layer.xml" in names:
        raise ValueError("Questo lavoro ha già dei cambi di filamento a metà stampa (più colori che "
                         "testine): i colori misti non si possono aggiungere. Usa meno colori.")
    try:
        cfg = json.loads(zin.read("Metadata/project_settings.config"))
        ms = zin.read("Metadata/model_settings.config").decode("utf-8")
    except KeyError as exc:
        raise ValueError("Questo file non ha i colori per pezzo: i colori misti non si possono usare.") from exc
    k = len(cfg.get("filament_colour") or [])
    if k != len(spec["slots"]):
        raise ValueError(f"Il lavoro ha {k} colori ma ne hai scelti {len(spec['slots'])}: rifai la scelta dei "
                         "colori.")
    new, extra, colors = _plan(spec)

    def sub(m: "re.Match[str]") -> str:
        old = int(m.group(1))
        if not 1 <= old <= k:
            raise ValueError("colori misti: pezzo con un filamento sconosciuto")
        return f'key="extruder" value="{new[old - 1]}"'

    ms = re.sub(r'key="extruder" value="(\d+)"', sub, ms)
    cfg["filament_colour"] = colors
    cfg.update(extra)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        for info in zin.infolist():
            raw = zin.read(info.filename)
            if info.filename == "Metadata/model_settings.config":
                raw = ms.encode("utf-8")
            elif info.filename == "Metadata/project_settings.config":
                raw = (json.dumps(cfg, indent=1) + "\n").encode("utf-8")
            zout.writestr(info, raw)
    return buf.getvalue()


def from_mesh(mesh_bytes: bytes, name: str, spec: Dict[str, Any]) -> bytes:
    """Modello a un colore (STL/OBJ) -> 3MF col pezzo sul suo slot."""
    from . import bumpmesh, color_export

    if len(spec["slots"]) != 1:
        raise ValueError("Il lavoro ha un colore solo: rifai la scelta dei colori.")
    verts, tris = bumpmesh.load_mesh(mesh_bytes)
    if not tris:
        raise ValueError("il modello non ha triangoli")
    xs, ys, zs = zip(*verts)
    cx, cy, z0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, min(zs)
    verts = [(x - cx, y - cy, z - z0) for x, y, z in verts]
    new, extra, colors = _plan(spec)
    return color_export.write_3mf([(name, new[0] - 1, verts, tris)], dict(enumerate(colors)),
                                  assembly_name=name, project_extra=extra)


PROCESS_SET = {"enable_mixed_color_sublayer": "1"}
