"""«Disegna un pezzo con Claude Code» (2026-11-29): CLAUDE.md con i dati
veri delle stampanti e la preparazione della stampa affidata a FabCompass."""

from fastapi.testclient import TestClient

from app import main as main_mod
from app.services import claude_workspace as CW


def _u1():
    return main_mod.MACHINES["snapmaker_u1"].model_dump()


def test_claude_md_con_i_dati_della_stampante():
    presets = {"snapmaker_u1": ["0.08 Extra Fine @U1", "0.20 Standard @U1", "0.20 Strength @U1",
                                "0.24 Draft @U1", "0.12 Fine @U1"]}
    text = CW.build([_u1()], presets, "http://127.0.0.1:8000", "http://localhost:5173",
                    r"C:\Program Files\OpenSCAD\openscad.com")
    assert "Snapmaker U1" in text and "`snapmaker_u1`" in text
    assert "270 × 270 × 270 mm" in text and "ugello 0,4 mm" in text
    assert "`0.20 Standard @U1`" in text and "0.08 Extra Fine" not in text
    assert 'machine_id=snapmaker_u1' in text and "http://127.0.0.1:8000/api/fdm/jobs" in text
    assert "http://localhost:5173/fdm?job=ID" in text
    assert "Non mandare mai in stampa" in text and "0,2 mm di gioco" in text
    assert r"C:\Program Files\OpenSCAD\openscad.com" in text


def test_senza_openscad_dice_dove_scaricarlo():
    text = CW.build([_u1()], {}, "http://e", "http://u", None)
    assert "NON ancora installato" in text and "openscad.org" in text


def test_scrittura_tiene_le_modifiche_a_mano(tmp_path):
    d = tmp_path / "Pezzi su misura"
    CW.write(d, "prima\n")
    (d / "CLAUDE.md").write_text("modificato da me\n", encoding="utf-8")
    out = CW.write(d, "nuovo\n")
    assert (d / "CLAUDE.md").read_text(encoding="utf-8") == "nuovo\n"
    assert (d / "CLAUDE.md.bak").read_text(encoding="utf-8") == "modificato da me\n"
    assert out["backup"]
    assert CW.write(d, "nuovo\n")["backup"] is None       # uguale: niente copia


def test_api_crea_la_cartella(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "EXPORT_DIR", tmp_path)
    monkeypatch.setattr(main_mod, "_fdm_presets", lambda m: {"process": ["0.20 Standard @X"]})
    c = TestClient(main_mod.app)
    st = c.get("/api/claude/workspace").json()
    assert st["exists"] is False and st["folder"].endswith("Pezzi su misura")
    r = c.post("/api/claude/workspace", json={"machine_ids": ["snapmaker_u1", "bambu_lab_a1_mini"],
                                              "ui_url": "http://localhost:5173"})
    assert r.status_code == 200, r.text
    text = (tmp_path / "Pezzi su misura" / "CLAUDE.md").read_text(encoding="utf-8")
    assert "Snapmaker U1" in text and "Bambu Lab A1 Mini" in text
    assert "http://testserver:80/api/fdm/jobs" in text
    assert c.get("/api/claude/workspace").json()["exists"] is True
    assert c.post("/api/claude/workspace", json={"machine_ids": ["makera_z1pro"]}).status_code == 422
    assert c.post("/api/claude/workspace", json={"machine_ids": ["snapmaker_u1"],
                                                 "ui_url": "javascript:alert(1)"}).status_code == 422
