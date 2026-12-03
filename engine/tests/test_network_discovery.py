"""Ricerca delle stampanti in rete (services/connections/discovery.py).

I campioni sono risposte vere: annuncio SSDP di una A1 mini e
/machine/system_info di una Snapmaker U1 (rete di casa, 2026-11-21).
"""

import asyncio

from fastapi.testclient import TestClient

from app import main
from app.services.connections import discovery as d

A1_NOTIFY = (
    b"NOTIFY * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nServer: UPnP/1.0\r\n"
    b"Location: 192.168.1.149\r\nNT: urn:bambulab-com:device:3dprinter:1\r\n"
    b"USN: 0309DA500000001\r\nCache-Control: max-age=1800\r\n"
    b"DevModel.bambu.com: N1\r\nDevName.bambu.com: A1 Mini\r\nDevSignal.bambu.com: -75\r\n"
    b"DevConnect.bambu.com: cloud\r\nDevBind.bambu.com: occupied\r\n"
    b"DevVersion.bambu.com: 01.07.01.00\r\n\r\n"
)

U1_PRINTER_INFO = {"result": {"state": "ready", "hostname": "lava",
                              "software_version": "2.1.0.157_20261028045538"}}
U1_SYSTEM_INFO = {"result": {"system_info": {"product_info": {
    "machine_type": "Snapmaker U1", "serial_number": "8110025101800189R03V",
    "device_name": "U1", "firmware_version": "2.1.0"}}}}


def test_parse_ssdp_bambu():
    dev = d.parse_ssdp(A1_NOTIFY, "192.168.1.149")
    assert dev["ip"] == "192.168.1.149"
    assert dev["kind"] == "bambu_lan"
    assert dev["model"] == "A1 mini"
    assert dev["serial"] == "0309DA500000001"
    assert dev["mode"] == "cloud"
    assert dev["firmware"] == "01.07.01.00"


def test_parse_ssdp_ignores_search_and_other_devices():
    search = (b"M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1990\r\n"
              b"ST: urn:bambulab-com:device:3dprinter:1\r\n\r\n")
    assert d.parse_ssdp(search, "192.168.1.63") is None
    tv = b"NOTIFY * HTTP/1.1\r\nNT: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n"
    assert d.parse_ssdp(tv, "192.168.1.20") is None


def test_parse_moonraker_product_info():
    info = d.parse_moonraker(U1_PRINTER_INFO, U1_SYSTEM_INFO)
    assert info["kind"] == "moonraker"
    assert (info["brand"], info["model"]) == ("Snapmaker", "U1")
    assert info["serial"] == "8110025101800189R03V"
    assert info["state"] == "ready"
    # Moonraker senza product_info: si usa l'hostname
    bare = d.parse_moonraker({"result": {"hostname": "voron24", "state": "ready"}}, None)
    assert bare["name"] == "voron24" and bare["model"] is None


def test_classify_http():
    assert d.classify_http(401, {"WWW-Authenticate": 'Digest realm="Printer API"'}, "") == "prusalink"
    assert d.classify_http(200, {}, "<title>OctoPrint Login</title>") == "octoprint"
    assert d.classify_http(200, {}, "<title>Mainsail</title>") == "moonraker_web"
    assert d.classify_http(200, {"Server": "lighttpd"}, "<title>Router</title>") is None


def test_bambu_model_from_serial():
    assert d.bambu_model_from_serial("0309DA500000001") == "A1 mini"
    assert d.bambu_model_from_serial("01P00A123456789") == "P1S"
    assert d.bambu_model_from_serial("ZZZ") is None
    assert d.bambu_model_from_serial(None) is None


MACHINES = [
    {"id": "bambu_lab_a1_mini", "name": "Bambu Lab A1 Mini", "brand": "Bambu Lab",
     "model": "A1 Mini", "process": "fdm", "gcode_dialect": "bambu", "connection": {}},
    {"id": "snapmaker_u1", "name": "Snapmaker U1", "brand": "Snapmaker", "model": "U1",
     "process": "fdm", "gcode_dialect": "klipper", "connection": {}},
    {"id": "any_cubic_kobra_x", "name": "Anycubic Kobra X", "brand": "Anycubic",
     "model": "Kobra X", "process": "fdm", "gcode_dialect": "klipper",
     "connection": {"type": "handoff"}},
    {"id": "makera_z1pro", "name": "Makera Z1 Pro", "model": "Z1 Pro", "process": "cnc",
     "gcode_dialect": "smoothieware", "connection": {}},
    {"id": "fdm_generic", "name": "FDM", "model": "FDM", "process": "fdm",
     "gcode_dialect": "marlin", "connection": {}},
]


def test_match_linked_best_and_handoff_excluded():
    u1 = {"ip": "192.168.1.110", "kind": "moonraker", "port": 7125,
          "brand": "Snapmaker", "model": "U1"}
    out = d.match(u1, MACHINES, {"snapmaker_u1": {"host": "192.168.1.110"}})
    assert out["linked"] == "snapmaker_u1"
    assert out["best"] == "snapmaker_u1"
    ids = [c["id"] for c in out["candidates"]]
    assert "any_cubic_kobra_x" not in ids  # solo slicer del produttore
    assert "fdm_generic" not in ids and "bambu_lab_a1_mini" not in ids


def test_match_bambu_unknown_model_suggests_catalog():
    p1s = {"ip": "192.168.1.150", "kind": "bambu_lan", "port": 8883,
           "brand": "Bambu Lab", "model": "P1S", "serial": "01P..."}
    out = d.match(p1s, MACHINES, {})
    assert out["linked"] is None and out["best"] is None
    assert [c["id"] for c in out["candidates"]] == ["bambu_lab_a1_mini"]
    assert out["catalog_query"] == "Bambu Lab P1S"
    a1 = d.match({**p1s, "model": "A1 mini"}, MACHINES, {})
    assert a1["best"] == "bambu_lab_a1_mini" and a1["catalog_query"] is None
    # una A1 (non mini) non va confusa con la A1 mini
    assert d.match({**p1s, "model": "A1"}, MACHINES, {})["best"] is None


def test_match_makera_only_smoothieware():
    mk = {"ip": "192.168.1.50", "kind": "makera", "port": 2222, "brand": "Makera"}
    assert [c["id"] for c in d.match(mk, MACHINES, {})["candidates"]] == ["makera_z1pro"]


def test_bambu_serial_none_when_nothing_listens():
    # porta chiusa su loopback: nessun certificato, nessun falso positivo
    assert asyncio.run(d._bambu_serial("127.0.0.1")) is None


def test_endpoint_matches_devices(monkeypatch):
    async def fake(seconds, wide):
        return {"devices": [{"ip": "192.168.1.149", "kind": "bambu_lan", "port": 8883,
                             "brand": "Bambu Lab", "model": "A1 mini",
                             "serial": "0309DA500000001", "name": "A1 Mini",
                             "firmware": None}],
                "networks": ["192.168.1.0/24"], "took_ms": 1}

    monkeypatch.setattr(main.net_discovery, "discover", fake)
    with TestClient(main.app) as c:
        r = c.get("/api/network/discover")
    assert r.status_code == 200
    dev = r.json()["devices"][0]
    assert dev["best"] == "bambu_lab_a1_mini"
    assert dev["serial"] == "0309DA500000001"
    assert r.json()["networks"] == ["192.168.1.0/24"]
