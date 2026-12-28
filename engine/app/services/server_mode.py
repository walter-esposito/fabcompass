"""Modalita' server e accesso dal telefono con Tailscale (2026-12-23).

Modalita' server (solo programma installato su Windows): FabCompass parte
con Windows nascosto accanto all'orologio, chiudere la finestra non ferma
il motore e il PC non va in sospensione (lo schermo si puo' spegnere).
Qui si scrivono la scelta (config.SERVER_PATH) e l'avvio automatico
(chiave Run dell'utente); icona, finestra e sospensione le gestisce la
finestra Tauri (src-tauri/src/lib.rs), che rilegge il file ogni 2 secondi.

Non e' un servizio di Windows: un servizio gira prima dell'accesso e con un
altro utente, quindi non puo' avere l'icona e non vede i dati di
~/.orcaforge. Serve percio' che l'utente abbia fatto l'accesso a Windows.

Telefono: il motore ascolta SOLO su 127.0.0.1. `tailscale serve` inoltra
https://nomepc.rete.ts.net alla porta locale, e solo ai dispositivi della
rete Tailscale. RemoteGuard rifiuta le richieste inoltrate che non sono
dell'utente che ha attivato l'accesso (dispositivi condivisi con altri,
Funnel aperto su internet).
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
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs

from .. import config

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "FabCompass"
HTTPS_PORTS = (443, 8443, 10000)
_LOCK = threading.Lock()


class ServerError(RuntimeError):
    """Messaggio gia' pronto per l'utente; url = pagina da aprire, se serve."""

    def __init__(self, text: str, url: Optional[str] = None):
        super().__init__(text)
        self.url = url


# --- scelte salvate ----------------------------------------------------------

def load() -> Dict[str, Any]:
    try:
        data = json.loads(config.SERVER_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(**changes: Any) -> Dict[str, Any]:
    with _LOCK:
        data = {**load(), **changes}
        p = config.SERVER_PATH
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)      # la finestra lo legge di continuo: mai a meta'
        return data


# --- modalita' server --------------------------------------------------------

def shell_exe() -> Optional[str]:
    """Il programma con la finestra: ce lo dice lui quando avvia il motore."""
    exe = os.environ.get("ORCAFORGE_SHELL_EXE") or ""
    return exe if exe and Path(exe).is_file() else None


def supported() -> bool:
    return sys.platform == "win32" and shell_exe() is not None


def _set_autostart(command: Optional[str]) -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if command:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


def set_enabled(on: bool) -> None:
    if not supported():
        raise ServerError("La modalità server c'è solo nel programma installato su Windows.")
    try:
        _set_autostart(f'"{shell_exe()}" --server' if on else None)
    except OSError as exc:
        raise ServerError(f"Windows non mi lascia cambiare l'avvio automatico: {exc}") from exc
    _save(enabled=on)


# --- Tailscale ---------------------------------------------------------------

def tailscale_exe() -> Optional[str]:
    found = shutil.which("tailscale")
    if found:
        return found
    mac = Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale")
    if sys.platform == "darwin" and mac.is_file():
        return str(mac)
    for base in (os.environ.get("ProgramFiles"), r"C:\Program Files"):
        p = Path(base) / "Tailscale" / "tailscale.exe" if base else None
        if p and p.is_file():
            return str(p)
    return None


def _flags() -> dict:
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def _run(args: List[str], timeout: float = 10) -> Tuple[int, str]:
    """(codice, testo). Allo scadere del tempo codice -1 e quanto scritto fin
    li': `tailscale serve` resta in attesa se la rete non e' abilitata, e
    l'indirizzo per abilitarla e' gia' stato stampato."""
    exe = tailscale_exe()
    if not exe:
        raise ServerError("Tailscale non è installato su questo PC.")
    try:
        proc = subprocess.Popen([exe, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, **_flags())
    except OSError as exc:
        raise ServerError(f"Tailscale non parte: {exc}") from exc
    try:
        out, _ = proc.communicate(timeout=timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()
        code = -1
    return code, (out or b"").decode("utf-8", "replace")


def _json(args: List[str]) -> dict:
    _code, text = _run(args)
    start = text.find("{")     # prima puo' esserci un avviso di versione
    try:
        data = json.JSONDecoder().raw_decode(text[start:])[0] if start >= 0 else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _engine_port() -> int:
    return int(os.environ.get("ORCAFORGE_PORT", "8000"))


def _is_ours(web: dict) -> bool:
    """Questa voce di `serve` porta la pagina principale al nostro motore?"""
    proxy = str(((web.get("Handlers") or {}).get("/") or {}).get("Proxy") or "")
    return re.fullmatch(rf"(http://)?(127\.0\.0\.1|localhost):{_engine_port()}/?", proxy) is not None


def _port_of(hostport: str) -> int:
    return int(hostport.rsplit(":", 1)[1])


def _serve_ports(serve: dict) -> Tuple[Optional[int], List[int]]:
    """(porta gia' nostra, porte occupate da altro)"""
    mine: Optional[int] = None
    busy = {int(p) for p in (serve.get("TCP") or {})}
    for hostport, web in (serve.get("Web") or {}).items():
        port = _port_of(hostport)
        busy.add(port)
        if _is_ours(web or {}) and mine is None:
            mine = port
    busy.discard(mine)      # type: ignore[arg-type]
    return mine, sorted(busy)


def _login(st: dict) -> Optional[str]:
    me = st.get("Self") or {}
    if me.get("Tags"):
        return None         # PC con etichetta: non appartiene a un utente
    user = (st.get("User") or {}).get(str(me.get("UserID"))) or {}
    return user.get("LoginName") or None


def _url(host: str, port: int) -> str:
    return f"https://{host}" + ("" if port == 443 else f":{port}")


def tailscale_status() -> Dict[str, Any]:
    out: Dict[str, Any] = {"installed": tailscale_exe() is not None, "connected": False, "state": None,
                           "serving": False, "url": None, "public": False, "phones": []}
    if not out["installed"]:
        return out
    st = _json(["status", "--json"])
    out["state"] = st.get("BackendState")
    out["connected"] = out["state"] == "Running"
    if not out["connected"]:
        return out
    me = st.get("Self") or {}
    host = str(me.get("DNSName") or "").rstrip(".")
    for p in (st.get("Peer") or {}).values():
        if str(p.get("OS", "")).lower() in ("ios", "android") and p.get("UserID") == me.get("UserID"):
            out["phones"].append({"name": p.get("HostName") or "", "os": p.get("OS"),
                                  "online": bool(p.get("Online"))})
    serve = _json(["serve", "status", "--json"])
    mine, _busy = _serve_ports(serve)
    if mine and host:
        # serve attivato a mano: senza l'utente salvato RemoteGuard rifiuta tutti
        out["serving"] = bool(load().get("remote_owner"))
        out["url"] = _url(host, mine)
        out["public"] = any(on and _port_of(h) == mine for h, on in (serve.get("AllowFunnel") or {}).items())
    return out


def remote_on() -> None:
    st = _json(["status", "--json"])
    if st.get("BackendState") != "Running":
        raise ServerError("Tailscale non è collegato: aprilo su questo PC e fai l'accesso.")
    owner = _login(st)
    if not owner:
        raise ServerError("Non riesco a capire di chi è questo PC nella rete Tailscale "
                          "(ha un'etichetta?): senza saperlo non apro l'accesso.")
    mine, busy = _serve_ports(_json(["serve", "status", "--json"]))
    if mine is None:
        free = [p for p in HTTPS_PORTS if p not in busy]
        if not free:
            raise ServerError("Tailscale su questo PC pubblica già altre pagine su tutte le porte che posso usare.")
        code, text = _run(["serve", "--bg", "--yes", f"--https={free[0]}", f"http://127.0.0.1:{_engine_port()}"],
                          timeout=20)
        link = re.search(r"https://login\.tailscale\.com/\S+", text)
        if code != 0 and link:
            raise ServerError("Manca un permesso nella tua rete Tailscale: apri la pagina, conferma, "
                              "poi torna qui e premi di nuovo «Attiva».", link.group(0))
        if code != 0:
            last = [ln.strip() for ln in text.splitlines() if ln.strip()]
            raise ServerError("Tailscale non ha attivato l'accesso: " + (last[-1] if last else "nessuna risposta"))
    _save(remote_owner=owner)


def remote_off() -> None:
    # prima si chiude la porta nel motore: vale anche se Tailscale non risponde
    _save(remote_owner=None)
    mine, _busy = _serve_ports(_json(["serve", "status", "--json"]))
    if mine is not None:
        code, text = _run(["serve", f"--https={mine}", "off"])
        if code != 0:
            raise ServerError("L'accesso è bloccato, ma Tailscale non ha tolto l'indirizzo: " + text.strip()[-200:])


# --- chi puo' entrare --------------------------------------------------------

_REMOTE_HEADERS = (b"tailscale-user-login", b"tailscale-headers-info", b"x-forwarded-for",
                   b"x-forwarded-host", b"x-forwarded-proto", b"forwarded")


def is_remote(headers: Dict[bytes, bytes]) -> bool:
    """Arriva da `tailscale serve` (o da un altro inoltro) e non da questo PC."""
    return any(h in headers for h in _REMOTE_HEADERS)


# --- laser e CNC da lontano --------------------------------------------------
# Dal telefono cio' che muove una macchina o accende un laser parte solo se
# l'utente conferma di esserci davanti (richiesta del 2026-12-24): la pagina
# lo chiede e ripete la richiesta con questa intestazione. Pausa, stop, file
# e simulazioni restano liberi. Sotto cnc/machines e galvo vale il contrario
# del solito: un comando nuovo nasce bloccato, i sicuri sono elencati.

PRESENCE_HEADER = b"x-fabcompass-presente"
PRESENCE_TEXT = ("Laser e CNC partono dal telefono solo se confermi di essere davanti alla macchina.")
_MACHINE = re.compile(r"^/api/(cnc/machines|galvo)/[^/]+/(.+?)/?$")
_MACHINE_SAFE = {"pause", "stop", "hold", "disconnect", "connection", "output",
                 "files", "files/upload", "files/upload-job"}
_LASER = re.compile(r"^/api/laser/(machines/[^/]+/send|jobs/[^/]+/frame|rotary/turn"
                    r"|metalcolor/galvo/.+|metalcolor/lens/(square|use))/?$")


def needs_presence(method: str, path: str, query: str = "") -> bool:
    if method in ("GET", "HEAD", "OPTIONS"):
        return False
    m = _MACHINE.match(path)
    if not (m and m.group(2) not in _MACHINE_SAFE) and not _LASER.match(path):
        return False
    if path.rstrip("/").endswith(("/send", "/frame")) and not path.startswith(("/api/galvo", "/api/laser/metalcolor")):
        # dry_run manca = simulazione (il default di queste rotte)
        values = parse_qs(query, keep_blank_values=True).get("dry_run", ["true"])
        return any(v.lower() != "true" for v in values)
    return True


def presence_missing(headers: Dict[bytes, bytes]) -> bool:
    return is_remote(headers) and headers.get(PRESENCE_HEADER) != b"si"


class RemoteGuard:
    """ASGI puro (niente BaseHTTPMiddleware: rovinerebbe i flussi delle
    telecamere). Le richieste di questo PC passano senza controlli."""

    _TTL = 2.0

    def __init__(self, app):
        self.app = app
        self._owner: Optional[str] = None
        self._path: Optional[Path] = None
        self._t = 0.0

    def _allowed(self) -> Optional[str]:
        now = time.monotonic()
        if now - self._t > self._TTL or self._path != config.SERVER_PATH:
            self._owner = load().get("remote_owner")
            self._t, self._path = now, config.SERVER_PATH
        return self._owner

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            headers = dict(scope.get("headers") or [])
            if is_remote(headers):
                login = headers.get(b"tailscale-user-login", b"").decode("latin-1").strip().casefold()
                owner = (self._allowed() or "").casefold()
                if not login or login != owner:
                    return await self._refuse(scope, send, 403, (
                        "Accesso non permesso: su questo FabCompass entra solo chi ha attivato "
                        "l'accesso dal telefono, con lo stesso account Tailscale."))
                if (scope["type"] == "http" and presence_missing(headers) and needs_presence(
                        scope["method"], scope["path"], scope.get("query_string", b"").decode("latin-1"))):
                    return await self._refuse(scope, send, 428, PRESENCE_TEXT)
        return await self.app(scope, receive, send)

    @staticmethod
    async def _refuse(scope, send, status: int, text: str) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        body = json.dumps({"detail": text}, ensure_ascii=False).encode("utf-8")
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json; charset=utf-8"),
                                (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
