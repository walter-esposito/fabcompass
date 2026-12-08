"""Progetti .3mf scaricati (MakerWorld) che OrcaSlicer rifiutava anche
senza modifiche: salvati con un Bambu Studio piu' recente (-24), con
impostazioni fuori dai limiti (-18, raft_first_layer_expansion -1) o da
stampare coi supporti (-100, primo strato vuoto)."""
import json
import subprocess
import zipfile

from app.models import MachineProfile
from app.services.fdm import presets, slicer


def _machine():
    return MachineProfile(id="fdm_test", name="Test FDM", brand="Test", model="T", process="fdm")


def _project(path, cfg, model_cfg=""):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", "<model/>")
        z.writestr("Metadata/project_settings.config", json.dumps(cfg))
        if model_cfg:
            z.writestr("Metadata/model_settings.config", model_cfg)
    return path


class _FakeOrca:
    """Esiti in sequenza; registra gli argomenti e il process.json usati."""

    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def __call__(self, cmd, **kw):
        assert kw.get("encoding") == "utf-8" and kw.get("errors") == "replace"
        out_dir = cmd[cmd.index("--outputdir") + 1]
        pj = cmd[cmd.index("--load-settings") + 1].split(";")[1]
        self.calls.append((list(cmd), json.loads(open(pj, encoding="utf-8").read())))
        rc, text = self.results.pop(0)
        if rc == 0:
            with open(f"{out_dir}/plate_1.gcode", "w", encoding="utf-8") as f:
                f.write("G1 X0\n")
        return subprocess.CompletedProcess(cmd, rc & 0xFFFFFFFF, text, "")


def _run(monkeypatch, tmp_path, src, results, overrides=None):
    fake = _FakeOrca(results)
    monkeypatch.setattr(slicer, "find_slicer", lambda m: "orca-slicer.exe")
    monkeypatch.setattr(slicer.subprocess, "run", fake)
    monkeypatch.setattr("app.services.fdm.thumbnails.safe_add_thumbnails", lambda p: None)
    res = slicer.run_slicer(_machine(), src, tmp_path / "job", process_overrides=overrides)
    return res, fake.calls


def test_file_di_una_versione_piu_recente(monkeypatch, tmp_path):
    src = _project(tmp_path / "fischietto.3mf", {})
    res, calls = _run(monkeypatch, tmp_path, src,
                      [(-24, "Slic3r::CLI::run found error, exit"), (0, "")])
    assert res["gcode_path"].endswith("plate_1.gcode")
    assert "--allow-newer-file=1" not in calls[0][0]
    assert "--allow-newer-file=1" in calls[1][0]


def test_impostazioni_fuori_dai_limiti_riportate_dentro(monkeypatch, tmp_path):
    src = _project(tmp_path / "albero.3mf",
                   {"raft_first_layer_expansion": "-1", "layer_height": "0.2",
                    "top_shell_layers": ["-3", "5"]},
                   '<config><object id="1"><metadata key="raft_first_layer_expansion" value="-1"/>'
                   '<metadata key="name" value="albero"/></object></config>')
    err = ("Param values in 3mf/config error: \n"
           "raft_first_layer_expansion: -1 not in range [0, 3.40282e+38]\n"
           "top_shell_layers: -3 not in range [0, 2147483647]\n")
    res, calls = _run(monkeypatch, tmp_path, src, [(-18, err), (0, "")])
    fixed = calls[1][0][-1]
    assert fixed != str(src) and fixed.endswith("fixed_albero.3mf")
    with zipfile.ZipFile(fixed) as z:
        cfg = json.loads(z.read("Metadata/project_settings.config"))
        ms = z.read("Metadata/model_settings.config").decode()
        assert z.read("3D/3dmodel.model") == b"<model/>"
    assert cfg["raft_first_layer_expansion"] == "0"
    assert cfg["top_shell_layers"] == ["0", "5"]
    assert cfg["layer_height"] == "0.2"
    assert 'key="raft_first_layer_expansion" value="0"' in ms
    # il file dell'utente resta com'era
    with zipfile.ZipFile(src) as z:
        assert json.loads(z.read("Metadata/project_settings.config"))["raft_first_layer_expansion"] == "-1"


def test_due_problemi_nello_stesso_file(monkeypatch, tmp_path):
    src = _project(tmp_path / "p.3mf", {"raft_first_layer_expansion": "-1"})
    err = "raft_first_layer_expansion: -1 not in range [0, 3.40282e+38]"
    res, calls = _run(monkeypatch, tmp_path, src, [(-24, ""), (-18, err), (0, "")])
    assert len(calls) == 3
    assert "--allow-newer-file=1" in calls[2][0] and calls[2][0][-1].endswith("fixed_p.3mf")


def test_primo_strato_vuoto_accende_i_supporti(monkeypatch, tmp_path):
    src = _project(tmp_path / "benchy.3mf", {})
    msg = "benchy: One object has an empty first layer and can't be printed."
    res, calls = _run(monkeypatch, tmp_path, src, [(-100, msg), (0, "")])
    assert calls[0][1].get("enable_support") != "1"
    assert calls[1][1]["enable_support"] == "1"


def test_supporti_spenti_dall_utente_restano_spenti(monkeypatch, tmp_path):
    src = _project(tmp_path / "benchy.3mf", {})
    msg = "One object has an empty first layer and can't be printed."
    try:
        _run(monkeypatch, tmp_path, src, [(-100, msg)], overrides={"supports": "off"})
    except slicer.FdmSlicerError as e:
        assert "primo strato" in str(e)
    else:
        raise AssertionError("doveva fallire")


def test_errore_sconosciuto_non_si_riprova(monkeypatch, tmp_path):
    src = _project(tmp_path / "x.3mf", {})
    try:
        _run(monkeypatch, tmp_path, src, [(-5, "boh")])
    except slicer.FdmSlicerError as e:
        assert "-5" in str(e)
    else:
        raise AssertionError("doveva fallire")


def _write(root, vendor, kind, data):
    d = root / vendor / kind
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{data['name']}.json").write_text(json.dumps(data), encoding="utf-8")


def test_profili_con_include(tmp_path):
    """OrcaSlicer 2.5: lo start G-code dell'A1 mini sta in un modello a
    parte ("include"); senza, restava quello generico del genitore."""
    presets._index.cache_clear()
    _write(tmp_path, "V", "machine", {"name": "common", "machine_start_gcode": "GENERICO",
                                      "machine_end_gcode": "FINE GENERICA", "gcode_flavor": "marlin"})
    _write(tmp_path, "V", "machine", {"name": "tpl start", "type": "machine", "instantiation": "false",
                                      "from": "system", "machine_start_gcode": "UFFICIALE"})
    _write(tmp_path, "V", "machine", {"name": "tpl end", "type": "machine", "instantiation": "false",
                                      "machine_end_gcode": "FINE UFFICIALE", "gcode_flavor": "klipper"})
    _write(tmp_path, "V", "machine", {"name": "A1 mini", "inherits": "common", "type": "machine",
                                      "instantiation": "true", "include": ["tpl start", "tpl end"],
                                      "gcode_flavor": "marlin2"})
    m = presets.flatten(tmp_path, "V", "machine", "A1 mini")
    presets._index.cache_clear()
    assert m["machine_start_gcode"] == "UFFICIALE"
    assert m["machine_end_gcode"] == "FINE UFFICIALE"
    assert m["gcode_flavor"] == "marlin2"  # il preset vince sul modello
    assert m["name"] == "A1 mini" and m["instantiation"] == "true"
    assert "include" not in m and "inherits" not in m
