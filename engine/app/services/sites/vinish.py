"""Adapter vinish.dev (https://vinish.dev/free-3d-models/categories): ~7.800
modelli 3D gratuiti in 650 categorie, licenza CC BY 4.0 (basta il credito),
senza account (2026-12-02, richiesta dell'utente: una libreria locale e
gestibile a mano, senza servizi a pagamento come Meshy o Tripo).

Indice pubblico del sito, verificato live 2026-12-02:
- https://models.vinish.dev/list/nav.json: {"cats": [[url pagina, titolo,
  "cartella/anteprima.webp", quanti, tipo], ...]};
- https://models.vinish.dev/list/search.json: {"packs": [[cartella,
  [[nome, titolo, descrizione], ...]], ...]};
- file: https://models.vinish.dev/<cartella>/<nome>.glb (anteprima .webp).
L'indice si tiene sul PC (DATA_DIR/vinish) e si aggiorna una volta a settimana.

id = "<cartella>/<nome>". Il file offerto è "<nome>.3mf": si scarica il GLB
e lo si converte (postprocess) in un 3MF a colori pronto da stampare
(colori dei materiali riuniti in 4 filamenti, pezzi aperti resi solidi).
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import httpx

from ... import config
from .base import SiteError, fetch_raw

BASE = "https://models.vinish.dev/"
SITE = "https://vinish.dev"
NAV_URL = BASE + "list/nav.json"
SEARCH_URL = BASE + "list/search.json"
LICENSE = "CC BY 4.0"
INDEX_TTL_S = 7 * 24 * 3600

_MEM: dict = {}

# Ricerca in italiano: i nomi del sito sono in inglese
_IT_EN = {
    "gatto": "cat", "cane": "dog", "cavallo": "horse", "uccello": "bird", "pesce": "fish", "drago": "dragon",
    "orso": "bear", "volpe": "fox", "lupo": "wolf", "coniglio": "rabbit", "topo": "mouse", "leone": "lion",
    "tigre": "tiger", "elefante": "elephant", "giraffa": "giraffe", "scimmia": "monkey", "pinguino": "penguin",
    "tartaruga": "turtle", "rana": "frog", "gufo": "owl", "mucca": "cow", "maiale": "pig", "pecora": "sheep",
    "gallina": "chicken", "anatra": "duck", "squalo": "shark", "balena": "whale", "delfino": "dolphin",
    "dinosauro": "dinosaur", "animale": "animal", "animali": "animals",
    "casa": "house", "castello": "castle", "torre": "tower", "chiesa": "church", "ponte": "bridge",
    "albero": "tree", "fiore": "flower", "pianta": "plant", "vaso": "vase", "fungo": "mushroom",
    "auto": "car", "macchina": "car", "camion": "truck", "treno": "train", "aereo": "plane", "nave": "ship",
    "barca": "boat", "razzo": "rocket", "bici": "bicycle", "bicicletta": "bicycle", "moto": "motorcycle",
    "robot": "robot", "astronauta": "astronaut", "cavaliere": "knight", "pirata": "pirate", "mago": "wizard",
    "principessa": "princess", "ninja": "ninja", "fata": "fairy", "supereroe": "hero",
    "sedia": "chair", "tavolo": "table", "letto": "bed", "divano": "sofa", "lampada": "lamp",
    "scatola": "box", "tazza": "mug", "bicchiere": "glass", "piatto": "plate", "bottiglia": "bottle",
    "orologio": "clock", "libro": "book", "chiave": "key", "spada": "sword", "scudo": "shield",
    "cappello": "hat", "occhiali": "glasses", "scarpa": "shoe", "scarpe": "shoes", "maglia": "shirt",
    "camicia": "shirt", "pantaloni": "pants", "gonna": "skirt", "vestito": "dress", "giacca": "jacket",
    "borsa": "bag", "zaino": "backpack", "anello": "ring", "collana": "necklace", "maschera": "mask",
    "capelli": "hair", "acconciatura": "hairstyle", "barba": "beard",
    "palla": "ball", "pallone": "ball", "calcio": "soccer", "chitarra": "guitar", "piano": "piano",
    "tamburo": "drum", "gioco": "toy", "giocattolo": "toy", "giocattoli": "toys", "puzzle": "puzzle",
    "dado": "dice", "scacchi": "chess", "carte": "cards", "trofeo": "trophy", "medaglia": "medal",
    "teschio": "skull", "zucca": "pumpkin", "natale": "christmas", "babbo": "santa", "neve": "snow",
    "pupazzo": "snowman", "stella": "star", "cuore": "heart", "luna": "moon", "sole": "sun",
    "pianeta": "planet", "montagna": "mountain", "isola": "island", "mare": "sea",
    "cibo": "food", "pizza": "pizza", "torta": "cake", "frutta": "fruit", "mela": "apple",
    "banana": "banana", "gelato": "ice cream", "pane": "bread", "formaggio": "cheese",
    "telefono": "phone", "computer": "computer", "tastiera": "keyboard", "cuffie": "headphones",
    "attrezzi": "tools", "martello": "hammer", "cacciavite": "screwdriver", "chiave inglese": "wrench",
    "personaggio": "character", "personaggi": "characters", "bambola": "doll", "statua": "statue",
    "cartone": "cartoon", "carino": "cute", "medievale": "medieval", "spazio": "space",
}


def _cache_dir() -> Path:
    d = Path(config.DATA_DIR) / "vinish"
    d.mkdir(parents=True, exist_ok=True)
    return d


async def _load_index(client: httpx.AsyncClient | None = None) -> dict:
    """Indice (categorie + modelli): in memoria, poi sul disco (7 giorni),
    poi dal sito."""
    now = time.time()
    if _MEM.get("t", 0) > now - 3600 and _MEM.get("idx"):
        return _MEM["idx"]
    f = _cache_dir() / "index.json"
    if f.is_file() and f.stat().st_mtime > now - INDEX_TTL_S:
        try:
            idx = json.loads(f.read_text(encoding="utf-8"))
            _MEM.update(t=now, idx=idx)
            return idx
        except ValueError:
            pass
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        _s, nav_txt = await fetch_raw(client, "GET", NAV_URL, timeout=20.0)
        _s, srch_txt = await fetch_raw(client, "GET", SEARCH_URL, timeout=30.0)
    except SiteError:
        if f.is_file():                        # vecchio ma meglio di niente
            idx = json.loads(f.read_text(encoding="utf-8"))
            _MEM.update(t=now, idx=idx)
            return idx
        raise
    finally:
        if own:
            await client.aclose()
    idx = build_index(json.loads(nav_txt), json.loads(srch_txt))
    f.write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
    _MEM.update(t=now, idx=idx)
    return idx


def build_index(nav: dict, srch: dict) -> dict:
    """{cats: [{folder, title, page, thumb, count, kind}], models: [{id,
    title, desc, folder}]} dalle due liste del sito."""
    cats = []
    for c in nav.get("cats") or []:
        if not isinstance(c, list) or len(c) < 4:
            continue
        page, title, img, n = c[0], c[1], c[2], c[3]
        folder = str(img).split("/", 1)[0]
        cats.append({"folder": folder, "title": title, "page": SITE + page, "thumb": BASE + img,
                     "count": int(n), "kind": c[4] if len(c) > 4 else "model"})
    models = []
    for pack in srch.get("packs") or []:
        if not isinstance(pack, list) or len(pack) < 2:
            continue
        folder = pack[0]
        for it in pack[1]:
            if isinstance(it, list) and len(it) >= 2:
                models.append({"id": f"{folder}/{it[0]}", "title": it[1],
                               "desc": it[2] if len(it) > 2 else "", "folder": folder})
    return {"cats": cats, "models": models}


def _cat_of(idx: dict, folder: str) -> dict:
    for c in idx["cats"]:
        if c["folder"] == folder:
            return c
    return {"folder": folder, "title": folder.replace("-", " ").title(), "page": SITE + "/free-3d-models/categories"}


def _norm(idx: dict, m: dict) -> dict:
    cat = _cat_of(idx, m["folder"])
    return {
        "source": "vinish",
        "id": m["id"],
        "title": m["title"],
        "author": "vinish.dev",
        "thumbnail": BASE + m["id"] + ".webp",
        "license": LICENSE,
        "kind": "3d_model",
        "downloads": None,
        "url": cat["page"],
        "category": cat["title"],
    }


def _terms(query: str) -> list[str]:
    q = (query or "").lower().strip()
    for it, en in _IT_EN.items():
        if " " in it and it in q:
            q = q.replace(it, en)
    out = []
    for w in re.findall(r"[a-zà-ù0-9]+", q):
        out.append(_IT_EN.get(w, _IT_EN.get(w[:-1] + "o", w) if w.endswith(("a", "i", "e")) else w))
    return [w for w in out if len(w) >= 2]


async def search(query: str, limit: int = 20, client: httpx.AsyncClient | None = None,
                 page: int = 1, folder: str | None = None) -> list[dict]:
    """Modelli per parola (titolo, descrizione, categoria) o di una categoria."""
    idx = await _load_index(client)
    terms = _terms(query)
    scored = []
    for m in idx["models"]:
        if folder and m["folder"] != folder:
            continue
        if not terms:
            if folder:
                scored.append((0, m))
            continue
        t, d, f = m["title"].lower(), m["desc"].lower(), m["folder"].replace("-", " ")
        sc = 0
        for w in terms:
            if re.search(rf"\b{re.escape(w)}", t):
                sc += 3
            elif re.search(rf"\b{re.escape(w)}", f):
                sc += 2
            elif re.search(rf"\b{re.escape(w)}", d):
                sc += 1
            else:
                sc = -1
                break
        if sc > 0:
            scored.append((sc, m))
    scored.sort(key=lambda x: -x[0])
    lim = max(1, limit)
    start = (max(1, page) - 1) * lim
    return [_norm(idx, m) for _s, m in scored[start:start + lim]]


async def categories(client: httpx.AsyncClient | None = None) -> list[dict]:
    idx = await _load_index(client)
    return [c for c in idx["cats"] if c.get("kind", "model") == "model"]


async def detail(rid: int | str, client: httpx.AsyncClient | None = None) -> dict:
    mid = str(rid).strip().strip("/")
    if "/" not in mid or ".." in mid:
        raise ValueError("id non valido (atteso cartella/nome)")
    idx = await _load_index(client)
    m = next((x for x in idx["models"] if x["id"] == mid), None)
    if m is None:
        raise SiteError(f"vinish.dev: modello {mid} inesistente", status=404)
    item = _norm(idx, m)
    slug = mid.split("/", 1)[1]
    return {
        "source": "vinish",
        "id": mid,
        "title": m["title"],
        "author": "vinish.dev",
        "license": LICENSE,
        "description": (f"{m['desc']}. Categoria: {item['category']}. Credito obbligatorio (CC BY 4.0): "
                        f"\"{m['title']}\" by vinish.dev (https://vinish.dev/free-3d-models/), CC BY 4.0."),
        "tags": [item["category"]],
        "url": item["url"],
        "files": [{"id": mid, "name": f"{slug}.3mf", "size": None, "format": "3mf",
                   "url": BASE + mid + ".glb"}],
    }


async def download_url(file: dict, client: httpx.AsyncClient | None = None) -> str:
    if not isinstance(file, dict) or not file.get("url"):
        raise SiteError("download_url: URL del file assente")
    return str(file["url"])


def postprocess(dest: Path) -> None:
    """Il GLB scaricato (salvato col nome .3mf) diventa un 3MF a colori."""
    data = Path(dest).read_bytes()
    if data[:4] != b"glTF":
        return
    from ..fdm.glb_import import glb_to_3mf
    Path(dest).write_bytes(glb_to_3mf(data))
