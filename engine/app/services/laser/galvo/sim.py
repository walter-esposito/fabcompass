"""Scheda JCZ simulata (2026-12-06): stessi pacchetti di quella vera.

Serve ai test e alla prova "senza macchina" dall'interfaccia: decodifica
ogni comando, tiene porta, oscillatore, posizione degli specchi e asse,
e registra cosa sarebbe successo (salti con la luce rossa, puntini
laser). Un puntino conta come "sparato" solo se la porta laser e'
accesa (e, sulle fibre, l'oscillatore aperto), come sulla scheda vera.
"""

from __future__ import annotations

import struct
from typing import List, Tuple

from . import jcz as J


class SimBoard:
    def __init__(self, source: str = "fiber", serial: Tuple[int, int, int, int] = (0x1234, 0x5678, 0, 0)):
        self.source = source
        self.serial = serial
        self.port = 0
        self.mo = 0
        self.laser_enabled = False
        self.executing = False
        self.pending: List[bytes] = []
        self.pos = (0x8000, 0x8000)
        self.axis = 0
        self.singles: List[Tuple[int, ...]] = []
        self.lists = 0
        self.jumps: List[Tuple[int, int, bool]] = []     # x, y, luce rossa accesa
        self.fired: List[Tuple[int, int, int]] = []      # x, y, durata (us)
        self.laser_cmds = 0                               # comandi laser ricevuti (anche a vuoto)
        self.params: dict = {}                            # ultimi parametri di marcatura (lista)
        self.marked: List[Tuple[int, int, int, int, dict]] = []   # righe marcate col raggio aperto
        self._reply = b"\x00" * 8

    # -- trasporto
    def write(self, data: bytes) -> None:
        data = bytes(data)
        if len(data) == J.SINGLE_LEN:
            self._single(J.unpack(data))
        elif len(data) == J.LIST_LEN:
            self.lists += 1
            if self.executing:
                self._run(data)
            else:
                self.pending.append(data)
        else:
            raise ValueError(f"pacchetto di lunghezza non valida: {len(data)}")

    def read(self) -> bytes:
        return self._reply

    # -- comandi
    def _single(self, c: Tuple[int, ...]) -> None:
        op, v = c[0], c[1:]
        self.singles.append(c)
        r = (0, 0, 0, J.READY)
        if op == J.GET_SERIAL:
            r = self.serial
        elif op == J.GET_VERSION:
            r = (0, 0x0505, 0, J.READY)
        elif op == J.ENABLE_LASER:
            self.laser_enabled = True
        elif op == J.DISABLE_LASER:
            self.laser_enabled = False
        elif op == J.WRITE_PORT:
            self.port = v[0]
        elif op == J.FIBER_SET_MO:
            self.mo = v[0]
        elif op == J.EXECUTE_LIST:
            self.executing = True
            for p in self.pending:
                self._run(p)
            self.pending = []
        elif op in (J.STOP_EXECUTE, J.RESET_LIST):
            self.executing = False
            self.pending = []
        elif op == J.GOTO_XY:
            self.pos = (v[0], v[1])
        elif op == J.MOVE_AXIS_TO:
            p = v[0] | v[1] << 16
            self.axis = -(p - 0x80000000) if p > 0x80000000 else p
        elif op == J.GET_AXIS_POS:
            a = self.axis if self.axis >= 0 else -self.axis + 0x80000000
            r = (0, a & 0xFFFF, (a >> 16) & 0xFFFF, J.READY)
        elif op == J.LASER_SIGNAL_ON:
            self.laser_cmds += 1
        self._reply = struct.pack("<4H", *r)

    def _beam_open(self) -> bool:
        return (self.laser_enabled and bool(self.port & (1 << J.LASER_BIT))
                and (self.mo == 1 or self.source != "fiber"))

    def _run(self, packet: bytes) -> None:
        for i in range(0, len(packet), J.SINGLE_LEN):
            op, a, b, *_ = J.unpack(packet[i:i + J.SINGLE_LEN])
            if op == J.L_JUMP:
                self.pos = (a, b)
                self.jumps.append((a, b, bool(self.port & (1 << J.LIGHT_BIT))))
            elif op == J.L_WRITE_PORT:
                self.port = a
            elif op == J.L_FIBER_MO:
                self.mo = a
            elif op in (J.L_QSWITCH, J.L_MARK_CURRENT, J.L_PULSE_WIDTH, J.L_MARK_SPEED):
                self.params[op] = a
            elif op in (J.L_LASER_ON_POINT, J.L_MARK):
                if op == J.L_MARK and self._beam_open():
                    self.marked.append((self.pos[0], self.pos[1], a, b, dict(self.params)))
                self.laser_cmds += 1
                if self._beam_open():
                    self.fired.append((self.pos[0], self.pos[1], a))
                if op == J.L_MARK:
                    self.pos = (a, b)

    @property
    def light_on(self) -> bool:
        return bool(self.port & (1 << J.LIGHT_BIT))
