"""Claude Code dentro FabCompass (2026-11-29): l'uscita stream-json diventa
passi leggibili, il lavoro di stampa preparato viene riconosciuto, i
permessi restano stretti. Claude Code vero non serve: il processo e' finto."""

import io
import sys
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services import claude_runner as CR

EVENTS = [
    {"type": "system", "subtype": "init", "session_id": "abcd1234-0000-1111-2222-333344445555"},
    {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Ok, disegno la vite M8 lunga 30 mm."},
        {"type": "tool_use", "name": "Write", "input": {"file_path": "C:/x/vite-m8/vite-m8.scad", "content": "..."}}]}},
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": "cd vite-m8 && openscad -o vite-m8.stl vite-m8.scad"}}]}},
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": "openscad -o vite-m8.png --imgsize=900,700 vite-m8.scad"}},
        {"type": "tool_use", "name": "Read", "input": {"file_path": "vite-m8.png"}}]}},
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": 'curl -s -F "file=@vite-m8.stl" -F "machine_id=snapmaker_u1" "http://127.0.0.1:8000/api/fdm/jobs"'}}]}},
    {"type": "user", "message": {"content": [
        {"type": "tool_result", "content": '{"id":"deadbeef","name":"fdm_deadbeef_vite-m8.stl","status":"draft"}'}]}},
    {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Pronto! Ho scelto 0.20 Standard.\nORCAFORGE_JOB=deadbeef"}]}},
    {"type": "result", "subtype": "success", "result": "Pronto!\nORCAFORGE_JOB=deadbeef",
     "session_id": "abcd1234-0000-1111-2222-333344445555", "total_cost_usd": 0.12, "is_error": False},
]


class FakeProc:
    seen = {}

    def __init__(self, cmd, cwd=None, env=None, **kw):
        FakeProc.seen = {"cmd": cmd, "cwd": cwd, "env": env}
        self.stdin = io.BytesIO()
        self.stdin.close = lambda: FakeProc.seen.update(prompt=self.stdin.getvalue().decode())
        self.stdout = io.BytesIO(("\n".join(json.dumps(e) for e in EVENTS) + "\n").encode())
        self.stderr = io.BytesIO(b"")
        self.pid = 1

    def wait(self):
        return 0


@pytest.fixture
def fake(monkeypatch, tmp_path):
    CR._RUNS.clear()
    monkeypatch.setattr(CR, "find_claude", lambda: "claude")
    monkeypatch.setattr(CR.subprocess, "Popen", FakeProc)
    return tmp_path


def _wait(rid):
    for _ in range(100):
        r = CR.get(rid)
        if r["phase"] != "running":
            return r
        time.sleep(0.02)
    raise AssertionError("non finisce")


def test_passi_leggibili_e_lavoro_riconosciuto(fake):
    r = CR.start("Fammi una vite M8", fake, "http://127.0.0.1:8000", None, str(fake / "OpenSCAD" / "openscad"))
    r = _wait(r["id"])
    assert r["phase"] == "done" and r["jobs"] == ["deadbeef"] and r["cost"] == 0.12
    assert r["session"].startswith("abcd1234")
    texts = [(e["kind"], e["text"]) for e in r["events"]]
    assert texts[0] == ("user", "Fammi una vite M8")
    assert ("step", "Disegna il pezzo") in texts
    assert any(e.get("file") == "vite-m8.scad" for e in r["events"])
    assert ("step", "OpenSCAD crea il pezzo 3D") in texts
    assert ("step", "Fa una foto del pezzo") in texts
    assert ("step", "Guarda la foto del pezzo per controllarlo") in texts
    assert ("step", "Chiede a FabCompass di preparare la stampa") in texts
    assert ("text", "Pronto! Ho scelto 0.20 Standard.") in texts       # il segnale non si mostra
    cmd = FakeProc.seen["cmd"]
    assert cmd[1] == "-p" and "--resume" not in cmd and FakeProc.seen["prompt"] == "Fammi una vite M8"
    allowed = cmd[cmd.index("--allowedTools") + 1]
    assert "Bash(openscad:*)" in allowed and "Bash(curl -s -F:*)" in allowed
    assert "Bash(curl:*)" not in allowed and "WebFetch" not in allowed
    assert cmd[cmd.index("--permission-mode") + 1] == "acceptEdits"
    assert "PowerShell" in cmd[cmd.index("--disallowedTools") + 1]
    assert "Bash(curl -s http://127.0.0.1:8000/api/fdm/jobs/*)" in allowed
    assert FakeProc.seen["env"]["PATH"].startswith(str(fake / "OpenSCAD"))
    assert FakeProc.seen["cwd"] == str(fake)


def test_risposta_nella_stessa_conversazione(fake):
    r = _wait(CR.start("prima", fake, "http://e", None)["id"])
    CR.start("la lunghezza è 40 mm", fake, "http://e", r["session"])
    cmd = FakeProc.seen["cmd"]
    assert cmd[cmd.index("--resume") + 1] == r["session"]


def test_controlli(fake):
    with pytest.raises(ValueError, match="Scrivi"):
        CR.start("  ", fake, "http://e")
    with pytest.raises(ValueError, match="non valida"):
        CR.start("ciao", fake, "http://e", "x; rm -rf")


def test_api_chat_e_file_solo_nella_cartella(fake, monkeypatch):
    monkeypatch.setattr(main_mod, "EXPORT_DIR", fake)
    monkeypatch.setattr(main_mod, "_fdm_presets", lambda m: {"process": []})
    c = TestClient(main_mod.app)
    st = c.get("/api/claude/status").json()
    assert st["claude"] == "claude" and st["workspace"] is False
    r = c.post("/api/claude/ask", json={"prompt": "una vite"})
    assert r.status_code == 200, r.text
    assert (fake / "Pezzi su misura" / "CLAUDE.md").exists()     # creato da solo
    rid = r.json()["id"]
    _wait(rid)
    (fake / "Pezzi su misura" / "vite.png").write_bytes(b"\x89PNG")
    j = c.get(f"/api/claude/runs/{rid}").json()
    assert j["phase"] == "done" and "vite.png" in j["images"]
    assert c.get("/api/claude/file", params={"path": "vite.png"}).status_code == 200
    assert c.get("/api/claude/file", params={"path": "../secret.png"}).status_code == 404
    assert c.get("/api/claude/file", params={"path": "CLAUDE.md"}).status_code == 404


# --- laser e CNC (2026-11-30) -------------------------------------------------

# come li esporta OpenSCAD: Y negativa, viewBox sull'ingombro, nessun colore
CUT_SVG = ('<svg width="80mm" height="40mm" viewBox="10 -45 80 40" xmlns="http://www.w3.org/2000/svg">'
           '<path d="M 10,-5 L 90,-5 L 90,-45 L 10,-45 z M 20,-20 L 24,-20 L 24,-24 L 20,-24 z"/></svg>')
ENG_SVG = ('<svg width="20mm" height="10mm" viewBox="40 -30 20 10" xmlns="http://www.w3.org/2000/svg">'
           '<path d="M 40,-20 L 60,-20 L 60,-30 L 40,-30 z"/></svg>')


def test_disegno_unito_allineato_e_colorato(tmp_path):
    from app.services import claude_drawing
    from app.services.cnc.pipeline import load_shapes, role_of

    (tmp_path / "t").mkdir()
    (tmp_path / "t" / "taglio.svg").write_text(CUT_SVG)
    (tmp_path / "t" / "incisione.svg").write_text(ENG_SVG)
    r = claude_drawing.make(tmp_path, "t/targa.svg", "t/taglio.svg", "t/incisione.svg", bed=(200, 200))
    assert (r["width_mm"], r["height_mm"]) == (80, 40)
    assert (r["cut_shapes"], r["engrave_shapes"], r["warnings"]) == (2, 1, [])
    assert (tmp_path / "t" / "targa.png").exists()
    sh = load_shapes(tmp_path / "t" / "targa.svg")      # come lo legge il laser/CNC
    eng = [s for s in sh if role_of(s) == "engrave"][0][0]
    xs, ys = [p[0] for p in eng], [p[1] for p in eng]
    # l'incisione resta dove era rispetto al taglio (non spostata nell'angolo)
    assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((30, 50, 15, 25), abs=0.01)
    assert sorted(role_of(s) for s in sh) == ["cut", "cut", "engrave"]
    with pytest.raises(ValueError):
        claude_drawing.make(tmp_path, "../fuori.svg", "t/taglio.svg")
    big = claude_drawing.make(tmp_path, "t/b.svg", "t/taglio.svg", bed=(50, 50))
    assert "non entra" in big["warnings"][0]


def test_laser_permessi_e_cartella(fake, monkeypatch):
    monkeypatch.setattr(main_mod, "EXPORT_DIR", fake)
    c = TestClient(main_mod.app)
    r = c.post("/api/claude/ask", json={"prompt": "una targhetta", "area": "laser"})
    assert r.status_code == 200, r.text
    md = (fake / "Disegni laser" / "CLAUDE.md").read_text(encoding="utf-8")
    assert "/api/claude/drawing?area=laser" in md and "parte == 1" in md
    assert FakeProc.seen["cwd"] == str(fake / "Disegni laser")
    cmd = FakeProc.seen["cmd"]
    allowed = cmd[cmd.index("--allowedTools") + 1]
    assert "/api/claude/drawing?*" in allowed and "/api/fdm/jobs" not in allowed and "curl -s -F" not in allowed
    assert "ORCAFORGE_DRAWING" in cmd[cmd.index("--append-system-prompt") + 1]
    _wait(r.json()["id"])
    # l'API del disegno lavora solo nella sua cartella
    d = fake / "Disegni laser" / "t"
    d.mkdir()
    (d / "taglio.svg").write_text(CUT_SVG)
    j = c.get("/api/claude/drawing", params={"area": "laser", "out": "t/x.svg", "cut": "t/taglio.svg"})
    assert j.status_code == 200 and j.json()["drawing"] == "t/x.svg"
    assert c.get("/api/claude/file", params={"path": "t/x.svg", "area": "laser"}).headers["content-type"].startswith("image/svg")
    assert c.get("/api/claude/drawing", params={"area": "fdm", "out": "x.svg", "cut": "t/taglio.svg"}).status_code == 422


def test_segnale_disegno(fake, monkeypatch):
    ev = [{"type": "user", "message": {"content": [{"type": "tool_result", "content": '{"drawing":"t/x.svg","png":"t/x.png"}'}]}},
          {"type": "assistant", "message": {"content": [{"type": "text", "text": "Fatto!\nORCAFORGE_DRAWING=t/y.svg"}]}}]
    monkeypatch.setattr(sys.modules[__name__], "EVENTS", ev)
    r = _wait(CR.start("x", fake, "http://e", None, None, "cnc")["id"])
    assert r["drawings"] == ["t/x.svg", "t/y.svg"] and r["area"] == "cnc"
    assert ("text", "Fatto!") in [(e["kind"], e["text"]) for e in r["events"]]
    with pytest.raises(ValueError, match="area"):
        CR.start("x", fake, "http://e", None, None, "robot")


def test_setup_primo_avvio():
    from app.main import app
    r = TestClient(app).get("/api/setup")
    assert r.status_code == 200
    d = r.json()
    for k in ("version", "installed", "orcaslicer", "orcaslicer_url", "openscad", "openscad_url",
              "claude", "claude_logged_in", "claude_url"):
        assert k in d
    assert d["installed"] is False
    assert d["orcaslicer_url"].startswith("https://")


def test_open_url_solo_http_e_dalla_pagina(monkeypatch):
    import os as _os
    from app.main import app
    opened = []
    monkeypatch.setattr(_os, "startfile", lambda u: opened.append(u), raising=False)
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda u: opened.append(u))
    c = TestClient(app)
    assert c.post("/api/open-url", json={"url": "file:///C:/Windows/system32/calc.exe"}).status_code == 422
    assert c.post("/api/open-url", json={"url": "https://openscad.org"},
                  headers={"Origin": "https://evil.example"}).status_code == 403
    r = c.post("/api/open-url", json={"url": "https://openscad.org/downloads.html"},
               headers={"Origin": "http://127.0.0.1:8000"})
    assert r.status_code == 200 and opened == ["https://openscad.org/downloads.html"]
    assert c.get("/health").json()["desktop"] is False


@pytest.mark.skipif(sys.platform != "win32", reason="registro di Windows")
def test_programma_installato_con_fabcompass_aperto(monkeypatch, tmp_path):
    """Il PATH nuovo sta nel registro, non nel processo gia' avviato."""
    import os
    from app.services import tool_paths as TP
    old, new = tmp_path / "vecchia", tmp_path / "nuova"
    old.mkdir(); new.mkdir()
    exe = new / ("claude.exe" if os.name == "nt" else "claude")
    exe.write_bytes(b""); exe.chmod(0o755)
    monkeypatch.setattr(CR.Path, "home", lambda: tmp_path)
    for v in ("APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(v, str(tmp_path))
    monkeypatch.setenv("PATH", str(old))
    monkeypatch.setattr(TP.sys, "platform", "win32")
    monkeypatch.setattr(TP, "_registry_path", lambda: [str(old) + os.sep])
    assert CR.find_claude() is None
    monkeypatch.setattr(TP, "_registry_path", lambda: [str(old), "", str(new)])
    assert CR.find_claude().lower() == str(exe).lower()
    assert os.environ["PATH"].split(os.pathsep) == [str(old), str(new)]
    CR.find_claude()
    assert os.environ["PATH"].count(str(new)) == 1
