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
  si puo' fornire per mantenere la validazione a catena. Default: la CA
  pubblica "BBL CA" inclusa in certs/bambu_lab_ca.pem (stessa di
  OrcaSlicer resources/cert/printer.cer): con le sole CA di sistema
  l'handshake fallisce sempre (verificato su A1 mini reale: 8883/990/6000
  -> CERTIFICATE_VERIFY_FAILED; con BBL CA -> OK).
- docs/mqtt.md: A1/P1 inviano nel report solo i campi cambiati: dopo la
  subscribe si chiede {"pushing": {"command": "pushall"}} e i report
  successivi vengono fusi (merge) sullo stato noto.
- docs/ftp.md: FTPS con TLS *implicito* (handshake appena aperto il
  socket), non AUTH TLS esplicito come ftplib.FTPS di default.
- docs/video.md: fotocamera A1/P1 = stream JPEG proprietario su TLS
  porta 6000: pacchetto di auth da 80 byte (header 16 byte + utente
  "bblp" e access code, 32 byte ciascuno zero-padded), poi frame con
  header 16 byte (primi 4 = lunghezza payload little-endian) + JPEG.
  (Le X1 usano invece RTSPS su 322, non gestito qui.)
"""

from __future__ import annotations

import asyncio
import ftplib
import json
import re
import ssl
import struct
import tempfile
import threading
import time
import uuid as uuid_mod
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple

import paho.mqtt.client as mqtt

from .bambu_errors import alert as bambu_alert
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
CAMERA_PORT = 6000        # docs/video.md (A1/P1)
CONNECT_TIMEOUT_S = 10
COMMAND_REPLY_WAIT_S = 5.0  # attesa della risposta (err_code) a un comando
FIRST_REPORT_WAIT_S = 3.0  # attesa del primo report dopo il pushall
CAMERA_MAX_FRAME = 8 * 1024 * 1024  # guardia su header corrotti
# CA pubblica Bambu Lab ("BBL CA", scade 2032): firma i certificati
# delle stampanti (CN = seriale) su MQTT/FTPS/camera.
BAMBU_CA_CERT = str(Path(__file__).with_name("certs") / "bambu_lab_ca.pem")

# Comandi di controllo (docs/mqtt.md, payload {"print": {...}}).
_CMD_PAUSE = "pause"       # print.pause
_CMD_RESUME = "resume"     # print.resume
_CMD_STOP = "stop"         # print.stop -> annulla la stampa
_CMD_START = "gcode_file"  # print.gcode_file; param = nome file remoto

# Stato "print" del topic report -> stato FabCompass. X1: gcode_state
# IDLE/RUNNING/PAUSED/FINISH/STOP; mapping difensivo anche per codici
# numerici e per i nomi alternativi dei campi.
_STATE_MAP = {
    "IDLE": "idle",
    "IDLE_": "idle",
    "RUNNING": "printing",
    "PRINTING": "printing",
    # avvio: riscaldamento, livellamento, preparazione del file. Per chi
    # usa FabCompass e' gia' "in stampa": deve poterla fermare subito.
    "PREPARE": "printing",
    "SLICING": "printing",
    "PAUSED": "paused",
    "PAUSE": "paused",
    "STOP": "cancelling",
    "CANCELLING": "cancelling",
    "CANCEL": "cancelling",
    "FINISH": "idle",
    "FINISHED": "idle",
    "COMPLETE": "idle",
    "ERROR": "error",
    "FAILED": "error",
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
    st = make_status(
        True,
        state,
        progress=_progress_from(print_payload),
        file=_file_name(print_payload),
        nozzle_temp=_num(print_payload, ("nozzle_temper", "v_temperature_actual_0")),
        bed_temp=_num(print_payload, ("bed_temper", "v_temperature_actual_1")),
        time_remaining_min=remaining / 60.0 if remaining else None,
        detail=detail,
    )
    why = bambu_alert(print_payload.get("print_error"), state in ("paused", "error"))
    if why:
        st["alert"] = why
        if state in ("paused", "error") and why["kind"] != "user":
            st["detail"] = why["it"]
    return st


def _file_name(p: Dict[str, Any]) -> Optional[str]:
    """Durante una stampa gcode_file puo' essere solo "plate_1.gcode" dentro
    il .3mf (o vuoto): il nome che conosce l'utente e' subtask_name."""
    name = _str(p, ("gcode_file", "gcode_file_name", "v_gcode_file"))
    if not name or re.search(r"(^|/)plate_\d+\.gcode$", name):
        return _str(p, ("subtask_name",)) or name
    return name


def _state_from(print_payload: Dict[str, Any]):
    """(stato FabCompass, detail) dal campo stato del report."""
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
        if key in ("PREPARE", "SLICING"):
            return state, "preparazione (riscaldamento e livellamento)"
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


def _deep_merge(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    """Fonde src in dst (ricorsivo sui dict): report incrementali A1/P1."""
    for key, value in src.items():
        if isinstance(value, dict) and isinstance(dst.get(key), dict):
            _deep_merge(dst[key], value)
        else:
            dst[key] = value



def _remain(v) -> Optional[int]:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if 0 <= n <= 100 else None

class _ImplicitFTPS(ftplib.FTP_TLS):
    """FTPS con TLS implicito (Bambu porta 990, docs/ftp.md): il socket di
    controllo e' cifrato appena aperto, e la connessione dati riusa la
    sessione TLS del canale di controllo (richiesto dal server della
    stampante). Il context (e quindi la verifica con la CA) e' lo stesso
    di MQTT."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value)
        self._sock = value

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, session=self.sock.session)
        return conn, size

    def storbinary(self, cmd, fp, blocksize=32768, callback=None, rest=None):
        """Come ftplib, ma chiude il canale dati SENZA unwrap() TLS: il
        server FTP delle stampanti Bambu non risponde al close_notify e
        unwrap() resterebbe in attesa fino al timeout (verificato su A1
        mini: file scritto, poi "read operation timed out")."""
        self.voidcmd("TYPE I")
        conn = self.transfercmd(cmd, rest)
        try:
            while True:
                buf = fp.read(blocksize)
                if not buf:
                    break
                conn.sendall(buf)
                if callback:
                    callback(buf)
        finally:
            conn.close()
        return self.voidresp()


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
        ca_cert: Optional[str] = BAMBU_CA_CERT,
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
        self._first_report = threading.Event()
        self._seq = 0
        # Risposte ai comandi (stesso sequence_id): la stampante segnala qui
        # un rifiuto con err_code. Con un mqtt_factory iniettato (test) non
        # arriva nessuna risposta: niente attesa.
        self._replies: Dict[str, Dict[str, Any]] = {}
        self._reply_event = threading.Event()
        self._reply_wait_s = COMMAND_REPLY_WAIT_S if mqtt_factory is None else 0.0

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
        self.close()  # sessione caduta: ferma il loop del client vecchio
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
        if isinstance(print_payload, dict) and print_payload.get("command") not in (None, "push_status"):
            # risposta a un nostro comando: non e' stato della stampante
            self._replies[str(print_payload.get("sequence_id"))] = print_payload
            self._reply_event.set()
            return
        if isinstance(print_payload, dict):
            # A1/P1 inviano solo i campi cambiati: merge sullo stato noto
            # (il primo report dopo il pushall e' completo).
            merged = dict(self._report)
            _deep_merge(merged, print_payload)
            self._report = merged
            self._first_report.set()

    def _send_command(self, command: str, param: str = "") -> None:
        # Payload richiesta (docs/mqtt.md): {"print": {sequence_id,
        # command, param}}; QoS 1 per i controlli.
        self._publish_print({"command": command, "param": param})

    def _publish_print(self, fields: Dict[str, Any]) -> None:
        self._ensure_connected()
        seq = str(self._seq)
        payload = {"print": {"sequence_id": seq, **fields}}
        self._seq += 1
        self._replies.pop(seq, None)
        self._reply_event.clear()
        info = self._mqtt.publish(
            self._topic_request, json.dumps(payload).encode("utf-8"), qos=1
        )
        if getattr(info, "rc", 1) != 0:
            raise PrinterOfflineError(
                f"bambu {self._host}: publish MQTT fallito "
                f"(rc={getattr(info, 'rc', '?')})"
            )
        # Attende la risposta: senza, un comando rifiutato sembrerebbe
        # riuscito (la stampante resta ferma senza dire niente).
        deadline = time.monotonic() + self._reply_wait_s
        while seq not in self._replies:
            left = deadline - time.monotonic()
            if left <= 0:
                return  # nessuna risposta: firmware che non conferma
            self._reply_event.wait(left)
            self._reply_event.clear()
        err = self._replies.pop(seq).get("err_code")
        if err:
            raise PrinterOfflineError(_command_error(fields.get("command"), err))

    def _publish_system(self, fields: Dict[str, Any]) -> None:
        """Comando nel namespace "system" (es. luce: ledctrl). La risposta
        arriva sotto "system", non "print": si pubblica e basta (QoS 1),
        lo stato si rilegge dal report (lights_report)."""
        self._ensure_connected()
        payload = {"system": {"sequence_id": str(self._seq), **fields}}
        self._seq += 1
        info = self._mqtt.publish(
            self._topic_request, json.dumps(payload).encode("utf-8"), qos=1)
        if getattr(info, "rc", 1) != 0:
            raise PrinterOfflineError(
                f"bambu {self._host}: publish MQTT fallito (rc={getattr(info, 'rc', '?')})")

    def _chamber_light_mode(self) -> Optional[str]:
        for entry in self._report.get("lights_report") or []:
            if isinstance(entry, dict) and entry.get("node") == "chamber_light":
                return entry.get("mode")
        return None

    async def has_light(self) -> bool:
        try:
            await asyncio.to_thread(self._ensure_connected)
            self._first_report.wait(3)
        except Exception:
            return True  # Bambu A1/P1/X1 hanno chamber_light; assume di si
        return self._chamber_light_mode() is not None or not self._report

    async def set_light(self, on: bool) -> None:
        fields = {"command": "ledctrl", "led_node": "chamber_light",
                  "led_mode": "on" if on else "off",
                  "led_on_time": 500, "led_off_time": 500,
                  "loop_times": 0, "interval_time": 0}
        try:
            await asyncio.to_thread(self._publish_system, fields)
        except PrinterOfflineError:
            raise
        except Exception as exc:
            raise PrinterOfflineError(f"bambu {self._host}: errore luce: {exc}") from exc

    async def light_is_on(self) -> Optional[bool]:
        try:
            await asyncio.to_thread(self._ensure_connected)
            self._first_report.wait(3)
        except Exception:
            return None
        mode = self._chamber_light_mode()
        return None if mode is None else mode == "on"

    # ------------------------------------------------------------- pubblico

    async def health(self) -> bool:
        try:
            await asyncio.to_thread(self._ensure_connected)
            return True
        except Exception:
            return False


    async def prestart_family(self) -> str:
        """Scelte prima della stampa (fdm/prestart.py)."""
        return "bambu"

    async def check(self) -> None:
        try:
            await asyncio.to_thread(self._ensure_connected)
        except PrinterOfflineError:
            raise
        except Exception as exc:
            raise PrinterOfflineError(f"bambu {self._host}: {exc}") from exc

    def close(self) -> None:
        """Chiude il loop MQTT del client throwaway (best-effort, mai
        solleva): evita loop aperti dopo un test di raggiungibilita'."""
        mqtt_client = self._mqtt
        if mqtt_client is None:
            return
        self._mqtt = None
        _stop_mqtt(mqtt_client)

    async def get_status(self) -> PrinterStatus:
        try:
            await asyncio.to_thread(self._ensure_connected)
        except PrinterOfflineError as exc:
            return make_status(False, "offline", detail=str(exc))
        except Exception as exc:
            return make_status(False, "offline", detail=f"non raggiungibile: {exc}")
        return normalize_report(self._report)

    async def start(
        self,
        file: str,
        ams_slot: Optional[int] = None,
        mapping: Optional[List[Optional[int]]] = None,
        prepare: Optional[Dict[str, bool]] = None,
    ) -> None:
        """Avvia un file gia' sulla scheda SD.

        .3mf (come lo carica upload_file) -> comando project_file, lo stesso
        di Bambu Studio/OrcaSlicer: e' l'unico che A1/P1 eseguono davvero
        (gcode_file su un .gcode semplice viene accettato e ignorato in
        silenzio, verificato su A1 mini reale). ams_slot = indice globale
        della bobina AMS (ams_id*4 + slot); None = bobina esterna.
        mapping (multicolore): bobina per ogni filamento del file, nello
        stesso formato -> ams_mapping (-1 = filamento non usato). Bobine
        AMS ed esterna non si mescolano nella stessa stampa.
        La root FTPS e' la scheda SD, che la stampante vede in /sdcard.
        prepare (fdm/prestart.py): livellamento / flusso / vibrazioni prima
        della stampa, gli stessi campi di Bambu Studio; mancanti = come
        prima (livellamento si', il resto no)."""
        prep = prepare or {}
        name = file.lstrip("/")
        if name.startswith("sdcard/"):
            name = name[len("sdcard/"):]
        if not name.lower().endswith(".3mf"):
            await self._send_command_async(_CMD_START, f"/sdcard/{name}")
            return
        if mapping is None:
            mapping = [ams_slot]
        used = [m for m in mapping if m is not None]
        use_ams = any(m >= 0 for m in used)
        if use_ams and any(m < 0 for m in used):
            raise PrinterOfflineError(
                "non si possono usare insieme bobine dell'AMS e il supporto "
                "esterno: carica tutti i colori nell'AMS")
        ams_mapping = [int(m) if m is not None and m >= 0 else -1 for m in mapping]
        payload = {
            "command": "project_file",
            "param": "Metadata/plate_1.gcode",
            "url": f"file:///sdcard/{name}",
            "subtask_name": name[: -len(".gcode.3mf")] if name.endswith(".gcode.3mf") else name[:-4],
            "project_id": "0",
            "profile_id": "0",
            "task_id": "0",
            "subtask_id": "0",
            "md5": "",
            "timelapse": False,
            "bed_type": "auto",
            "bed_leveling": bool(prep.get("livellamento", True)),
            "flow_cali": bool(prep.get("flusso", False)),
            "vibration_cali": bool(prep.get("vibrazioni", False)),
            "layer_inspect": False,
            "use_ams": use_ams,
            "ams_mapping": ams_mapping if use_ams else [],
        }
        try:
            await asyncio.to_thread(self._publish_print, payload)
        except PrinterOfflineError:
            raise
        except Exception as exc:
            raise PrinterOfflineError(f"bambu {self._host}: errore MQTT: {exc}") from exc

    def filaments(self) -> list:
        """Bobine caricate (AMS + supporto esterno) dall'ultimo report:
        [{slot, label, type, color, external}] (slot None = esterna)."""
        out = []
        ams = (self._report.get("ams") or {}).get("ams") or []
        for unit in ams if isinstance(ams, list) else []:
            try:
                unit_id = int(unit.get("id", 0))
            except (TypeError, ValueError):
                continue
            for tray in unit.get("tray") or []:
                if not isinstance(tray, dict) or not tray.get("tray_type"):
                    continue  # slot vuoto
                try:
                    tray_id = int(tray.get("id", 0))
                except (TypeError, ValueError):
                    continue
                out.append({
                    "slot": unit_id * 4 + tray_id,
                    "label": f"AMS {unit_id + 1} · slot {tray_id + 1}",
                    "type": tray.get("tray_type"),
                    "color": "#" + str(tray.get("tray_color") or "")[:6] if tray.get("tray_color") else None,
                    "external": False,
                    # % rimasta: solo bobine Bambu con chip (-1 = sconosciuta)
                    "remain_pct": _remain(tray.get("remain")),
                })
        vt = self._report.get("vt_tray")
        if isinstance(vt, dict) and vt.get("tray_type"):
            out.append({
                "slot": None,
                "label": "Supporto esterno",
                "type": vt.get("tray_type"),
                "color": "#" + str(vt.get("tray_color") or "")[:6] if vt.get("tray_color") else None,
                "external": True,
            })
        return out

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

    async def upload_file(self, local_path: str, remote_name: Optional[str] = None) -> str:
        """Carica sulla scheda SD. Un .gcode viene impacchettato in un
        .gcode.3mf (Metadata/plate_1.gcode + md5), il formato che la
        stampante sa avviare (vedi start)."""
        return await asyncio.to_thread(self._upload_as_3mf, local_path, remote_name)

    def _upload_as_3mf(self, local_path: str, remote_name: Optional[str]) -> str:
        path = Path(local_path)
        if path.suffix.lower() != ".gcode":
            return self._ftp_upload(local_path, remote_name)
        stem = Path(remote_name or path.name).name
        if stem.lower().endswith(".gcode"):
            stem = stem[: -len(".gcode")]
        with tempfile.TemporaryDirectory(prefix="orcaforge-3mf-") as tmp:
            pkg = Path(tmp) / f"{stem}.gcode.3mf"
            pkg.write_bytes(gcode_to_3mf(path.read_bytes(), thumbs=plate_thumbnails(path)))
            return self._ftp_upload(str(pkg), pkg.name)

    # ----------------------------------------------------------- camera

    async def camera_frames(self, camera: Optional[str] = None) -> AsyncIterator[bytes]:
        """Frame JPEG dalla fotocamera A1/P1 (TLS 6000, docs/video.md)."""
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    self._host,
                    CAMERA_PORT,
                    ssl=_build_tls_context(self._ca_cert),
                    server_hostname=self._uuid,
                ),
                timeout=CONNECT_TIMEOUT_S,
            )
        except (OSError, asyncio.TimeoutError, ssl.SSLError) as exc:
            raise PrinterOfflineError(
                f"bambu {self._host}: fotocamera non raggiungibile: {exc}"
            ) from exc
        try:
            writer.write(_camera_auth_packet(self._access_code))
            await writer.drain()
            while True:
                try:
                    header = await asyncio.wait_for(
                        reader.readexactly(16), timeout=CONNECT_TIMEOUT_S
                    )
                    size = struct.unpack_from("<I", header, 0)[0]
                    if not 0 < size <= CAMERA_MAX_FRAME:
                        raise PrinterOfflineError(
                            f"bambu {self._host}: frame fotocamera non valido "
                            f"({size} byte)"
                        )
                    frame = await asyncio.wait_for(
                        reader.readexactly(size), timeout=CONNECT_TIMEOUT_S
                    )
                except asyncio.IncompleteReadError as exc:
                    # la stampante chiude subito il socket se l'access
                    # code e' sbagliato
                    raise PrinterOfflineError(
                        f"bambu {self._host}: fotocamera chiusa dalla "
                        "stampante (access code errato?)"
                    ) from exc
                except asyncio.TimeoutError as exc:
                    raise PrinterOfflineError(
                        f"bambu {self._host}: timeout fotocamera"
                    ) from exc
                yield frame
        finally:
            writer.close()

    async def camera_snapshot(self, camera: Optional[str] = None) -> bytes:
        frames = self.camera_frames()
        try:
            return await frames.__anext__()
        finally:
            await frames.aclose()

    # ------------------------------------------------------------- FTP

    def _ftp_upload(self, local_path: str, remote_name: Optional[str] = None) -> str:
        path = Path(local_path)
        if not path.is_file():
            raise PrinterOfflineError(
                f"upload_file: file locale assente: {local_path}"
            )
        name = remote_name or path.name
        # FTPS = TLS implicito su 990 (docs/ftp.md), utente bblp +
        # access code LAN; cartella remota non specificata dal doc.
        ftp = _ImplicitFTPS(
            context=_build_tls_context(self._ca_cert), timeout=CONNECT_TIMEOUT_S
        )
        try:
            ftp.connect(self._host, FTP_PORT)
        except OSError as exc:
            raise PrinterOfflineError(
                f"bambu {self._host}: FTPS non raggiungibile: {exc}"
            ) from exc
        try:
            ftp.login(LAN_USER, self._access_code)
            ftp.prot_p()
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


# err_code 84033543 (0x05024007) + HMS 0500-0500-0001-0007 "MQTT command
# verification failed": firmware Bambu 2025 con controllo di
# autorizzazione; da LAN accetta solo comandi firmati, salvo Modalita'
# sviluppatore (verificato su A1 mini reale).
_ERR_NOT_AUTHORIZED = 0x05024007


def _command_error(command: Any, err: Any) -> str:
    try:
        code = int(err)
    except (TypeError, ValueError):
        code = None
    if code == _ERR_NOT_AUTHORIZED:
        return (
            "la stampante ha rifiutato il comando: il firmware Bambu accetta "
            "comandi da altre app solo in Modalità sviluppatore. Sulla "
            "stampante: Impostazioni → Rete/WLAN → attiva 'Solo LAN' e poi "
            "'Modalità sviluppatore' (nota: così si scollega dal cloud Bambu "
            "e dall'app Handy). In alternativa avvia il file dal display "
            "della stampante: è già sulla scheda SD"
        )
    shown = f"0x{code:08X}" if code is not None else str(err)
    return f"la stampante ha rifiutato il comando {command} (codice {shown})"


_3MF_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
    ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
    ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
    ' <Default Extension="png" ContentType="image/png"/>\n'
    ' <Default Extension="gcode" ContentType="text/x.gcode"/>\n'
    '</Types>\n'
)
_3MF_RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
    ' <Relationship Target="/3D/3dmodel.model" Id="rel-1" '
    'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
    ' <Relationship Target="/Metadata/plate_1.png" Id="rel-2" '
    'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"/>\n'
    '</Relationships>\n'
)
_3MF_MODEL = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<model unit="millimeter" xml:lang="en-US" '
    'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
    'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">\n'
    ' <metadata name="Application">BambuStudio-01.10.01.50</metadata>\n'
    ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
    ' <resources/>\n <build/>\n</model>\n'
)
_3MF_MODEL_SETTINGS = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<config>\n  <plate>\n'
    '    <metadata key="plater_id" value="1"/>\n'
    '    <metadata key="plater_name" value=""/>\n'
    '    <metadata key="locked" value="false"/>\n'
    '    <metadata key="gcode_file" value="Metadata/plate_1.gcode"/>\n'
    '    <metadata key="thumbnail_file" value="Metadata/plate_1.png"/>\n'
    '    <metadata key="top_file" value="Metadata/top_1.png"/>\n'
    '    <metadata key="pick_file" value="Metadata/pick_1.png"/>\n'
    '  </plate>\n</config>\n'
)
# printer_model (profilo OrcaSlicer/Bambu Studio) -> printer_model_id
# che il firmware si aspetta in slice_info.config.
_BAMBU_MODEL_IDS = {
    "Bambu Lab A1 mini": "N1",
    "Bambu Lab A1": "N2S",
    "Bambu Lab P1P": "C11",
    "Bambu Lab P1S": "C12",
    "Bambu Lab X1 Carbon": "BL-P001",
    "Bambu Lab X1": "BL-P002",
    "Bambu Lab X1E": "C13",
}


def _gcode_config(gcode: bytes) -> Dict[str, str]:
    """Blocco CONFIG di OrcaSlicer ("; chiave = valore") + statistiche."""
    text = gcode.decode("utf-8", errors="ignore")
    out: Dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("; ") and " = " in line:
            key, _, value = line[2:].partition(" = ")
            out.setdefault(key.strip(), value.strip())
    head = text[:2000]
    for marker in ("total estimated time:", "model printing time:"):
        i = head.find(marker)
        if i >= 0:
            out.setdefault("_time", head[i + len(marker):].split(";")[0].split("\n")[0].strip())
    return out


def _seconds(duration: str) -> int:
    total = 0
    for part in duration.split():
        try:
            n = int(part[:-1])
        except ValueError:
            continue
        total += n * {"d": 86400, "h": 3600, "m": 60, "s": 1}.get(part[-1], 0)
    return total


def _png(width: int, height: int, rgb=(200, 200, 200)) -> bytes:
    """PNG a tinta unita (miniatura: la CLI di OrcaSlicer non la disegna)."""
    import struct as st
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return st.pack(">I", len(data)) + kind + data + st.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    row = b"\x00" + bytes(rgb) * width
    raw = zlib.compress(row * height, 9)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", st.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def _first(value: str) -> str:
    return value.split(";")[0].strip().strip('"')


def plate_thumbnails(gcode_path) -> Optional[Tuple[bytes, bytes]]:
    """Miniature vere del pezzo (512 e 128 px) disegnate dal G-code, quelle
    che la stampante e l'app Bambu Handy mostrano; None se non riesce
    (2026-12-10: prima erano quadrati grigi)."""
    try:
        from ..fdm.thumbnails import encode, read_gcode, render

        segs, colors, _spec, _has = read_gcode(gcode_path)
        if len(segs) == 0:
            return None
        return (encode(render(segs, colors, 512, 512), "PNG"),
                encode(render(segs, colors, 128, 128), "PNG"))
    except Exception:  # la miniatura non deve mai fermare la stampa
        return None


def gcode_to_3mf(gcode: bytes, thumbs: Optional[Tuple[bytes, bytes]] = None) -> bytes:
    """Pacchetto .gcode.3mf per la stampa da scheda SD, con la struttura dei
    file che Bambu Studio/OrcaSlicer inviano alla stampante: senza
    slice_info.config completo (modello stampante, filamenti, tempi) il
    firmware risponde "impossibile analizzare il file" (A1 mini reale)."""
    import hashlib
    import io
    import zipfile
    from xml.sax.saxutils import quoteattr

    cfg = _gcode_config(gcode)
    model = cfg.get("printer_model", "").strip('"')
    model_id = _BAMBU_MODEL_IDS.get(model, "")
    nozzle = _first(cfg.get("nozzle_diameter", "0.4")) or "0.4"
    # un <filament> per ogni filamento usato (multicolore: id = T+1)
    def field(key: str, sep: str = ";") -> List[str]:
        raw = cfg.get(key, "")
        return [v.strip().strip('"') for v in re.split(sep, raw)] if raw else []

    def num(vals: List[str], i: int) -> float:
        try:
            return float(vals[i]) if i < len(vals) else 0.0
        except ValueError:
            return 0.0

    types, colors, ids = field("filament_type"), field("filament_colour"), field("filament_ids")
    # quantita' separate da virgole ("filament used [g] = 1.20, 3.40")
    mms, gs = field("filament used [mm]", "[;,]"), field("filament used [g]", "[;,]")
    filaments = []
    total_g = 0.0
    for i in range(max(len(types), 1)):
        g, mm = num(gs, i), num(mms, i)
        if g <= 0 and mm <= 0 and len(types) > 1:
            continue  # filamento del progetto non usato
        total_g += g
        filaments.append(
            f'    <filament id="{i + 1}" '
            f'tray_info_idx={quoteattr((ids[i] if i < len(ids) else "") or "GFL99")} '
            f'type={quoteattr((types[i] if i < len(types) else "") or "PLA")} '
            f'color={quoteattr((colors[i] if i < len(colors) else "")[:7] or "#FFFFFF")} '
            f'used_m={quoteattr(f"{mm / 1000:.2f}")} used_g={quoteattr(f"{g:.2f}")}/>\n')
    used_g = f"{total_g:.2f}"
    prediction = _seconds(cfg.get("_time", ""))
    slice_info = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n  <header>\n'
        '    <header_item key="X-BBL-Client-Type" value="slicer"/>\n'
        '    <header_item key="X-BBL-Client-Version" value="01.10.01.50"/>\n'
        '  </header>\n  <plate>\n'
        '    <metadata key="index" value="1"/>\n'
        f'    <metadata key="printer_model_id" value={quoteattr(model_id)}/>\n'
        f'    <metadata key="nozzle_diameters" value={quoteattr(nozzle)}/>\n'
        '    <metadata key="timelapse_type" value="0"/>\n'
        f'    <metadata key="prediction" value="{prediction}"/>\n'
        f'    <metadata key="weight" value={quoteattr(used_g)}/>\n'
        '    <metadata key="outside" value="false"/>\n'
        '    <metadata key="support_used" value="false"/>\n'
        '    <metadata key="label_object_enabled" value="false"/>\n'
        + "".join(filaments)
        + '  </plate>\n</config>\n'
    )
    settings = {k: v for k, v in cfg.items() if not k.startswith("_")}
    thumb, small = thumbs or (_png(512, 512), _png(128, 128))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _3MF_CONTENT_TYPES)
        z.writestr("_rels/.rels", _3MF_RELS)
        z.writestr("3D/3dmodel.model", _3MF_MODEL)
        z.writestr("Metadata/plate_1.gcode", gcode)
        z.writestr("Metadata/plate_1.gcode.md5", hashlib.md5(gcode).hexdigest().upper())
        z.writestr("Metadata/slice_info.config", slice_info)
        z.writestr("Metadata/model_settings.config", _3MF_MODEL_SETTINGS)
        z.writestr("Metadata/project_settings.config", json.dumps(settings, indent=4))
        z.writestr("Metadata/plate_1.png", thumb)
        z.writestr("Metadata/plate_1_small.png", small)
        z.writestr("Metadata/top_1.png", thumb)
        z.writestr("Metadata/pick_1.png", thumb)
    return buf.getvalue()


def _stop_mqtt(client) -> None:
    """Ferma il client MQTT SENZA bloccare il chiamante.

    loop_stop() fa join del thread di rete di paho, che puo' restare
    appeso (lettura TLS, tentativi di riconnessione con access code
    errato). Chiamato dall'event loop (es. dopo "Prova connessione")
    bloccava l'INTERO engine: nessuna API rispondeva piu'. Ora disconnect
    + loop_stop girano in un thread daemon, best-effort."""
    def _run():
        for step in (client.disconnect, client.loop_stop):
            try:
                step()
            except Exception:
                pass

    threading.Thread(target=_run, name="orcaforge-mqtt-stop", daemon=True).start()


def _camera_auth_packet(access_code: str) -> bytes:
    """Pacchetto di auth fotocamera (docs/video.md): 0x40 (lunghezza),
    0x3000 (tipo), 0, 0 come uint32 LE + utente e access code a 32 byte."""
    return (
        struct.pack("<IIII", 0x40, 0x3000, 0, 0)
        + LAN_USER.encode("ascii").ljust(32, b"\0")
        + access_code.encode("ascii").ljust(32, b"\0")
    )


def _create_mqtt_client(owner: "BambuLanClient") -> "mqtt.Client":
    """Costruisce e avvia il client MQTT TLS (paho v2) verso la stampante.

    Fonte: docs/mqtt.md (OpenBambuAPI) — mqtt://{IP}:8883, TLS, utente
    `bblp`, password = access code LAN. I test iniettano un'altra
    factory (mqtt_factory) e non usano mai questa.
    """
    # client_id univoco: il broker della stampante disconnette il client
    # precedente con lo stesso id (es. test di connessione + polling stato).
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"orcaforge-{uuid_mod.uuid4().hex[:8]}",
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
        _stop_mqtt(client)
        raise PrinterOfflineError(f"bambu {owner._host}: timeout connessione MQTT")
    reason = outcome.get("reason")
    if reason is None or getattr(reason, "is_failure", False):
        _stop_mqtt(client)
        raise PrinterOfflineError(f"bambu {owner._host}: MQTT rifiutato ({reason})")
    # Senza subscribe non arriva nessun report; A1/P1 inviano poi solo
    # i delta, quindi si chiede subito lo stato completo (pushall).
    client.subscribe(owner._topic_report, qos=0)
    client.publish(
        owner._topic_request,
        json.dumps(
            {"pushing": {"sequence_id": "0", "command": "pushall"}}
        ).encode("utf-8"),
        qos=1,
    )
    owner._first_report.wait(FIRST_REPORT_WAIT_S)
    return client
