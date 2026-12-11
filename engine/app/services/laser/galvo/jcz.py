"""Schede galvo JCZ / BJJCZ "LMC" (quelle di EZCAD2), via USB (2026-12-06).

Protocollo dal driver "balormk" di MeerK40t (licenza MIT, Copyright (c)
2021 meerk40t; vedi THIRD-PARTY-NOTICES): codici dei comandi, formato dei
pacchetti, sequenza di avvio e bit delle porte. Il codice qui e' scritto
da capo, in piu' ci sono i blocchi di sicurezza di FabCompass.

Formato:
- USB VID 0x9588 PID 0x9899, scrittura sull'endpoint 0x02, lettura 0x88;
- comando singolo = 12 byte "<6H" (codice + 5 parole), risposta di 8 byte
  "<4H": l'ultima parola e' lo stato (BUSY 0x04, READY 0x20, AXIS 0x40);
- lista = 0xC00 byte = 256 comandi da 12 byte (codici 0x80xx), riempita
  con "fine lista" (0x8002); la scheda esegue le liste dopo ExecuteList;
- coordinate galvo 0..0xFFFF, centro 0x8000, su tutto il campo della lente
  (es. 110 x 110 mm);
- porta di uscita: bit 0 = laser (abilitazione), bit 8 = luce rossa.

SICUREZZA: un JczBoard nasce con allow_fire=False e allora RIFIUTA ogni
comando che puo' far uscire il raggio (punto laser, segmento marcato,
porta con il bit 0, apertura dell'oscillatore della fibra, segnale laser
acceso): si possono solo accendere la luce rossa e muovere gli specchi.
"""

from __future__ import annotations

import struct
import time
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Tuple

VID, PID = 0x9588, 0x9899
EP_OUT, EP_IN = 0x02, 0x88
SINGLE_LEN, LIST_LEN = 12, 0xC00

BUSY, READY, AXIS = 0x04, 0x20, 0x40
LASER_BIT, LIGHT_BIT = 0, 8

# -- comandi di lista
L_JUMP = 0x8001
L_END = 0x8002
L_LASER_ON_POINT = 0x8003
L_DELAY = 0x8004
L_MARK = 0x8005
L_JUMP_SPEED = 0x8006
L_LASER_ON_DELAY = 0x8007
L_LASER_OFF_DELAY = 0x8008
L_MARK_FREQ = 0x800A
L_POWER_RATIO = 0x800B
L_MARK_SPEED = 0x800C
L_JUMP_DELAY = 0x800D
L_POLY_DELAY = 0x800F
L_WRITE_PORT = 0x8011
L_MARK_CURRENT = 0x8012
L_QSWITCH = 0x801B
L_SET_FPK = 0x801E
L_FIBER_MO = 0x8021
L_PULSE_WIDTH = 0x8026
L_READY = 0x8051

# -- comandi singoli
DISABLE_LASER = 0x0002
ENABLE_LASER = 0x0004
EXECUTE_LIST = 0x0005
SET_PWM_PULSE = 0x0006
GET_VERSION = 0x0007
GET_SERIAL = 0x0009
GET_LIST_STATUS = 0x000A
GOTO_XY = 0x000D
LASER_SIGNAL_OFF = 0x000E
LASER_SIGNAL_ON = 0x000F
WRITE_COR_LINE = 0x0010
RESET_LIST = 0x0012
WRITE_COR_TABLE = 0x0015
SET_CONTROL_MODE = 0x0016
SET_DELAY_MODE = 0x0017
SET_END_OF_LIST = 0x0019
SET_FPK = 0x001A
SET_LASER_MODE = 0x001B
SET_TIMING = 0x001C
SET_STANDBY = 0x001D
SET_PWM_HALF = 0x001E
STOP_EXECUTE = 0x001F
WRITE_PORT = 0x0021
WRITE_ANALOG_1 = 0x0022
READ_PORT = 0x0025
SET_AXIS_MOTION = 0x0026
SET_AXIS_ORIGIN = 0x0027
MOVE_AXIS_TO = 0x0029
GET_AXIS_POS = 0x002A
SET_FPK2 = 0x002E
FIBER_SET_MO = 0x0033
SET_FLY_RES = 0x0032
DISABLE_Z = 0x0039
ENABLE_Z = 0x003A
RESET = 0x0040

# comandi che fanno (o permettono di far) uscire il raggio
_FIRE_LIST = {L_LASER_ON_POINT, L_MARK}
_FIRE_SINGLE = {LASER_SIGNAL_ON}

# valori di avvio di serie (MeerK40t balormk/device.py, uguali a EZCAD)
DEFAULTS = {
    "first_pulse_killer": 200, "pwm_half_period": 125, "pwm_pulse_width": 125,
    "standby": (2000, 20), "timing_mode": 1, "delay_mode": 1, "laser_mode": 1,
    "control_mode": 0, "fpk2": (0xFFB, 1, 409, 100), "fly_res": (0, 99, 1000, 25),
}


class FireBlocked(RuntimeError):
    """Comando laser rifiutato: questo collegamento e' solo per la luce rossa."""


def pack(op: int, *v: int) -> bytes:
    w = [int(x) & 0xFFFF for x in v][:5]
    return struct.pack("<6H", op & 0xFFFF, *(w + [0] * (5 - len(w))))


def unpack(cmd: bytes) -> Tuple[int, ...]:
    return struct.unpack("<6H", cmd)


@dataclass
class Lens:
    """Campo della lente in mm (es. 110): mm <-> unita' galvo."""
    field_mm: float = 110.0

    @property
    def per_mm(self) -> float:
        return 0x10000 / float(self.field_mm)

    def units(self, x: float, y: float) -> Tuple[int, int]:
        """(0, 0) mm = centro del campo; y in alto positivo."""
        gx = int(round(0x8000 + x * self.per_mm))
        gy = int(round(0x8000 + y * self.per_mm))
        if not (0 <= gx <= 0xFFFF and 0 <= gy <= 0xFFFF):
            raise ValueError(f"punto fuori dal campo della lente ({x:.1f}, {y:.1f} mm; "
                             f"campo {self.field_mm:g} x {self.field_mm:g} mm)")
        return gx, gy

    def speed(self, mm_s: float) -> int:
        """mm/s -> unita' galvo per ms (come la scheda le vuole)."""
        return max(1, min(0xFFFF, int(abs(mm_s) * self.per_mm / 1000.0)))


class ListBuilder:
    """Comandi di lista impacchettati in blocchi da 0xC00 byte."""

    def __init__(self) -> None:
        self.cmds: List[bytes] = []

    def add(self, op: int, *v: int) -> "ListBuilder":
        self.cmds.append(pack(op, *v))
        return self

    def packets(self) -> List[bytes]:
        cmds = list(self.cmds)
        if not cmds or unpack(cmds[-1])[0] != L_END:
            cmds.append(pack(L_END))
        out = []
        for i in range(0, len(cmds), 256):
            chunk = b"".join(cmds[i:i + 256])
            out.append(chunk + pack(L_END) * ((LIST_LEN - len(chunk)) // SINGLE_LEN))
        return out


def read_cor(data: bytes) -> List[Tuple[int, int]]:
    """File di correzione della lente di EZCAD (.cor): tabella 65 x 65."""
    def fix(v: int) -> int:
        return (v if v >= 0 else -v + 0x8000) & 0xFFFF

    label = data[:0x16]
    try:
        name = label.decode("utf-16")
    except UnicodeDecodeError:
        name = label.decode("utf-8", "ignore")
    out = []
    if name == "LMC1COR_1.0":
        off = 0x16 + 0x1FA
        for i in range(65 * 65):
            dx, dy = struct.unpack_from("<dd", data, off + 16 * i)
            out.append((fix(int(round(dx))), fix(int(round(dy)))))
    else:
        off = 0x16 + 0xE
        for i in range(65 * 65):
            dx, dy = struct.unpack_from("<ii", data, off + 8 * i)
            out.append((fix(dx), fix(dy)))
    return out


class JczBoard:
    """Comandi di alto livello sulla scheda. conn: oggetto con
    write(bytes) e read() -> 8 byte (UsbLink o SimBoard)."""

    def __init__(self, conn, lens: Optional[Lens] = None, source: str = "fiber",
                 allow_fire: bool = False):
        self.conn = conn
        self.lens = lens or Lens()
        self.source = source
        self.allow_fire = bool(allow_fire)
        self.port = 0
        self.serial: Optional[str] = None
        self.version: Optional[Tuple[int, ...]] = None

    # -- trasporto con i blocchi di sicurezza
    def _guard_single(self, op: int, v: Sequence[int]) -> None:
        if self.allow_fire:
            return
        if (op in _FIRE_SINGLE or (op == FIBER_SET_MO and v and v[0])
                or (op == WRITE_PORT and v and v[0] & (1 << LASER_BIT))):
            raise FireBlocked("comando laser rifiutato: collegamento solo luce rossa")

    def _guard_list(self, packet: bytes) -> None:
        if self.allow_fire:
            return
        for i in range(0, len(packet), SINGLE_LEN):
            op, v1, *_ = unpack(packet[i:i + SINGLE_LEN])
            if (op in _FIRE_LIST or (op == L_FIBER_MO and v1)
                    or (op == L_WRITE_PORT and v1 & (1 << LASER_BIT))):
                raise FireBlocked("comando laser rifiutato: collegamento solo luce rossa")

    def cmd(self, op: int, *v: int) -> Tuple[int, int, int, int]:
        self._guard_single(op, v)
        self.conn.write(pack(op, *v))
        r = bytes(self.conn.read())
        return struct.unpack("<4H", r[:8])

    def send_list(self, lb: ListBuilder) -> int:
        pk = lb.packets()
        for p in pk:          # tutti controllati PRIMA di mandarne uno
            self._guard_list(p)
        # come EZCAD: dopo i primi 3 blocchi la scheda parte, gli altri
        # arrivano mentre lavora (READY = c'e' posto per un altro blocco)
        started = False
        for i, p in enumerate(pk):
            self.wait(READY)
            self.conn.write(p)
            self.cmd(SET_END_OF_LIST, 0)
            if i == 2:
                self.cmd(EXECUTE_LIST)
                started = True
        if not started:
            self.cmd(EXECUTE_LIST)
        return len(pk)

    # -- stato
    def status(self) -> int:
        return self.cmd(GET_VERSION)[3]

    def wait(self, bit: int = READY, timeout: float = 30.0) -> None:
        """READY: aspetta che sia pronta; BUSY/AXIS: che il bit si spenga."""
        end = time.monotonic() + timeout
        while True:
            s = self.status()
            if (bit == READY and s & READY) or (bit != READY and not s & bit):
                return
            if time.monotonic() > end:
                raise TimeoutError("la scheda galvo non risponde in tempo")
            time.sleep(0.01)

    def hello(self) -> dict:
        sn = self.cmd(GET_SERIAL)
        self.serial = "".join(f"{w:04x}" for w in sn)
        self.version = self.cmd(GET_VERSION)
        return {"serial": self.serial, "version": list(self.version)}

    def init(self, cor: Optional[List[Tuple[int, int]]] = None, params: Optional[dict] = None) -> dict:
        """Avvio come EZCAD/MeerK40t. Laser abilitato sulla scheda ma con la
        porta laser spenta e l'oscillatore della fibra chiuso: il raggio non
        puo' uscire finche' una lista di marcatura non li apre."""
        p = dict(DEFAULTS, **(params or {}))
        info = self.hello()
        self.cmd(RESET)
        if cor:
            if len(cor) != 65 * 65:
                raise ValueError("tabella di correzione non valida (servono 65 x 65 valori)")
            self.cmd(WRITE_COR_TABLE, 1)
            for i, (dx, dy) in enumerate(cor):
                self.cmd(WRITE_COR_LINE, dx, dy, 0 if i == 0 else 1)
        else:
            self.cmd(WRITE_COR_TABLE, 0)
        self.cmd(ENABLE_LASER)
        self.cmd(SET_CONTROL_MODE, p["control_mode"])
        self.cmd(SET_LASER_MODE, p["laser_mode"])
        self.cmd(SET_DELAY_MODE, p["delay_mode"])
        self.cmd(SET_TIMING, p["timing_mode"])
        self.cmd(SET_STANDBY, *p["standby"])
        self.cmd(SET_FPK, p["first_pulse_killer"])
        self.cmd(SET_PWM_HALF, p["pwm_half_period"])
        self.cmd(SET_PWM_PULSE, p["pwm_pulse_width"])
        self.cmd(FIBER_SET_MO, 0)
        self.cmd(SET_FPK2, *p["fpk2"])
        self.cmd(SET_FLY_RES, *p["fly_res"])
        self.cmd(ENABLE_Z)
        self.cmd(WRITE_ANALOG_1, 0x7FF)
        self.cmd(ENABLE_Z)
        self.port = 0
        self.cmd(WRITE_PORT, self.port)
        return info

    # -- luce rossa
    def light(self, on: bool) -> None:
        self.port = (self.port | (1 << LIGHT_BIT)) if on else (self.port & ~(1 << LIGHT_BIT))
        self.port &= ~(1 << LASER_BIT)
        self.cmd(WRITE_PORT, self.port)

    def trace(self, path_mm: Iterable[Tuple[float, float]], speed_mm_s: float = 2000.0,
              repeat: int = 1) -> int:
        """La luce rossa percorre il contorno (per vedere dove cadra' il
        lavoro). Solo salti, mai marcatura."""
        pts = [self.lens.units(x, y) for x, y in path_mm]
        if not pts:
            return 0
        lb = ListBuilder().add(L_READY)
        lb.add(L_WRITE_PORT, (self.port | (1 << LIGHT_BIT)) & ~(1 << LASER_BIT))
        lb.add(L_JUMP_SPEED, self.lens.speed(speed_mm_s))
        for _ in range(max(1, int(repeat))):
            for gx, gy in pts:
                lb.add(L_JUMP, gx, gy, 0, 0)
        n = self.send_list(lb)
        self.port |= 1 << LIGHT_BIT
        return n

    # -- asse Z (piano o testa motorizzati collegati alla scheda)
    def move_axis(self, steps: int, min_speed: int = 100, max_speed: int = 5000, acc: int = 100) -> None:
        pos = steps if steps >= 0 else -steps + 0x80000000
        self.cmd(SET_AXIS_MOTION, min_speed & 0xFFFF, max_speed & 0xFFFF)
        self.cmd(SET_AXIS_ORIGIN, acc)
        self.cmd(MOVE_AXIS_TO, pos & 0xFFFF, (pos >> 16) & 0xFFFF)
        self.wait(AXIS, timeout=120.0)

    def axis_pos(self) -> int:
        r = self.cmd(GET_AXIS_POS, 0)
        cur = r[1] | r[2] << 16
        return -(cur - 0x80000000) if cur > 0x80000000 else cur

    # -- marcatura a punti (cristallo)
    def mark_points(self, pts_mm: Sequence[Tuple[float, float]], dwell_us: int, power: float,
                    freq_khz: float, jump_mm_s: float = 3000.0) -> int:
        """Un puntino laser per punto (listLaserOnPoint). Rifiutato se il
        collegamento non e' stato aperto con allow_fire=True."""
        if not self.allow_fire:
            raise FireBlocked("comando laser rifiutato: collegamento solo luce rossa")
        if not 0 < power <= 100:
            raise ValueError("potenza fra 1 e 100 %")
        lb = ListBuilder().add(L_READY)
        if self.source == "fiber":
            lb.add(L_FIBER_MO, 1)
            lb.add(L_QSWITCH, int(round(20000.0 / freq_khz)) & 0xFFFF)
            lb.add(L_MARK_CURRENT, int(round(power * 0xFFF / 100.0)))
        else:   # uv / verde / co2: frequenza e rapporto di potenza
            lb.add(L_MARK_FREQ, int(round(10000.0 / freq_khz)) & 0xFFFF)
            lb.add(L_POWER_RATIO, int(round(200 * power / freq_khz)))
        lb.add(L_WRITE_PORT, (self.port | (1 << LASER_BIT)) & ~(1 << LIGHT_BIT))
        lb.add(L_JUMP_SPEED, self.lens.speed(jump_mm_s))
        for x, y in pts_mm:
            gx, gy = self.lens.units(x, y)
            lb.add(L_JUMP, gx, gy, 0, 0)
            lb.add(L_LASER_ON_POINT, max(1, int(dwell_us)))
        lb.add(L_WRITE_PORT, self.port & ~(1 << LASER_BIT))
        if self.source == "fiber":
            lb.add(L_FIBER_MO, 0)
        return self.send_list(lb)

    # -- marcatura a righe (colori sul metallo con il MOPA, 2026-12-11)
    def mark_hatch(self, segments: Sequence[Tuple[float, float, float, float]], power: float, speed_mm_s: float,
                   freq_khz: float, pulse_ns: Optional[float] = None, jump_mm_s: float = 3000.0,
                   on_delay_us: int = 100, off_delay_us: int = 100, poly_delay_us: int = 100) -> int:
        """Righe marcate (x0, y0, x1, y1 in mm) con i parametri di un colore.
        Sui MOPA anche la durata dell'impulso (listFiberYLPMPulseWidth, in
        ns, come MeerK40t). Rifiutato se il collegamento non e' stato aperto
        con allow_fire=True. Codici e unita' dal driver balormk di MeerK40t:
        mai provati sul B4 vero."""
        if not self.allow_fire:
            raise FireBlocked("comando laser rifiutato: collegamento solo luce rossa")
        if not 0 < power <= 100:
            raise ValueError("potenza fra 1 e 100 %")
        if not 1 <= freq_khz <= 4000:
            raise ValueError("frequenza fra 1 e 4000 kHz")
        lb = ListBuilder().add(L_READY)
        if self.source == "fiber":
            lb.add(L_FIBER_MO, 1)
            lb.add(L_QSWITCH, int(round(20000.0 / freq_khz)) & 0xFFFF)
            lb.add(L_MARK_CURRENT, int(round(power * 0xFFF / 100.0)))
            if pulse_ns:
                if not 1 <= pulse_ns <= 500:
                    raise ValueError("durata dell'impulso fra 1 e 500 ns")
                lb.add(L_PULSE_WIDTH, int(round(pulse_ns)))
        else:
            lb.add(L_MARK_FREQ, int(round(10000.0 / freq_khz)) & 0xFFFF)
            lb.add(L_POWER_RATIO, int(round(200 * power / freq_khz)))
        lb.add(L_LASER_ON_DELAY, int(on_delay_us) & 0xFFFF, 0)
        lb.add(L_LASER_OFF_DELAY, int(off_delay_us) & 0xFFFF, 0)
        lb.add(L_POLY_DELAY, int(poly_delay_us // 10) & 0xFFFF)
        lb.add(L_MARK_SPEED, self.lens.speed(speed_mm_s))
        lb.add(L_JUMP_SPEED, self.lens.speed(jump_mm_s))
        lb.add(L_WRITE_PORT, (self.port | (1 << LASER_BIT)) & ~(1 << LIGHT_BIT))
        cur = None
        for x0, y0, x1, y1 in segments:
            a, b = self.lens.units(x0, y0), self.lens.units(x1, y1)
            if cur != a:
                d = int(abs(complex(a[0] - (cur or a)[0], a[1] - (cur or a)[1])))
                lb.add(L_JUMP, a[0], a[1], 0, d & 0xFFFF)
            lb.add(L_MARK, b[0], b[1], 0, int(abs(complex(b[0] - a[0], b[1] - a[1]))) & 0xFFFF)
            cur = b
        lb.add(L_WRITE_PORT, self.port & ~(1 << LASER_BIT))
        if self.source == "fiber":
            lb.add(L_FIBER_MO, 0)
        return self.send_list(lb)

    def stop(self) -> None:
        """Ferma subito: lista interrotta, laser e luce spenti (comandi che
        spengono: i blocchi non li fermano mai)."""
        self.cmd(STOP_EXECUTE)
        self.cmd(FIBER_SET_MO, 0)
        self.cmd(RESET_LIST)
        self.port = 0
        self.cmd(WRITE_PORT, 0)
