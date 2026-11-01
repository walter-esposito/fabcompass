"""Client Bambu Lab via rete LAN (senza cloud).

Riferimenti protocollo (docs del progetto OpenBambuAPI,
Doridian/OpenBambuAPI — l'URL trysmtd/OpenBambuAPI non esiste):
- docs/mqtt.md: broker locale `mqtt://{IP}:8883`, TLS obbligatorio,
  utente `bblp`, password = access code LAN. Il codice di accesso serve
  quindi per l'autenticazione MQTT (username_pw_set) e NON nel payload
  JSON. Topic: `device/{uuid}/report` (stampante -> engine) e
  `device/{uuid}/request` (engine -> stampante). Payload richiesta:
  {"print": {"sequence_id": "...", "command": "...", "param": ""}};
  comandi (QoS 1): pause, resume, stop (annulla), gcode_file (avvia:
  param = nome file gia' presente sulla stampante).
- docs/ftp.md: `ftps://{IP}:990` (TLS implicito), stesso utente `bblp`
  + access code. Il doc NON specifica la cartella remota di
  destinazione: e' un parametro (ftp_upload_dir, default "/") da
  verificare su hardware reale.
- docs/tls.md: il certificato della stampante e' emesso dalla CA Bambu
  Lab e ha CN = seriale (non IP): check_hostname e' disattivato; la CA
  si puo' fornire per mantenere la validazione a catena.
"""

from __future__ import annotations

import asyncio
import ftplib
import json
import ssl
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import paho.mqtt.client as mqtt

from .base import (
    NotConfiguredError,
    PrinterConnection,
    PrinterOfflineError,
    PrinterStatus,
    make_status,
)

LAN_USER = "bblp"         # docs/mqtt.md + docs/ftp.md (OpenBambuAPI)
MQTT_PORT = 8883          # docs/mqtt.md
FTP_PORT = 990            # docs/ftp.md (NON 21)
DEFAULT_FTP_DIR = "/"     # docs/ftp.md non specifica la cartella remota
CONNECT_TIMEOUT_S = 10

# Comandi di controllo (docs/mqtt.md, payload {"print": {...}}).
_CMD_PAUSE = "pause"       # print.pause
_CMD_RESUME = "resume"     # print.resume
_CMD_STOP = "stop"         # print.stop -> annulla la stampa
_CMD_START = "gcode_file"  # print.gcode_file; param = nome file remoto

# Stato "print" del topic report -> stato OrcaForge. X1: gcode_state
# IDLE/RUNNING/PAUSED/FINISH/STOP; mapping difensivo anche per codici
# numerici e per i nomi alternativi dei campi.
_STATE_MAP = {
    "IDLE": "idle",
    "IDLE_": "idle",
    "RUNNING": "printing",
    "PRINTING": "printing",
    "PAUSED": "paused",
    "PAUSE": "paused",
    "STOP": "cancelling",
    "CANCELLING": "cancelling",
    "CANCEL": "cancelling",
    "FINISH": "idle",
    "FINISHED": "idle",
    "COMPLETE": "idle",
    "ERROR": "error",
}
_STATE_NUM = {0: "idle", 1: "printing", 2: "paused", 3: "cancelling", 4: "error"}


def normalize_report(payload: Dict[str, Any]) -> PrinterStatus:
    """Normalizza il payload "print" del topic report in PrinterStatus.

    Campi X1 (docs/mqtt.md): gcode_state, gcode_file, mc_percent (0..100),
    mc_remaining_time (secondi), nozzle_temper, bed_temper. In
    difensivo sono accettati anche i nomi alternativi: print_state,
    print_percent, v_gcode_states, v_temperature_actual_0/1,
    gcode_file_name, remain_time.
    """
    print_payload = payload.get("print") if isinstance(payload, dict) else None
    if not isinstance(print_payload, dict):
        print_payload = payload if isinstance(payload, dict) else {}
    state, detail = _state_from(print_payload)
    remaining = _num(print_payload, ("mc_remaining_time", "remain_time"))
    return make_status(
        True,
        state,
        progress=_progress_from(print_payload),
        file=_str(print_payload, ("gcode_file", "gcode_file_name", "v_gcode_file")),
        nozzle_temp=_num(print_payload, ("nozzle_temper", "v_temperature_actual_0")),
        bed_temp=_num(print_payload, ("bed_temper", "v_temperature_actual_1")),
        time_remaining_min=remaining / 60.0 if remaining else None,
        detail=detail,
    )


def _state_from(print_payload: Dict[str, Any]):
    """(stato OrcaForge, detail) dal campo stato del report."""
    raw = None
    for key in ("gcode_state", "v_gcode_states", "print_state"):
        value = print_payload.get(key)
        if value not in (None, ""):
            raw = value
            break
    if raw is None:
        return "idle", None
    if isinstance(raw, str):
        key = raw.strip().upper()
        state = _STATE_MAP.get(key)
        if state is None:
            return "idle", f"stato non riconosciuto: {raw}"
        if key in ("FINISH", "FINISHED", "COMPLETE"):
            return state, "stampa completata"
        if key == "ERROR":
            return state, "errore di stampa"
        return state, None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        state = _STATE_NUM.get(int(raw))
        if state is None:
            return "idle", f"stato non riconosciuto: {int(raw)}"
        return state, None
    return "idle", f"stato non riconosciuto: {raw!r}"


def _progress_from(print_payload: Dict[str, Any]) -> Optional[float]:
    """0..1; mc_percent/print_percent sono 0..100 (docs/mqtt.md)."""
    for key in ("mc_percent", "print_percent"):
        value = _num(print_payload, (key,))
        if value is not None:
            return max(0.0, min(1.0, value / 100.0))
    value = _num(print_payload, ("progress",))
    if value is None:
        return None
    return max(0.0, min(1.0, value / 100.0 if value > 1.0 else value))


def _num(d: Dict[str, Any], keys: tuple) -> Optional[float]:
    for key in keys:
        value = d.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return float(value)
    return None


def _str(d: Dict[str, Any], keys: tuple) -> Optional[str]:
    for key in keys:
        value = d.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _build_tls_context(ca_cert: Optional[str]) -> ssl.SSLContext:
    """Context TLS per MQTT/FTPS (vedi docs/tls.md del progetto)."""
    ctx = ssl.create_default_context(cafile=ca_cert)
    # CN del certificato stampante = seriale, non IP -> check_hostname off
    ctx.check_hostname = False
    return ctx


class BambuLanClient(PrinterConnection):
    """Connessione Bambu Lab LAN: MQTT TLS 8883 (stato/controlli) +
    FTPS 990 (upload file). Nessun cloud, solo broker locale della
    stampante."""

    def __init__(
        self,
        host: str,
        uuid: str,
        access_code: str,
        *,
        ca_cert: Optional[str] = None,
        mqtt_factory: Optional[Callable[["BambuLanClient"], Any]] = None,
        ftp_upload_dir: str = DEFAULT_FTP_DIR,
    ) -> None:
        if not host or not uuid or not access_code:
            raise NotConfiguredError(
                "bambu_lan: connection richiede host, uuid e access_code"
            )
        self._host = host
        self._uuid = uuid
        # access code = password di autenticazione MQTT/FTPS (docs/mqtt.md)
        self._access_code = access_code
        self._ca_cert = ca_cert
        self._mqtt_factory = mqtt_factory or _create_mqtt_client
        self._ftp_upload_dir = ftp_upload_dir
        self._mqtt: Any = None
        self._report: Dict[str, Any] = {}
        self._seq = 0

    # ------------------------------------------------------------- MQTT

    @property
    def _topic_report(self) -> str:
        return f"device/{self._uuid}/report"

    @property
    def _topic_request(self) -> str:
        return f"device/{self._uuid}/request"

    def _ensure_connected(self) -> None:
        if self._mqtt is not None and self._mqtt.is_connected():
            return
        client = self._mqtt_factory(self)
        self._mqtt = client
        if not client.is_connected():
            raise PrinterOfflineError(f"bambu {self._host}: MQTT non connesso")

    def _on_message(self, _client, _userdata, message) -> None:
        """Callback paho: memorizza l'ultimo report della stampante."""
        topic = str(getattr(message, "topic", ""))
        if not topic.endswith("/report"):
            return
        try:
            payload = json.loads(message.payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return
        if isinstance(payload, dict):
            self.handle_report(payload)

    def handle_report(self, payload: Dict[str, Any]) -> None:
        """Aggiorna lo stato noto dall'ultimo payload report (anche da test)."""
        if not isinstance(payload, dict):
            return
        print_payload = payload.get("print")
        if isinstance(print_payload, dict):
            self._report = print_payload

    def _send_command(self, command: str, param: str = "") -> None:
        self._ensure_connected()
        # Payload richiesta (docs/mqtt.md): {"print": {sequence_id,
        # command, param}}; QoS 1 per i controlli.
        payload = {
            "print": {
                "sequence_id": str(self._seq),
                "command": command,
                "param": param,
            }
        }
        self._seq += 1
        info = self._mqtt.publish(
            self._topic_request, json.dumps(payload).encode("utf-8"), qos=1
        )
        if getattr(info, "rc", 1) != 0:
            raise PrinterOfflineError(
                f"bambu {self._host}: publish MQTT fallito "
                f"(rc={getattr(info, 'rc', '?')})"
            )

    # ------------------------------------------------------------- pubblico

    async def health(self) -> bool:
        try:
            await asyncio.to_thread(self._ensure_connected)
            return True
        except Exception:
            return False


    def close(self) -> None:
        """Chiude il loop MQTT del client throwaway (best-effort, mai
        solleva): evita loop aperti dopo un test di raggiungibilita'."""
        mqtt_client = self._mqtt
        if mqtt_client is None:
            return
        self._mqtt = None
        try:
            mqtt_client.loop_stop()
        except Exception:
            pass

    async def get_status(self) -> PrinterStatus:
        try:
            await asyncio.to_thread(self._ensure_connected)
        except PrinterOfflineError as exc:
            return make_status(False, "offline", detail=str(exc))
        except Exception as exc:
            return make_status(False, "offline", detail=f"non raggiungibile: {exc}")
        return normalize_report(self._report)

    async def start(self, file: str) -> None:
        # gcode_file (docs/mqtt.md): avvia il file gia' sulla stampante
        await self._send_command_async(_CMD_START, file)

    async def pause(self) -> None:
        await self._send_command_async(_CMD_PAUSE)

    async def resume(self) -> None:
        await self._send_command_async(_CMD_RESUME)

    async def cancel(self) -> None:
        await self._send_command_async(_CMD_STOP)

    async def _send_command_async(self, command: str, param: str = "") -> None:
        try:
            await asyncio.to_thread(self._send_command, command, param)
        except PrinterOfflineError:
            raise
        except Exception as exc:
            raise PrinterOfflineError(
                f"bambu {self._host}: errore MQTT: {exc}"
            ) from exc

    async def upload_file(self, local_path: str) -> str:
        return await asyncio.to_thread(self._ftp_upload, local_path)

    # ------------------------------------------------------------- FTP

    def _ftp_upload(self, local_path: str) -> str:
        path = Path(local_path)
        if not path.is_file():
            raise PrinterOfflineError(
                f"upload_file: file locale assente: {local_path}"
            )
        name = path.name
        # FTPS = TLS implicito su 990 (docs/ftp.md), utente bblp +
        # access code LAN; cartella remota non specificata dal doc.
        try:
            ftp = ftplib.FTPS(
                self._host,
                FTP_PORT,
                context=_build_tls_context(self._ca_cert),
                timeout=CONNECT_TIMEOUT_S,
            )
        except OSError as exc:
            raise PrinterOfflineError(
                f"bambu {self._host}: FTPS non raggiungibile: {exc}"
            ) from exc
        try:
            ftp.login(LAN_USER, self._access_code)
            if self._ftp_upload_dir not in ("", "/"):
                ftp.cwd(self._ftp_upload_dir)
            with path.open("rb") as fh:
                ftp.storbinary(f"STOR {name}", fh)
        except ftplib.all_errors as exc:
            raise PrinterOfflineError(f"bambu {self._host}: errore FTPS: {exc}") from exc
        finally:
            try:
                ftp.quit()
            except OSError:
                pass
        return name


def _create_mqtt_client(owner: "BambuLanClient") -> "mqtt.Client":
    """Costruisce e avvia il client MQTT TLS (paho v2) verso la stampante.

    Fonte: docs/mqtt.md (OpenBambuAPI) — mqtt://{IP}:8883, TLS, utente
    `bblp`, password = access code LAN. I test iniettano un'altra
    factory (mqtt_factory) e non usano mai questa.
    """
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id="orcaforge",
    )
    client.username_pw_set(LAN_USER, owner._access_code)
    client.tls_set_context(_build_tls_context(owner._ca_cert))
    client.on_message = owner._on_message

    done = threading.Event()
    outcome: Dict[str, Any] = {}

    def _on_connect(_c, _ud, _flags, reason_code, _properties=None):
        # firma callback paho v2 (CallbackAPIVersion.VERSION2)
        outcome["reason"] = reason_code
        done.set()

    client.on_connect = _on_connect
    try:
        client.connect(owner._host, MQTT_PORT, keepalive=30)
    except OSError as exc:
        raise PrinterOfflineError(
            f"bambu {owner._host}: MQTT non raggiungibile: {exc}"
        ) from exc
    client.loop_start()
    if not done.wait(CONNECT_TIMEOUT_S):
        client.loop_stop()
        raise PrinterOfflineError(f"bambu {owner._host}: timeout connessione MQTT")
    reason = outcome.get("reason")
    if reason is None or getattr(reason, "is_failure", False):
        client.loop_stop()
        raise PrinterOfflineError(f"bambu {owner._host}: MQTT rifiutato ({reason})")
    return client
