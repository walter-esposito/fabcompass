"""Diagnosi di rete guidata: "riesco a raggiungere la stampante, e perche' no?".

Pensata per chi non e' esperto di reti, anche fuori casa tramite VPN. Il
controllo procede a passi, e ognuno ha un esito e un consiglio:

1. indirizzo: l'host e' un IP valido o un nome risolvibile?
2. percorso: da quale interfaccia del PC passerebbe il traffico (stessa
   rete di casa, Tailscale, altra VPN, nessuna)? Si ricava senza inviare
   pacchetti, con un socket UDP "connesso": il sistema operativo sceglie
   l'indirizzo sorgente in base alla tabella di routing.
3. porte: le porte del servizio (Moonraker 7125; Bambu MQTT 8883 e FTPS 990)
   accettano una connessione TCP? Si misura anche il tempo di risposta.
4. servizio: la stampante risponde davvero (check() del client: codice
   d'accesso, Klipper pronto, ...).

Solo libreria standard: niente dipendenze per leggere le interfacce.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from typing import Any, Dict, List, Optional, Tuple

TCP_TIMEOUT_S = 3.0
# Tailscale assegna indirizzi nello spazio CGNAT 100.64.0.0/10
TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")

# porte TCP da provare per tipo di connessione: (porta, a cosa serve)
SERVICE_PORTS: Dict[str, List[Tuple[int, str]]] = {
    "moonraker": [(7125, "Moonraker (comandi e file)")],
    "bambu_lan": [(8883, "MQTT (stato e comandi)"), (990, "FTPS (invio file)")],
    "anycubic_lan": [(18910, "Anycubic LAN (collegamento e file)"), (9883, "MQTT (stato e comandi)")],
    "prusalink": [(80, "PrusaLink (comandi e file)")],
    "octoprint": [(80, "OctoPrint (comandi e file)")],
}
# tipi con porta HTTP configurabile dall'utente
_HTTP_PORT_TYPES = {"moonraker": "Moonraker (comandi e file)",
                    "prusalink": "PrusaLink (comandi e file)",
                    "octoprint": "OctoPrint (comandi e file)"}


def local_ipv4() -> List[str]:
    """Indirizzi IPv4 di questo PC (esclusi loopback e link-local)."""
    found = set()
    for name in {socket.gethostname(), socket.getfqdn()}:
        try:
            infos = socket.getaddrinfo(name, None, socket.AF_INET)
        except OSError:
            continue
        for info in infos:
            found.add(info[4][0])
    out = []
    for a in found:
        ip = ipaddress.ip_address(a)
        if ip.is_loopback or ip.is_link_local:
            continue
        out.append(a)
    return sorted(out, key=lambda a: tuple(int(p) for p in a.split(".")))


def _kind(ip: ipaddress.IPv4Address) -> str:
    if ip in TAILSCALE_NET:
        return "tailscale"
    if ip.is_private:
        return "lan"
    return "other"


def network_info() -> Dict[str, Any]:
    """Interfacce del PC: rete di casa (192.168.x/10.x/172.16-31.x),
    Tailscale (100.64-127.x), altro."""
    addrs = local_ipv4()
    items = [{"address": a, "kind": _kind(ipaddress.ip_address(a))} for a in addrs]
    return {
        "addresses": items,
        "tailscale": any(i["kind"] == "tailscale" for i in items),
        "lan_subnets": sorted({_subnet24(i["address"]) for i in items if i["kind"] == "lan"}),
    }


def _subnet24(addr: str) -> str:
    # Le reti di casa sono quasi sempre /24 (255.255.255.0): la maschera
    # reale non e' leggibile senza dipendenze, basta per guidare l'utente.
    return str(ipaddress.ip_network(f"{addr}/24", strict=False))


def route_source(ip: str) -> Optional[str]:
    """Indirizzo del PC da cui uscirebbe il traffico verso ip (nessun
    pacchetto inviato); None se non c'e' una rotta."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((ip, 9))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


async def tcp_probe(host: str, port: int, timeout: float = TCP_TIMEOUT_S) -> Dict[str, Any]:
    start = time.monotonic()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except asyncio.TimeoutError:
        return {"ok": False, "error": "timeout"}
    except ConnectionRefusedError:
        return {"ok": False, "error": "refused"}
    except OSError as exc:
        return {"ok": False, "error": str(exc) or exc.__class__.__name__}
    ms = (time.monotonic() - start) * 1000
    writer.close()
    try:
        await writer.wait_closed()
    except Exception:
        pass
    return {"ok": True, "ms": round(ms)}


def _step(key: str, title: str, status: str, detail: str, hint: str = "") -> Dict[str, str]:
    return {"key": key, "title": title, "status": status, "detail": detail, "hint": hint}


async def diagnose(conn_type: str, host: str, port: Optional[int], check=None) -> Dict[str, Any]:
    """Passi della diagnosi + verdetto. check: coroutine function del client
    (solleva col motivo) per l'ultimo passo; None = salta."""
    steps: List[Dict[str, str]] = []
    info = network_info()
    via = "unknown"

    # 1. indirizzo
    try:
        ip = str(ipaddress.ip_address(host))
        steps.append(_step("address", "Indirizzo della stampante", "ok", f"IP {ip}"))
    except ValueError:
        try:
            ip = (await asyncio.get_running_loop().getaddrinfo(host, None, family=socket.AF_INET))[0][4][0]
            steps.append(_step("address", "Indirizzo della stampante", "ok", f"{host} → {ip}"))
        except OSError:
            steps.append(_step(
                "address", "Indirizzo della stampante", "error", f"il nome {host} non si risolve",
                "Usa l'indirizzo IP della stampante (lo trovi nel suo menu Rete/WLAN)."))
            return _verdict(steps, info, "unknown")

    # 2. percorso
    src = route_source(ip)
    target = ipaddress.ip_address(ip)
    if src is None:
        steps.append(_step(
            "route", "Percorso di rete", "error", "nessuna rete verso la stampante",
            "Il PC non è collegato a una rete: controlla Wi-Fi o cavo."))
        return _verdict(steps, info, "none")
    src_ip = ipaddress.ip_address(src)
    same_lan = target.is_private and target not in TAILSCALE_NET and \
        _subnet24(src) == _subnet24(ip)
    if same_lan:
        via = "lan"
        steps.append(_step("route", "Percorso di rete", "ok",
                           f"stessa rete di casa ({_subnet24(ip)}, questo PC è {src})"))
    elif src_ip in TAILSCALE_NET:
        via = "tailscale"
        steps.append(_step("route", "Percorso di rete", "ok",
                           f"attraverso Tailscale (questo PC è {src})",
                           "Serve che a casa un dispositivo acceso condivida la rete "
                           f"{_subnet24(ip)} (subnet router approvato)."))
    elif target.is_private:
        via = "other"
        vpn = info["tailscale"]
        steps.append(_step(
            "route", "Percorso di rete", "warn",
            f"la stampante ({ip}) non è nella rete di questo PC ({src})",
            ("Tailscale è attivo ma non instrada la rete di casa: controlla che il "
             f"dispositivo di casa condivida {_subnet24(ip)} e che la rotta sia approvata."
             if vpn else
             "Sei fuori casa (o su un'altra rete): attiva la VPN verso casa. "
             "Vedi la guida \"Usare le stampanti da fuori casa\".")))
    else:
        via = "other"
        steps.append(_step("route", "Percorso di rete", "ok", f"indirizzo pubblico, uscita da {src}"))

    # 3. porte
    ports = list(SERVICE_PORTS.get(conn_type, []))
    if port and conn_type in _HTTP_PORT_TYPES:
        ports = [(int(port), _HTTP_PORT_TYPES[conn_type])]
    port_ok = True
    for p, what in ports:
        r = await tcp_probe(ip, p)
        if r["ok"]:
            steps.append(_step(f"port{p}", f"Porta {p} — {what}", "ok", f"risponde in {r['ms']} ms"))
            continue
        port_ok = False
        if r["error"] == "refused":
            hint = ("La stampante è raggiungibile ma il servizio non ascolta: "
                    + ("attiva 'Solo LAN' nel menu Rete della stampante."
                       if conn_type == "bambu_lan" else
                       "accendi la Modalità LAN sul display (Impostazioni → Rete)."
                       if conn_type == "anycubic_lan" else
                       "controlla la porta nel profilo (Moonraker usa di solito 7125)."
                       if conn_type == "moonraker" else
                       "controlla la porta (di solito 80) e che il servizio sia attivo."))
            detail = "connessione rifiutata"
        else:
            if via == "lan":
                hint = ("Stampante spenta oppure IP cambiato: controllalo nel suo menu "
                        "Rete/WLAN e aggiornalo qui.")
            elif via == "tailscale" or info["tailscale"]:
                hint = ("La VPN è attiva ma non porta alla rete di casa: il dispositivo "
                        "di casa che la condivide è acceso e la rotta è approvata? "
                        "Oppure la stampante è spenta.")
            else:
                hint = "Normale se sei fuori casa: attiva la VPN verso casa e riprova."
            detail = "nessuna risposta" if r["error"] == "timeout" else r["error"]
        steps.append(_step(f"port{p}", f"Porta {p} — {what}", "error", detail, hint))

    # 4. servizio
    if port_ok and check is not None:
        try:
            await asyncio.wait_for(check(), timeout=10.0)
            steps.append(_step("service", "La stampante risponde", "ok", "connessione completa"))
        except Exception as exc:  # motivo leggibile dal client
            msg = str(exc) or exc.__class__.__name__
            hint = ""
            if "access" in msg.lower() or "codice" in msg.lower() or "auth" in msg.lower():
                hint = "Ricontrolla il codice d'accesso nel menu Rete della stampante."
            steps.append(_step("service", "La stampante risponde", "error", msg, hint))
    return _verdict(steps, info, via)


def _verdict(steps, info, via) -> Dict[str, Any]:
    ok = all(s["status"] != "error" for s in steps)
    return {"ok": ok, "via": via, "steps": steps, "network": info}
