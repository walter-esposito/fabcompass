"""Bobine di filamento gestite da FabCompass (2026-11-22).

Le bobine stanno sul PC dell'utente (config.SPOOLS_PATH), senza server da
installare. Spoolman e' FACOLTATIVO: se e' collegato, FabCompass
- importa le bobine di Spoolman e le tiene aggiornate (Spoolman comanda
  sulle bobine collegate, campo spoolman_id);
- crea su Spoolman le bobine nuove aggiunte da FabCompass;
- scala i grammi anche su Spoolman.
Se Spoolman non risponde, le bobine locali restano utilizzabili; si
blocca solo lo scalare i grammi di una bobina collegata (per non perdere
la detrazione alla sincronizzazione successiva).

Forma di una bobina (la stessa di services/spoolman._normalize_spool,
piu' i campi propri):
  id (str "s_..."), name, material, color "#rrggbb", vendor, remaining_g,
  used_g, initial_g, price_eur (prezzo della bobina intera), diameter,
  location, comment, archived, td, spoolman_id (int|None), created.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from .. import config
from . import spoolman as spoolman_svc

_LOCK = threading.Lock()

# campi modificabili dall'utente
_TEXT = ("name", "material", "color", "vendor", "location", "comment")
_NUM = ("remaining_g", "initial_g", "price_eur", "diameter", "td")


class SpoolsError(Exception):
    """Errore leggibile (bobina inesistente, dati non validi)."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------ archivio

def _load() -> List[Dict[str, Any]]:
    try:
        data = json.loads(config.SPOOLS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("spools") if isinstance(data, dict) else None
    return [s for s in (items or []) if isinstance(s, dict) and s.get("id")]


def _save(spools: List[Dict[str, Any]]) -> None:
    config.SPOOLS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = config.SPOOLS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"spools": spools}, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(config.SPOOLS_PATH)


def _num(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise SpoolsError(f"numero non valido: {v}") from None
    if f != f or f < 0:
        raise SpoolsError(f"numero non valido: {v}")
    return f


def _color(v: Any) -> Optional[str]:
    if not v:
        return None
    s = str(v).strip().lstrip("#")[:6]
    if not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise SpoolsError("colore non valido (es. #1a9e59)")
    return "#" + s.lower()


def _finish(s: Dict[str, Any]) -> Dict[str, Any]:
    """Coerenza dei numeri: rimasti >= 0, usati = iniziali - rimasti."""
    ini, rem = s.get("initial_g"), s.get("remaining_g")
    if rem is not None:
        rem = max(0.0, round(float(rem), 1))
        s["remaining_g"] = rem
    if ini is not None and rem is not None:
        s["used_g"] = round(max(0.0, float(ini) - rem), 1)
    s.setdefault("remaining_mm", None)
    return s


def list_spools(include_archived: bool = False) -> List[Dict[str, Any]]:
    with _LOCK:
        items = _load()
    return [s for s in items if include_archived or not s.get("archived")]


def get(spool_id: str) -> Dict[str, Any]:
    for s in list_spools(include_archived=True):
        if s["id"] == spool_id:
            return s
    raise SpoolsError("bobina non trovata", status=404)


def add_local(fields: Dict[str, Any], spoolman_id: Optional[int] = None) -> Dict[str, Any]:
    material = str(fields.get("material") or "").strip()
    if not material:
        raise SpoolsError("indica il materiale (es. PLA)")
    initial = _num(fields.get("initial_g"))
    if not initial:
        raise SpoolsError("indica il peso del filamento nuovo in grammi (es. 1000)")
    rem = _num(fields.get("remaining_g"))
    spool: Dict[str, Any] = {
        "id": "s_" + uuid.uuid4().hex[:10],
        "name": (str(fields.get("name") or "").strip() or None),
        "material": material,
        "color": _color(fields.get("color")),
        "vendor": (str(fields.get("vendor") or "").strip() or None),
        "initial_g": initial,
        "remaining_g": initial if rem is None else min(rem, initial),
        "price_eur": _num(fields.get("price_eur")),
        "diameter": _num(fields.get("diameter")) or 1.75,
        "location": (str(fields.get("location") or "").strip() or None),
        "comment": (str(fields.get("comment") or "").strip() or None),
        "td": _num(fields.get("td")),
        "archived": False,
        "spoolman_id": spoolman_id,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    _finish(spool)
    with _LOCK:
        items = _load()
        items.append(spool)
        _save(items)
    return spool


def update_local(spool_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        items = _load()
        for s in items:
            if s["id"] != spool_id:
                continue
            for k in _TEXT:
                if k in fields:
                    v = fields[k]
                    if k == "color":
                        s[k] = _color(v)
                    else:
                        s[k] = (str(v).strip() or None) if v is not None else None
            for k in _NUM:
                if k in fields:
                    s[k] = _num(fields[k])
            if "archived" in fields:
                s["archived"] = bool(fields["archived"])
            if not s.get("material"):
                raise SpoolsError("il materiale non può essere vuoto")
            if s.get("initial_g") and s.get("remaining_g") is not None and s["remaining_g"] > s["initial_g"]:
                s["initial_g"] = s["remaining_g"]
            _finish(s)
            _save(items)
            return s
    raise SpoolsError("bobina non trovata", status=404)


def use_local(spool_id: str, grams: float) -> Dict[str, Any]:
    if not grams or grams <= 0 or grams > 20000:
        raise SpoolsError("grammi non validi")
    s = get(spool_id)
    rem = s.get("remaining_g")
    return update_local(spool_id, {"remaining_g": max(0.0, (rem or 0.0) - grams)})


def delete_local(spool_id: str) -> None:
    with _LOCK:
        items = _load()
        keep = [s for s in items if s["id"] != spool_id]
        if len(keep) == len(items):
            raise SpoolsError("bobina non trovata", status=404)
        _save(keep)


def price_per_kg(spool: Dict[str, Any]) -> Optional[float]:
    p, ini = spool.get("price_eur"), spool.get("initial_g")
    if not p or not ini:
        return None
    return round(p / ini * 1000.0, 2)


# ------------------------------------------------- Spoolman (facoltativo)

_FROM_SM = ("name", "material", "color", "vendor", "remaining_g", "location",
            "comment", "archived", "td", "initial_g", "price_eur")


def merge_spoolman(sm_spools: List[Dict[str, Any]]) -> Dict[str, int]:
    """Porta le bobine di Spoolman (normalizzate, archiviate comprese) fra
    quelle di FabCompass: aggiorna le collegate, aggiunge le nuove attive,
    archivia le collegate sparite da Spoolman."""
    added = updated = 0
    with _LOCK:
        items = _load()
        by_sm = {s.get("spoolman_id"): s for s in items if s.get("spoolman_id") is not None}
        seen = set()
        for sm in sm_spools:
            sid = sm.get("id")
            if sid is None:
                continue
            seen.add(sid)
            local = by_sm.get(sid)
            if local is None:
                if sm.get("archived"):
                    continue
                local = {"id": "s_" + uuid.uuid4().hex[:10], "spoolman_id": sid,
                         "diameter": 1.75, "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
                items.append(local)
                added += 1
            else:
                updated += 1
            for k in _FROM_SM:
                if k in sm:
                    local[k] = sm[k]
            if not local.get("initial_g") and local.get("remaining_g") is not None:
                local["initial_g"] = (local["remaining_g"] or 0) + (sm.get("used_g") or 0)
            if not local.get("material"):
                local["material"] = "?"
            _finish(local)
        for s in items:
            if s.get("spoolman_id") is not None and s["spoolman_id"] not in seen and not s.get("archived"):
                s["archived"] = True
                updated += 1
        _save(items)
    return {"added": added, "updated": updated}


async def sync() -> Dict[str, Any]:
    """Sincronizza con Spoolman se collegato. Mai eccezioni: lo stato dice
    se e' collegato, se ha risposto e cosa e' cambiato."""
    url = spoolman_svc.get_url()
    if not url:
        return {"configured": False}
    try:
        sm = await spoolman_svc.SpoolmanClient(url).spools(allow_archived=True)
    except spoolman_svc.SpoolmanError as exc:
        return {"configured": True, "ok": False, "error": str(exc)}
    return {"configured": True, "ok": True, **merge_spoolman(sm)}


async def add(fields: Dict[str, Any]) -> Dict[str, Any]:
    """Nuova bobina. Con Spoolman collegato (e to_spoolman non False) la
    crea anche li'; se Spoolman non risponde la salva solo in FabCompass
    e lo dice in `warning`."""
    url = spoolman_svc.get_url()
    warning = None
    sm_id = None
    if url and fields.get("to_spoolman", True):
        try:
            sm = await spoolman_svc.SpoolmanClient(url).create_spool(
                material=str(fields.get("material") or ""),
                weight_g=float(fields.get("initial_g") or 0),
                color=fields.get("color"), vendor=fields.get("vendor"),
                name=fields.get("name"), location=fields.get("location"))
            sm_id = sm.get("id")
            if fields.get("price_eur") and sm_id is not None:
                await spoolman_svc.SpoolmanClient(url).patch(sm_id, price=float(fields["price_eur"]))
        except spoolman_svc.SpoolmanError as exc:
            warning = f"Salvata solo in FabCompass: {exc}"
        except (TypeError, ValueError):
            pass  # dati non validi: li segnala add_local
    spool = add_local(fields, spoolman_id=sm_id)
    return {"spool": spool, "warning": warning}


async def update(spool_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    s = get(spool_id)
    sm_id, url = s.get("spoolman_id"), spoolman_svc.get_url()
    if sm_id is not None and url:
        push = {k: fields[k] for k in ("remaining_g", "location", "comment", "archived") if k in fields}
        if "price_eur" in fields:
            push["price"] = _num(fields["price_eur"])
        if push:
            try:
                await spoolman_svc.SpoolmanClient(url).patch(sm_id, **push)
            except spoolman_svc.SpoolmanError as exc:
                raise SpoolsError(f"Non aggiornata: {exc}", status=502) from None
    return update_local(spool_id, fields)


async def use(spool_id: str, grams: float) -> Dict[str, Any]:
    s = get(spool_id)
    sm_id, url = s.get("spoolman_id"), spoolman_svc.get_url()
    if sm_id is not None and url:
        try:
            await spoolman_svc.SpoolmanClient(url).use(sm_id, grams=grams)
        except spoolman_svc.SpoolmanError as exc:
            raise SpoolsError(
                f"Grammi non scalati: la bobina è collegata a Spoolman. {exc}", status=502) from None
    return use_local(spool_id, grams)


async def delete(spool_id: str) -> None:
    s = get(spool_id)
    sm_id, url = s.get("spoolman_id"), spoolman_svc.get_url()
    if sm_id is not None and url:
        try:  # su Spoolman la bobina si archivia (non sparisce lo storico)
            await spoolman_svc.SpoolmanClient(url).patch(sm_id, archived=True)
        except spoolman_svc.SpoolmanError as exc:
            raise SpoolsError(f"Non eliminata: {exc}", status=502) from None
    delete_local(spool_id)


async def set_td(spool_id: str, td: float) -> Dict[str, Any]:
    s = get(spool_id)
    sm_id, url = s.get("spoolman_id"), spoolman_svc.get_url()
    if sm_id is not None and url:
        try:
            await spoolman_svc.SpoolmanClient(url).set_td(sm_id, td)
        except spoolman_svc.SpoolmanError:
            pass  # il TD resta comunque in FabCompass
    return update_local(spool_id, {"td": td})


# ------------------------------------------------ slot della stampante

def _family(material: Optional[str]) -> str:
    """'PLA Silk' / 'PLA+' / 'PLA-CF' -> 'PLA'; 'PETG-HF' -> 'PETG'."""
    m = re.match(r"[A-Za-z]+", (material or "").strip().upper())
    return m.group(0) if m else ""


def _rgb(c: Optional[str]):
    s = (c or "").lstrip("#")[:6]
    if not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return None
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def color_distance(a: Optional[str], b: Optional[str]) -> float:
    ra, rb = _rgb(a), _rgb(b)
    if ra is None or rb is None:
        return 1e9
    return sum((x - y) ** 2 for x, y in zip(ra, rb)) ** 0.5


def match_slots(slots: List[Dict[str, Any]], spools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Per ogni slot letto dalla stampante, la bobina piu' probabile: stesso
    materiale (famiglia) e colore piu' vicino. match 'sicura' se il colore
    e' quasi uguale, 'probabile' se simile, None se nessuna va bene."""
    active = [s for s in spools if not s.get("archived")]
    taken: set = set()
    out = []
    for slot in slots:
        fam = _family(slot.get("type"))
        cands = [s for s in active if _family(s.get("material")) == fam] if fam else []
        # a pari colore (bobine uguali) si preferisce una non ancora usata
        ranked = sorted(cands, key=lambda s: (round(color_distance(slot.get("color"), s.get("color"))),
                                              s["id"] in taken))
        best = ranked[0] if ranked else None
        dist = color_distance(slot.get("color"), best.get("color")) if best else 1e9
        quality = None
        if best is not None:
            quality = "sicura" if dist <= 50 else "probabile" if dist <= 120 else None
        if quality:
            taken.add(best["id"])
        out.append({**slot,
                    "spool_id": best["id"] if quality else None,
                    "spool_name": (best.get("name") or best.get("material")) if quality else None,
                    "match": quality})
    return out
