"""Credenziali dei portali (chiavi/token personali dell'utente).

Ogni utente inserisce le PROPRIE credenziali dalla pagina "Account
portali" dell'app; vengono salvate nel suo profilo in
config.CREDENTIALS_PATH (default ~/.orcaforge/credentials.json):

    {"thingiverse_key": "...", "makeronline_token": "..."}

Precedenza: valore salvato dall'app, poi variabile d'ambiente (per
installazioni gia' configurate con ORCAFORGE_THINGIVERSE_KEY /
ORCAFORGE_MO_TOKEN / ORCAFORGE_MAKERWORLD_TOKEN). Il valore non viene mai restituito in chiaro dalle
API: solo stato + versione mascherata.
"""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Dict, Optional

from .. import config

# nome -> variabile d'ambiente di riserva
CREDENTIALS: Dict[str, str] = {
    "thingiverse_key": "ORCAFORGE_THINGIVERSE_KEY",
    "makeronline_token": "ORCAFORGE_MO_TOKEN",
    "makerworld_token": "ORCAFORGE_MAKERWORLD_TOKEN",
}


def _load() -> Dict[str, str]:
    try:
        data = json.loads(config.CREDENTIALS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str) and v.strip()}


def get(name: str) -> str:
    """Credenziale effettiva ("" se assente): app, poi variabile d'ambiente."""
    stored = _load().get(name, "").strip()
    if stored:
        return stored
    env = CREDENTIALS.get(name)
    return os.environ.get(env, "").strip() if env else ""


def source(name: str) -> Optional[str]:
    """"app" | "env" | None: da dove arriva la credenziale effettiva."""
    if _load().get(name, "").strip():
        return "app"
    env = CREDENTIALS.get(name)
    if env and os.environ.get(env, "").strip():
        return "env"
    return None


def save(name: str, value: str) -> None:
    """Salva (o cancella, con value vuoto) la credenziale dell'app."""
    if name not in CREDENTIALS:
        raise KeyError(name)
    data = _load()
    value = (value or "").strip()
    if value:
        data[name] = value
    else:
        data.pop(name, None)
    config.CREDENTIALS_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.CREDENTIALS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def mask(value: str) -> str:
    """Ultimi 4 caratteri visibili, il resto nascosto."""
    value = value or ""
    if len(value) <= 4:
        return "•" * len(value)
    return "•" * min(len(value) - 4, 12) + value[-4:]


def jwt_expiry(value: str) -> Optional[int]:
    """Scadenza (epoch s) di un token JWT, letta dal campo "exp" del
    payload; None se il valore non e' un JWT o non ha scadenza. Nessuna
    verifica della firma: serve solo ad avvisare prima che scada."""
    parts = (value or "").strip().split(".")
    if len(parts) != 3:
        return None
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
        exp = data.get("exp") if isinstance(data, dict) else None
        return int(exp) if isinstance(exp, (int, float)) else None
    except (ValueError, TypeError):
        return None


def expiry_info(value: str, now: Optional[float] = None) -> Dict[str, object]:
    """{expires_at, days_left, expired} per l'interfaccia (vuoto se il
    token non dichiara una scadenza)."""
    exp = jwt_expiry(value)
    if exp is None:
        return {}
    now = time.time() if now is None else now
    return {"expires_at": exp, "days_left": int((exp - now) // 86400), "expired": exp <= now}
