"""Ricerca delle stampanti nella rete di casa, senza digitare l'IP.

Tre modi insieme, in pochi secondi:

1. **Annunci Bambu Lab (SSDP)**: le Bambu mandano ogni pochi secondi un
   messaggio NOTIFY (UDP 2021/1900) con IP, numero di serie, modello e
   nome. Ascoltiamo la porta 2021 e mandiamo anche una richiesta M-SEARCH
   per avere la risposta subito.
2. **Annunci Makera** (UDP 3333): riuso di cnc.machine.discover.
3. **Prova delle porte** nella rete di casa (/24 dell'interfaccia
   principale): per ogni indirizzo si prova la connessione TCP a 7125
   (Moonraker), 8883 (MQTT Bambu) e 80 (PrusaLink / OctoPrint /
   Mainsail-Fluidd). Sulle porte aperte una richiesta HTTP riconosce il
   servizio (senza credenziali: solo le pagine pubbliche):
   - Moonraker: /printer/info (hostname) e /machine/system_info
     (product_info: modello e seriale, es. "Snapmaker U1");
   - PrusaLink: risposta 401 con realm "Printer API" o "PrusaLink";
   - OctoPrint: pagina con "OctoPrint";
   - Bambu: connessione TLS a 8883 verificata con la CA pubblica Bambu
     (come il client bambu_lan): il certificato vale solo per le Bambu
     vere (la U1 per esempio ha 8883 aperta ma con un altro certificato)
     e il suo CN e' il numero di serie.

Solo la rete locale dell'utente (indirizzi privati), nessun servizio
esterno. Le funzioni di riconoscimento sono pure, per i test.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import time
from typing import Any, Dict, List, Optional

import httpx

from . import network
from .bambu_lan import BAMBU_CA_CERT, _build_tls_context

BAMBU_SSDP_PORT = 2021
BAMBU_ST = "urn:bambulab-com:device:3dprinter:1"
ANYCUBIC_PORT = 18910
SCAN_PORTS = (7125, 8883, 80, ANYCUBIC_PORT)
CONNECT_TIMEOUT_S = 0.8
HTTP_TIMEOUT_S = 2.0
MAX_PARALLEL = 192

# codici modello degli annunci Bambu -> nome commerciale (come nei
# profili OrcaSlicer, "Bambu Lab <nome>")
BAMBU_MODELS = {
    "N1": "A1 mini",
    "N2S": "A1",
    "C11": "P1P",
    "C12": "P1S",
    "N7": "P2S",
    "BL-P001": "X1 Carbon",
    "BL-P002": "X1",
    "C13": "X1E",
    "O1D": "H2D",
    "O1E": "H2D Pro",
    "O2D": "H2D",
    "O1S": "H2S",
    "O1C": "H2C",
}


# prime cifre del numero di serie Bambu -> modello (quando manca l'annuncio)
BAMBU_SERIAL_PREFIX = {
    "030": "A1 mini",
    "039": "A1",
    "01S": "P1P",
    "01P": "P1S",
    "00M": "X1 Carbon",
    "03W": "X1E",
    "094": "H2D",
}


def bambu_model_from_serial(serial: Optional[str]) -> Optional[str]:
    s = (serial or "").upper()
    return BAMBU_SERIAL_PREFIX.get(s[:3])


def parse_ssdp(data: bytes, sender_ip: str) -> Optional[Dict[str, Any]]:
    """Annuncio NOTIFY / risposta M-SEARCH di una Bambu -> dispositivo,
    None se non e' una stampante Bambu."""
    text = data.decode("utf-8", "replace")
    if "bambulab-com:device:3dprinter" not in text.lower():
        return None
    if text.startswith("M-SEARCH"):  # la nostra richiesta (o di Bambu Studio)
        return None
    h: Dict[str, str] = {}
    for line in text.split("\r\n")[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            h[k.strip().lower()] = v.strip()
    ip = h.get("location") or sender_ip
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        ip = sender_ip
    code = h.get("devmodel.bambu.com") or ""
    model = BAMBU_MODELS.get(code.upper(), code or None)
    return {
        "ip": ip,
        "kind": "bambu_lan",
        "port": 8883,
        "name": h.get("devname.bambu.com") or None,
        "brand": "Bambu Lab",
        "model": model,
        "serial": h.get("usn") or None,
        "firmware": h.get("devversion.bambu.com") or None,
        # "lan" = modalita' Solo LAN; "cloud" = collegata al cloud Bambu
        "mode": h.get("devconnect.bambu.com") or None,
    }


def parse_moonraker(printer_info: Optional[dict], system_info: Optional[dict]) -> Dict[str, Any]:
    """Risposte di /printer/info e /machine/system_info -> nome/modello."""
    pi = (printer_info or {}).get("result") or {}
    si = ((system_info or {}).get("result") or {}).get("system_info") or {}
    prod = si.get("product_info") or {}
    model = prod.get("machine_type") or None
    brand = None
    if model:
        parts = model.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() in _KNOWN_BRANDS:
            brand, model = parts[0], parts[1]
    return {
        "kind": "moonraker",
        "name": prod.get("device_name") or pi.get("hostname") or None,
        "brand": brand,
        "model": model,
        "serial": prod.get("serial_number") or None,
        "firmware": prod.get("firmware_version") or pi.get("software_version") or None,
        "state": pi.get("state") or None,
    }


_KNOWN_BRANDS = {"snapmaker", "creality", "anycubic", "elegoo", "sovol", "qidi",
                 "voron", "flashforge", "artillery", "prusa", "ratrig", "bambu"}


def parse_anycubic(info: Any) -> Optional[Dict[str, Any]]:
    """Risposta di :18910/info di una Anycubic recente. mode "cloud" = la
    modalita' LAN e' spenta. Il token e l'indirizzo di invio firmato, che sono
    nella stessa risposta, non escono da qui."""
    if not isinstance(info, dict) or not info.get("ctrlType"):
        return None
    model = re.sub(r"^anycubic\s+", "", str(info.get("modelName") or ""), flags=re.I) or None
    return {"kind": "anycubic_lan", "brand": "Anycubic", "model": model,
            "name": info.get("deviceName") or None, "serial": info.get("cn") or None,
            "firmware": None, "mode": str(info["ctrlType"])}


def classify_http(status: int, headers: Dict[str, str], body: str) -> Optional[str]:
    """Pagina sulla porta 80 -> "prusalink" | "octoprint" | "moonraker_web"
    | None (altro dispositivo: router, TV, ...)."""
    h = {k.lower(): v for k, v in headers.items()}
    auth = h.get("www-authenticate", "").lower()
    server = h.get("server", "").lower()
    low = body[:20000].lower()
    if "printer api" in auth or "prusalink" in server or "prusalink" in low or "prusa-link" in low:
        return "prusalink"
    if "octoprint" in low or "octoprint" in server:
        return "octoprint"
    if re.search(r"\b(mainsail|fluidd)\b", low):
        return "moonraker_web"
    return None


def scan_targets(wide: bool = False) -> List[str]:
    """Reti /24 da esplorare: quella dell'interfaccia che porta a internet
    (la rete di casa); con wide anche le altre reti private del PC
    (schede virtuali, seconda scheda di rete)."""
    nets: List[str] = []
    main = network.route_source("1.1.1.1")
    if main and ipaddress.ip_address(main).is_private:
        nets.append(network._subnet24(main))
    if wide or not nets:
        for item in network.network_info()["addresses"]:
            if item["kind"] == "lan":
                n = network._subnet24(item["address"])
                if n not in nets:
                    nets.append(n)
    return nets


async def _open(ip: str, port: int, sem: asyncio.Semaphore) -> bool:
    async with sem:
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), CONNECT_TIMEOUT_S)
        except (OSError, asyncio.TimeoutError):
            return False
        w.close()
        try:
            await w.wait_closed()
        except Exception:
            pass
        return True


async def _get_json(client: httpx.AsyncClient, url: str) -> Optional[dict]:
    try:
        r = await client.get(url)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


async def _identify(client: httpx.AsyncClient, ip: str, ports: List[int]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    moon_port = 7125 if 7125 in ports else None
    if 80 in ports:
        try:
            r = await client.get(f"http://{ip}/")
            kind = classify_http(r.status_code, dict(r.headers), r.text)
            if kind is None and r.status_code in (401, 403):
                r2 = await client.get(f"http://{ip}/api/version")
                kind = classify_http(r2.status_code, dict(r2.headers), r2.text)
        except httpx.HTTPError:
            kind = None
        if kind in ("prusalink", "octoprint"):
            out.append({"ip": ip, "kind": kind, "port": 80,
                        "brand": "Prusa" if kind == "prusalink" else None,
                        "name": None, "model": None, "serial": None, "firmware": None})
        elif kind == "moonraker_web" and moon_port is None:
            moon_port = 80  # Moonraker dietro nginx (Mainsail/Fluidd)
    if moon_port is not None:
        base = f"http://{ip}:{moon_port}"
        pi = await _get_json(client, f"{base}/printer/info")
        if pi is not None or moon_port == 7125:
            si = await _get_json(client, f"{base}/machine/system_info")
            out.append({"ip": ip, "port": moon_port, **parse_moonraker(pi, si)})
    if ANYCUBIC_PORT in ports:
        dev = parse_anycubic(await _get_json(client, f"http://{ip}:{ANYCUBIC_PORT}/info"))
        if dev:
            out.append({"ip": ip, "port": ANYCUBIC_PORT, **dev})
    if 8883 in ports:
        serial = await _bambu_serial(ip)
        if serial:
            out.append({"ip": ip, "kind": "bambu_lan", "port": 8883, "brand": "Bambu Lab",
                        "name": None, "model": bambu_model_from_serial(serial),
                        "serial": serial, "firmware": None})
    return out


async def _bambu_serial(ip: str) -> Optional[str]:
    """Numero di serie dal certificato MQTT, verificato con la CA Bambu;
    None se il certificato non e' Bambu (altro dispositivo con 8883)."""
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(
            ip, 8883, ssl=_build_tls_context(BAMBU_CA_CERT), server_hostname=ip), HTTP_TIMEOUT_S)
    except (OSError, asyncio.TimeoutError, ValueError):  # ssl.SSLError e' un OSError
        return None
    try:
        cert = w.get_extra_info("peercert") or {}
        for rdn in cert.get("subject", ()):
            for k, v in rdn:
                if k == "commonName" and v:
                    return str(v)
        return None
    finally:
        w.close()


class _SsdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, found: Dict[str, Dict[str, Any]]):
        self.found = found

    def datagram_received(self, data: bytes, addr) -> None:
        dev = parse_ssdp(data, addr[0])
        if dev:
            self.found[dev["ip"]] = dev


async def _listen_bambu(seconds: float) -> Dict[str, Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", BAMBU_SSDP_PORT))
        sock.setblocking(False)
    except OSError:
        sock.close()
        return found
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(lambda: _SsdpProtocol(found), sock=sock)
    try:
        msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1990\r\n"
               "MAN: \"ssdp:discover\"\r\nMX: 1\r\n"
               f"ST: {BAMBU_ST}\r\n\r\n").encode()
        for dst in (("239.255.255.250", 1990), ("255.255.255.255", BAMBU_SSDP_PORT)):
            try:
                transport.sendto(msg, dst)
            except OSError:
                pass
        await asyncio.sleep(seconds)
    finally:
        transport.close()
    return found


async def _scan(nets: List[str], skip: set) -> List[Dict[str, Any]]:
    sem = asyncio.Semaphore(MAX_PARALLEL)
    hosts = [str(h) for n in nets for h in ipaddress.ip_network(n).hosts() if str(h) not in skip]

    async def probe(ip: str):
        res = await asyncio.gather(*(_open(ip, p, sem) for p in SCAN_PORTS))
        return ip, [p for p, ok in zip(SCAN_PORTS, res) if ok]

    open_ports = [r for r in await asyncio.gather(*(probe(h) for h in hosts)) if r[1]]
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_S, follow_redirects=True) as client:
        found = await asyncio.gather(*(_identify(client, ip, ports) for ip, ports in open_ports))
    return [d for group in found for d in group]


async def discover(seconds: float = 4.0, wide: bool = False) -> Dict[str, Any]:
    """Cerca le stampanti: annunci Bambu + Makera + prova delle porte.
    Ritorna {devices, networks, took_ms}; ogni dispositivo ha ip, kind
    (moonraker | bambu_lan | anycubic_lan | prusalink | octoprint | makera), port e, se
    noti, name/brand/model/serial/firmware."""
    from ..cnc import machine as cnc_machine

    start = time.monotonic()
    nets = scan_targets(wide)
    own = set(network.local_ipv4())

    async def makera() -> List[dict]:
        try:
            return await asyncio.to_thread(cnc_machine.discover, seconds)
        except OSError:
            return []

    bambu, scanned, mk = await asyncio.gather(_listen_bambu(seconds), _scan(nets, own), makera())

    devices: Dict[tuple, Dict[str, Any]] = {}
    for d in scanned:
        devices[(d["ip"], d["kind"])] = d
    for ip, d in bambu.items():  # l'annuncio ha piu' dati del certificato
        devices[(ip, "bambu_lan")] = {**devices.get((ip, "bambu_lan"), {}),
                                      **{k: v for k, v in d.items() if v is not None}}
    for m in mk:
        devices[(m["host"], "makera")] = {
            "ip": m["host"], "kind": "makera", "port": m["port"], "brand": "Makera",
            "name": m.get("name"), "model": None, "serial": None, "firmware": None,
            "state": m.get("state")}
    ordered = sorted(devices.values(), key=lambda d: tuple(int(p) for p in d["ip"].split(".")))
    return {"devices": ordered, "networks": nets,
            "took_ms": round((time.monotonic() - start) * 1000)}


# ---- abbinamento alle macchine di FabCompass

_CNC_KINDS = {"makera"}


def _norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def compatible(machine: dict, kind: str) -> bool:
    """La macchina puo' usare questo tipo di collegamento?"""
    proc = machine.get("process")
    dialect = machine.get("gcode_dialect") or ""
    if kind == "makera":
        return dialect == "smoothieware"
    if proc != "fdm" or machine.get("id") == "fdm_generic":
        return False
    if kind == "anycubic_lan":
        return _norm(machine.get("brand")) == "anycubic"
    if ((machine.get("connection") or {}).get("type")) == "handoff":
        return False  # solo con lo slicer del produttore
    if kind == "bambu_lan":
        return dialect == "bambu"
    return dialect != "bambu"


def model_score(machine: dict, dev: Dict[str, Any]) -> int:
    """Quanto il modello annunciato somiglia alla macchina (0 = per niente)."""
    model = _norm(dev.get("model"))
    if not model:
        return 0
    mm = _norm(machine.get("model"))
    full = _norm(f"{machine.get('brand') or ''}{machine.get('model') or ''}")
    if model == mm or model == full:
        return 3
    # "A1" non e' la "A1 mini": conta solo il modello della macchina
    # contenuto in quello annunciato (es. "Kobra 3 Combo" -> "Kobra 3")
    if len(mm) >= 3 and mm in model:
        return 2
    return 0


def match(dev: Dict[str, Any], machines: List[dict], connections: Dict[str, dict]) -> Dict[str, Any]:
    """Aggiunge al dispositivo: linked (macchina gia' collegata a questo
    IP), candidates (macchine compatibili, la piu' simile per prima) e
    catalog_query (cosa cercare nel catalogo se nessuna corrisponde)."""
    linked = None
    for m in machines:
        conn = connections.get(m["id"]) or {}
        if conn.get("host") == dev["ip"] and compatible(m, dev["kind"]):
            linked = m["id"]
            break
    cands = [m for m in machines if compatible(m, dev["kind"])]
    cands.sort(key=lambda m: -model_score(m, dev))
    best = cands[0]["id"] if cands and model_score(cands[0], dev) > 0 else None
    query = " ".join(x for x in (dev.get("brand"), dev.get("model")) if x) or None
    return {**dev, "linked": linked, "best": best,
            "candidates": [{"id": m["id"], "name": m.get("name")} for m in cands],
            "catalog_query": None if best or linked else query}
