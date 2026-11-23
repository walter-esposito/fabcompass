"""Avvio di un programma dalla memoria della Z1 (2026-11-23): controlli
prima del play, dimensione del file, fine lavoro come OpenSpindle
(P a 100 poi sparito con la macchina ferma), STOP dell'utente, errori.
Una Z1 finta: nessuna macchina vera."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.cnc import makera_play as mp
from app.services.cnc import z1proto

F = z1proto.FRAME_TYPES


class Fr:
    def __init__(self, t, p=b""):
        self.type, self.payload = t, p


def status_text(state="Idle", p=None, rpm=0.0, tool=(6, -17.4, -1)):
    parts = [state, "MPos:-1,-1,-1", "WPos:0,0,0", f"S:{rpm},10000,100",
             "T:" + ",".join(str(x) for x in tool)]
    if p is not None:
        parts.append("P:" + ",".join(str(x) for x in p))
    return "<" + "|".join(parts) + ">"


class FakePlayer:
    def __init__(self, homed=True, size=120, play_reply=None, statuses=(), state="Idle", rpm=0.0,
                 tool=(6, -17.4, -1)):
        self.homed = homed
        self.size = size
        self.play_reply = play_reply
        self.statuses = list(statuses)
        self.state, self.rpm, self.tool = state, rpm, tool
        self.out = []
        self.sent = []
        self.commands = []
        self.closed = False

    # usato da preflight / confirm_tool
    def status(self):
        return z1proto.parse_status(status_text(self.state, None, self.rpm, self.tool))

    def command(self, text, ack=True, **kw):
        self.commands.append(text)
        if text.startswith("M493.2"):
            self.tool = (-1, 0, -1)
        return []

    def send_frame(self, t, p):
        self.sent.append((t, p))
        if t == F["command"] and p == b"G28.6":
            flag = "1" if self.homed else "0"
            # a pezzi, come la Z1 Pro vera: un frame per asse, poi a capo e "ok"
            for part in ("X:1 ", "Y:1 ", f"Z:{flag} ", "A:1 ", "\r\n", "ok\r\n"):
                self.out.append(Fr(F["normal_info"], part.encode()))
        elif t == F["command"] and p.startswith(b"play "):
            if self.play_reply is not None:
                self.out.append(Fr(F["normal_info"], self.play_reply))
            elif self.size is not None:
                self.out.append(Fr(F["normal_info"], f"  File size {self.size}\r\n".encode()))
        elif t == F["control"] and p == b"?":
            item = self.statuses.pop(0) if self.statuses else status_text()
            if isinstance(item, tuple):  # (riga info, stato)
                self.out.append(Fr(F["normal_info"], item[0].encode()))
                item = item[1]
            self.out.append(Fr(F["status"], item.encode()))

    def read_frames(self, timeout, keep_status=False):
        out, self.out = self.out, []
        return [f for f in out if keep_status or f.type != F["status"]]

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def clean():
    mp._PLAYS.clear()
    mp._STOP_REQ.clear()
    yield
    mp._PLAYS.clear()
    mp._STOP_REQ.clear()


def run(link, mid="z1"):
    """Partenza + inseguimento nello stesso thread (niente attese)."""
    mp.preflight(link, None)
    mp.play(link, "/sd/gcodes/prova.nc", 120)
    st = {"phase": "starting", "path": "/sd/gcodes/prova.nc", "line": 0, "percent": 0.0,
          "elapsed": 0.0, "faults": [], "error": None, "overdue": False, "started": 0.0}
    mp._PLAYS[mid] = st
    mp.follow(link, lambda: link, mp.Tracker(st, mid), poll=0, sleep=lambda s: None)
    return st


def test_lavoro_completo():
    link = FakePlayer(statuses=[
        status_text("Run", (3, 10, 1)),
        status_text("Run", (40, 60, 5)),
        status_text("Pause", (50, 70, 6)),
        status_text("Run", (80, 100, 9)),    # 100 arrotondato: gira ancora
        status_text("Run"),                  # P sparito ma non ancora fermo
        status_text("Idle"),
    ])
    st = run(link)
    assert st["phase"] == "completed" and st["error"] is None
    assert st["line"] == 80 and st["percent"] == 100.0
    plays = [p for t, p in link.sent if t == F["command"] and p.startswith(b"play")]
    assert plays == [b"play /sd/gcodes/prova.nc"]  # uno solo, senza -v
    assert link.closed


def test_avanzamento_sparito_senza_fine():
    st = run(FakePlayer(statuses=[status_text("Run", (3, 40, 1)), status_text("Idle")]))
    assert st["phase"] == "unverified"


def test_stop_dell_utente():
    link = FakePlayer(statuses=[status_text("Run", (3, 10, 1)), status_text("Alarm")])
    mp._STOP_REQ["z1"] = 1.0  # STOP premuto dopo la partenza
    st = run(link)
    assert st["phase"] == "stopped"


def test_arresto_mentre_in_pausa():
    link = FakePlayer(statuses=[status_text("Run", (3, 10, 1)), status_text("Pause", (5, 70, 6)),
                                ("Suspend aborted by halt\r\n", status_text("Alarm"))])
    st = run(link)
    assert st["phase"] == "stopped"


def test_allarme_della_macchina():
    link = FakePlayer(statuses=[status_text("Run", (3, 10, 1)),
                                ("ALARM: Hard limit +X\r\n", status_text("Alarm"))])
    st = run(link)
    assert st["phase"] == "failed" and "Hard limit" in st["error"]


def test_riga_saltata_ferma_la_macchina():
    link = FakePlayer(statuses=[("Alarm:push queue error at line 7\r\n", status_text("Run", (8, 20, 1))),
                                status_text("Alarm")])
    st = run(link)
    assert (F["control"], b"\x18") in link.sent
    assert st["phase"] == "failed" and "push queue" in st["error"]


def test_cambio_utensile_in_attesa():
    tr = mp.Tracker({"phase": "starting", "faults": [], "started": 0.0}, "z1")
    tr.status(z1proto.parse_status(status_text("Tool", (12, 30, 4), tool=(-1, 0, 2))))
    assert tr.st["phase"] == "tool" and tr.st["wait_tool"] == 2


def test_mai_partito():
    clock = [0.0]
    tr = mp.Tracker({"phase": "starting", "faults": [], "started": 0.0}, "z1", now=lambda: clock[0])
    tr.status(z1proto.parse_status(status_text("Idle")))
    assert tr.st["phase"] == "starting"
    clock[0] = mp.START_LIMIT + 1
    tr.status(z1proto.parse_status(status_text("Idle")))
    assert tr.st["phase"] == "unverified"


def test_controlli_prima_di_partire():
    with pytest.raises(mp.PlayError, match="homing"):
        mp.preflight(FakePlayer(homed=False), None)
    with pytest.raises(mp.PlayError, match="ferma"):
        mp.preflight(FakePlayer(state="Run"), None)
    with pytest.raises(mp.PlayError, match="allarme"):
        mp.preflight(FakePlayer(state="Alarm"), None)
    with pytest.raises(mp.PlayError, match="mandrino gira"):
        mp.preflight(FakePlayer(rpm=8000.0), None)
    # programma che accende il mandrino senza utensile attivo
    with pytest.raises(mp.PlayError, match="utensile"):
        mp.preflight(FakePlayer(tool=(-1, 0, -1)), mp.analyze(b"G0 Z5\nM3 S10000\nG1 X1\n"))
    # cambio utensile prima del mandrino: si azzera l'utensile (M493.2 T-1)
    link = FakePlayer()
    mp.preflight(link, mp.analyze(b"T1 M6\nM3 S10000\n"))
    assert link.commands == ["M493.2 T-1"]
    # solo movimenti: nessun comando in piu'
    link = FakePlayer()
    mp.preflight(link, mp.analyze(b"G53 G0 Z-2\nG53 G1 X-60 F1000\n"))
    assert link.commands == []


def test_dimensione_diversa_ferma_subito():
    link = FakePlayer(size=999)
    with pytest.raises(mp.PlayError, match="999"):
        mp.play(link, "/sd/gcodes/prova.nc", 120)
    assert (F["control"], b"\x18") in link.sent


def test_rifiuto_e_silenzio():
    with pytest.raises(mp.PlayError, match="Currently printing"):
        mp.play(FakePlayer(play_reply=b"Currently printing\r\n"), "/sd/gcodes/a.nc", 120)
    mp.STEP_TIMEOUT, old = 0.2, mp.STEP_TIMEOUT
    try:
        with pytest.raises(mp.PlayError, match="non ha aperto"):
            mp.play(FakePlayer(size=None), "/sd/gcodes/a.nc", 120)
    finally:
        mp.STEP_TIMEOUT = old


def test_analisi():
    a = mp.analyze(b"(M6 nel commento)\nG0 X1 ; M3\nM3 S9000\nT2 M6\n")
    assert a["spindle_before_tool"] and not a["tool_before_spindle"] and a["lines"] == 4
    assert not mp.analyze(b"G1 X1 F100\nM600\n")["uses_spindle"]


def test_endpoint():
    c = TestClient(app)
    assert c.get("/api/cnc/machines/makera_z1pro/files/play").json()["phase"] == "none"
    r = c.post("/api/cnc/machines/bambu_lab_a1_mini/files/play", json={"path": "a.nc"})
    assert r.status_code == 422
    # un programma in corso blocca l'elenco e l'eliminazione dei file
    mp._PLAYS["makera_z1pro"] = {"phase": "running"}
    from app.services.cnc import machine as cm
    with pytest.raises(RuntimeError, match="programma in corso"):
        cm._require_no_transfer("makera_z1pro")
