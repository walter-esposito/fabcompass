"""Motivi di errore delle Bambu (campo print_error, in esadecimale).

Significati controllati il 2027-01-01 sulla tabella ufficiale «device_error»
di Bambu Lab (nella copia del progetto ha-bambulab); testi nostri, corti.
Solo i piu' comuni: per gli altri si mostra il codice, che si cerca nella
guida di Bambu Lab.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

# chiesti dall'utente: non sono problemi
USER = {0x0300400C, 0x0500400E, 0x03008001}

_KNOWN = {
    0x03004006: ("l'ugello è intasato", "the nozzle is clogged"),
    0x03008002: ("il primo strato ha difetti", "the first layer has defects"),
    0x03008003: ("la stampante vede spaghetti", "the printer sees spaghetti"),
    0x03008004: ("filamento finito", "the filament ran out"),
    0x03008005: ("si è staccato il coperchio della testina", "the toolhead front cover fell off"),
    0x03008006: ("non riconosce il piatto: controlla che sia messo bene", "the plate is not recognised: check it is placed properly"),
    0x03008007: ("è mancata la corrente: puoi riprendere la stampa", "there was a power loss: you can resume the print"),
    0x03008008: ("problema di temperatura dell'ugello", "nozzle temperature problem"),
    0x03008009: ("problema di temperatura del piatto", "bed temperature problem"),
    0x0300800C: ("ha perso passi: controlla che niente blocchi la testina", "it lost steps: check nothing blocks the toolhead"),
    0x0300800F: ("la porta è aperta", "the door is open"),
    0x03008011: ("il piatto montato non è quello scelto", "the plate is not the one you selected"),
    0x03008013: ("pausa prevista dal file, per esempio un cambio colore", "pause set in the file, for example a colour change"),
    0x03008014: ("plastica attorno all'ugello", "plastic around the nozzle"),
    0x03008015: ("bobina esterna finita", "the external spool ran out"),
    0x03008016: ("l'ugello è intasato", "the nozzle is clogged"),
    0x03008017: ("c'è qualcosa sul piatto: puliscilo", "there is something on the bed: clean it"),
    0x03008019: ("il piatto non c'è o è messo male", "the plate is missing or misplaced"),
    0x0300801A: ("il filamento non esce bene", "the filament is not extruding properly"),
    0x0300801C: ("l'estrusore può essere intasato", "the extruder may be clogged"),
    0x05008099: ("il pezzo può essersi spostato o staccato", "the part may have shifted or come off"),
}
# AMS: 07 + numero dell'AMS, poi lo stesso motivo
_AMS = {
    0x8003: ("il filamento non si sfila dall'estrusore", "the filament can't be pulled out of the extruder"),
    0x8004: ("l'AMS non riesce a riavvolgere il filamento", "the AMS can't pull the filament back"),
    0x8007: ("il filamento non esce: può essere intasato", "the filament isn't extruding: it may be clogged"),
    0x8011: ("filamento finito nell'AMS", "the AMS filament ran out"),
    0x8013: ("non riesce a spurgare: può essere intasato", "it can't purge: it may be clogged"),
}
_SPAGHETTI = {0x03008003, 0x05008099}


def alert(code: Any, stopped: bool) -> Optional[Dict[str, str]]:
    """{it, en, kind} o None. stopped = in pausa o in errore: solo allora un
    codice sconosciuto conta (a stampa in corso puo' essere un avviso da niente)."""
    if isinstance(code, bool) or not isinstance(code, int) or code <= 0:
        return None
    if code in USER:
        return {"it": "fermata dal display", "en": "stopped from the display", "kind": "user"}
    text = _KNOWN.get(code)
    if text is None and 0x0700 <= code >> 16 <= 0x0707:
        text = _AMS.get(code & 0xFFFF)
    if text is None:
        if not stopped:
            return None
        h = f"{code >> 16:04X}-{code & 0xFFFF:04X}"
        text = (f"codice {h}: guarda il display", f"code {h}: check the display")
    return {"it": text[0], "en": text[1], "kind": "spaghetti" if code in _SPAGHETTI else "problem"}
