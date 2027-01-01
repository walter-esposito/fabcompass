"""Avvisi e notifiche sul telefono (2027-01-01)."""

import asyncio
import base64
import io
import json

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.hashes import SHA256
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from app.services import failure_watch as F
from app.services import notify as N
from app.services import webpush as W
from app.services.connections.bambu_errors import alert
from app.services.connections.bambu_lan import normalize_report

# esempio ufficiale della norma (RFC 8291, appendice A)
UA = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
END = "https://web.push.apple.com/abc"
DONE = {"state": "idle", "detail": "stampa completata"}


@pytest.fixture(autouse=True)
def _pulito(monkeypatch):
    N._SEEN.clear()
    N._OWN.clear()
    yield


def see(*states, mid="a1", process="fdm", step=20.0, t0=1000.0):
    return [N.observe(mid, "A1 mini", process, {"state": s} if isinstance(s, str) else s, now=t0 + i * step)
            for i, s in enumerate(states)]


def test_cifratura_uguale_all_esempio_della_norma():
    out = W.encrypt(b"When I grow up, I want to be a watermelon", UA, AUTH,
                    salt=W.unb64("DGv6ra1nlYgDCS1FRnbzlw"), sender="yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw")
    assert W.b64(out) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8w"
        "EqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_firma_del_mittente():
    key = W.new_key()
    head = W.authorization(END, key, now=1e9)
    token, k = head.removeprefix("vapid t=").split(", k=")
    h, c, s = token.split(".")
    claims = json.loads(W.unb64(c))
    assert claims["aud"] == "https://web.push.apple.com" and 0 < claims["exp"] - 1e9 <= 86400
    assert "@" not in claims["sub"]          # mai l'indirizzo di qualcuno
    raw = W.unb64(s)
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), W.unb64(k))
    pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
               f"{h}.{c}".encode(), ec.ECDSA(SHA256()))
    assert W.authorization(END, key, now=1e9 + 3600) == head      # non si rifà ogni volta
    assert W.authorization(END, key, now=1e9 + 7 * 3600) != head


@pytest.mark.parametrize("url,ok", [
    (END, True), ("https://fcm.googleapis.com/fcm/send/x", True), ("http://web.push.apple.com/x", False),
    ("https://push.apple.com.evil.it/x", False), ("https://127.0.0.1/x", False), ("https://a@fcm.googleapis.com/x", False),
    ("https://fcm.googleapis.com:8080/x", False), ("https://evilfcm.googleapis.com/x", False)])
def test_si_spedisce_solo_ai_servizi_dei_browser(url, ok):
    assert W.allowed(url) is ok


def test_stampa_finita_una_volta_sola():
    assert see("idle", "printing", DONE, DONE) == [None, None, "done", None]
    ev = N.info()["events"]
    assert len(ev) == 1 and ev[0]["kind"] == "finished" and "A1 mini" in ev[0]["it"]["title"]


def test_motore_appena_partito_non_avvisa():
    assert see(DONE, DONE) == [None, None]
    N._SEEN.clear()
    assert see({"state": "error", "detail": "x"}, {"state": "error", "detail": "x"}) == [None, None]


def test_libera_senza_spiegazioni_si_riguarda():
    # una lettura vuota dopo il ricollegamento non e' una stampa fermata
    assert see("printing", "idle", "printing", "idle", "idle", "idle") == [None, None, None, None, "stopped", None]
    N._SEEN.clear()
    assert see({"state": "printing", "progress": 0.97}, "idle", "idle")[-1] == "done"


def test_pausa_e_stop_dell_utente_non_avvisano(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(N.time, "monotonic", lambda: clock[0])
    see("idle", "printing")
    N.note_command("a1", "pause")
    assert see("paused", t0=1050) == [None]
    N.note_command("a1", "resume")
    assert see("printing", "paused", t0=1100) == [None, "paused"]      # questa non l'ha chiesta nessuno
    N.note_command("a1", "cancel")
    assert see("error", t0=1150) == [None]                             # Bambu: annullata = FAILED
    assert see("printing", "cancelling", "idle", "idle", t0=1200) == [None] * 4   # dal display


def test_dopo_una_pausa_dell_utente_un_guasto_avvisa(monkeypatch):
    monkeypatch.setattr(N.time, "monotonic", lambda: 1000.0)
    see("printing")
    N.note_command("a1", "pause")
    assert see("paused", {"state": "error", "detail": "errore di stampa"}, t0=1020) == [None, "error"]


def test_sparita_dalla_rete_dopo_cinque_minuti():
    out = see("printing", *["offline"] * 20)
    assert out.count("lost") == 1 and out.index("lost") == 16
    N._SEEN.clear()
    assert set(see("idle", *["offline"] * 20)) == {None}


def test_klipper_bloccato_avvisa_subito():
    bad = {"state": "offline", "detail": "MCU shutdown", "alert": {"it": "MCU shutdown", "en": "MCU shutdown", "kind": "problem"}}
    assert see("printing", bad, bad) == [None, "error", None]


def test_cnc_e_laser():
    assert see("printing", "attention", "printing", {"state": "idle", "outcome": "done"}, process="cnc", mid="z1") == [
        None, "attention", None, "done"]
    assert see("printing", "paused", {"state": "idle", "outcome": "stopped"}, process="laser", mid="l") == [None] * 3
    assert see("printing", {"state": "error", "outcome": "error", "detail": "porta"}, process="laser", mid="m")[-1] == "error"


def test_motivi_bambu():
    st = normalize_report({"print": {"gcode_state": "PAUSE", "print_error": 0x07018011}})
    assert st["alert"]["it"] == "filamento finito nell'AMS" and st["detail"] == st["alert"]["it"]
    assert see("printing", st) == [None, "paused"]
    assert "Filamento finito nell'AMS" in N.info()["events"][0]["it"]["body"]
    assert "alert" not in normalize_report({"print": {"gcode_state": "RUNNING", "print_error": 0}})
    assert alert(0x05024007, False) is None and "0502-4007" in alert(0x05024007, True)["it"]
    cancelled = normalize_report({"print": {"gcode_state": "FAILED", "print_error": 0x0300400C}})
    assert see("printing", cancelled, mid="b") == [None, None]
    ai = normalize_report({"print": {"gcode_state": "PAUSE", "print_error": 0x03008003}})
    assert see("printing", ai, mid="c") == [None, "spaghetti"]
    left = normalize_report({"print": {"gcode_state": "FINISH", "print_error": 0x03008004}})
    assert see("printing", left, mid="d")[-1] == "done"      # codice rimasto li': la stampa e' finita


def test_tipi_spenti():
    N.set_kind("finished", False)
    see("printing", DONE)
    assert N.info()["events"] == []


def _sub(client, endpoint=END, **h):
    return client.post("/api/notify/devices", headers=h, json={"endpoint": endpoint, "keys": {"p256dh": UA, "auth": AUTH}, "lang": "en"})


def test_consegna_e_telefono_che_non_riceve_piu(monkeypatch):
    client = TestClient(main.app)
    assert _sub(client).status_code == 200 and _sub(client).status_code == 200
    assert len(N.info()["devices"]) == 1
    codes, sent = [503, 201, 410], []

    def post(self, url, content, headers):
        sent.append((url, headers))
        return httpx.Response(codes.pop(0))
    monkeypatch.setattr(httpx.Client, "post", post)
    monkeypatch.setattr(N.time, "sleep", lambda s: None)
    ev = {"id": 1, "machine_id": "a1", "it": {"title": "t", "body": "b"}, "en": {"title": "t", "body": "b"}}
    assert N._deliver_all(ev)[0]["error"] is None and len(sent) == 2      # la prima volta si riprova
    assert sent[0][1]["Content-Encoding"] == "aes128gcm"
    assert N._deliver_all(ev)[0]["error"] and N.info()["devices"] == []


def test_registrazione_solo_dalla_nostra_pagina():
    client = TestClient(main.app)
    assert _sub(client, origin="https://cattivo.it").status_code == 403
    assert _sub(client, origin="http://testserver").status_code == 200
    assert _sub(client, "https://cattivo.it/x").status_code == 422
    body = client.get("/api/notify").text
    assert END not in body and N._load()["key"] not in body       # niente segreti nella pagina


def _jpeg(v):
    b = io.BytesIO()
    Image.new("RGB", (64, 64), (v, v, v)).save(b, "JPEG")
    return b.getvalue()


def _watch(monkeypatch, states, frame, score=0.9, auto=True):
    told, paused = [], []
    monkeypatch.setattr(F, "model_ready", lambda: True)
    monkeypatch.setattr(F, "detect", lambda j: [(score, (0, 0, 1, 1))])
    monkeypatch.setattr(F, "on_event", lambda mid, what: told.append(what))
    states = list(states)

    async def status():
        return {"state": states.pop(0) if states else "idle"}

    async def snap(cam):
        return frame

    async def pause():
        paused.append(1)

    async def run():
        w = F.start(f"w{id(states)}", 0.001, auto, status, snap, pause)
        await w.task
    asyncio.run(run())
    return told, len(paused)


def test_ripresa_dall_utente_non_la_ferma_di_nuovo(monkeypatch):
    told, n = _watch(monkeypatch, ["printing"] * 2 + ["paused"] * 2 + ["printing"] * 6, _jpeg(120))
    assert n == 1 and told == ["alarm", "paused", "alarm"]


def test_telecamera_al_buio_lo_dice_una_volta(monkeypatch):
    assert _watch(monkeypatch, ["printing"] * 12, _jpeg(3)) == (["blind"], 0)


def test_controllo_automatico(monkeypatch):
    started = []
    monkeypatch.setattr(main.fwatch, "model_ready", lambda: True)
    monkeypatch.setattr(main.fwatch, "current", lambda mid: None)
    monkeypatch.setattr(main.fwatch, "start", lambda mid, *a: started.append((mid, a[1])))

    class C:
        get_status = camera_snapshot = pause = None
    monkeypatch.setattr(main, "_require_client", lambda mid: C())
    rows = [({"id": "a1"}, None)]
    go = lambda s: asyncio.run(main._auto_watch(rows, {"a1": {"state": s}}))  # noqa: E731
    go("printing")
    assert started == []
    N.set_watch("a1", True, True)
    go("idle"), go("printing")
    assert started == [("a1", True)]
    main.printer_watch_stop("a1")           # spento a mano: vale per questa stampa
    go("printing")
    assert len(started) == 1
    go("idle"), go("printing")
    assert len(started) == 2
