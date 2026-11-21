"""Lavori (job) salvati su disco: non si perdono quando il motore si riavvia.

Ogni job e' un file `<JOBS_DIR>/<id>.json.gz` (il modello Job intero,
anteprima compresa: per un G-code FDM grande sono parecchi MB di JSON, gzip
li riduce di ~10 volte). Il dizionario in memoria resta la fonte di verita'
durante il funzionamento:

- `store[id] = job` scrive subito il file;
- `store.pop(id)` (retention) cancella il file;
- i cambi DENTRO un job (stato, G-code, anteprima scritti dai worker in
  background) li salva `flush()`, chiamato ogni pochi secondi dal motore e
  alla chiusura: confronta una firma leggera e riscrive solo i job cambiati.

All'avvio `load()` rilegge i file: i job a meta' (ancora in preparazione
quando il motore si e' fermato) diventano "errore" con un messaggio chiaro;
quelli pronti il cui G-code non c'e' piu' su disco vengono scartati.
"""

from __future__ import annotations

import gzip
import json
import logging
import os
import threading
from pathlib import Path
from typing import Callable, Optional

from ..models import Job, JobStatus, Process

log = logging.getLogger(__name__)

INTERRUPTED = ("Il motore si è fermato mentre preparavo questo lavoro: "
               "rifai la preparazione.")


def _signature(job: Job) -> str:
    """Firma economica: tutto tranne l'anteprima (di cui conta l'identita'
    e il numero di avvisi, che vengono aggiunti subito dopo)."""
    pv = job.preview
    warn = len(pv.get("warnings") or []) if isinstance(pv, dict) else 0
    head = job.model_dump_json(exclude={"preview"})
    return f"{head}|{id(pv)}|{warn}"


class JobStore(dict):
    """dict[str, Job] che si salva da solo in `dir_fn()`."""

    def __init__(self, dir_fn: Callable[[], Path]) -> None:
        super().__init__()
        self._dir_fn = dir_fn
        self._saved: dict[str, str] = {}
        self._lock = threading.Lock()

    # --------------------------------------------------------------- file
    def _path(self, job_id: str) -> Path:
        safe = "".join(c for c in job_id if c.isalnum() or c in "-_")
        return self._dir_fn() / f"{safe}.json.gz"

    def _write(self, job: Job) -> None:
        sig = _signature(job)
        try:
            data = job.model_dump_json().encode("utf-8")
            p = self._path(job.id)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(p.name + ".tmp")
            with gzip.open(tmp, "wb", compresslevel=5) as fh:
                fh.write(data)
            os.replace(tmp, p)
            self._saved[job.id] = sig
        except Exception:  # disco pieno, permessi...: il job resta in memoria
            log.warning("job %s: salvataggio su disco non riuscito", job.id, exc_info=True)

    # -------------------------------------------------------- dict hooks
    def __setitem__(self, key: str, job: Job) -> None:
        super().__setitem__(key, job)
        with self._lock:
            self._write(job)

    def pop(self, key, *default):  # type: ignore[override]
        job = super().pop(key, *default)
        self._saved.pop(key, None)
        try:
            self._path(str(key)).unlink(missing_ok=True)
        except OSError:
            pass
        return job

    def __delitem__(self, key: str) -> None:
        self.pop(key)

    # -------------------------------------------------------------- sync
    def flush(self) -> int:
        """Riscrive i job cambiati dall'ultimo salvataggio; quanti."""
        n = 0
        with self._lock:
            for job in list(self.values()):
                try:
                    if self._saved.get(job.id) != _signature(job):
                        self._write(job)
                        n += 1
                except Exception:
                    log.warning("job %s: flush non riuscito", job.id, exc_info=True)
        return n

    def load(self) -> int:
        """Rilegge i job salvati (quelli gia' in memoria restano). Quanti."""
        d = self._dir_fn()
        if not d.is_dir():
            return 0
        n = 0
        for f in sorted(d.glob("*.json.gz")):
            try:
                with gzip.open(f, "rb") as fh:
                    job = Job.model_validate(json.loads(fh.read().decode("utf-8")))
            except Exception:
                log.warning("job salvato illeggibile, ignorato: %s", f.name)
                continue
            if job.id in self:
                continue
            fixed = _restore(job)
            if fixed is None:
                f.unlink(missing_ok=True)
                continue
            super().__setitem__(job.id, fixed)
            self._saved[job.id] = "" if fixed is not job else _signature(job)
            n += 1
        if n:
            self.flush()  # i job "interrotti" riscritti col loro stato nuovo
        return n


def _restore(job: Job) -> Optional[Job]:
    """Job riletto dal disco -> job utilizzabile, o None da scartare."""
    if job.status == JobStatus.DRAFT or job.status == JobStatus.RUNNING:
        # a meta': non c'e' piu' nessuno che lo finisca
        return job.model_copy(update={
            "status": JobStatus.ERROR if job.process == Process.FDM else JobStatus.FAILED,
            "error": INTERRUPTED})
    if job.status in (JobStatus.READY, JobStatus.SENT, JobStatus.DONE):
        if not job.gcode_path or not Path(job.gcode_path).exists():
            return None  # il file e' stato cancellato: il job non serve piu'
    return job
