"""Diagnosi guidata della connessione (rete di casa / VPN / porte / servizio)."""

import asyncio

from app.services.connections import network as net


def _run(monkeypatch, src, ports_ok, conn_type="moonraker", check=None, tailscale=False):
    monkeypatch.setattr(net, "route_source", lambda ip: src)
    monkeypatch.setattr(net, "network_info", lambda: {
        "addresses": [], "tailscale": tailscale, "lan_subnets": []})

    async def probe(host, port, timeout=net.TCP_TIMEOUT_S):
        return {"ok": True, "ms": 12} if ports_ok else {"ok": False, "error": "timeout"}

    monkeypatch.setattr(net, "tcp_probe", probe)
    return asyncio.run(net.diagnose(conn_type, "192.168.1.107", None, check))


def test_stessa_rete_tutto_ok(monkeypatch):
    async def check():
        return None

    r = _run(monkeypatch, "192.168.1.20", True, check=check)
    assert r["ok"] and r["via"] == "lan"
    assert [s["key"] for s in r["steps"]] == ["address", "route", "port7125", "service"]


def test_fuori_casa_senza_vpn_spiega_cosa_fare(monkeypatch):
    r = _run(monkeypatch, "192.168.55.79", False)
    assert not r["ok"] and r["via"] == "other"
    route = r["steps"][1]
    assert route["status"] == "warn" and "VPN" in route["hint"]
    assert "fuori casa" in r["steps"][2]["hint"]


def test_tailscale_senza_rotta_di_casa(monkeypatch):
    r = _run(monkeypatch, "100.101.2.3", False, tailscale=True)
    assert r["via"] == "tailscale"
    assert "approvata" in r["steps"][2]["hint"]


def test_bambu_prova_mqtt_e_ftps_e_riporta_il_motivo(monkeypatch):
    async def check():
        raise RuntimeError("codice d'accesso errato")

    r = _run(monkeypatch, "192.168.1.20", True, conn_type="bambu_lan", check=check)
    keys = [s["key"] for s in r["steps"]]
    assert "port8883" in keys and "port990" in keys
    assert r["steps"][-1]["status"] == "error"
    assert "codice" in r["steps"][-1]["hint"]


def test_nome_non_risolvibile():
    r = asyncio.run(net.diagnose("moonraker", "stampante.invalid", None))
    assert not r["ok"] and r["steps"][0]["status"] == "error"
