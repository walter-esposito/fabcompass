"""Contratto comune per i client di connessione alle stampanti reali.

PrinterStatus e' un dict con chiavi fisse (valori None quando assenti):
- online: bool — la stampante risponde sul suo protocollo (HTTP/MQTT).
- state: "idle" | "printing" | "paused" | "cancelling" | "error" |
  "offline" | "not_configured".
- progress: float 0..1 | None — avanzamento della stampa in corso.
- file: str | None — nome file di stampa corrente (come riportato dalla
  stampante).
- nozzle_temp: float | None — temperatura ugello in C.
- bed_temp: float | None — temperatura piano in C.
- time_remaining_min: float | None — minuti rimanenti stimati.
- detail: str | None — messaggio aggiuntivo (errore, nota di stato).

Eccezioni del package:
- NotConfiguredError: la macchina non ha una connessione di rete
  configurabile (campi mancanti nel blocco "connection" del profilo).
- PrinterOfflineError: stampante irraggiungibile, non pronta, o controllo
  fallito (ogni controllo start/pause/resume/cancel/upload la solleva con
  un dettaglio leggibile).

Le classi client sono asincrone e non aprono connessioni al momento della
costruzione (lazy): i test iniettano trasporti/client stub senza rete.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import Any, AsyncIterator, Dict, List, Optional

PrinterStatus = Dict[str, Any]


class NotConfiguredError(Exception):
    """Configurazione di connessione assente o incompleta nel profilo."""


class PrinterOfflineError(Exception):
    """Stampante offline, non pronta, o controllo fallito.

    Il messaggio e' sempre una spiegazione leggibile (errore di rete,
    messaggio del server, HTTP status), pensata per essere mostrata in UI.
    """


def make_status(
    online: bool,
    state: str,
    *,
    progress: Optional[float] = None,
    file: Optional[str] = None,
    nozzle_temp: Optional[float] = None,
    bed_temp: Optional[float] = None,
    time_remaining_min: Optional[float] = None,
    detail: Optional[str] = None,
) -> PrinterStatus:
    """Costruisce un PrinterStatus completo (tutte le chiavi del contratto)."""
    return {
        "online": online,
        "state": state,
        "progress": progress,
        "file": file,
        "nozzle_temp": nozzle_temp,
        "bed_temp": bed_temp,
        "time_remaining_min": time_remaining_min,
        "detail": detail,
    }


class PrinterConnection(ABC):
    """Interfaccia asincrona comune per parlare con una stampante."""

    @abstractmethod
    async def health(self) -> bool:
        """True se la stampante risponde sul suo protocollo. Non solleva."""

    @abstractmethod
    async def get_status(self) -> PrinterStatus:
        """Restituisce sempre un PrinterStatus completo (anche offline)."""

    @abstractmethod
    async def upload_file(self, local_path: str, remote_name: Optional[str] = None) -> str:
        """Carica un file G-code sulla stampante (col nome remote_name, se
        dato, altrimenti quello locale); restituisce il nome remoto."""

    @abstractmethod
    async def start(
        self,
        file: str,
        ams_slot: Optional[int] = None,
        mapping: Optional[List[Optional[int]]] = None,
        prepare: Optional[Dict[str, bool]] = None,
    ) -> None:
        """Avvia la stampa del file remoto indicato (nome come da upload).
        mapping[i] = bobina/testina fisica per il filamento i del file
        (None = non usato); ams_slot = scorciatoia per un solo colore.
        prepare = scelte prima della stampa (fdm/prestart.py: livellamento,
        flusso, vibrazioni); le stampanti senza scelte la ignorano."""

    @abstractmethod
    async def pause(self) -> None:
        """Mette in pausa la stampa in corso."""

    @abstractmethod
    async def resume(self) -> None:
        """Riprende una stampa in pausa."""

    @abstractmethod
    async def cancel(self) -> None:
        """Annulla/ferma la stampa in corso."""


    async def check(self) -> None:
        """Come health() ma solleva PrinterOfflineError col motivo (per il
        test di connessione in UI: codice errato vs rete vs non pronta)."""
        if not await self.health():
            raise PrinterOfflineError("non raggiungibile")

    # Fotocamera (opzionale): i client che la supportano sovrascrivono
    # camera_snapshot (e camera_frames se hanno uno stream nativo).
    CAMERA_POLL_S = 0.5

    async def cameras(self) -> List[Dict[str, str]]:
        """Fotocamere disponibili [{id, name}] (default: una sola)."""
        return [{"id": "default", "name": "Fotocamera"}]

    async def camera_snapshot(self, camera: Optional[str] = None) -> bytes:
        """Un fotogramma JPEG; PrinterOfflineError se non disponibile."""
        raise PrinterOfflineError("fotocamera non supportata per questa connessione")

    async def camera_frames(self, camera: Optional[str] = None) -> AsyncIterator[bytes]:
        """Sequenza infinita di JPEG (default: snapshot ripetuti)."""
        while True:
            yield await self.camera_snapshot(camera)
            await asyncio.sleep(self.CAMERA_POLL_S)

    # Luce della stampante (opzionale): i client che la supportano
    # sovrascrivono has_light, set_light e light_is_on.
    async def has_light(self) -> bool:
        """True se la stampante ha una luce comandabile. Non solleva."""
        return False

    async def set_light(self, on: bool) -> None:
        """Accende/spegne la luce; PrinterOfflineError se non supportata."""
        raise PrinterOfflineError("controllo luce non supportato per questa connessione")

    async def light_is_on(self) -> Optional[bool]:
        """True/False se la luce e' accesa, None se sconosciuto. Non solleva."""
        return None

    def close(self) -> None:
        """Chiusura best-effort delle risorse (default: niente)."""
