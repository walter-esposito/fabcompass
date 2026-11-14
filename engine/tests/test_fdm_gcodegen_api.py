"""Test API generatore G-code nativo FDM (2026-11-06): POST
/api/fdm/gcodegen/preview (anteprima del G-code completo per cubo/cilindro
dal generatore nativo fullcontrol_gcode; strumento generatore/preview che
NON crea job: l'utente scarica il .gcode e, se vuole un job macchina, lo
importa col flusso esistente).

Offline-safe: TestClient (stesso pattern di tests/test_fdm_coaster_api.py /
tests/test_fdm_qr_api.py); build_gcode nativo veloce, nessun OrcaSlicer,
nessuna rete. Stile e convenzioni come le altre test API di anteprima.

Si esegue da engine/ con:  python -m pytest tests/test_fdm_gcodegen_api.py -q
"""

import os
import re
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import main as main_mod

ENDPOINT = "/api/fdm/gcodegen/preview"

# Assi delle righe G0/G1: FullControl emette solo gli assi che cambiano
# (gli assenti ereditano il valore della riga precedente), quindi le
# posizioni vanno ricostruite cumulativamente (stesso pattern di
# tests/test_fdm_fullcontrol.py).
_RE_ASSE = re.compile(r"([XYZ])([-+]?\d+(?:\.\d+)?)")


def _posizioni(gcode: str):
    """Posizioni cumulative (x, y, z) visitate dalle righe G0/G1."""
    x = y = z = 0.0
    out = []
    for riga in gcode.splitlines():
        tok = riga.split()
        if not tok or tok[0] not in ("G0", "G1"):
            continue
        for m in _RE_ASSE.finditer(riga):
            if m.group(1) == "X":
                x = float(m.group(2))
            elif m.group(1) == "Y":
                y = float(m.group(2))
            else:
                z = float(m.group(2))
        out.append((x, y, z))
    return out


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con GCODE_DIR/DESIGNS_DIR su cartelle tmp isolate
    (stesso pattern di test_fdm_coaster_api)."""
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    with TestClient(main_mod.app) as c:
        yield c


# --- POST /api/fdm/gcodegen/preview (anteprima, no job) -----------------------


def test_gcodegen_preview_200_default(client):
    """200 con body vuoto: gcode non vuoto (M104/M109 hotend + G1), lines =
    numero righe, layers = round(z/layer) = 100, range X/Y dentro
    inset..x-inset (1..19, entro 0.5), filename
    gcodegen_cubo_20x20x20.gcode."""
    r = client.post(ENDPOINT, json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"gcode", "lines", "layers", "x_range", "y_range",
                         "z_range", "filename"}
    gcode = body["gcode"]
    assert isinstance(gcode, str) and gcode
    # hotend: FullControl emette M109 (attesa) e/o M104 (set) come
    # test_fdm_fullcontrol verifica (stesso contratto); bed M190/M140
    assert ("M104" in gcode or "M109" in gcode)
    assert "G1" in gcode
    assert body["lines"] == len(gcode.splitlines())
    assert body["lines"] > 1000
    assert body["layers"] == 100
    assert abs(body["x_range"][0] - 1.0) <= 0.5   # inset
    assert abs(body["x_range"][1] - 19.0) <= 0.5  # x - inset
    assert abs(body["y_range"][0] - 1.0) <= 0.5
    assert abs(body["y_range"][1] - 19.0) <= 0.5
    assert body["z_range"][1] == pytest.approx(20.0, abs=0.01)
    assert body["filename"] == "gcodegen_cubo_20x20x20.gcode"


def test_gcodegen_preview_200_cilindro(client):
    """200 con shape cilindro: z_range max ~20 (ultimo layer a z=20),
    layers = 100, filename gcodegen_cilindro_20x20x20.gcode."""
    r = client.post(ENDPOINT, json={"shape": "cilindro"})
    assert r.status_code == 200, r.text
    body = r.json()
    gcode = body["gcode"]
    assert isinstance(gcode, str) and gcode
    assert ("M104" in gcode or "M109" in gcode) and "G1" in gcode
    assert body["lines"] == len(gcode.splitlines())
    assert body["layers"] == 100
    assert body["z_range"][1] == pytest.approx(20.0, abs=0.01)
    assert body["filename"] == "gcodegen_cilindro_20x20x20.gcode"
    # le posizioni restano sul piatto (z non negativa, X/Y dentro la base)
    assert body["z_range"][0] >= 0.0
    punti = _posizioni(gcode)
    assert min(pt[0] for pt in punti) >= 0.5
    assert max(pt[0] for pt in punti) <= 19.5
    assert min(pt[1] for pt in punti) >= 0.5
    assert max(pt[1] for pt in punti) <= 19.5


@pytest.mark.parametrize("body", [
    {"shape": "sfera"},        # shape non permessa
    {"layer": 0.3, "z": 0.2},  # layer > z
    {"print_speed": -1000.0},  # velocita' di stampa negativa
])
def test_gcodegen_preview_422_invalidi(client, body):
    """ValueError di build_gcode (shape male, layer > z, velocita'
    negativa) -> 422 con motivo leggibile in ASCII (mai 500)."""
    r = client.post(ENDPOINT, json=body)
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail
    assert detail.isascii()


def test_gcodegen_preview_no_job(client):
    """Il generatore non crea job: dopo le anteprime la lista FDM ha
    ancora gli stessi job e nessuno 'gcodegen' (niente draft nuovi)."""
    prima = client.get("/api/fdm/jobs").json()
    assert client.post(ENDPOINT, json={}).status_code == 200
    assert client.post(ENDPOINT, json={"shape": "cilindro"}).status_code == 200
    assert client.post(ENDPOINT, json={"shape": "sfera"}).status_code == 422
    dopo = client.get("/api/fdm/jobs").json()
    assert len(dopo) == len(prima)
    assert all("gcodegen" not in j.get("name", "") for j in dopo)


# --- avvio/fine sicuri e pezzo centrato (2026-11-14) ---

def _righe_mov(gcode):
    return [i for i, r in enumerate(gcode.splitlines())
            if r.split() and r.split()[0] in ("G0", "G1")]


def test_gcodegen_homing_prima_di_muoversi_e_fine_sicura():
    from app.services.fdm.fullcontrol_gcode import GenParams, build_gcode
    g = build_gcode(GenParams(bed_x=220, bed_y=220, bed_z=250))
    righe = g.splitlines()
    home = next(i for i, r in enumerate(righe) if r.startswith("G28"))
    assert home < _righe_mov(g)[0]               # homing prima di tutto
    assert sum(r.startswith("G28") for r in righe) == 1   # mai G28 Z a fine
    coda = "\n".join(righe[-12:])
    assert "M104 S0" in coda and "M140 S0" in coda and "M84" in coda
    assert "G0 Z10" in coda                      # ugello alzato, non abbassato


def test_gcodegen_pezzo_centrato_sulla_stampante():
    from fastapi.testclient import TestClient
    from app import main as m
    c = TestClient(m.app)
    r = c.post("/api/fdm/gcodegen/preview",
               json={"machine_id": "bambu_lab_a1_mini"})   # piatto 180
    assert r.status_code == 200, r.text
    assert r.json()["x_range"] == [80.0, 100.0]   # pezzo 80..100 sul piatto da 180
    r = c.post("/api/fdm/gcodegen/preview",
               json={"machine_id": "bambu_lab_a1_mini", "x": 175, "y": 20})
    assert r.status_code == 422 and "non sta sul piatto" in r.json()["detail"]
