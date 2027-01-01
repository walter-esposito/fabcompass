"""Avvisi: stampa finita, problemi, spaghetti (2027-01-01).

Le macchine si leggono gia' ogni pochi secondi (ciclo delle ore di lavoro):
qui si guarda solo cosa e' cambiato da una lettura all'altra. Ogni avviso va
nell'elenco della pagina «Notifiche» e, con Web Push, ai telefoni che le
hanno attivate.

Non si avvisa di cio' che l'utente ha appena fatto lui (pausa e stop da
FabCompass), ne' di com'era la macchina prima che il motore partisse.

File: config.NOTIFY_PATH = {key, devices, kinds, watch, events}.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from .. import config
from . import webpush

log = logging.getLogger("orcaforge.notify")

KINDS = ("finished", "problem", "spaghetti", "lost")
KEEP = 60
LOST_S = 300.0        # sparita dalla rete durante un lavoro: si aspetta, puo' essere il Wi-Fi
OWN_S = 600.0         # per quanto un comando dell'utente spiega pausa e stop
BUSY = ("printing", "paused", "cancelling", "attention")
MAX_DEVICES = 20
RETRY_S = (5.0, 30.0, 120.0)

_LOCK = threading.RLock()
_SEEN: Dict[str, dict] = {}
_OWN: Dict[str, tuple] = {}
_POOL: Optional[ThreadPoolExecutor] = None


# --- file --------------------------------------------------------------------

def _load() -> Dict[str, Any]:
    try:
        d = json.loads(config.NOTIFY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    for k, t in (("devices", list), ("kinds", dict), ("watch", dict), ("events", list)):
        if not isinstance(d.get(k), t):
            d[k] = t()
    return d


def _save(d: Dict[str, Any]) -> None:
    p = config.NOTIFY_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _key(d: Dict[str, Any]) -> str:
    if not d.get("key"):
        d["key"] = webpush.new_key()
        _save(d)
    return d["key"]


# --- impostazioni ------------------------------------------------------------

def _device_id(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()[:12]


def info() -> Dict[str, Any]:
    with _LOCK:
        d = _load()
        return {"key": webpush.public_key(_key(d)),
                "kinds": {k: bool(d["kinds"].get(k, True)) for k in KINDS},
                "devices": [{"id": _device_id(s["endpoint"]), "name": s.get("name"), "added": s.get("added"),
                             "error": s.get("error")} for s in d["devices"]],
                "watch": {m: {"on": bool(w.get("on")), "pause": bool(w.get("pause"))} for m, w in d["watch"].items()},
                "events": d["events"][::-1]}


def subscribe(endpoint: str, p256dh: str, auth: str, name: str, lang: str) -> str:
    if not webpush.allowed(endpoint) or not webpush.check_keys(p256dh, auth):
        raise ValueError("Questo browser non ha dato un indirizzo valido per le notifiche.")
    with _LOCK:
        d = _load()
        old = next((s for s in d["devices"] if s["endpoint"] == endpoint), {})
        d["devices"] = [s for s in d["devices"] if s["endpoint"] != endpoint][-(MAX_DEVICES - 1):]
        d["devices"].append({"endpoint": endpoint, "p256dh": p256dh, "auth": auth, "name": name, "lang": lang,
                             "added": old.get("added") or time.strftime("%Y-%m-%d")})
        _save(d)
    return _device_id(endpoint)


def unsubscribe(device_id: str) -> None:
    with _LOCK:
        d = _load()
        keep = [s for s in d["devices"] if _device_id(s["endpoint"]) != device_id]
        if len(keep) != len(d["devices"]):
            d["devices"] = keep
            _save(d)


def set_kind(kind: str, on: bool) -> None:
    with _LOCK:
        d = _load()
        d["kinds"][kind] = on
        _save(d)


def set_watch(mid: str, on: bool, pause: bool) -> None:
    with _LOCK:
        d = _load()
        d["watch"][mid] = {"on": on, "pause": pause}
        _save(d)


def watch_for(mid: str) -> dict:
    return _load()["watch"].get(mid) or {}


def clear_events() -> None:
    with _LOCK:
        d = _load()
        d["events"] = []
        _save(d)


# --- testi -------------------------------------------------------------------

_TEXT = {
    "done": ("✅ {m}: finito", "✅ {m}: finished"),
    "error": ("⚠️ {m}: c'è un problema", "⚠️ {m}: there is a problem"),
    "paused": ("⏸ {m} è in pausa", "⏸ {m} is paused"),
    "attention": ("✋ {m} ti aspetta", "✋ {m} is waiting for you"),
    "stopped": ("⏹ {m}: lavoro interrotto", "⏹ {m}: job interrupted"),
    "lost": ("📡 {m} non risponde più", "📡 {m} stopped responding"),
    "spaghetti": ("🍝 {m}: la stampa si sta rovinando?", "🍝 {m}: is the print failing?"),
    "spaghetti_paused": ("🍝 {m}: stampa messa in pausa", "🍝 {m}: print paused"),
    "blind": ("📷 {m}: non vedo la stampa", "📷 {m}: I can't see the print"),
    "test": ("🔔 FabCompass", "🔔 FabCompass"),
}
_BODY = {
    "done": ("Puoi togliere il pezzo.", "You can remove the part."),
    "error": ("Guarda il display della macchina.", "Check the machine's display."),
    "paused": ("Guarda il display: può essere il filo finito o un cambio colore.",
               "Check the display: the filament may have run out, or it is a colour change."),
    "attention": ("Serve il tuo intervento per continuare.", "It needs you to continue."),
    "stopped": ("Si è fermata prima della fine.", "It stopped before the end."),
    "lost": ("Stava lavorando: controlla corrente e Wi-Fi.", "It was working: check power and Wi-Fi."),
    "spaghetti": ("La fotocamera vede fili sparsi o un pezzo staccato: guardala subito.",
                  "The camera sees loose strands or a detached part: check it now."),
    "spaghetti_paused": ("La fotocamera vede fili sparsi o un pezzo staccato. Se riprendi, non la fermo più da solo.",
                         "The camera sees loose strands or a detached part. If you resume, I won't pause it again."),
    "blind": ("Il controllo spaghetti non funziona: foto assente o troppo buia. Accendi la luce.",
              "Spaghetti detection isn't working: no picture, or too dark. Turn on the light."),
    "test": ("Le notifiche funzionano.", "Notifications are working."),
}
_KIND = {"done": "finished", "lost": "lost", "spaghetti": "spaghetti", "spaghetti_paused": "spaghetti"}

# dettagli che arrivano dagli stati delle macchine, per chi usa l'inglese
_DETAIL_EN = {
    "aspetta l'utensile": "waiting for the tool",
    "serve un intervento sul display": "action needed on the display",
    "errore di stampa": "print error",
    "la stampa si è interrotta: guarda il display": "the print was interrupted: check the display",
}


def _clean(name: Any) -> str:
    """Il nome che riconosce l'utente (come cleanName nella pagina)."""
    import re
    n = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    n = re.sub(r"(\.gcode)?(\.3mf)?$", "", re.sub(r"^fdm_[0-9a-f]{8}_", "", n), flags=re.I)
    return re.sub(r"_[0-9a-f]{8}$", "", n)[:80]


# --- cosa e' successo ----------------------------------------------------------

def note_command(mid: str, cmd: str) -> None:
    """«pause» o «cancel» chiesti da FabCompass: il cambio che segue non e'
    una notizia. «resume» chiude la pausa di prima."""
    if cmd == "resume":
        _OWN.pop(mid, None)
    else:
        _OWN[mid] = (cmd, time.monotonic())


def _own(mid: str, now: float, *cmds: str) -> bool:
    cmd, t = _OWN.get(mid, ("", -1e9))
    return cmd in cmds and now - t < OWN_S


def observe(mid: str, name: str, process: str, st: Dict[str, Any], now: Optional[float] = None) -> Optional[str]:
    """Una lettura. Ritorna l'avviso partito, se c'e'.

    st puo' avere, oltre allo stato: alert {it, en, kind} = motivo detto dalla
    macchina; outcome «done|stopped|error» = com'e' finito un lavoro CNC/laser."""
    now = time.monotonic() if now is None else now
    state = st.get("state")
    if state in (None, "not_configured"):
        return None
    with _LOCK:
        s = _SEEN.get(mid)
        alert = st.get("alert") or {}
        if state == "offline" and not alert:
            if s and s["busy"] and not s.get("lost"):
                s.setdefault("away", now)
                if now - s["away"] >= LOST_S:
                    s["lost"] = True
                    return _emit("lost", mid, name, process, s.get("file"))
            return None
        if s is None:
            # com'era prima che il motore partisse non e' una notizia
            _SEEN[mid] = {"busy": state in BUSY, "state": state, "file": st.get("file"), "p": st.get("progress"),
                          "alert": alert.get("it")}
            return None
        s.pop("away", None)
        s.pop("lost", None)
        was, before = s["busy"], s["state"]
        said, s["alert"] = s.get("alert"), alert.get("it")
        what = None
        if state in BUSY:
            s.pop("ended", None)
            if not was:
                s.update(busy=True, file=None, p=None)
            if state == "printing" and (not was or before == "paused"):
                _OWN.pop(mid, None)       # lavoro nuovo o ripreso: i comandi di prima non valgono piu'
            s["file"] = st.get("file") or s.get("file")
            if isinstance(st.get("progress"), (int, float)):
                s["p"] = st["progress"]
            quiet = alert.get("kind") == "user" or _own(mid, now, "pause", "cancel")
            if state == "paused" and before != "paused" and process == "fdm" and not quiet:
                what = "spaghetti" if alert.get("kind") == "spaghetti" else "paused"
            elif state == "attention" and before != "attention":
                what = "attention"
            elif alert and alert.get("it") != said and not quiet:
                # motivo arrivato dopo la pausa, o avviso a stampa in corso
                what = "spaghetti" if alert.get("kind") == "spaghetti" else "error"
        elif state in ("error", "offline"):
            quiet = alert.get("kind") == "user" or before == "cancelling" or _own(mid, now, "cancel")
            if not quiet and (was or (alert and alert.get("it") != said)):
                what = "error"
            s["busy"] = False
        elif was:
            outcome = st.get("outcome") or ("done" if st.get("detail") == "stampa completata" else None)
            if outcome is None and not s.get("ended"):
                # appena ricollegata una stampante puo' sembrare libera: si riguarda
                s["ended"] = True
                return None
            if outcome is None:
                outcome = "done" if (s.get("p") or 0) >= 0.95 else "stopped"
            s["busy"] = False
            s.pop("ended", None)
            quiet = before == "cancelling" or alert.get("kind") == "user" or _own(mid, now, "cancel") or (process != "fdm" and outcome == "stopped")
            what = outcome if outcome == "done" or not quiet else None
            if outcome == "done" and quiet and not st.get("outcome") and st.get("detail") != "stampa completata":
                what = None                # fermata da FabCompass quasi alla fine
        s["state"] = state
        if what is None:
            return None
        detail = st.get("detail") if what in ("error", "attention", "paused") else None
        reason = (alert["it"], alert.get("en") or alert["it"]) if alert and what not in ("done", "stopped") else (
            (detail, _DETAIL_EN.get(detail, detail)) if detail else None)
        return _emit(what, mid, name, process, s.get("file"), reason)


def watch_event(mid: str, name: str, what: str) -> None:
    """Dal controllo con la fotocamera (failure_watch): alarm, paused, blind."""
    s = _SEEN.get(mid) or {}
    if what == "paused":
        note_command(mid, "pause")
    _emit({"alarm": "spaghetti", "paused": "spaghetti_paused"}.get(what, "blind"), mid, name, "fdm", s.get("file"))


def _emit(what: str, mid: str, name: str, process: str, file: Any, reason=None) -> str:
    kind = _KIND.get(what, "problem")
    job = _clean(file)
    ev: Dict[str, Any] = {"what": what, "kind": kind, "machine_id": mid, "process": process, "t": int(time.time())}
    for i, lang in enumerate(("it", "en")):
        body = str(reason[i]) if reason else _BODY[what][i]
        body = body[:1].upper() + body[1:200]
        ev[lang] = {"title": _TEXT[what][i].format(m=name), "body": f"{job} · {body}" if job else body}
    with _LOCK:
        d = _load()
        if not d["kinds"].get(kind, True):
            return what
        last = d["events"][-1]["id"] if d["events"] else 0
        ev["id"] = max(int(time.time() * 1000), last + 1)
        d["events"] = (d["events"] + [ev])[-KEEP:]
        _save(d)
        devices = bool(d["devices"])
    log.info("avviso %s: %s", what, mid)
    if devices:
        _pool().submit(_deliver_all, ev)
    return what


# --- consegna ------------------------------------------------------------------

def _pool() -> ThreadPoolExecutor:
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="notifiche")
    return _POOL


def _message(ev: dict, lang: str) -> dict:
    mid = ev.get("machine_id")
    return {**ev["en" if lang == "en" else "it"], "tag": f"{mid}-{ev['id']}",
            "url": f"/m/macchine/{mid}" if mid else "/m/notifiche"}


def _deliver_all(ev: dict, only: Optional[str] = None, retries=RETRY_S) -> List[dict]:
    import httpx
    d = _load()
    key, out = _key(d), []
    todo = [s for s in d["devices"] if only is None or _device_id(s["endpoint"]) == only]
    with httpx.Client(timeout=15) as client:
        for n in range(len(retries) + 1):
            again = []
            for s in todo:
                did, error = _device_id(s["endpoint"]), None
                try:
                    webpush.send(s, _message(ev, s.get("lang") or "it"), key, client)
                except webpush.PushError as exc:
                    error = str(exc)
                    if exc.retry and n < len(retries):
                        again.append(s)
                        continue
                    if exc.gone:
                        unsubscribe(did)
                except Exception as exc:  # noqa: BLE001 - un telefono non blocca gli altri
                    log.warning("notifica non inviata", exc_info=True)
                    error = type(exc).__name__
                _note_result(did, error)
                out.append({"id": did, "error": error})
            if not again:
                break
            todo = again
            time.sleep(retries[n])
    return out


def _note_result(did: str, error: Optional[str]) -> None:
    with _LOCK:
        d = _load()
        for s in d["devices"]:
            if _device_id(s["endpoint"]) == did and s.get("error") != error:
                s["error"] = error
                _save(d)


def test(device_id: str) -> Optional[str]:
    """Notifica di prova. Ritorna l'errore, o None se e' partita."""
    ev = {"id": int(time.time() * 1000), "machine_id": None,
          **{lg: {"title": _TEXT["test"][i], "body": _BODY["test"][i]} for i, lg in enumerate(("it", "en"))}}
    out = _deliver_all(ev, only=device_id, retries=())
    return out[0]["error"] if out else "questo telefono non è registrato"
