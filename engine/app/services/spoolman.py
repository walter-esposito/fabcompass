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
- GET /api/v1/field/filament, POST /api/v1/field/filament/td -> campo
      aggiuntivo "td" (float, mm) del filamento: la trasparenza misurata con
      la stampa di prova CMY. I valori extra viaggiano come testo JSON ("1.2")
      e un PATCH /filament/{id} di "extra" li SOSTITUISCE tutti: si leggono
      quelli che ci sono e si uniscono.

La config (URL) sta in config.SPOOLMAN_CONFIG_PATH; i dati delle bobine
restano su Spoolman, FabCompass li legge e aggiorna soltanto.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from .. import config

TIMEOUT_S = 5.0


def _unreachable_hint(base: str, exc: Exception) -> str:
    """Messaggio guidato quando Spoolman non risponde (2026-11-22): il caso
    tipico e' Spoolman in Docker su questo PC con Docker Desktop spento."""
    host = (urlparse(base).hostname or "").lower()
    msg = f"Spoolman non risponde ({base})."
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        if host in ("127.0.0.1", "localhost", "::1"):
            return msg + (" Spoolman è spento su questo PC: se lo usi con Docker, apri Docker"
                          " Desktop e avvia il container di Spoolman, poi riprova.")
        return msg + (" Controlla che il computer o la stampante dove gira Spoolman sia acceso"
                      " e nella stessa rete, e che l'indirizzo e la porta (di solito 7912) siano giusti.")
    return f"{msg} {exc or exc.__class__.__name__}"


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
            raise SpoolmanError(_unreachable_hint(self._base, exc)) from exc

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


    async def patch(self, spool_id: int, **fields: Any) -> Dict[str, Any]:
        """Aggiorna una bobina (2026-11-22): remaining_g, location, comment,
        archived, price (prezzo della bobina). Solo i campi passati."""
        names = {"remaining_g": "remaining_weight", "location": "location",
                 "comment": "comment", "archived": "archived", "price": "price"}
        body = {names[k]: v for k, v in fields.items() if k in names}
        if not body:
            raise SpoolmanError("niente da aggiornare")
        r = await self._request("PATCH", f"/spool/{int(spool_id)}", json=body)
        if r.status_code == 404:
            raise SpoolmanError(f"bobina {spool_id} non trovata su Spoolman")
        if r.status_code >= 400:
            raise SpoolmanError(f"Spoolman: aggiornamento bobina fallito (HTTP {r.status_code})")
        try:
            return _normalize_spool(r.json() or {})
        except ValueError as exc:
            raise SpoolmanError("Spoolman: risposta non valida") from exc

    async def _ensure_td_field(self) -> None:
        """Crea su Spoolman il campo aggiuntivo del filamento "td" se manca."""
        r = await self._request("GET", "/field/filament")
        if r.status_code < 400:
            try:
                if any(isinstance(f, dict) and f.get("key") == TD_KEY for f in r.json() or []):
                    return
            except ValueError:
                pass
        cr = await self._request("POST", f"/field/filament/{TD_KEY}", json={
            "name": "TD (trasparenza)", "field_type": "float", "unit": "mm", "order": 0})
        if cr.status_code >= 400:
            raise SpoolmanError(f"Spoolman: creazione del campo TD fallita (HTTP {cr.status_code})")

    async def set_td(self, spool_id: int, td: float) -> Dict[str, Any]:
        """Scrive il TD (mm) sul filamento della bobina, tenendo gli altri
        campi aggiuntivi. Restituisce la bobina aggiornata."""
        if not 0.05 <= float(td) <= 50:
            raise SpoolmanError("TD fuori misura (da 0,05 a 50 mm)")
        r = await self._request("GET", f"/spool/{int(spool_id)}")
        if r.status_code == 404:
            raise SpoolmanError(f"bobina {spool_id} non trovata su Spoolman")
        if r.status_code >= 400:
            raise SpoolmanError(f"Spoolman /spool: HTTP {r.status_code}")
        try:
            raw = r.json() or {}
            fil = raw.get("filament") or {}
            fid = int(fil["id"])
        except (ValueError, KeyError, TypeError) as exc:
            raise SpoolmanError("Spoolman: bobina senza filamento") from exc
        await self._ensure_td_field()
        extra = {k: v for k, v in (fil.get("extra") or {}).items() if isinstance(v, str)}
        extra[TD_KEY] = json.dumps(round(float(td), 2))
        pr = await self._request("PATCH", f"/filament/{fid}", json={"extra": extra})
        if pr.status_code >= 400:
            raise SpoolmanError(f"Spoolman: salvataggio del TD fallito (HTTP {pr.status_code})")
        try:
            new_fil = pr.json() or {}
        except ValueError:
            new_fil = {}
        fil = {**fil, "extra": extra, **(new_fil if isinstance(new_fil, dict) else {})}
        return _normalize_spool({**raw, "filament": fil})


TD_KEY = "td"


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


def _td_of(fil: Dict[str, Any]) -> Optional[float]:
    """TD (mm) dal campo aggiuntivo del filamento, None se assente/non valido."""
    extra = fil.get("extra") if isinstance(fil.get("extra"), dict) else {}
    raw = extra.get(TD_KEY)
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        return None
    return float(v)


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
        "filament_id": fil.get("id"),
        "td": _td_of(fil),
        "initial_g": _f(s.get("initial_weight")) or _f(fil.get("weight")),
        "price_eur": _f(s.get("price")) if s.get("price") is not None else _f(fil.get("price")),
    }
