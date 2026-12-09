"""Pezzi a incastro dal catalogo (2026-12-04), fra le «Idee da stampare».

I 179 pezzi di esempio di LEGO.scad di Christopher Finke (MIT, copia in
lego_scad/ con la sua licenza; commit d717ca8, una riga modificata: vedi «FabCompass» in LEGO.scad): mattoncini, piastrine,
tegole, pendenze, ali, curve, basi e il formato grande. Ogni pezzo ha il suo
numero di catalogo (3001, 1751…) e si genera con OpenSCAD, che si installa
a parte come per «Disegna un pezzo con Claude Code». I modelli fatti si
tengono in una cartella temporanea: la seconda volta escono subito.

Nell'interfaccia nessun marchio: solo il nome del pezzo in italiano e il
numero. L'incastro si regola con stud_rescale di LEGO.scad.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

from . import signs3d as S
from .ideas3d import _model
from .parametric3d import _view
from .signs3d import Model, Part, _choice

HERE = Path(__file__).parent / "lego_scad"
SCAD = HERE / "LEGO.scad"
# diametro dei bottoncini: +2% duro, -2% morbido (come i ±0,1 mm dei mattoncini)
FIT = {"stretto": 1.02, "normale": 1.0, "morbido": 0.98, "molto_morbido": 0.96}
# finezza dei cerchi: anteprima veloce, file per la stampa piu' liscio
QUALITY = {True: (0.5, 12), False: (0.25, 6)}   # ($fs, $fa)
PITCH = 8.0          # passo dei bottoncini (formato grande: il doppio)

# nessuno escluso: i tondi 2x2 (4032, 98225) li ha sistemati la modifica in LEGO.scad
EXCLUDED: set = set()

FAMILIES: List[Tuple[str, str]] = [
    ("mattoncini", "Mattoncini"), ("piastrine", "Piastrine"), ("tegole", "Tegole lisce"),
    ("tondi", "Pezzi arrotondati"), ("pendenze", "Pendenze (tetti)"), ("ali", "Ali e angoli tagliati"),
    ("curve", "Curve"), ("basi", "Basi"), ("grandi", "Formato grande (per i più piccoli)"),
]


def _num(v: float) -> str:
    return f"{v:g}"


def _height_txt(h: float) -> str:
    for k, t in ((1 / 3, "1/3"), (2 / 3, "2/3"), (4 / 3, "1 e 1/3"), (1.5, "1 e 1/2"), (8 / 3, "2 e 2/3")):
        if abs(h - k) < 1e-6:
            return t
    return _num(h)


def describe(part: dict) -> Tuple[str, str]:
    """(famiglia, nome in italiano) di un pezzo del catalogo."""
    a = part["args"]
    w, l = int(a["width"]), int(a["length"])
    h = float(a.get("height", 1))
    t = a.get("type", "brick")
    size = f"{w}x{l}"
    extra = []
    if a.get("stud_type") == "hollow" and a.get("brand") != "duplo":
        extra.append("bottoncini cavi")
    if a.get("stud_matrix_string"):
        extra.append("bottoncini solo in parte")
    if a.get("horizontal_axle_holes") or a.get("vertical_axle_holes"):
        extra.append("con fori")
    if a.get("brand") == "duplo":
        fam = "grandi"
        name = {"brick": "Mattoncino grande", "slope": "Pendenza grande", "curve": "Curva grande",
                "round": "Pezzo grande arrotondato"}.get(t, "Pezzo grande")
        if t == "brick" and h < 1:
            name = "Base grande" if w * l >= 200 else "Piastra grande"
    elif t == "baseplate":
        fam, name = "basi", "Base"
    elif t == "tile":
        fam, name = "tegole", "Tegola liscia"
    elif t == "round-tile":
        fam, name = "tegole", "Tegola arrotondata"
    elif t == "round":
        fam, name = "tondi", "Piastrina arrotondata" if h < 1 else "Mattoncino arrotondato"
    elif t == "slope":
        fam, name = "pendenze", "Pendenza"
    elif t == "wing":
        fam = "ali"
        name = {"left": "Ala sinistra", "right": "Ala destra"}.get(a.get("wing_type", "full"), "Ala")
    elif t == "curve":
        fam = "curve"
        name = "Curva concava" if a.get("curve_type", "concave") == "concave" else "Curva convessa"
    elif h < 1:
        fam, name = "piastrine", "Piastrina" if w * l < 24 else "Piastra"
    else:
        fam, name = "mattoncini", "Mattoncino"
    label = f"{name} {size}"
    flat = fam in ("piastrine", "tegole", "ali") or name.startswith(("Piastr", "Tegola"))
    usual = 0.5 if fam == "grandi" and h < 1 else (1 / 3 if flat else 1.0)
    if fam != "basi" and name != "Base grande" and abs(h - usual) > 1e-6:
        fem = name.startswith(("Piastr", "Tegola", "Pendenza", "Curva", "Ala", "Base"))
        label += f", alt{'a' if fem else 'o'} {_height_txt(h)}"
    if extra:
        label += " (" + ", ".join(extra) + ")"
    return fam, label


@lru_cache(maxsize=1)
def catalog() -> Dict[str, dict]:
    """Numero -> {args, family, label}, nell'ordine in cui si mostrano."""
    raw = json.loads((HERE / "parts.json").read_text(encoding="utf-8"))
    rows = []
    for p in raw:
        if p["code"] in EXCLUDED:
            continue
        fam, label = describe(p)
        a = p["args"]
        rows.append((p["code"], {"args": a, "family": fam, "label": label,
                                 "sort": (label.split(" ")[0], a.get("height", 1), a["width"] * a["length"],
                                          int(p["code"]))}))
    rows.sort(key=lambda r: r[1]["sort"])
    return dict(rows)


def _lit(v) -> str:
    """Valore per OpenSCAD: solo quelli letti dal catalogo (numeri, si/no, testo semplice)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(float(v))
    s = str(v)
    if any(ch in s for ch in '"\\;'):
        raise ValueError("valore non valido nel catalogo")
    return '"' + s.replace("\n", "\\n") + '"'


def scad_source(code: str, fit: str, preview: bool) -> str:
    a = dict(catalog()[code]["args"])
    a["stud_rescale"] = FIT[fit]
    fs, fa = QUALITY[preview]
    args = ", ".join(f"{k}={_lit(v)}" for k, v in a.items())
    return f"use <LEGO.scad>;\nblock({args}, $fs={fs}, $fa={fa});\n"


def _cache_dir() -> Path:
    """Cartella dei pezzi fatti, con accanto la copia di LEGO.scad (cosi' il
    file del pezzo la trova anche se FabCompass e' in una cartella con spazi)."""
    d = Path(tempfile.gettempdir()) / "orcaforge-pezzi"
    d.mkdir(parents=True, exist_ok=True)
    lib = d / "LEGO.scad"
    if not lib.is_file() or lib.read_bytes() != SCAD.read_bytes():
        lib.write_bytes(SCAD.read_bytes())
    return d


def _read_stl(path: Path):
    """STL binario -> (vertici, facce) con i vertici uniti."""
    data = path.read_bytes()
    n = int(np.frombuffer(data, dtype="<u4", count=1, offset=80)[0])
    rec = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    tri = np.frombuffer(data, dtype=rec, count=n, offset=84)["v"].reshape(-1, 3).astype(np.float64)
    v, inv = np.unique(np.round(tri, 5), axis=0, return_inverse=True)
    return v, inv.reshape(-1, 3).astype(np.int64)


def render_part(code: str, fit: str, preview: bool):
    """Mesh del pezzo (vertici, facce), spigolo in basso al centro."""
    from .. import openscad
    if code not in catalog():
        raise ValueError("pezzo non trovato nel catalogo")
    src = scad_source(code, fit, preview)
    key = hashlib.sha1(src.encode() + SCAD.read_bytes()).hexdigest()[:16]
    out = _cache_dir() / f"{code}_{key}.stl"
    if not out.is_file():
        exe = openscad.find()
        if not exe:
            raise ValueError("Per i pezzi dal catalogo serve OpenSCAD, gratuito: scaricalo da "
                             + openscad.DOWNLOAD_URL + ", installalo e riprova.")
        scad = _cache_dir() / f"{code}_{key}.scad"
        scad.write_text(src, encoding="utf-8")
        tmp = out.with_suffix(".part.stl")
        import subprocess
        import sys
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        err = ""
        for extra in (["--backend=manifold"], []):
            cmd = [exe, *extra, "--export-format", "binstl", "-o", str(tmp), str(scad)]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=600,
                                   cwd=str(scad.parent), creationflags=flags)
            except subprocess.TimeoutExpired:
                raise ValueError("OpenSCAD ci mette troppo per questo pezzo.") from None
            err = (r.stderr or "") + (r.stdout or "")
            if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 84:
                break
            if "backend" not in err.lower():
                break
        if not (tmp.is_file() and tmp.stat().st_size > 84):
            last = [ln for ln in err.splitlines() if ln.strip()][-3:]
            raise ValueError("OpenSCAD non è riuscito a fare il pezzo: " + " ".join(last)[:300])
        tmp.replace(out)
    v, f = _read_stl(out)
    lo, hi = v.min(axis=0), v.max(axis=0)
    v = v - np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
    return v, f


def build_pezzo(p: dict, colors: List[str], preview: bool) -> Model:
    fam = p["famiglia"]
    code = p["pezzo_" + fam]
    item = catalog()[code]
    v, f = render_part(code, p["fit"], preview)
    size = v.max(axis=0) - v.min(axis=0)
    parts = [Part(item["label"], 0, (v, f))]
    notes = [f"Pezzo numero {code}: {item['label']}. Modello di LEGO.scad (Christopher Finke, MIT).",
             "Si stampa così com'è, con la parte aperta sul piatto. Strati da 0,12-0,16 mm per "
             "bottoncini più precisi.",
             "Prima stampa un pezzo piccolo e prova l'incastro: se è troppo duro scegli «Morbido», "
             "se si stacca da solo «Stretto»."]
    a = item["args"]
    if a.get("type") in ("slope", "curve", "wing") or float(a.get("height", 1)) > 1:
        notes.append("Le parti inclinate o alte possono avere sbalzi: guarda il controllo prima di stampare.")
    if max(size[0], size[1]) > 220:
        notes.append(f"È grande ({size[0]:.0f}x{size[1]:.0f} mm): controlla che stia sul piatto della tua "
                     "stampante.")
    view = _view([(0, (v, f))], float(max(size[0], size[1])) * 1.3 + 10)
    model = _model(parts, colors, ["Pezzo"], notes, view)
    if a.get("type", "brick") in ("brick", "tile", "baseplate", "round", "round-tile") \
            and float(a.get("height", 1)) <= 1:
        model.bridges_only = True
    return model


def _fields() -> List[dict]:
    cat = catalog()
    used = [(k, lab) for k, lab in FAMILIES if any(it["family"] == k for it in cat.values())]
    fields = [_choice("famiglia", "Tipo di pezzo", "mattoncini", used)]
    defaults = {"mattoncini": "3001", "piastrine": "3020", "tegole": "3069", "pendenze": "3039",
                "grandi": "3011", "ali": "41769", "basi": "3857", "tondi": "3062"}
    for k, lab in used:
        opts = [(code, f"{it['label']} · n. {code}") for code, it in cat.items() if it["family"] == k]
        d = defaults.get(k) if defaults.get(k) in dict(opts) else opts[0][0]
        fields.append(_choice("pezzo_" + k, "Pezzo", d, opts, show_if={"famiglia": [k]}))
    fields.append(_choice("fit", "Incastro", "normale", [("stretto", "Stretto"), ("normale", "Normale"),
                                                         ("morbido", "Morbido"),
                                                         ("molto_morbido", "Molto morbido")]))
    return fields


NEW_KINDS: Dict[str, dict] = {
    "pezzo_catalogo": {
        "label": "Pezzi a incastro dal catalogo", "group": "Giochi",
        "desc": "179 pezzi pronti, ognuno con il suo numero di catalogo (per esempio 3001, 3039, 1751): "
                "mattoncini, tegole, pendenze, ali, curve, basi e formato grande. Serve OpenSCAD, gratuito.",
        "colors": [("Pezzo", "#1e6fd9")],
        "fields": _fields(),
    },
}

S.KINDS.update(NEW_KINDS)
S.BUILDERS.update({"pezzo_catalogo": build_pezzo})
