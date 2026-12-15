"""«Descrivi il pezzo» con un'IA locale (2026-12-15): impostazioni, server
compatibile OpenAI finto (httpx.MockTransport), lettura della risposta,
controlli di misure/fori/scritte e il giro completo con OpenSCAD vero
(saltato se OpenSCAD non c'è)."""

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services import claude_runner as CR
from app.services import local_agent as LA
from app.services import openscad

SCAD = openscad.find()
needs_scad = pytest.mark.skipif(not SCAD, reason="OpenSCAD non installato")

PREFS = {"provider": "local", "url": "http://127.0.0.1:11434/v1", "model": "prova:1b", "api_key": ""}
U1 = [{"id": "snapmaker_u1", "name": "Snapmaker U1", "bed": {"x": 270, "y": 270, "z": 270},
       "nozzle": {"diameter": 0.4}}]
PRESETS = {"snapmaker_u1": ["0.20mm Standard @Snapmaker U1 (0.4 nozzle)", "0.28mm Draft @Snapmaker U1 (0.4 nozzle)"]}


def _server(replies, seen=None):
    """Server finto: /models e /chat/completions in stream, una risposta per chiamata."""
    replies = list(replies)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen2.5-coder:7b"}, {"id": "nomic-embed-text"}]})
        body = json.loads(req.content)
        if seen is not None:
            seen.append(body)
        text = replies.pop(0)
        chunks = [text[i:i + 40] for i in range(0, len(text), 40)]
        sse = "".join(f"data: {json.dumps({'choices': [{'delta': {'content': c}}]})}\n\n" for c in chunks)
        return httpx.Response(200, text=sse + "data: [DONE]\n\n",
                              headers={"content-type": "text/event-stream"})
    return httpx.MockTransport(handler)


def _wait(rid, s=60):
    t = time.time()
    while CR.get(rid)["phase"] == "running" and time.time() - t < s:
        time.sleep(0.05)
    return CR.get(rid)


@pytest.fixture(autouse=True)
def _pulito():
    CR._RUNS.clear()
    LA._SESSIONS.clear()
    yield
    CR._RUNS.clear()


# --- impostazioni --------------------------------------------------------------

def test_impostazioni_salvate_e_chiave_nascosta():
    assert LA.load_prefs()["provider"] == "claude"          # di serie resta Claude Code
    out = LA.save_prefs({"provider": "local", "url": "http://127.0.0.1:1234/v1/", "model": "qwen", "api_key": "s3gr3t0"})
    assert out == {**out, "provider": "local", "url": "http://127.0.0.1:1234/v1", "model": "qwen", "has_key": True}
    assert "api_key" not in out and "s3gr3t0" not in json.dumps(out)
    assert LA.load_prefs()["api_key"] == "s3gr3t0"
    for bad in ({"provider": "gpt"}, {"url": "ftp://x"}, {"url": "http://x/ a"}, {"model": "a\nb"}):
        with pytest.raises(ValueError):
            LA.save_prefs(bad)


def test_modelli_senza_embedding_e_indirizzo_senza_v1():
    seen = []

    def h(req):
        seen.append(str(req.url))
        return httpx.Response(200, json={"data": [{"id": "gemma"}, {"id": "nomic-embed-text"}]})
    assert LA.list_models("http://127.0.0.1:11434", transport=httpx.MockTransport(h)) == ["gemma"]
    assert seen == ["http://127.0.0.1:11434/v1/models"]


def test_server_spento_messaggio_chiaro():
    def h(req):
        raise httpx.ConnectError("rifiutata")
    with pytest.raises(LA.LocalAIError, match="è acceso"):
        LA.list_models("http://127.0.0.1:9", transport=httpx.MockTransport(h))


def test_modello_mancante_dice_come_scaricarlo():
    t = httpx.MockTransport(lambda req: httpx.Response(404, json={"error": "model 'x' not found"}))
    with pytest.raises(LA.LocalAIError, match="ollama pull prova:1b"):
        LA.chat(PREFS, [{"role": "user", "content": "ciao"}], transport=t)


def test_chat_a_pezzi_senza_ragionamento():
    t = _server(["<think>penso…</think>Ciao! Quanto è lungo?"])
    assert LA.chat(PREFS, [{"role": "user", "content": "x"}], transport=t) == "Ciao! Quanto è lungo?"


# --- lettura della risposta e controlli ------------------------------------------

def test_risposta_codice_e_campi():
    p = LA.parse_reply("Ecco la scatola.\n```openscad\nlarghezza = 60;\ncube([larghezza, 40, 25]);\n```\n"
                       "NOME: scatola-60\n**QUALITÀ:** Standard\nSUPPORTI: off\n")
    assert p["code"].startswith("larghezza = 60;")
    assert p["fields"] == {"NOME": "scatola-60", "QUALITA": "Standard", "SUPPORTI": "off"}
    assert p["text"] == "Ecco la scatola."
    assert LA.parse_reply("Quanto deve essere alta?")["code"] is None
    assert LA._pick_preset("Standard", PRESETS["snapmaker_u1"]).startswith("0.20mm Standard")
    assert LA._pick_preset("bozza", PRESETS["snapmaker_u1"]).startswith("0.28mm Draft")
    assert LA._pick_preset("Ultra", PRESETS["snapmaker_u1"]) is None
    assert LA.slug("Targhetta «FUFFI» 80×40!") == "targhetta-fuffi-80-40"


def test_misure_e_fori_dalla_richiesta():
    assert LA.wanted_size("Una targhetta 80 × 40 mm con") == [40, 80]
    assert LA.wanted_size("scatolina 60x40x25 mm") == [25, 40, 60]
    assert LA.wanted_size("una vite M8") is None
    assert LA.wanted_holes("due fori da 4 mm") == 2 and LA.wanted_holes("con 4 fori") == 4
    assert LA.size_problem("80 × 40 mm", [80.4, 40]) == ""
    assert "91.2" in LA.size_problem("80 × 40 mm", [91.2, 42.9])
    # stampa 3D: il coperchio accanto allarga il pezzo, ma non deve essere più piccolo
    assert LA.size_problem("60x40x25 mm", [130, 40, 25], only_smaller=True) == ""
    assert LA.size_problem("60x40x25 mm", [30, 20, 25], only_smaller=True) != ""


# --- giro completo con OpenSCAD vero ----------------------------------------------

BOX_BAD = "```openscad\nscatola = cube([60, 40, 25]);\nview();\n```\nNOME: scatola\n"
BOX_OK = ("Ho fatto una scatola piena.\n```openscad\nlarghezza = 60; // larghezza\n"
          "cube([larghezza, 40, 25]);\n```\nNOME: scatola\nQUALITA: Standard\nSUPPORTI: off\n")


@needs_scad
def test_stampa_3d_corregge_errore_e_prepara_la_stampa(tmp_path):
    seen, posted = [], []
    t = _server([BOX_BAD, BOX_OK], seen)
    r = LA.start("Una scatola 60 x 40 x 25 mm", tmp_path, "http://e", "SISTEMA", None, SCAD, "fdm", U1,
                 PRESETS, None, PREFS, transport=t,
                 http_post=lambda stl, mid, params: posted.append((stl.name, mid, params)) or {"id": "cafe1234"})
    run = _wait(r["id"])
    assert run["phase"] == "done", run
    assert run["jobs"] == ["cafe1234"]
    assert posted == [("scatola.stl", "snapmaker_u1",
                       {"supports": "off", "process_preset": "0.20mm Standard @Snapmaker U1 (0.4 nozzle)"})]
    # il secondo giro ha ricevuto l'errore vero di OpenSCAD
    assert len(seen) == 2 and "problema" in seen[1]["messages"][-1]["content"]
    assert seen[0]["messages"][0] == {"role": "system", "content": "SISTEMA"}
    texts = " ".join(e["text"] for e in run["events"])
    assert "60 × 40 × 25" in texts and "L'IA locale corregge il disegno" in texts
    assert (tmp_path / "scatola" / "scatola.scad").read_text(encoding="utf-8").startswith("larghezza = 60;")
    assert (tmp_path / "scatola" / "scatola.png").exists()


def test_domanda_poi_risposta_nella_stessa_conversazione(tmp_path):
    seen = []
    t = _server(["Quanto deve essere alto il gancio?", "Va bene, ora lo disegno… (nessun codice)"], seen)
    r = LA.start("Un gancio", tmp_path, "http://e", "S", None, SCAD or "openscad", "fdm", U1, {}, None,
                 PREFS, transport=t)
    run = _wait(r["id"])
    assert run["phase"] == "done" and run["jobs"] == []
    assert run["events"][-1] == {"kind": "text", "text": "Quanto deve essere alto il gancio?"}
    r2 = LA.start("10 cm", tmp_path, "http://e", "S", run["session"], SCAD or "openscad", "fdm", U1, {},
                  None, PREFS, transport=t)
    _wait(r2["id"])
    roles = [m["role"] for m in seen[1]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]
    assert seen[1]["messages"][-1]["content"] == "10 cm"


TAG_OUT = ("```openscad\nparte = 0;\n$fn = 32;\nmodule taglio() { square([80, 40]); }\n"
           "module incisione() { translate([-30, 0]) square([20, 5]); }\n"
           "if (parte == 1) taglio(); else if (parte == 2) incisione(); else { taglio(); incisione(); }\n```\nNOME: targa\n")
TAG_OK = ("```openscad\nparte = 0;\n$fn = 32;\n"
          "module taglio() { difference() { square([80, 40]); translate([8, 20]) circle(d=4); translate([72, 20]) circle(d=4); } }\n"
          "module incisione() { translate([30, 18]) square([20, 5]); }\n"
          "if (parte == 1) taglio(); else if (parte == 2) incisione(); else { taglio(); incisione(); }\n```\nNOME: targa\n")


@needs_scad
def test_laser_scritta_fuori_e_fori_mancanti_tornano_all_ia(tmp_path):
    seen = []
    t = _server([TAG_OUT, TAG_OK], seen)
    r = LA.start("Una targhetta 80 × 40 mm con due fori da 4 mm", tmp_path, "http://e", "S", None, SCAD,
                 "laser", [], {}, (400, 400), PREFS, transport=t)
    run = _wait(r["id"])
    assert run["phase"] == "done", run
    assert "escono dal pezzo" in seen[1]["messages"][-1]["content"]
    assert run["drawings"] == ["targa/targa.svg"]
    assert (tmp_path / "targa" / "targa.png").exists()
    assert "80 × 40 mm, 3 forme da tagliare e 1 da incidere" in run["events"][-1]["text"]


def test_ferma_il_lavoro(tmp_path):
    import threading
    gate = threading.Event()

    def slow(req):
        gate.wait(5)
        return httpx.Response(200, text="data: [DONE]\n\n")
    r = LA.start("x", tmp_path, "http://e", "S", None, "openscad", "fdm", U1, {}, None, PREFS,
                 transport=httpx.MockTransport(slow))
    assert CR.stop(r["id"])["phase"] == "stopped"
    gate.set()
    time.sleep(0.2)
    assert CR.get(r["id"])["phase"] == "stopped"


def test_senza_modello_o_senza_openscad(tmp_path):
    with pytest.raises(ValueError, match="modello"):
        LA.start("x", tmp_path, "http://e", "S", None, "openscad", prefs={**PREFS, "model": ""})
    with pytest.raises(ValueError, match="OpenSCAD"):
        LA.start("x", tmp_path, "http://e", "S", None, None, prefs=PREFS)


def test_istruzioni_con_stampanti_e_regole_2d():
    s = LA.system_prompt("fdm", U1, PRESETS, "PETG")
    assert "Snapmaker U1: piatto 270 x 270 x 270 mm" in s and "0.20mm Standard" in s and "PETG" in s
    s2 = LA.system_prompt("cnc", [], {})
    assert "module taglio()" in s2 and "fresa = 3.175" in s2 and "200 x 200" in s2


# --- indirizzi del motore ----------------------------------------------------------

def test_api_impostazioni_e_chat_passa_all_ia_locale(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "EXPORT_DIR", tmp_path)
    monkeypatch.setattr(main_mod, "_fdm_presets", lambda m: {"process": ["0.20mm Standard"]})
    called = {}

    def fake_start(prompt, d, url, system, session, exe, area, machines, presets, bed):
        called.update(prompt=prompt, area=area, system=system, machines=[m["id"] for m in machines])
        return {"id": "x", "phase": "running", "events": []}
    monkeypatch.setattr(LA, "start", fake_start)
    c = TestClient(main_mod.app)
    assert c.get("/api/ai/settings").json()["provider"] == "claude"
    assert c.post("/api/ai/settings", json={"url": "ftp://x"}).status_code == 422
    j = c.post("/api/ai/settings", json={"provider": "local", "model": "gemma4:e4b"}).json()
    assert j["provider"] == "local" and j["model"] == "gemma4:e4b"
    assert c.get("/api/claude/status").json()["ai"]["provider"] == "local"
    r = c.post("/api/claude/ask", json={"prompt": "un gancio", "machine_ids": ["snapmaker_u1"]})
    assert r.status_code == 200, r.text
    assert called["area"] == "fdm" and called["machines"] == ["snapmaker_u1"]
    assert "0.20mm Standard" in called["system"]
    assert not (tmp_path / "Pezzi su misura" / "CLAUDE.md").exists()     # Claude non serve
    m = c.get("/api/ai/models", params={"url": "http://127.0.0.1:9/v1"}).json()
    assert m["ok"] is False and "acceso" in m["error"]


# --- «Prova la connessione» (2026-12-15) --------------------------------------

def test_prova_connessione_chiave_e_modello():
    seen = []

    def h(req):
        seen.append(req.headers.get("authorization"))
        if req.headers.get("authorization") != "Bearer giusta":
            return httpx.Response(401, json={"error": "Unauthorized"})
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen4"}]})
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"pronto"}}]}\n\ndata: [DONE]\n\n')
    t = httpx.MockTransport(h)
    base = {**PREFS, "model": "qwen4"}
    bad = LA.test({**base, "api_key": "sbagliata"}, transport=t)
    assert bad["ok"] is False and bad["step"] == "server" and "chiave" in bad["error"]
    ok = LA.test({**base, "api_key": "giusta"}, transport=t)
    assert ok["ok"] is True and ok["reply"] == "pronto" and ok["models"] == ["qwen4"]
    missing = LA.test({**base, "api_key": "giusta", "model": "altro"}, transport=t)
    assert missing["ok"] is False and missing["step"] == "model"
    assert set(seen) == {"Bearer sbagliata", "Bearer giusta"}


def test_api_prova_connessione_e_chiave_tolta(monkeypatch):
    c = TestClient(main_mod.app)
    c.post("/api/ai/settings", json={"provider": "local", "api_key": "x1"})
    assert c.get("/api/ai/settings").json()["has_key"] is True
    assert c.post("/api/ai/settings", json={"api_key": ""}).json()["has_key"] is False
    monkeypatch.setattr(LA, "test", lambda p: {"ok": True, "got": p["provider"]})
    assert c.post("/api/ai/test").json() == {"ok": True, "got": "local"}
