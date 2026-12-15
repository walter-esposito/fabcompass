"""«Descrivi il pezzo» con un'IA locale invece di Claude Code (2026-12-15,
richiesta dell'utente: chi non ha l'abbonamento Claude deve poter usare
Ollama, LM Studio, vLLM, llama.cpp…).

Tutti questi programmi parlano la stessa lingua (le API «compatibili
OpenAI»: /v1/models e /v1/chat/completions), quindi basta un indirizzo e il
nome del modello.

Diverso da Claude Code: un modello piccolo sul PC non sa guidare da solo
un terminale (scrivere file, lanciare OpenSCAD, chiamare FabCompass). Qui
il modello scrive SOLO il codice OpenSCAD; il resto lo fa FabCompass, sempre
nello stesso ordine:
1. salva il .scad nella cartella del pezzo;
2. lo fa girare in OpenSCAD (STL, oppure SVG di taglio e incisione);
3. se OpenSCAD dà errore, o il pezzo non entra nel piatto, rimanda il
   problema al modello e gli chiede il codice corretto (al massimo
   MAX_FIX volte);
4. stampa 3D: foto del pezzo e stampa preparata da FabCompass
   (POST /api/fdm/jobs); laser e CNC: disegno unito e controllato
   (/api/claude/drawing).
Se il modello fa una domanda invece di disegnare, la domanda arriva nella
chat e la risposta continua la stessa conversazione.

I lavori stanno nello stesso elenco di Claude (claude_runner._RUNS), così
pagina, stato e «Ferma» sono gli stessi.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional

import httpx

from .. import config
from . import claude_runner

PROVIDERS = ("claude", "local")
DEFAULTS = {"provider": "claude", "url": "http://127.0.0.1:11434/v1", "model": "", "api_key": ""}
# indirizzi di partenza dei programmi più usati (vLLM di solito usa la 8000,
# che è già del motore di FabCompass: va avviato con --port 8001)
SERVERS = [
    {"name": "Ollama", "url": "http://127.0.0.1:11434/v1"},
    {"name": "LM Studio", "url": "http://127.0.0.1:1234/v1"},
    {"name": "vLLM", "url": "http://127.0.0.1:8001/v1"},
    {"name": "llama.cpp", "url": "http://127.0.0.1:8080/v1"},
]
MAX_FIX = 3
MAX_HISTORY = 30
CHAT_TIMEOUT = 900.0          # un modello grande sul solo processore è lento
_URL = re.compile(r"https?://[A-Za-z0-9.\-:\[\]]+(/[A-Za-z0-9._~\-/]*)?")
_SESSIONS: Dict[str, dict] = {}


class LocalAIError(Exception):
    pass


# --- impostazioni -----------------------------------------------------------

def load_prefs() -> dict:
    try:
        d = json.loads(config.AI_PREFS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    out = dict(DEFAULTS)
    out.update({k: v for k, v in d.items() if k in DEFAULTS and isinstance(v, str)})
    if out["provider"] not in PROVIDERS:
        out["provider"] = "claude"
    return out


def public_prefs(p: Optional[dict] = None) -> dict:
    p = p or load_prefs()
    return {"provider": p["provider"], "url": p["url"], "model": p["model"],
            "has_key": bool(p["api_key"]), "servers": SERVERS}


def save_prefs(values: dict) -> dict:
    p = load_prefs()
    if "provider" in values:
        if values["provider"] not in PROVIDERS:
            raise ValueError("scegli claude oppure local")
        p["provider"] = values["provider"]
    if "url" in values:
        u = str(values["url"] or "").strip().rstrip("/")
        if not _URL.fullmatch(u):
            raise ValueError("Indirizzo non valido: deve iniziare con http:// (per esempio "
                             "http://127.0.0.1:11434/v1).")
        p["url"] = u
    if "model" in values:
        m = str(values["model"] or "").strip()
        if len(m) > 200 or any(c in m for c in "\r\n"):
            raise ValueError("nome del modello non valido")
        p["model"] = m
    if "api_key" in values and values["api_key"] is not None:
        k = str(values["api_key"]).strip()
        if len(k) > 400 or any(c in k for c in "\r\n"):
            raise ValueError("chiave non valida")
        p["api_key"] = k
    config.AI_PREFS_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.AI_PREFS_PATH.write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
    return public_prefs(p)


def _base(url: str) -> str:
    """Accetta anche l'indirizzo senza /v1 (http://127.0.0.1:11434)."""
    u = url.rstrip("/")
    return u if re.search(r"/v\d+$", u) else u + "/v1"


def _headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"} if key else {}


def _friendly_http(exc: Exception, url: str) -> LocalAIError:
    if isinstance(exc, httpx.ConnectError):
        return LocalAIError(f"Il programma dell'IA locale non risponde su {url}: è acceso? "
                            "(Ollama: apri l'app Ollama; LM Studio: avvia il server nella scheda Developer.)")
    if isinstance(exc, httpx.TimeoutException):
        return LocalAIError("L'IA locale non ha risposto in tempo: il modello è forse troppo grande per "
                            "questo PC. Prova un modello più piccolo.")
    return LocalAIError(f"Errore dell'IA locale: {exc}")


def list_models(url: str, api_key: str = "", transport=None) -> List[str]:
    base = _base(url)
    try:
        with httpx.Client(timeout=8.0, transport=transport) as c:
            r = c.get(base + "/models", headers=_headers(api_key))
    except httpx.HTTPError as exc:
        raise _friendly_http(exc, url) from None
    if r.status_code == 401:
        raise LocalAIError("Il server rifiuta la chiave (API key): manca o è sbagliata. Scrivila qui sotto e riprova.")
    if r.status_code >= 400:
        raise LocalAIError(f"Il server ha risposto {r.status_code}: l'indirizzo è giusto? "
                           "Di solito finisce con /v1.")
    try:
        data = r.json().get("data") or []
    except ValueError:
        raise LocalAIError("Il server non sembra compatibile OpenAI (risposta non JSON).") from None
    ids = [str(m.get("id")) for m in data if isinstance(m, dict) and m.get("id")]
    # i modelli per le «embedding» non sanno scrivere
    return [i for i in ids if "embed" not in i.lower()]


def test(prefs: dict, transport=None) -> dict:
    """«Prova la connessione»: il server risponde, la chiave va bene, il
    modello scelto scrive davvero (una parola sola)."""
    t0 = time.time()
    try:
        models = list_models(prefs["url"], prefs.get("api_key", ""), transport)
    except LocalAIError as exc:
        return {"ok": False, "step": "server", "models": [], "error": str(exc), "seconds": None}
    if not prefs.get("model"):
        return {"ok": False, "step": "model", "models": models, "seconds": None,
                "error": "Il server risponde: ora scegli il modello."}
    if models and prefs["model"] not in models:
        return {"ok": False, "step": "model", "models": models, "seconds": None,
                "error": f"Il modello «{prefs['model']}» non c'è su questo server: scegline uno dall'elenco."}
    try:
        reply = chat(prefs, [{"role": "user", "content": "Rispondi solo con la parola: pronto"}],
                     transport=transport)
    except LocalAIError as exc:
        return {"ok": False, "step": "chat", "models": models, "error": str(exc), "seconds": None}
    return {"ok": True, "step": "chat", "models": models, "error": None, "reply": reply[:80],
            "seconds": round(time.time() - t0, 1)}


# --- conversazione con il modello ------------------------------------------

_THINK = re.compile(r"<think>.*?</think>", re.S)


def chat(prefs: dict, messages: List[dict], cancel: Optional[threading.Event] = None,
         transport=None) -> str:
    """Una risposta intera, letta a pezzi (stream) per poter fermare."""
    if not prefs.get("model"):
        raise LocalAIError("Scegli il modello dell'IA locale nelle impostazioni.")
    body = {"model": prefs["model"], "messages": messages, "stream": True, "temperature": 0.2}
    out: List[str] = []
    try:
        with httpx.Client(timeout=httpx.Timeout(CHAT_TIMEOUT, connect=10.0), transport=transport) as c:
            with c.stream("POST", _base(prefs["url"]) + "/chat/completions", json=body,
                          headers=_headers(prefs.get("api_key", ""))) as r:
                if r.status_code >= 400:
                    txt = r.read().decode("utf-8", "replace")[:400]
                    if r.status_code in (401, 403):
                        raise LocalAIError("Il server rifiuta la chiave (API key): controllala nelle impostazioni.")
                    if r.status_code == 404 or "not found" in txt.lower():
                        raise LocalAIError(f"Il modello «{prefs['model']}» non c'è sul server: scaricalo "
                                           f"(Ollama: ollama pull {prefs['model']}) o scegline un altro.")
                    raise LocalAIError(f"L'IA locale ha risposto {r.status_code}: {txt}")
                for line in r.iter_lines():
                    if cancel is not None and cancel.is_set():
                        raise LocalAIError("fermato")
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        ev = json.loads(data)
                    except ValueError:
                        continue
                    for ch in ev.get("choices") or []:
                        piece = (ch.get("delta") or {}).get("content") or (ch.get("message") or {}).get("content")
                        if piece:
                            out.append(piece)
    except httpx.HTTPError as exc:
        raise _friendly_http(exc, prefs["url"]) from None
    return _THINK.sub("", "".join(out)).strip()


# --- istruzioni per il modello ---------------------------------------------

def _fmt(v) -> str:
    try:
        return f"{float(v):g}"
    except (TypeError, ValueError):
        return str(v)


def system_prompt(area: str, machines: List[dict], presets: Optional[dict] = None,
                  material: str = "PLA") -> str:
    from .claude_workspace import _quality_lines
    presets = presets or {}
    L = ["Sei il progettista di FabCompass. Aiuti una persona che non è esperta: rispondi in italiano "
         "semplice, con frasi brevi, senza gergo. Disegni i pezzi in OpenSCAD."]
    if area == "fdm":
        L.append("\nLe stampanti 3D della persona:")
        for m in machines:
            bed = m.get("bed") or {}
            noz = (m.get("nozzle") or {}).get("diameter", 0.4)
            q = _quality_lines(presets.get(m["id"]) or [])
            L.append(f"- {m.get('name')}: piatto {_fmt(bed.get('x'))} x {_fmt(bed.get('y'))} x "
                     f"{_fmt(bed.get('z'))} mm, ugello {_fmt(noz)} mm"
                     + (". Qualità: " + "; ".join(q) if q else ""))
        L.append(f"Materiale di solito: {material}.")
        L.append(
            "\nCome rispondi:\n"
            "- Se manca una misura importante, fai UNA domanda breve e fermati, senza codice.\n"
            "- Altrimenti: una o due frasi su cosa hai disegnato, poi TUTTO il codice in un solo blocco "
            "```openscad ... ```, poi queste tre righe:\n"
            "NOME: nome-breve-senza-spazi\n"
            "QUALITA: una delle qualità della stampante scritte sopra\n"
            "SUPPORTI: auto, on oppure off\n"
            "\nRegole per il codice OpenSCAD:\n"
            "- Misure in millimetri, tutte come variabili in cima al file, ognuna con un commento che dice "
            "cos'è (per esempio `larghezza = 60; // larghezza della scatola`).\n"
            "- Metti `$fn = 64;` in cima.\n"
            "- Un solo pezzo solido, appoggiato sul piano (z da 0 in su), che entra nel piatto.\n"
            "- Pareti di almeno 1.2 mm; 0.2 mm di gioco per lato negli incastri; niente sbalzi oltre "
            "45 gradi se si possono evitare.\n"
            "- Niente include, use o librerie esterne: solo i comandi di base di OpenSCAD.\n"
            "- Se la persona chiede una modifica, rimanda il codice completo aggiornato.")
    else:
        what = "laser" if area == "laser" else "CNC (fresatrice)"
        L.append(f"\nLe macchine ({what}) della persona:")
        for m in machines:
            bed = m.get("bed") or {}
            L.append(f"- {m.get('name')}: area di lavoro {_fmt(bed.get('x'))} x {_fmt(bed.get('y'))} mm")
        if not machines:
            L.append("- nessuna configurata: tieni il disegno entro 200 x 200 mm")
        L.append(
            "\nCome rispondi:\n"
            "- Se manca una misura importante, fai UNA domanda breve e fermati, senza codice.\n"
            "- Altrimenti: una o due frasi su cosa hai disegnato, poi TUTTO il codice in un solo blocco "
            "```openscad ... ```, poi la riga:\n"
            "NOME: nome-breve-senza-spazi\n"
            "\nRegole per il codice OpenSCAD:\n"
            "- Il disegno è 2D (square, circle, polygon, text, offset, translate, difference…): "
            "niente linear_extrude, niente cube o cylinder.\n"
            "- Misure in millimetri come variabili in cima, ognuna con un commento. Metti `$fn = 64;`.\n"
            "- Le linee da TAGLIARE (contorno e fori) e quelle da INCIDERE (scritte, decorazioni) vanno "
            "separate. Il file deve avere esattamente questa struttura:\n"
            "parte = 0; // 0 = tutto, 1 = da tagliare, 2 = da incidere\n"
            "module taglio() { /* contorno con i fori tolti con difference() */ }\n"
            "module incisione() { /* scritte e decorazioni; vuoto se non ce ne sono */ }\n"
            "if (parte == 1) taglio(); else if (parte == 2) incisione(); else { taglio(); incisione(); }\n"
            "- Scritte: text(\"...\", size=..., font=\"Liberation Sans:style=Bold\", halign=\"center\", "
            "valign=\"center\").\n"
            "- Niente include, use o librerie esterne.\n"
            "- Se la persona chiede una modifica, rimanda il codice completo aggiornato.")
        if area == "laser":
            L.append("- Il laser brucia circa 0.15 mm: per gli incastri usa una variabile `gioco = 0.1`. "
                     "Scritte alte almeno 4 mm.")
        else:
            L.append("- La fresa è tonda: usa `fresa = 3.175;` e arrotonda gli angoli interni del contorno con "
                     "offset(r=-fresa/2) offset(delta=fresa/2). Scritte alte almeno 6 mm.")
    L.append("\nFabCompass prova il tuo codice: se c'è un errore te lo rimanda e tu rispondi con il codice "
             "corretto completo. Non mandare mai in stampa e non comandare la macchina: lo fa la persona.")
    return "\n".join(L)


# --- lettura della risposta ------------------------------------------------

_CODE = re.compile(r"```[ \t]*(?:openscad|scad)?[ \t]*\r?\n(.*?)```", re.S | re.I)
_FIELD = re.compile(r"^\s*\**\s*(NOME|QUALITA|QUALITÀ|SUPPORTI)\s*\**\s*:\s*(.+?)\s*$", re.I | re.M)


def parse_reply(text: str) -> dict:
    codes = [c for c in _CODE.findall(text) if ";" in c]
    code = max(codes, key=len) if codes else None
    fields = {}
    for k, v in _FIELD.findall(text):
        k = k.upper().replace("À", "A")
        fields[k] = v.strip(" \t`*\"'")
    clean = _FIELD.sub("", _CODE.sub("", text)).strip()
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return {"code": code, "fields": fields, "text": clean}


def slug(text: str, fallback: str = "pezzo") -> str:
    t = unicodedata.normalize("NFKD", (text or "").replace("×", " ")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    t = "-".join(t.split("-")[:5])[:40].strip("-")
    return t or fallback


# --- OpenSCAD --------------------------------------------------------------

def _run_scad(exe: str, args: List[str], cwd: Path, timeout: float = 300.0) -> str:
    """Errore leggibile ("" se è andato bene)."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout,
                           cwd=str(cwd), creationflags=flags)
    except subprocess.TimeoutExpired:
        return "OpenSCAD ci mette troppo: semplifica il disegno (meno dettagli, $fn più basso)."
    err = (r.stderr or "") + (r.stdout or "")
    if r.returncode == 0:
        return ""
    lines = [ln for ln in err.splitlines()
             if "ERROR" in ln or "WARNING" in ln or "empty" in ln.lower()] or err.splitlines()[-5:]
    return " | ".join(dict.fromkeys(lines))[:900] or f"OpenSCAD si è fermato (codice {r.returncode})."


def _stl_size(stl: Path):
    import trimesh
    m = trimesh.load(str(stl), force="mesh")
    ext = m.bounds[1] - m.bounds[0]
    return [round(float(v), 1) for v in ext], float(m.bounds[0][2])


# --- controlli che un modello piccolo non sa fare da solo (non vede le foto)

_NUM = r"(\d+(?:[.,]\d+)?)"
_SIZE = re.compile(_NUM + r"\s*(?:mm)?\s*[x×]\s*" + _NUM + r"(?:\s*(?:mm)?\s*[x×]\s*" + _NUM + r")?\s*mm",
                   re.I)
_WORDS = {"un": 1, "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6,
          "otto": 8}
_HOLES = re.compile(r"\b(\d+|un|uno|una|due|tre|quattro|cinque|sei|otto)\s+for[oi]\b", re.I)


def wanted_size(prompt: str) -> Optional[List[float]]:
    """«80 × 40 mm», «60x40x25 mm» nella richiesta (la prima)."""
    m = _SIZE.search(prompt or "")
    if not m:
        return None
    return sorted(float(v.replace(",", ".")) for v in m.groups() if v)


def size_problem(prompt: str, got: List[float], only_smaller: bool = False) -> str:
    """only_smaller (stampa 3D): coperchi e pezzi messi uno accanto
    all'altro allargano il piatto; più piccolo di quanto chiesto no."""
    want = wanted_size(prompt)
    if not want:
        return ""
    have = sorted(got)
    if len(want) == 2 and len(have) == 3:
        have = have[1:]                      # 80 × 40 su un pezzo 3D: le due più grandi
    if len(want) != len(have):
        return ""
    if only_smaller and all(h >= w - max(1.0, 0.03 * w) for w, h in zip(want, have)):
        return ""
    if all(abs(w - h) <= max(1.0, 0.03 * w) for w, h in zip(want, have)):
        return ""
    return (f"la persona ha chiesto {' x '.join(f'{v:g}' for v in want)} mm ma il pezzo misura "
            f"{' x '.join(f'{v:g}' for v in have)} mm. Correggi le misure (scritte e decorazioni devono "
            "stare DENTRO il pezzo).")


def wanted_holes(prompt: str) -> int:
    m = _HOLES.search(prompt or "")
    if not m:
        return 0
    v = m.group(1).lower()
    return int(v) if v.isdigit() else _WORDS.get(v, 0)


def _bbox(shapes) -> Optional[tuple]:
    pts = [p for s in shapes for p in s[0]]
    if not pts:
        return None
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def flat_problem(prompt: str, cut_svg: Path, engrave_svg: Optional[Path]) -> str:
    from .claude_drawing import _load
    cut = _load(cut_svg, "cut")
    cb = _bbox(cut)
    if not cb:
        return "il contorno da tagliare è vuoto."
    if engrave_svg is not None:
        eb = _bbox(_load(engrave_svg, "engrave"))
        if eb and (eb[0] < cb[0] - 0.5 or eb[1] < cb[1] - 0.5 or eb[2] > cb[2] + 0.5 or eb[3] > cb[3] + 0.5):
            return ("le scritte o le decorazioni da incidere escono dal pezzo: spostale dentro il contorno "
                    "(per esempio con translate([larghezza/2, altezza/2]) per centrare il testo).")
    p = size_problem(prompt, [cb[2] - cb[0], cb[3] - cb[1]])
    if p:
        return p
    holes = wanted_holes(prompt)
    closed = sum(1 for s in cut if s[1])
    if holes and closed < holes + 1:
        return (f"la persona ha chiesto {holes} fori ma nel contorno da tagliare ce ne sono {max(0, closed - 1)}: "
                "togli i fori dal contorno con difference() { forma; translate([x, y]) circle(d=...); }.")
    return ""


# --- il lavoro --------------------------------------------------------------

def _emit(run: dict, kind: str, text: str, **extra) -> None:
    if kind == "step" and run["events"] and run["events"][-1].get("text") == text:
        return
    run["events"].append({"kind": kind, "text": text, **extra})


def start(prompt: str, workdir: Path, engine_url: str, system: str, session: Optional[str],
          openscad_exe: Optional[str], area: str = "fdm", machines: Optional[List[dict]] = None,
          presets: Optional[dict] = None, bed=None, prefs: Optional[dict] = None,
          transport=None, http_post: Optional[Callable] = None) -> dict:
    if area not in claude_runner.AREAS:
        raise ValueError("area non valida")
    prefs = prefs or load_prefs()
    if not prefs.get("model"):
        raise ValueError("Scegli il modello dell'IA locale nelle impostazioni (sotto la chat).")
    if not openscad_exe:
        raise ValueError("Serve OpenSCAD (gratuito): installalo e riprova.")
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("Scrivi cosa ti serve.")
    if len(prompt) > 4000:
        raise ValueError("Messaggio troppo lungo (massimo 4000 caratteri).")
    if session and not re.fullmatch(r"[0-9a-fA-F-]{8,64}", session):
        raise ValueError("conversazione non valida")
    with claude_runner._LOCK:
        if any(r["phase"] == "running" for r in claude_runner._RUNS.values()):
            raise ValueError("L'IA sta già lavorando: aspetta che finisca o fermala.")
    sess = _SESSIONS.get(session or "")
    if sess is None or sess.get("area") != area:
        session = uuid.uuid4().hex
        sess = {"area": area, "messages": [{"role": "system", "content": system}], "name": None}
        _SESSIONS[session] = sess
        for old in list(_SESSIONS)[:-20]:
            _SESSIONS.pop(old, None)
    else:
        sess["messages"][0] = {"role": "system", "content": system}   # stampanti aggiornate
    rid = uuid.uuid4().hex[:10]
    run = {"id": rid, "phase": "running", "events": [{"kind": "user", "text": prompt}],
           "session": session, "jobs": [], "drawings": [], "area": area, "started": time.time(),
           "result": None, "error": None, "cost": None, "provider": "local", "model": prefs["model"],
           "_proc": None, "_cancel": threading.Event()}
    with claude_runner._LOCK:
        claude_runner._RUNS[rid] = run
        for old in sorted(claude_runner._RUNS.values(), key=lambda r: r["started"])[:-claude_runner.MAX_RUNS]:
            claude_runner._RUNS.pop(old["id"], None)
    args = dict(prompt=prompt, workdir=workdir, engine_url=engine_url.rstrip("/"), sess=sess,
                exe=openscad_exe, machines=machines or [], presets=presets or {}, bed=bed,
                prefs=prefs, transport=transport, http_post=http_post)
    threading.Thread(target=_work, args=(run, args), daemon=True, name=f"local-ai-{rid}").start()
    return claude_runner.public(run)


def _work(run: dict, a: dict) -> None:
    try:
        _loop(run, a)
        if run["phase"] == "running":
            run["phase"] = "done"
    except LocalAIError as exc:
        if run["phase"] == "running":
            run["error"] = str(exc)
            run["phase"] = "error"
    except Exception as exc:  # pragma: no cover - imprevisti: si vede nella chat
        if run["phase"] == "running":
            run["error"] = f"Qualcosa è andato storto: {exc}"
            run["phase"] = "error"


def _remember(sess: dict, role: str, content: str) -> None:
    msgs = sess["messages"]
    msgs.append({"role": role, "content": content})
    if len(msgs) > MAX_HISTORY:
        del msgs[1:len(msgs) - MAX_HISTORY + 1]


def _loop(run: dict, a: dict) -> None:
    sess, cancel = a["sess"], run["_cancel"]
    area = run["area"]
    _remember(sess, "user", a["prompt"])
    for attempt in range(MAX_FIX + 1):
        _emit(run, "step", "L'IA locale pensa al pezzo" if attempt == 0 else "L'IA locale corregge il disegno")
        reply = chat(a["prefs"], sess["messages"], cancel, a["transport"])
        if cancel.is_set():
            return
        _remember(sess, "assistant", reply)
        p = parse_reply(reply)
        if p["text"] and attempt == 0:
            _emit(run, "text", p["text"])
        if not p["code"]:
            if attempt and not p["text"]:
                raise LocalAIError("L'IA locale non ha rimandato il codice corretto.")
            if attempt and p["text"]:
                _emit(run, "text", p["text"])
            return                                    # una domanda o una risposta
        name = sess.get("name") or slug(p["fields"].get("NOME") or a["prompt"])
        sess["name"] = name
        folder = a["workdir"] / name
        folder.mkdir(parents=True, exist_ok=True)
        scad = folder / f"{name}.scad"
        scad.write_text(p["code"].strip() + "\n", encoding="utf-8")
        _emit(run, "step", "Disegna il pezzo", file=scad.name)
        a["strict"] = attempt < MAX_FIX       # all'ultimo giro basta che funzioni
        problem = (_make_fdm if area == "fdm" else _make_flat)(run, a, folder, scad, p["fields"])
        if not problem:
            return
        if cancel.is_set():
            return
        if attempt == MAX_FIX:
            raise LocalAIError("L'IA locale non è riuscita a correggere il disegno: " + problem
                               + " Prova a descriverlo in un altro modo o con un modello più grande.")
        _emit(run, "step", "OpenSCAD ha trovato un problema: lo rimanda all'IA")
        _remember(sess, "user", "FabCompass ha provato il codice e c'è un problema: " + problem
                  + "\nCorreggilo e rimanda TUTTO il codice in un blocco ```openscad```.")


def _pick_preset(asked: str, presets: List[str]) -> Optional[str]:
    """La qualità come l'ha scritta il modello, anche abbreviata
    («Standard», «0.20mm Standard»…)."""
    a = asked.strip().lower()
    if not a:
        return None
    for p in presets:
        if p.lower() == a:
            return p
    for p in presets:
        if a in p.lower() or p.lower() in a:
            return p
    for w in ("standard", "draft", "fine", "strength", "bozza", "fine", "resistente"):
        if w in a:
            ww = {"bozza": "draft", "resistente": "strength"}.get(w, w)
            for p in presets:
                if ww in p.lower():
                    return p
    return None


def _post_job(a: dict, stl: Path, machine_id: str, fields: dict) -> dict:
    params = {}
    sup = (fields.get("SUPPORTI") or "auto").lower()
    params["supports"] = sup if sup in ("auto", "on", "off") else "auto"
    q = _pick_preset(fields.get("QUALITA") or "", a["presets"].get(machine_id) or [])
    if q:
        params["process_preset"] = q
    if a.get("http_post"):
        return a["http_post"](stl, machine_id, params)
    with httpx.Client(timeout=60.0) as c:
        r = c.post(a["engine_url"] + "/api/fdm/jobs", params=params,
                   data={"machine_id": machine_id},
                   files={"file": (stl.name, stl.read_bytes(), "model/stl")})
    if r.status_code >= 400:
        raise LocalAIError(f"FabCompass non ha preparato la stampa: {r.text[:300]}")
    return r.json()


def _make_fdm(run: dict, a: dict, folder: Path, scad: Path, fields: dict) -> str:
    stl = folder / f"{scad.stem}.stl"
    if stl.exists():
        stl.unlink()
    _emit(run, "step", "OpenSCAD crea il pezzo 3D")
    # il motore veloce (manifold) se la versione di OpenSCAD lo conosce;
    # gli errori VERI (con gli avvisi) tornano al modello
    err = _run_scad(a["exe"], ["--backend=manifold", "-o", stl.name, scad.name], folder)
    if err and "backend" in err.lower():
        err = _run_scad(a["exe"], ["-o", stl.name, scad.name], folder)
    if err or not stl.exists() or stl.stat().st_size <= 84:
        if "2d object" in err.lower():
            return err + " (Serve un pezzo 3D: usa cube, cylinder, linear_extrude…)"
        return err or "OpenSCAD non ha creato nessun oggetto 3D."
    try:
        size, zmin = _stl_size(stl)
    except Exception as exc:
        return f"il file STL non si legge ({exc})"
    machine = a["machines"][0] if a["machines"] else {"id": "fdm_generic", "bed": {}}
    bed = machine.get("bed") or {}
    bx, by, bz = (float(bed.get(k) or 0) for k in ("x", "y", "z"))
    if min(size) <= 0.1:
        return "il pezzo è piatto o vuoto: non ha spessore."
    if bx and by and (max(size[0], size[1]) > max(bx, by) or min(size[0], size[1]) > min(bx, by)
                      or (bz and size[2] > bz)):
        return (f"il pezzo misura {size[0]} x {size[1]} x {size[2]} mm e non entra nel piatto "
                f"({bx:g} x {by:g} x {bz:g} mm). Riducilo o dividilo.")
    if a.get("strict"):
        sp = size_problem(a["prompt"], size, only_smaller=True)
        if sp:
            return sp
    if abs(zmin) > 0.5:
        _emit(run, "text", f"(Il pezzo partiva da z = {zmin:.1f} mm: FabCompass lo appoggia sul piatto.)")
    _emit(run, "text", f"Misure del pezzo: {size[0]:g} × {size[1]:g} × {size[2]:g} mm.")
    _emit(run, "step", "Fa una foto del pezzo")
    _run_scad(a["exe"], ["-o", f"{scad.stem}.png", "--imgsize=900,700", "--viewall", "--autocenter",
                         scad.name], folder, 180.0)
    _emit(run, "step", "Chiede a FabCompass di preparare la stampa")
    job = _post_job(a, stl, machine["id"], fields)
    jid = str(job.get("id") or "")
    if jid:
        claude_runner._add_job(run, jid)
    sup = fields.get("SUPPORTI")
    q = _pick_preset(fields.get("QUALITA") or "", a["presets"].get(machine["id"]) or [])
    if q or sup:
        _emit(run, "text", "Impostazioni scelte dall'IA: " + ", ".join(
            x for x in (f"qualità {q}" if q else "", f"supporti {sup}" if sup else "") if x) + ".")
    return ""


def _make_flat(run: dict, a: dict, folder: Path, scad: Path, fields: dict) -> str:
    from . import claude_drawing
    name = scad.stem
    _emit(run, "step", "OpenSCAD crea il disegno 2D")
    parts = {}
    errs = []
    for n, fn in ((1, "taglio.svg"), (2, "incisione.svg")):
        out = folder / fn
        if out.exists():
            out.unlink()
        e = _run_scad(a["exe"], ["-D", f"parte={n}", "-o", fn, scad.name], folder, 180.0)
        if not e and out.exists() and out.stat().st_size > 0:
            parts[n] = f"{name}/{fn}"
        elif e and "empty" not in e.lower():
            errs.append(e)
    if errs and not parts:
        return errs[0]
    if 1 not in parts:
        return ("manca il contorno da tagliare: il modulo taglio() deve disegnare la forma del pezzo "
                "(2D, senza linear_extrude)." + (" Errore: " + errs[0] if errs else ""))
    if a.get("strict"):
        fp = flat_problem(a["prompt"], folder / "taglio.svg",
                          folder / "incisione.svg" if 2 in parts else None)
        if fp:
            return fp
    _emit(run, "step", "FabCompass controlla il disegno come lo vedrà la macchina")
    try:
        res = claude_drawing.make(a["workdir"], f"{name}/{name}.svg", parts.get(1), parts.get(2), None, a["bed"])
    except ValueError as exc:
        return str(exc)
    if any("non sono chiuse" in w or "non entra" in w for w in res["warnings"]):
        return " ".join(res["warnings"])
    claude_runner._add_drawing(run, res["drawing"])
    _emit(run, "text", f"Disegno pronto: {res['width_mm']:g} × {res['height_mm']:g} mm, "
                       f"{res['cut_shapes']} forme da tagliare e {res['engrave_shapes']} da incidere."
                       + ("".join(" " + w for w in res["warnings"])))
    return ""
