"""OpenSCAD come programma esterno (2026-11-29).

OpenSCAD (GPL-2.0 o successiva, gratuito) non e' incluso in FabCompass: si
installa a parte e FabCompass lo usa da riga di comando, come OrcaSlicer.
Serve a "Disegna un pezzo con Claude Code" (Claude lo usa per fare l'STL) e
ad aprire i file .scad con le misure modificabili.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Optional

DOWNLOAD_URL = "https://openscad.org/downloads.html"


def _candidates() -> list:
    out = []
    env = os.environ.get("ORCAFORGE_OPENSCAD")
    if env:
        out.append(Path(env))
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                     os.environ.get("LOCALAPPDATA") and str(Path(os.environ["LOCALAPPDATA"]) / "Programs")):
            if not base:
                continue
            for name in ("OpenSCAD", "OpenSCAD (Nightly)", "OpenSCAD-Nightly"):
                # openscad.com e' la versione da riga di comando (scrive gli errori)
                out += [Path(base) / name / "openscad.com", Path(base) / name / "openscad.exe"]
    elif sys.platform == "darwin":
        out.append(Path("/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD"))
    return out


def find() -> Optional[str]:
    """Percorso di OpenSCAD, None se non c'e'."""
    for p in _candidates():
        if p.is_file():
            return str(p)
    for name in ("openscad", "openscad.com", "openscad.exe"):
        w = shutil.which(name)
        if w:
            return w
    return None


# ------------------------------------------------ misure modificabili
# Convenzione del Customizer di OpenSCAD (la usano i modelli
# «personalizzabili» di Printables/Thingiverse e il CLAUDE.md di FabCompass):
#   /* [Gruppo] */                  -> gruppo di caselle
#   // descrizione                  -> riga sopra: etichetta
#   larghezza = 40; // [10:1:200]   -> numero con min:passo:max (o min:max)
#   forma = "tondo"; // [tondo, quadro]  -> scelta
#   foro = true;                    -> si/no
#   larghezza = 40; // Larghezza del pezzo  -> etichetta
# Ci si ferma al primo module/function o oggetto; /* [Hidden] */ nasconde.

import re as _re

_ASSIGN = _re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*;\s*(?://\s*(.*))?$')
_GROUP = _re.compile(r'^\s*/\*\s*\[([^\]]+)\]\s*\*/\s*$')
_STOP = _re.compile(r'^\s*(module|function|include|use|[a-z_]+\s*\(|translate|rotate|union|difference|'
                    r'intersection|cube|cylinder|sphere|linear_extrude|rotate_extrude|color|mirror|scale|'
                    r'hull|minkowski|for\s*\(|if\s*\()', _re.I)
MAX_PARAMS = 80


def _value(raw: str):
    raw = raw.strip()
    if raw in ("true", "false"):
        return "bool", raw == "true"
    if _re.fullmatch(r'"(?:[^"\\]|\\.)*"', raw):
        return "text", raw[1:-1].replace('\\"', '"')
    try:
        v = float(raw)
        return "number", (int(v) if v.is_integer() and "." not in raw else v)
    except ValueError:
        return None, None          # espressioni, vettori: non si mostrano


def parse_params(text: str) -> list:
    out: list = []
    group = ""
    label = ""
    hidden = False
    for line in text.splitlines()[:2000]:
        s = line.strip()
        m = _GROUP.match(s)
        if m:
            group = m.group(1).strip()
            hidden = group.lower() == "hidden"
            label = ""
            continue
        if not s:
            label = ""
            continue
        if s.startswith("//"):
            label = s.lstrip("/").strip()
            continue
        if s.startswith("/*") or s.startswith("*"):
            continue
        m = _ASSIGN.match(s)
        if not m:
            if _STOP.match(s):
                break
            label = ""
            continue
        name, raw, comment = m.group(1), m.group(2), (m.group(3) or "").strip()
        typ, val = _value(raw)
        if typ is None or hidden:
            label = ""
            continue
        p = {"name": name, "type": typ, "default": val, "group": group,
             "label": label or name.replace("_", " ")}
        rng = _re.fullmatch(r"\[\s*(-?[\d.]+)\s*(?::\s*(-?[\d.]+)\s*)?(?::\s*(-?[\d.]+)\s*)?\]", comment)
        opts = _re.fullmatch(r"\[(.+)\]", comment)
        if typ == "number" and rng:
            a, b, c = rng.group(1), rng.group(2), rng.group(3)
            if c is not None:
                p.update(min=float(a), step=float(b), max=float(c))
            elif b is not None:
                p.update(min=float(a), max=float(b))
            else:
                p.update(max=float(a))
        elif opts and typ in ("number", "text"):
            items = []
            for it in opts.group(1).split(","):
                it = it.strip()
                key, _, lab = it.partition(":")
                key = key.strip().strip('"')
                items.append([key, (lab.strip() or key)])
            p["type"] = "choice"
            p["options"] = items
            p["default"] = str(val)
            p["quoted"] = typ == "text"
        elif comment and not label:
            p["label"] = comment
        out.append(p)
        label = ""
        if len(out) >= MAX_PARAMS:
            break
    return out


def define_args(params: list, values: dict) -> list:
    """-D nome=valore per OpenSCAD, solo per i parametri conosciuti e con
    valori controllati (niente codice OpenSCAD dall'esterno)."""
    args = []
    known = {p["name"]: p for p in params}
    for name, v in (values or {}).items():
        p = known.get(name)
        if p is None:
            continue
        t = p["type"]
        if t == "bool":
            lit = "true" if (v is True or str(v).lower() in ("true", "1", "si", "sì")) else "false"
        elif t == "number" or (t == "choice" and not p.get("quoted")):
            try:
                f = float(str(v).replace(",", "."))
            except ValueError:
                raise ValueError(f"{p['label']}: serve un numero") from None
            if not (f == f) or abs(f) > 1e6:
                raise ValueError(f"{p['label']}: numero fuori misura")
            if "min" in p and f < p["min"] - 1e-9 or "max" in p and f > p["max"] + 1e-9:
                raise ValueError(f"{p['label']}: scegli un valore da {p.get('min', '')} a {p.get('max', '')}")
            if t == "choice" and str(v) not in [o[0] for o in p["options"]]:
                raise ValueError(f"{p['label']}: scelta non valida")
            lit = f"{f:g}"
        else:
            s = str(v)
            if t == "choice" and s not in [o[0] for o in p["options"]]:
                raise ValueError(f"{p['label']}: scelta non valida")
            if len(s) > 200:
                raise ValueError(f"{p['label']}: testo troppo lungo")
            lit = '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
        args += ["-D", f"{name}={lit}"]
    return args


def render(exe: str, scad: Path, params: list, values: dict, out: Path, timeout: float = 600.0) -> dict:
    """OpenSCAD -> STL. Prova il motore veloce (manifold, versioni recenti),
    se la versione non lo conosce rifa' senza."""
    import subprocess
    import time
    base = [exe, "-o", str(out)] + define_args(params, values) + [str(scad)]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    t0 = time.time()
    tries = [base[:1] + ["--backend=manifold"] + base[1:], base]
    err = ""
    for cmd in tries:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                               cwd=str(scad.parent), creationflags=flags)
        except subprocess.TimeoutExpired:
            raise ValueError(f"OpenSCAD ci mette troppo (più di {timeout / 60:.0f} minuti): "
                             "riduci i dettagli (per esempio $fn) o la misura.") from None
        err = (r.stderr or "") + (r.stdout or "")
        if r.returncode == 0 and out.exists() and out.stat().st_size > 84:
            return {"seconds": round(time.time() - t0, 1), "log": err[-2000:]}
        if "backend" not in err.lower():
            break
    if "not a 3d object" in err.lower() or "2d object" in err.lower():
        raise ValueError("Questo file OpenSCAD è un disegno 2D (per il laser o la CNC): esportalo in SVG "
                         "e aprilo in Laser → «Dal tuo disegno» o nella CNC.")
    lines = [l for l in err.splitlines() if "ERROR" in l or "WARNING" in l] or err.splitlines()[-5:]
    if "Current top level object is empty" in err or "empty" in err.lower() and not lines:
        raise ValueError("Il file OpenSCAD non crea nessun oggetto 3D con queste misure.")
    raise ValueError("OpenSCAD non è riuscito a creare il modello: " + " | ".join(lines)[:600])
