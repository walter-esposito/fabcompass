"""Luce stampante: Moonraker (SET_LED su [led]) e Bambu (ledctrl system).
Comandi verificati su Snapmaker U1 e Bambu A1 mini reali."""

import asyncio
import json

import httpx
import pytest

from app.services.connections import MoonrakerClient
from app.services.connections.bambu_lan import BambuLanClient


# ---------------------------------------------------------- Moonraker (U1)

def _u1(rec, objects=("led cavity_led", "extruder"), on=False):
    state = {"on": on}

    def handler(request):
        p = request.url.path
        if p == "/printer/objects/list":
            return httpx.Response(200, json={"result": {"objects": list(objects)}})
        if p == "/printer/objects/query":
            v = 1.0 if state["on"] else 0.0
            return httpx.Response(200, json={"result": {"status": {
                "led cavity_led": {"color_data": [[v, v, v, v]]}}}})
        if p == "/printer/gcode/script":
            body = json.loads(request.content)["script"]
            rec.append(body)
            state["on"] = "RED=1" in body
            return httpx.Response(200, json={"result": "ok"})
        return httpx.Response(404, json={"message": "no"})

    return handler


def _run_mr(handler, fn, **kw):
    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler),
                                     base_url="http://u1:7125") as http:
            return await fn(MoonrakerClient("u1", client=http, **kw))
    return asyncio.run(main())


def test_u1_ha_luce_e_accende_spegne():
    rec = []

    async def fn(c):
        assert await c.has_light() is True
        assert await c.light_is_on() is False
        await c.set_light(True)
        s1 = await c.light_is_on()
        await c.set_light(False)
        return s1

    on = _run_mr(_u1(rec), fn)
    assert on is True
    assert rec[0] == "SET_LED LED=cavity_led RED=1 GREEN=1 BLUE=1 WHITE=1 SYNC=0 TRANSMIT=1"
    assert "RED=0" in rec[1]


def test_stampante_senza_led_non_ha_luce():
    rec = []
    assert _run_mr(_u1(rec, objects=("extruder", "heater_bed")),
                   lambda c: c.has_light()) is False


# ------------------------------------------------------------ Bambu (A1 mini)

class _FakeMqtt:
    def __init__(self):
        self.published = []
        self.owner = None

    def is_connected(self):
        return True

    def publish(self, topic, payload, qos=0):
        self.published.append(json.loads(payload.decode()))

        class I:
            rc = 0
        return I()


def _bambu():
    fake = _FakeMqtt()
    c = BambuLanClient("1.2.3.4", "SER", "code", mqtt_factory=lambda o: fake)
    return c, fake


def test_bambu_ledctrl_on_off():
    c, fake = _bambu()
    c.handle_report({"print": {"lights_report": [{"node": "chamber_light", "mode": "off"}]}})
    assert asyncio.run(c.light_is_on()) is False
    asyncio.run(c.set_light(True))
    sysmsg = [m["system"] for m in fake.published if "system" in m][0]
    assert sysmsg["command"] == "ledctrl" and sysmsg["led_node"] == "chamber_light"
    assert sysmsg["led_mode"] == "on"
    c.handle_report({"print": {"lights_report": [{"node": "chamber_light", "mode": "on"}]}})
    assert asyncio.run(c.light_is_on()) is True


def test_bambu_ha_luce():
    c, _ = _bambu()
    c.handle_report({"print": {"lights_report": [{"node": "chamber_light", "mode": "on"}]}})
    assert asyncio.run(c.has_light()) is True
