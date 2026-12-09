"""Colori misti di OrcaSlicer 2.5 (stile FullSpectrum) per un modello.

OrcaSlicer 2.5 ha il "color mixing" (PR 15347, dal lavoro di
BambuStudio/FullSpectrum): uno slot filamento VIRTUALE e' composto da
filamenti veri che lo slicer alterna a strati interi o a sotto-strati
(enable_mixed_color_sublayer); in modo sfumatura la proporzione cambia
con l'altezza. Lo slot si descrive nella configurazione del progetto 3MF
(PrintConfig.cpp v2.5.1, array paralleli per slot):

    filament_is_mixed               ["0","0","1"]
    filament_mixed_components       ["","","1,2"]      indici 1-based
    filament_mixed_sublayer_ratios  ["","","0.7,0.3"]  somma 1
    filament_mixed_gradient         ["0","0","1"]
    filament_mixed_gradient_range   ["","","0.10,0.90"] (primo componente)
    filament_mixed_gradient_curve / _per_part

e la CLI vuole un profilo filamento anche per lo slot misto (FabCompass lo
carica da solo: un filamento per colore del progetto). Verificato con
slicing reale su Snapmaker U1 (OrcaSlicer 2.5.1): cubo misto 1+2 al 50% =
T0/T1 a strati alterni; con i sotto-strati strati da 0,1 mm alterni.

Il colore si mescola sulle PARETI (viste di lato): una faccia piatta in
cima mostra solo l'ultimo strato.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Sequence, Tuple

from . import bumpmesh, color_export

MAX_PHYSICAL = 4
_HEX = re.compile(r"^#?[0-9a-fA-F]{6}$")


def _rgb(h: str) -> Tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def _lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _srgb(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def mix_hex(colors: Sequence[str], ratios: Sequence[float]) -> str:
    """Colore che si vede da lontano: media pesata in luce lineare (le
    righe sottili si fondono come pixel vicini)."""
    acc = [0.0, 0.0, 0.0]
    for h, w in zip(colors, ratios):
        for i, c in enumerate(_rgb(h)):
            acc[i] += _lin(c) * w
    return "#" + "".join(f"{round(_srgb(c) * 255):02X}" for c in acc)


def validate(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Normalizza la richiesta (ValueError col motivo):
    {colors: ["#..", ...] colori caricati nelle testine 1..N (2-4),
     components: [i, j] (1-based, 2-4 diversi),
     ratios: [..] facoltativo (default parti uguali, somma 1),
     gradient: bool, range: [da, a] quota del PRIMO componente 0.05-0.95,
     sublayer: bool}."""
    if not isinstance(spec, dict):
        raise ValueError("mix: serve un oggetto")
    colors = spec.get("colors")
    if not isinstance(colors, list) or not 2 <= len(colors) <= MAX_PHYSICAL:
        raise ValueError(f"mix.colors: da 2 a {MAX_PHYSICAL} colori, uno per testina")
    if not all(isinstance(c, str) and _HEX.match(c) for c in colors):
        raise ValueError("mix.colors: colori nel formato #rrggbb")
    colors = ["#" + c.lstrip("#").upper() for c in colors]
    comps = spec.get("components")
    if (not isinstance(comps, list) or not 2 <= len(comps) <= len(colors)
            or len(set(comps)) != len(comps)
            or not all(isinstance(i, int) and 1 <= i <= len(colors) for i in comps)):
        raise ValueError("mix.components: 2 o più testine diverse fra quelle indicate")
    gradient = bool(spec.get("gradient"))
    if gradient and len(comps) != 2:
        raise ValueError("la sfumatura si fa fra 2 colori")
    ratios = spec.get("ratios")
    if ratios is None:
        ratios = [1 / len(comps)] * len(comps)
    if (not isinstance(ratios, list) or len(ratios) != len(comps)
            or not all(isinstance(r, (int, float)) and 0.05 <= r <= 0.95 for r in ratios)
            or abs(sum(ratios) - 1) > 0.02):
        raise ValueError("mix.ratios: una quota per colore, ognuna fra 5% e 95%, totale 100%")
    rng = spec.get("range") or [0.1, 0.9]
    if (not isinstance(rng, list) or len(rng) != 2
            or not all(isinstance(r, (int, float)) and 0.0 <= r <= 1.0 for r in rng)
            or abs(rng[0] - rng[1]) < 0.05):
        raise ValueError("mix.range: due quote fra 0 e 1 diverse (es. [0.1, 0.9])")
    return {"colors": colors, "components": list(comps), "ratios": [float(r) for r in ratios],
            "gradient": gradient, "range": [float(rng[0]), float(rng[1])],
            "sublayer": bool(spec.get("sublayer", True))}


def preview_colors(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Colori da mostrare: misto fisso, o inizio/meta'/fine della sfumatura."""
    s = validate(spec)
    cols = [s["colors"][i - 1] for i in s["components"]]
    if not s["gradient"]:
        return {"mixed": mix_hex(cols, s["ratios"])}
    a, b = s["range"]
    return {"bottom": mix_hex(cols, [a, 1 - a]), "middle": mix_hex(cols, [(a + b) / 2, 1 - (a + b) / 2]),
            "top": mix_hex(cols, [b, 1 - b])}


def project_extra(s: Dict[str, Any]) -> Dict[str, List[str]]:
    """Array per slot di project_settings.config: N fisici + 1 misto."""
    n = len(s["colors"])
    empty = [""] * n
    return {
        "filament_is_mixed": ["0"] * n + ["1"],
        "filament_mixed_components": empty + [",".join(str(i) for i in s["components"])],
        "filament_mixed_sublayer_ratios": empty + [",".join(f"{r:.3f}" for r in s["ratios"])],
        "filament_mixed_gradient": ["0"] * n + ["1" if s["gradient"] else "0"],
        "filament_mixed_gradient_range": empty + [f"{s['range'][0]:.2f},{s['range'][1]:.2f}" if s["gradient"] else ""],
        "filament_mixed_gradient_curve": empty + [""],
        "filament_mixed_gradient_per_part": ["0"] * (n + 1),
    }


def build_3mf(mesh_bytes: bytes, name: str, spec: Dict[str, Any]) -> Tuple[bytes, Dict[str, str]]:
    """Modello (STL/OBJ) -> 3MF con il pezzo sullo slot misto.
    Ritorna (3MF, process_set da passare al job)."""
    s = validate(spec)
    verts, tris = bumpmesh.load_mesh(mesh_bytes)
    if not tris:
        raise ValueError("il modello non ha triangoli")
    # appoggiato sul piano e centrato (lo slicer lo dispone con --arrange)
    xs, ys, zs = zip(*verts)
    cx, cy, z0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, min(zs)
    verts = [(x - cx, y - cy, z - z0) for x, y, z in verts]
    n = len(s["colors"])
    cols = [s["colors"][i - 1] for i in s["components"]]
    mid = s["ratios"] if not s["gradient"] else [sum(s["range"]) / 2, 1 - sum(s["range"]) / 2]
    colors = {i: c for i, c in enumerate(s["colors"])}
    colors[n] = mix_hex(cols, mid)
    data = color_export.write_3mf([(name, n, verts, tris)], colors, assembly_name=name,
                                  project_extra=project_extra(s))
    return data, {"enable_mixed_color_sublayer": "1" if s["sublayer"] else "0"}
