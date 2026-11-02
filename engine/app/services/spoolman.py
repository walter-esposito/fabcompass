"""Integrazione Spoolman (gestore bobine open-source, https://github.com/Donkie/Spoolman).

Spoolman espone una REST API documentata, senza autenticazione (pensata per
la rete di casa), sotto /api/v1. L'utente indica l'URL del proprio server
(di solito http://host:7912) nella pagina Bobine.

Endpoint usati (verificati sull'OpenAPI ufficiale):
- GET /api/v1/health            -> {"status": "healthy"}
- GET /api/v1/info              -> {"version": ...}
- GET /api/v1/spool?allow_archived=false
      -> [ {id, remaining_weight, used_weight, remaining_length, location,
            archived, comment,
            filament: {name, material, color_hex, density, diameter,
                       vendor: {name}}} ]
- PUT /api/v1/spool/{id}/use    body {"use_weight": g} | {"use_length": mm}
      -> scala il filamento usato dalla bobina.

La config (URL) sta in config.SPOOLMAN_CONFIG_PATH; i dati delle bobine
restano su Spoolman, OrcaForge li legge e aggiorna soltanto.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import httpx

from .. import config

TIMEOUT_S = 5.0


class SpoolmanError(Exception):
    """Errore leggibile dell'integrazione Spoolman (URL mancante, server
    irraggiungibile, risposta non valida)."""


# --------------------------------------------------------------- config

def _normalize_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and not url.startswith(("http://", "https://")):
        url = "http://" + url
    # togli un eventuale /api/v1 finale: lo aggiungiamo noi
    for suffix in ("/api/v1", "/api"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    return url


def get_url() -> str:
    try:
        data = json.loads(config.SPOOLMAN_CONFIG_PATH.read_text(encoding="utf-8"))
        return _normalize_url(str(data.get("url") or "")) if isinstance(data, dict) else ""
    except (OSError, ValueError):
        return ""


def save_url(url: str) -> str:
    url = _normalize_url(url)
    config.SPOOLMAN_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.SPOOLMAN_CONFIG_PATH.write_text(
        json.dumps({"url": url}, indent=2), encoding="utf-8")
    return url


# --------------------------------------------------------------- client

class SpoolmanClient:
    def __init__(self, url: str, *, client: Optional[httpx.AsyncClient] = None) -> None:
        self._base = _normalize_url(url)
        if not self._base:
            raise SpoolmanError("Spoolman: URL non configurato")
        self._client = client

    def _api(self, path: str) -> str:
        return f"{self._base}/api/v1{path}"

    async def _request(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            if self._client is not None:
                return await self._client.request(method, self._api(path), **kw)
            async with httpx.AsyncClient(timeout=TIMEOUT_S) as http:
                return await http.request(method, self._api(path), **kw)
        except httpx.HTTPError as exc:
            raise SpoolmanError(
                f"Spoolman non raggiungibile ({self._base}): "
                f"{exc or exc.__class__.__name__}") from exc

    async def health(self) -> bool:
        try:
            r = await self._request("GET", "/health")
            return r.status_code < 400 and (r.json() or {}).get("status") == "healthy"
        except (SpoolmanError, ValueError):
            return False

    async def info(self) -> Dict[str, Any]:
        r = await self._request("GET", "/info")
        if r.status_code >= 400:
            raise SpoolmanError(f"Spoolman /info: HTTP {r.status_code}")
        try:
            return r.json() or {}
        except ValueError as exc:
            raise SpoolmanError("Spoolman: risposta /info non valida") from exc

    async def spools(self, allow_archived: bool = False) -> List[Dict[str, Any]]:
        r = await self._request("GET", "/spool",
                                params={"allow_archived": str(allow_archived).lower()})
        if r.status_code >= 400:
            raise SpoolmanError(f"Spoolman /spool: HTTP {r.status_code}")
        try:
            raw = r.json()
        except ValueError as exc:
            raise SpoolmanError("Spoolman: risposta /spool non valida") from exc
        return [_normalize_spool(s) for s in raw if isinstance(s, dict)]

    async def _vendor_id(self, name: str) -> Optional[int]:
        """id del fornitore `name` (lo crea se non c'è); None se name vuoto."""
        name = (name or "").strip()
        if not name:
            return None
        r = await self._request("GET", "/vendor")
        if r.status_code < 400:
            try:
                for v in r.json() or []:
                    if isinstance(v, dict) and str(v.get("name", "")).strip().lower() == name.lower():
                        return int(v["id"])
            except (ValueError, KeyError, TypeError):
                pass
        cr = await self._request("POST", "/vendor", json={"name": name})
        if cr.status_code >= 400:
            raise SpoolmanError(f"Spoolman: creazione fornitore fallita (HTTP {cr.status_code})")
        return int(cr.json()["id"])

    async def create_spool(self, *, material: str, weight_g: float,
                           color: Optional[str] = None, vendor: Optional[str] = None,
                           name: Optional[str] = None, diameter: float = 1.75,
                           density: Optional[float] = None,
                           location: Optional[str] = None) -> Dict[str, Any]:
        """Crea una bobina su Spoolman (fornitore+filamento+bobina) da pochi
        campi semplici. weight_g = peso netto del filamento nuovo."""
        material = (material or "").strip()
        if not material:
            raise SpoolmanError("indica il materiale (es. PLA)")
        if not weight_g or weight_g <= 0:
            raise SpoolmanError("indica il peso della bobina in grammi (es. 1000)")
        vendor_id = await self._vendor_id(vendor or "")
        filament: Dict[str, Any] = {
            "material": material,
            "density": float(density if density is not None else _density_for(material)),
            "diameter": float(diameter or 1.75),
            "weight": float(weight_g),
        }
        if color:
            filament["color_hex"] = str(color).lstrip("#")[:6]
        if name and name.strip():
            filament["name"] = name.strip()
        if vendor_id is not None:
            filament["vendor_id"] = vendor_id
        fr = await self._request("POST", "/filament", json=filament)
        if fr.status_code >= 400:
            raise SpoolmanError(f"Spoolman: creazione filamento fallita (HTTP {fr.status_code})")
        filament_id = int(fr.json()["id"])
        spool: Dict[str, Any] = {"filament_id": filament_id, "initial_weight": float(weight_g)}
        if location and location.strip():
            spool["location"] = location.strip()
        sr = await self._request("POST", "/spool", json=spool)
        if sr.status_code >= 400:
            raise SpoolmanError(f"Spoolman: creazione bobina fallita (HTTP {sr.status_code})")
        return _normalize_spool(sr.json())

    async def use(self, spool_id: int, *, grams: Optional[float] = None,
                  length_mm: Optional[float] = None) -> Dict[str, Any]:
        if grams is None and length_mm is None:
            raise SpoolmanError("indicare i grammi o i mm di filamento usato")
        body = {"use_weight": grams} if grams is not None else {"use_length": length_mm}
        r = await self._request("PUT", f"/spool/{int(spool_id)}/use", json=body)
        if r.status_code == 404:
            raise SpoolmanError(f"bobina {spool_id} non trovata su Spoolman")
        if r.status_code >= 400:
            raise SpoolmanError(f"Spoolman /use: HTTP {r.status_code}")
        try:
            return _normalize_spool(r.json())
        except ValueError as exc:
            raise SpoolmanError("Spoolman: risposta /use non valida") from exc


# densità tipiche (g/cm3) per materiale, per precompilare la creazione bobina
_DENSITY = {
    "PLA": 1.24, "PETG": 1.27, "PET": 1.27, "ABS": 1.04, "ASA": 1.07,
    "TPU": 1.21, "NYLON": 1.14, "PA": 1.14, "PC": 1.20, "PVA": 1.23,
    "HIPS": 1.04, "PP": 0.90,
}


def _density_for(material: str) -> float:
    m = (material or "").upper()
    for key, value in _DENSITY.items():
        if key in m:
            return value
    return 1.24


def _f(value) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) else None


def _normalize_spool(s: Dict[str, Any]) -> Dict[str, Any]:
    """Bobina in forma semplice per l'interfaccia (i campi utili, piatti)."""
    fil = s.get("filament") or {}
    vendor = (fil.get("vendor") or {}) if isinstance(fil.get("vendor"), dict) else {}
    color = fil.get("color_hex")
    return {
        "id": s.get("id"),
        "name": fil.get("name"),
        "material": fil.get("material"),
        "color": f"#{color}" if isinstance(color, str) and not color.startswith("#") else color,
        "vendor": vendor.get("name"),
        "remaining_g": _f(s.get("remaining_weight")),
        "used_g": _f(s.get("used_weight")),
        "remaining_mm": _f(s.get("remaining_length")),
        "location": s.get("location"),
        "archived": bool(s.get("archived")),
        "comment": s.get("comment"),
    }
