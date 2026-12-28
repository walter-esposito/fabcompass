"""Avvio del motore nella versione installata (beta, 2026-11-30).

PyInstaller ne fa `orcaforge-engine.exe` (su Linux `orcaforge-engine`) (vedi orcaforge-engine.spec); la
finestra Tauri lo avvia in sottofondo e lo chiude all'uscita. Il motore
serve anche la pagina (cartella `ui` accanto, vedi fondo di app/main.py).

Senza console (exe "windowed") stdout e stderr non esistono: si scrive
tutto in ~/.orcaforge/logs/engine.log, utile quando qualcuno segnala un
problema.
"""

from __future__ import annotations

import multiprocessing
import os
import sys
from pathlib import Path


def _base() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def _log_to_file() -> None:
    logs = Path.home() / ".orcaforge" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    f = logs / "engine.log"
    if f.exists() and f.stat().st_size > 5_000_000:      # tiene solo l'ultimo avvio grande
        f.replace(logs / "engine.old.log")
    stream = open(f, "a", encoding="utf-8", buffering=1)
    sys.stdout = stream
    sys.stderr = stream


def _no_terminal() -> bool:
    """Senza console (Windows) o avviato dalla finestra (Linux: l'uscita
    andrebbe persa): si scrive nel file di registro."""
    if sys.stdout is None or sys.stderr is None:
        return True
    try:
        return bool(getattr(sys, "frozen", False)) and not sys.stderr.isatty()
    except (AttributeError, ValueError, OSError):
        return True


def main() -> None:
    multiprocessing.freeze_support()
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        # il Python incluso non trova i certificati di sistema del Mac
        import certifi
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    if len(sys.argv) == 3 and sys.argv[1] == "--scan-worker":
        # «Copia un oggetto»: la ricostruzione gira in un processo suo
        from app.services.scan3d.worker import main as scan
        sys.exit(scan(sys.argv[2:]))
    if _no_terminal():
        _log_to_file()
    base = _base()
    ui = base / "ui"
    if (ui / "index.html").is_file():
        os.environ.setdefault("ORCAFORGE_UI_DIR", str(ui))
    port = int(os.environ.get("ORCAFORGE_PORT", "8000"))

    import uvicorn

    from app.main import app

    # solo questo PC: nessuno dalla rete locale puo' comandare le macchine
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info", access_log=False)


if __name__ == "__main__":
    main()
