"""Claude Code dentro FabCompass (2026-11-29, richiesta dell'utente: chi non
è esperto non deve aprire un terminale).

FabCompass avvia Claude Code dell'utente in modalità non interattiva
(`claude -p`, uscita stream-json) nella cartella «Pezzi su misura», dove
c'è il CLAUDE.md scritto da FabCompass, e trasforma quello che fa in passi
leggibili. Le domande di Claude si rispondono nella stessa chat
(`--resume <sessione>`). Permessi stretti: scrivere file nella cartella,
OpenSCAD, e curl solo verso le API di preparazione di FabCompass. Usa
l'abbonamento Claude dell'utente: dentro FabCompass non c'è nessuna IA.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional

_RUNS: Dict[str, dict] = {}
_LOCK = threading.Lock()
MAX_RUNS = 20
MAX_TURNS = "40"
JOB_MARK = re.compile(r"ORCAFORGE_JOB\s*=\s*([0-9a-f]{8})")
JOB_JSON = re.compile(r'"id"\s*:\s*"([0-9a-f]{8})"\s*,\s*"name"\s*:\s*"fdm_')
# laser e CNC (2026-11-30): il disegno unito e controllato da /api/claude/drawing
DRAW_MARK = re.compile(r"ORCAFORGE_DRAWING\s*=\s*([\w./-]+\.svg)")
DRAW_JSON = re.compile(r'"drawing"\s*:\s*"([^"]+\.svg)"')
AREAS = ("fdm", "laser", "cnc")

SYSTEM_EXTRA = (
    "Stai lavorando dentro FabCompass per una persona che non è esperta di 3D: scrivi messaggi brevi, "
    "in italiano semplice, senza gergo. Segui il CLAUDE.md di questa cartella. Se ti manca una misura "
    "importante chiedila e fermati (la persona risponde nella stessa chat). Quando la stampa è pronta "
    "in FabCompass scrivi, su una riga da sola, ORCAFORGE_JOB=<id del lavoro>. Non aprire programmi "
    "con finestre e non mandare mai in stampa. Non dire alla persona di aprire indirizzi web o file: "
    "FabCompass le mostra da solo i pulsanti per vedere l'anteprima della stampa e per cambiare le misure. "
    "Dentro FabCompass NON serve controllare lo stato della stampa: appena FabCompass ti ha risposto con "
    "l'id del lavoro scrivi ORCAFORGE_JOB=<id> e hai finito, FabCompass segue da solo la preparazione e "
    "mostra l'anteprima. Usa comandi semplici, uno alla volta, con percorsi relativi a questa cartella "
    "(niente cicli for, niente cd con altri comandi)."
)

SYSTEM_FLAT = (
    "Stai lavorando dentro FabCompass per una persona che non è esperta di {what}: scrivi messaggi brevi, "
    "in italiano semplice, senza gergo. Segui il CLAUDE.md di questa cartella: il disegno è 2D in "
    "OpenSCAD, con le linee da tagliare separate da quelle da incidere, e lo fai unire e controllare da "
    "FabCompass con /api/claude/drawing. Se ti manca una misura importante chiedila e fermati (la persona "
    "risponde nella stessa chat). Quando il disegno è giusto scrivi, su una riga da sola, "
    "ORCAFORGE_DRAWING=<percorso del .svg unito> e hai finito: FabCompass mostra da solo il pulsante per "
    "usarlo. Non comandare mai la macchina, non aprire programmi con finestre e non dire alla persona di "
    "aprire indirizzi web o file. Usa comandi semplici, uno alla volta, con percorsi relativi a questa "
    "cartella (niente cicli for, niente cd con altri comandi)."
)


def system_prompt(area: str) -> str:
    if area == "laser":
        return SYSTEM_FLAT.format(what="laser")
    if area == "cnc":
        return SYSTEM_FLAT.format(what="CNC")
    return SYSTEM_EXTRA


def find_claude() -> Optional[str]:
    from .tool_paths import refresh_path
    refresh_path()          # installato con FabCompass gia' aperto
    cands = [shutil.which("claude")]
    home = Path.home()
    cands += [str(home / ".local" / "bin" / ("claude.exe" if sys.platform == "win32" else "claude"))]
    if os.environ.get("APPDATA"):
        cands.append(str(Path(os.environ["APPDATA"]) / "npm" / "claude.cmd"))
    if os.environ.get("LOCALAPPDATA"):
        cands.append(str(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet" / "Links" / "claude.exe"))
    for c in cands:
        if c and Path(c).is_file():
            return c
    return None


def logged_in() -> bool:
    """Indizio (non garanzia): Claude Code ha già salvato l'accesso."""
    if (Path.home() / ".claude" / ".credentials.json").exists():
        return True
    if sys.platform != "darwin":
        return False
    # sul Mac l'accesso sta nel Portachiavi: resta il nome dell'account qui
    try:
        return '"oauthAccount"' in (Path.home() / ".claude.json").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def _allowed(engine_url: str, area: str = "fdm") -> str:
    u = engine_url.rstrip("/")
    base = ["Read", "Write", "Edit", "Glob", "Grep",
            "Bash(openscad:*)", "Bash(mkdir:*)", "Bash(ls:*)", "Bash(cd:*)"]
    if area in ("laser", "cnc"):
        # solo unire e controllare il disegno: nessun lavoro, nessuna macchina
        return ",".join(base + [f"Bash(curl -s \"{u}/api/claude/drawing?*)",
                                f"Bash(curl -s {u}/api/claude/drawing?*)"])
    return ",".join([
        *base,
        "Bash(curl -s -F:*)",                 # POST /api/fdm/jobs (preparare)
        # leggere lo stato: "…/jobs/:*" non scatta (dopo /jobs/ non c'e' uno
        # spazio ma l'id): serve il carattere jolly (visto nel registro di Claude Code)
        f"Bash(curl -s {u}/api/fdm/jobs/*)",
        f"Bash(curl -s \"{u}/api/fdm/jobs/*)",
    ])


# Su Windows Claude Code ha anche PowerShell e lo prova per primo: i suoi
# controlli rifiutano cd e variabili (visto nel registro della sessione).
# Senza, usa Bash, dove i permessi qui sopra bastano.
DISALLOWED = "PowerShell,WebFetch,WebSearch"


def _friendly(name: str, inp: dict) -> Optional[str]:
    """Il passo, detto in modo semplice."""
    if name in ("Write", "Edit"):
        f = Path(str(inp.get("file_path", ""))).name
        if f.lower().endswith(".scad"):
            return "Disegna il pezzo"
        return "Scrive un file"
    if name == "Read":
        f = Path(str(inp.get("file_path", ""))).name
        if f.lower().endswith(".png"):
            return "Guarda la foto del pezzo per controllarlo"
        return None
    if name == "Bash":
        c = str(inp.get("command", ""))
        if "/api/claude/drawing" in c:
            return "FabCompass controlla il disegno come lo vedrà la macchina"
        if "openscad" in c and ".svg" in c:
            return "OpenSCAD crea il disegno 2D"
        if "openscad" in c and ".png" in c:
            return "Fa una foto del pezzo"
        if "openscad" in c and ".stl" in c:
            return "OpenSCAD crea il pezzo 3D"
        if "curl" in c and "-F" in c:
            return "Chiede a FabCompass di preparare la stampa"
        if "curl" in c and "/api/fdm/jobs/" in c:
            return "Aspetta che la stampa sia pronta"
        return None
    return None


def _result_text(block) -> str:
    c = block.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
    return ""


def start(prompt: str, workdir: Path, engine_url: str, session: Optional[str] = None,
          openscad: Optional[str] = None, area: str = "fdm") -> dict:
    if area not in AREAS:
        raise ValueError("area non valida")
    exe = find_claude()
    if not exe:
        raise ValueError("Claude Code non è installato su questo PC.")
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("Scrivi cosa ti serve.")
    if len(prompt) > 4000:
        raise ValueError("Messaggio troppo lungo (massimo 4000 caratteri).")
    if session and not re.fullmatch(r"[0-9a-fA-F-]{8,64}", session):
        raise ValueError("conversazione non valida")
    with _LOCK:
        if any(r["phase"] == "running" for r in _RUNS.values()):
            raise ValueError("Claude sta già lavorando: aspetta che finisca o fermalo.")
    cmd = [exe, "-p", "--output-format", "stream-json", "--verbose",
           "--permission-mode", "acceptEdits", "--allowedTools", _allowed(engine_url, area),
           "--disallowedTools", DISALLOWED,
           "--max-turns", MAX_TURNS, "--append-system-prompt", system_prompt(area)]
    if session:
        cmd += ["--resume", session]
    env = dict(os.environ)
    if openscad:
        env["PATH"] = str(Path(openscad).parent) + os.pathsep + env.get("PATH", "")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    proc = subprocess.Popen(cmd, cwd=str(workdir), env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    rid = uuid.uuid4().hex[:10]
    run = {"id": rid, "phase": "running", "events": [{"kind": "user", "text": prompt}],
           "session": session, "jobs": [], "drawings": [], "area": area, "started": time.time(), "result": None,
           "error": None, "cost": None, "_proc": proc}
    with _LOCK:
        _RUNS[rid] = run
        for old in sorted(_RUNS.values(), key=lambda r: r["started"])[:-MAX_RUNS]:
            _RUNS.pop(old["id"], None)
    proc.stdin.write(prompt.encode("utf-8"))
    proc.stdin.close()
    threading.Thread(target=_pump, args=(run,), daemon=True, name=f"claude-{rid}").start()
    return public(run)


def _add_drawing(run: dict, rel: str) -> None:
    rel = rel.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    if rel in run["drawings"]:
        run["drawings"].remove(rel)
    run["drawings"].append(rel)          # l'ultimo e' quello buono


def _add_job(run: dict, jid: str) -> None:
    if jid not in run["jobs"]:
        run["jobs"].append(jid)


def _pump(run: dict) -> None:
    proc = run["_proc"]
    err_tail: List[str] = []

    def drain_err():
        for raw in proc.stderr:
            err_tail.append(raw.decode("utf-8", "replace").strip())
            del err_tail[:-20]

    threading.Thread(target=drain_err, daemon=True).start()
    for raw in proc.stdout:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        t = ev.get("type")
        if t == "system" and ev.get("session_id"):
            run["session"] = ev["session_id"]
        elif t == "assistant":
            for b in (ev.get("message") or {}).get("content") or []:
                if b.get("type") == "text" and b.get("text", "").strip():
                    txt = b["text"].strip()
                    for m in JOB_MARK.finditer(txt):
                        _add_job(run, m.group(1))
                    for m in DRAW_MARK.finditer(txt):
                        _add_drawing(run, m.group(1))
                    clean = DRAW_MARK.sub("", JOB_MARK.sub("", txt)).strip()
                    if clean:
                        run["events"].append({"kind": "text", "text": clean})
                elif b.get("type") == "tool_use":
                    inp = b.get("input") or {}
                    lab = _friendly(str(b.get("name")), inp)
                    if lab and (not run["events"] or run["events"][-1].get("text") != lab):
                        ev_ = {"kind": "step", "text": lab}
                        if b.get("name") in ("Write", "Edit") and inp.get("file_path"):
                            ev_["file"] = Path(str(inp["file_path"])).name
                        run["events"].append(ev_)
        elif t == "user":
            for b in (ev.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    rt = _result_text(b)
                    for m in JOB_JSON.finditer(rt):
                        _add_job(run, m.group(1))
                    for m in DRAW_JSON.finditer(rt):
                        _add_drawing(run, m.group(1))
        elif t == "result":
            run["session"] = ev.get("session_id") or run["session"]
            run["cost"] = ev.get("total_cost_usd")
            res = str(ev.get("result") or "")
            for m in JOB_MARK.finditer(res):
                _add_job(run, m.group(1))
            for m in DRAW_MARK.finditer(res):
                _add_drawing(run, m.group(1))
            if ev.get("is_error") or (ev.get("subtype") not in (None, "success")):
                run["error"] = res or str(ev.get("subtype"))
    code = proc.wait()
    if run["phase"] == "stopped":
        return
    if run["error"] is None and code != 0:
        tail = " ".join(err_tail[-3:])
        if "login" in tail.lower() or "auth" in tail.lower() or "401" in tail:
            run["error"] = "Claude Code non ha l'accesso: premi «Accedi a Claude» (una volta sola)."
        else:
            run["error"] = tail or f"Claude Code si è fermato (codice {code})."
    run["phase"] = "error" if run["error"] else "done"


def stop(rid: str) -> dict:
    run = _RUNS.get(rid)
    if not run:
        raise KeyError(rid)
    proc = run["_proc"]
    if run["phase"] == "running" and proc is None:   # IA locale (local_agent.py)
        run["phase"] = "stopped"
        run["_cancel"].set()
    elif run["phase"] == "running":
        run["phase"] = "stopped"
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            proc.kill()
    return public(run)


def get(rid: str) -> dict:
    run = _RUNS.get(rid)
    if not run:
        raise KeyError(rid)
    return public(run)


def public(run: dict) -> dict:
    return {k: v for k, v in run.items() if not k.startswith("_")}


def recent_files(workdir: Path, since: float, exts=(".png", ".scad"), limit: int = 4) -> Dict[str, List[str]]:
    """File creati o cambiati da Claude durante il lavoro (percorsi relativi)."""
    out: Dict[str, List[str]] = {e: [] for e in exts}
    if not workdir.is_dir():
        return out
    found = []
    for p in workdir.rglob("*"):
        if p.is_file() and p.suffix.lower() in exts:
            try:
                mt = p.stat().st_mtime
            except OSError:
                continue
            if mt >= since - 1:
                found.append((mt, p))
    for mt, p in sorted(found, reverse=True):
        lst = out[p.suffix.lower()]
        if len(lst) < limit:
            lst.append(p.relative_to(workdir).as_posix())
    return out
