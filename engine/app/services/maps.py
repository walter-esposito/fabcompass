"""Dati per le mappe (2026-12-10): luogo -> coordinate, quote del terreno,
strade e acqua. Usato dalla mappa in rilievo (FDM e CNC) e dalla mappa
della citta' (laser).

Servizi pubblici e gratuiti, chiamati solo quando l'utente genera una
mappa e solo con il luogo scritto e il riquadro da scaricare (niente dati
personali, User-Agent dell'app):
- Nominatim (OpenStreetMap) per trovare il luogo, al massimo 1 richiesta al
  secondo come chiede la loro policy;
- tessere «Terrarium» delle quote (Mapzen/AWS Open Data, pubbliche);
- tessere della mappa di openstreetmap.org, solo quelle guardate mentre si
  sceglie la zona (2026-12-30), tenute su disco come chiede la loro policy;
- Overpass API per strade, fiumi, laghi ed edifici (dati © OpenStreetMap,
  ODbL: l'attribuzione va nelle note).

Overpass (2026-12-13): un server solo non basta. overpass-api.de puo'
bloccare per sempre un indirizzo (e' successo sul PC di sviluppo) e il
server di riserva a volte risponde con un errore interno: si provano piu'
server, chi blocca o sbaglia viene saltato per un po', e tutto quello gia'
scaricato (OpenStreetMap, quote, luoghi) resta in una copia su disco
(config.MAPS_CACHE_DIR), cosi' la stessa mappa si rifa' anche senza rete.
Se c'e' la mappa della nazione scaricata (maps_local), si usa quella.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from .. import config
from .sites.base import USER_AGENT

NOMINATIM = "https://nominatim.openstreetmap.org/search"
TERRARIUM = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
OVERPASS_SERVERS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
MAP_TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
MAP_TILE_DAYS = 30
MAP_TILES_MAX = 6000                                # file tenuti su disco (~100 MB)
MAP_ZOOM = (2, 18)
ATTRIBUTION = "Strade e acqua: © OpenStreetMap e collaboratori (licenza ODbL)."
ATTR_BUILDINGS = "Edifici, strade e acqua: © OpenStreetMap e collaboratori (licenza ODbL)."
OSM_CACHE_DAYS = 90
ATTR_TERRAIN = "Luogo trovato con OpenStreetMap; quote del terreno da Mapzen/AWS Terrain Tiles."
ATTR_MS = "Altri edifici: Microsoft Global ML Building Footprints (licenza ODbL)."
MS_LINKS = "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv"
MS_CACHE_DAYS = 180

_lock = threading.Lock()
_last_nominatim = [0.0]
_geo_cache: Dict[str, Tuple[float, float, str]] = {}
_tile_cache: Dict[Tuple[int, int, int], np.ndarray] = {}
_tile_lock = threading.Lock()

Pt = Tuple[float, float]


def _client():
    import httpx
    return httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=30.0, follow_redirects=True)


_shared: List[object] = []


def _tiles_client():
    """Un collegamento solo per tutte le tessere: aprirne uno nuovo per
    ognuna costa piu' del download."""
    with _tile_lock:
        if not _shared:
            _shared.append(_client())
        return _shared[0]


class MapError(ValueError):
    pass


# ------------------------------------------------------------ copia su disco


def _cache_dir(kind: str) -> Path:
    d = Path(config.MAPS_CACHE_DIR) / kind
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_read(kind: str, name: str, max_days: Optional[float] = None) -> Optional[bytes]:
    try:
        f = Path(config.MAPS_CACHE_DIR) / kind / name
        if not f.is_file():
            return None
        if max_days is not None and time.time() - f.stat().st_mtime > max_days * 86400:
            return None
        return f.read_bytes()
    except OSError:
        return None


def _cache_write(kind: str, name: str, data: bytes) -> None:
    try:
        f = _cache_dir(kind) / name
        tmp = f.with_suffix(f.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(f)
    except OSError:
        pass                                        # la copia e' un di piu': mai un errore


def _key(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:20]


# ------------------------------------------------------------ Overpass

_skip_until: Dict[str, float] = {}


def _skip_file() -> Path:
    return Path(config.MAPS_CACHE_DIR) / "server_saltati.json"


def _load_skips() -> None:
    try:
        for url, t in json.loads(_skip_file().read_text(encoding="utf-8")).items():
            _skip_until[url] = max(_skip_until.get(url, 0.0), float(t))
    except (OSError, ValueError):
        pass


def _skip(url: str, seconds: float, remember: bool = False) -> None:
    _skip_until[url] = time.time() + seconds
    if remember:                                    # i blocchi lunghi valgono anche al prossimo avvio
        try:
            _skip_file().parent.mkdir(parents=True, exist_ok=True)
            keep = {u: t for u, t in _skip_until.items() if t - time.time() > 3600}
            _skip_file().write_text(json.dumps(keep), encoding="utf-8")
        except OSError:
            pass


def reset_servers() -> None:
    _skip_until.clear()


def overpass(query: str, what: str = "le strade") -> dict:
    """Risposta JSON di Overpass: dalla copia su disco se c'e', altrimenti
    dal primo server che risponde bene. Chi risponde «troppe richieste» o
    va in tempo scaduto si riprova una volta dopo qualche secondo."""
    name = _key(query) + ".json"
    hit = _cache_read("osm", name, OSM_CACHE_DAYS)
    if hit is not None:
        try:
            return json.loads(hit)
        except ValueError:
            pass
    _load_skips()
    now = time.time()
    servers = [u for u in OVERPASS_SERVERS if _skip_until.get(u, 0.0) <= now] or list(OVERPASS_SERVERS)
    reached = False
    for attempt in range(2):
        later: List[str] = []
        for url in servers:
            status, data = _ask(url, query, what)
            reached = reached or status != "rete"
            if status == "ok":
                _cache_write("osm", name, json.dumps(data).encode("utf-8"))
                return data
            if status == "riprova":
                later.append(url)
        if not later or attempt:
            break
        time.sleep(4.0)
        servers = later
    if not reached:
        raise MapError(f"Non riesco a scaricare {what}: controlla la connessione a internet "
                       "(oppure scarica la mappa della tua nazione per usarla senza rete).")
    raise MapError(f"I server di OpenStreetMap ora non rispondono, quindi non posso scaricare {what}: "
                   "riprova fra qualche minuto, oppure scarica la mappa della tua nazione per non "
                   "dipendere da loro.")


def _ask(url: str, query: str, what: str) -> Tuple[str, Optional[dict]]:
    """Una richiesta a un server: ("ok", dati), ("rete", None) se non si
    raggiunge, ("riprova", None) se e' solo occupato, ("no", None) altrimenti."""
    try:
        with _client() as c:
            r = c.post(url, data={"data": query}, timeout=90.0)
    except Exception:
        _skip(url, 300)
        return "rete", None
    if r.status_code == 200:
        try:
            data = r.json()                         # un server occupato risponde 200 con una pagina HTML
        except ValueError:
            _skip(url, 1800)
            return "no", None
        remark = str(data.get("remark", "")).lower()
        if "error" in remark and not data.get("elements"):
            _skip(url, 600)                         # «runtime error»: tempo scaduto o server rotto
            return ("riprova" if "timed out" in remark or "timeout" in remark else "no"), None
        return "ok", data
    if "banned" in r.text[:600].lower():
        _skip(url, 30 * 86400, remember=True)       # blocco per sempre: non insistere
        return "no", None
    if r.status_code in (400, 413):
        raise MapError(f"Il server di OpenStreetMap ha rifiutato la richiesta per {what}: "
                       "prova una zona più piccola.")
    busy = r.status_code in (429, 503, 504)
    _skip(url, 120 if busy else 600)
    return ("riprova" if busy else "no"), None


_COORDS = re.compile(r"\s*(-?\d+(?:\.\d+)?)\s*[,; ]\s*(-?\d+(?:\.\d+)?)\s*")


def parse_coords(text: str) -> Optional[Tuple[float, float]]:
    """«45.07, 7.68» -> (45.07, 7.68); None se non sono coordinate."""
    m = _COORDS.fullmatch(text or "")
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    if not (-85 <= lat <= 85 and -180 <= lon <= 180):
        raise MapError("Coordinate fuori dal mondo: scrivi latitudine, longitudine (es. 45.07, 7.68).")
    return lat, lon


def locate(place: str, center: str = "") -> Tuple[float, float, str]:
    """Centro della zona: quello scelto sulla mappa («lat, lon») se c'e',
    altrimenti il luogo scritto. Il nome resta quello scritto."""
    if (center or "").strip():
        c = parse_coords(center)
        if c is None:
            raise MapError("Il centro della zona non è valido: sceglila di nuovo sulla mappa.")
        return c[0], c[1], (place or "").strip() or f"{c[0]:.4f}, {c[1]:.4f}"
    return geocode(place)


def geocode(place: str) -> Tuple[float, float, str]:
    """«Roma», «Monte Bianco», «Via Roma 1, Torino» o «45.07, 7.68»."""
    q = (place or "").strip()
    if not q:
        raise MapError("Scrivi il luogo (una città, una montagna, un indirizzo) o le coordinate.")
    c = parse_coords(q)
    if c is not None:
        return c[0], c[1], f"{c[0]:.4f}, {c[1]:.4f}"
    key = q.lower()
    if key in _geo_cache:
        return _geo_cache[key]
    hit = _cache_read("luoghi", _key(key) + ".json")
    if hit is not None:
        try:
            la, lo, nm = json.loads(hit)
            _geo_cache[key] = (float(la), float(lo), str(nm))
            return _geo_cache[key]
        except (ValueError, TypeError):
            pass
    with _lock:
        wait = 1.1 - (time.time() - _last_nominatim[0])
        if wait > 0:
            time.sleep(wait)
        _last_nominatim[0] = time.time()
        try:
            with _client() as c:
                r = c.get(NOMINATIM, params={"q": q, "format": "jsonv2", "limit": 5})
        except Exception:
            r = None
    if r is None or r.status_code != 200:
        # senza rete (o ricerca ferma): citta' e paesi delle mappe scaricate
        from . import maps_local
        local = maps_local.find_place(q)
        if local is not None:
            _geo_cache[key] = local
            return local
        if r is None:
            raise MapError("Non riesco a cercare il luogo: controlla la connessione a internet.")
        raise MapError("La ricerca del luogo non risponde, riprova fra un minuto.")
    js = r.json()
    if not js:
        raise MapError(f"Non trovo «{q}»: prova a scriverlo in un altro modo (es. «Torino, Italia»).")
    best = pick_place(js, q)
    res = float(best["lat"]), float(best["lon"]), str(best.get("display_name", q))
    _geo_cache[key] = res
    _cache_write("luoghi", _key(key) + ".json", json.dumps(list(res)).encode("utf-8"))
    return res


def pick_place(results: List[dict], q: str) -> dict:
    """Il primo risultato, ma non una provincia o una regione se c'e' una
    citta' con lo stesso nome: «Chieti» dava la provincia, con il centro in
    campagna a 30 km dalla citta' (2026-12-13)."""
    first = results[0]
    if int(first.get("place_rank", 30)) >= 13:
        return first
    word = q.split(",")[0].strip().lower()
    for r in results[1:]:
        if 13 <= int(r.get("place_rank", 0)) <= 22 and str(r.get("name", "")).strip().lower() == word:
            return r
    return first


# ------------------------------------------------------------ quote


def _tile(z: int, x: int, y: int) -> np.ndarray:
    k = (z, x, y)
    hit = _tile_cache.get(k)
    if hit is None:
        name = f"{z}_{x}_{y}.png"
        content = _cache_read("quote", name)
        if content is None:
            try:
                r = _tiles_client().get(TERRARIUM.format(z=z, x=x, y=y))
            except Exception:
                raise MapError("Non riesco a scaricare le quote del terreno: controlla la connessione.") from None
            if r.status_code != 200:
                raise MapError("Il server delle quote del terreno non risponde, riprova fra poco.")
            content = r.content
            _cache_write("quote", name, content)
        a = np.asarray(Image.open(io.BytesIO(content)).convert("RGB"), np.float32)
        h = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
        with _tile_lock:                            # la mappa ne chiede tante insieme
            _tile_cache[k] = h
            while len(_tile_cache) > 200:
                _tile_cache.pop(next(iter(_tile_cache)))
        return h
    return hit


# ------------------------------------------------------------ mappa da guardare

_tile_writes = [0]


def _prune_map_tiles() -> None:
    """Ogni tanto toglie le tessere guardate da piu' tempo."""
    try:
        files = sorted(_cache_dir("tessere").glob("*.png"), key=lambda f: f.stat().st_mtime)
        for f in files[:max(0, len(files) - MAP_TILES_MAX)]:
            f.unlink(missing_ok=True)
    except OSError:
        pass


def map_tile(z: int, x: int, y: int, relief: bool = False) -> bytes:
    """Una tessera (PNG 256 x 256) della mappa per scegliere la zona; con
    relief ci aggiunge le ombre delle montagne, dalle stesse quote del pezzo."""
    n = 2 ** z if MAP_ZOOM[0] <= z <= MAP_ZOOM[1] else 0
    if not (0 <= x < n and 0 <= y < n):
        raise MapError("Pezzo di mappa inesistente.")
    name = f"{z}_{x}_{y}.png"
    data = _cache_read("tessere", name, MAP_TILE_DAYS)
    if data is None:
        try:
            r = _tiles_client().get(MAP_TILES.format(z=z, x=x, y=y), timeout=15.0)
            ok = r.status_code == 200
        except Exception:
            ok = False
        if ok:
            data = r.content
            _cache_write("tessere", name, data)
            _tile_writes[0] += 1
            if _tile_writes[0] % 300 == 0:
                _prune_map_tiles()
        else:
            data = _cache_read("tessere", name)     # senza rete va bene anche vecchia
        if data is None:
            raise MapError("La mappa non si carica: controlla la connessione a internet.")
    if not relief:
        return data
    try:
        shade = _tile_shade(z, x, y)
    except MapError:
        return data                                 # le ombre sono un di piu'
    rgb = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"), np.float32) * shade[..., None]
    buf = io.BytesIO()
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).save(buf, "PNG")
    return buf.getvalue()


def _tile_shade(z: int, x: int, y: int) -> np.ndarray:
    """Ombre (luce da nord-ovest) su una tessera: 1 = in piano."""
    from scipy import ndimage as ndi
    d = max(0, z - 14)                              # oltre 14 le quote non hanno piu' dettaglio
    h = _tile(z - d, x >> d, y >> d)
    if d:
        k = 256 >> d
        r0, c0 = (y & ((1 << d) - 1)) * k, (x & ((1 << d) - 1)) * k
        i = (np.arange(256) + 0.5) / (1 << d) - 0.5
        R, C = np.meshgrid(r0 + i, c0 + i, indexing="ij")
        h = ndi.map_coordinates(h, [R, C], order=1, mode="nearest")
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 0.5) / 2 ** z))))
    mpp = 156543.03 * math.cos(math.radians(lat)) / 2 ** z
    exag = float(np.clip(mpp / 20.0, 1.0, 12.0))    # da lontano le montagne sparirebbero
    gy, gx = np.gradient(h.astype(np.float32) * exag / mpp)
    light = (gx + gy + 1.4) / np.sqrt(gx ** 2 + gy ** 2 + 1.0) / 1.4
    return np.clip(light, 0.45, 1.12)


def _merc(lat: float, lon: float, z: int) -> Tuple[float, float]:
    n = 256 * 2 ** z
    x = (lon + 180) / 360 * n
    la = math.radians(lat)
    y = (1 - math.log(math.tan(la) + 1 / math.cos(la)) / math.pi) / 2 * n
    return x, y


def elevation(lat: float, lon: float, size_m: float, nx: int, ny: int) -> np.ndarray:
    """Quote (m) su una griglia ny x nx che copre size_m (il lato piu' lungo)
    centrata nel luogo; riga 0 = nord."""
    from scipy import ndimage as ndi
    wm = size_m if nx >= ny else size_m * nx / ny
    hm = size_m if ny >= nx else size_m * ny / nx
    mpp_want = max(wm / nx, hm / ny)
    z = int(np.clip(math.floor(math.log2(156543.03 * math.cos(math.radians(lat)) / max(mpp_want, 1e-3))), 3, 14))
    xs = np.linspace(-wm / 2, wm / 2, nx)
    ys = np.linspace(hm / 2, -hm / 2, ny)
    lons = lon + xs / (111320.0 * math.cos(math.radians(lat)))
    lats = lat + ys / 110540.0
    px = np.array([_merc(lat, lo, z)[0] for lo in lons])
    py = np.array([_merc(la, lon, z)[1] for la in lats])
    tx0, tx1 = int(px.min() // 256), int(px.max() // 256)
    ty0, ty1 = int(py.min() // 256), int(py.max() // 256)
    if (tx1 - tx0 + 1) * (ty1 - ty0 + 1) > 36:
        raise MapError("Zona troppo grande per il dettaglio scelto: riduci la zona.")
    big = np.zeros(((ty1 - ty0 + 1) * 256, (tx1 - tx0 + 1) * 256), np.float32)
    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            big[(ty - ty0) * 256:(ty - ty0 + 1) * 256, (tx - tx0) * 256:(tx - tx0 + 1) * 256] = _tile(z, tx % (2 ** z), ty)
    PX, PY = np.meshgrid(px - tx0 * 256, py - ty0 * 256)
    return ndi.map_coordinates(big, [PY - 0.5, PX - 0.5], order=1, mode="nearest").astype(np.float32)


# ------------------------------------------------------------ strade e acqua

ROAD_W = {"motorway": 3.0, "trunk": 2.6, "primary": 2.2, "secondary": 1.8, "tertiary": 1.5,
          "residential": 1.0, "unclassified": 1.0, "living_street": 0.9, "service": 0.6,
          "pedestrian": 0.9, "footway": 0.4, "path": 0.4, "cycleway": 0.4, "track": 0.5, "steps": 0.4}


def _bbox(lat: float, lon: float, size_m: float) -> Tuple[float, float, float, float]:
    half = size_m / 2 * 1.05
    dlat = half / 110540.0
    dlon = half / (111320.0 * math.cos(math.radians(lat)))
    return lat - dlat, lon - dlon, lat + dlat, lon + dlon


def _elements(kind: str, query: str, bbox: Tuple[float, float, float, float], what: str) -> List[dict]:
    """Elementi OpenStreetMap (formato Overpass «out geom»): dalla mappa
    della nazione scaricata se copre la zona, altrimenti da Overpass."""
    from . import maps_local
    local = maps_local.elements(kind, bbox)
    if local is not None:
        return local
    return overpass(query, what).get("elements", [])


def features(lat: float, lon: float, size_m: float, small_roads: bool = True
             ) -> Tuple[List[Tuple[str, List[Pt]]], List[List[Pt]], List[Tuple[float, List[Pt]]]]:
    """(strade [(tipo, punti in m)], laghi/mare [poligoni in m], fiumi [(larghezza, punti)]),
    con l'origine nel luogo e y verso nord."""
    s, w, n, e = bb = _bbox(lat, lon, size_m)
    hw = '"highway"' if small_roads else '"highway"~"motorway|trunk|primary|secondary|tertiary|residential|unclassified|living_street|pedestrian"'
    q = (f'[out:json][timeout:60];(way[{hw}]({s},{w},{n},{e});'
         f'way["natural"="water"]({s},{w},{n},{e});way["waterway"~"river|canal"]({s},{w},{n},{e}););'
         'out geom;')
    els = _elements("strade" if small_roads else "strade_grandi", q, bb, "le strade")
    cosl = math.cos(math.radians(lat))

    def xy(g):
        return [((pt["lon"] - lon) * 111320.0 * cosl, (pt["lat"] - lat) * 110540.0) for pt in g]

    big = set(ROAD_W) - {"service", "footway", "path", "cycleway", "track", "steps"}
    roads, water, rivers = [], [], []
    for el in els:
        tags = el.get("tags", {})
        if el["type"] == "way" and "geometry" in el:
            pts = xy(el["geometry"])
            if "highway" in tags:
                kind = tags["highway"].replace("_link", "")
                if kind in ROAD_W and (small_roads or kind in big):
                    roads.append((kind, pts))
            elif tags.get("natural") == "water" and len(pts) > 3:
                water.append(pts)
            elif tags.get("waterway") in ("river", "canal"):
                rivers.append((3.0 if tags["waterway"] == "river" else 1.5, pts))
    return roads, water, rivers


# ------------------------------------------------------------ edifici

BUILDING_H = {"garage": 3.0, "garages": 3.0, "shed": 3.0, "hut": 3.0, "carport": 3.0, "roof": 4.0,
              "kiosk": 3.0, "house": 7.0, "detached": 7.0, "semidetached_house": 7.0, "terrace": 9.0,
              "residential": 10.0, "apartments": 15.0, "commercial": 12.0, "office": 15.0, "retail": 6.0,
              "supermarket": 6.0, "industrial": 8.0, "warehouse": 8.0, "school": 10.0, "university": 14.0,
              "hospital": 18.0, "hotel": 15.0, "church": 16.0, "chapel": 8.0, "cathedral": 28.0,
              "basilica": 25.0, "bell_tower": 30.0, "tower": 25.0, "castle": 18.0, "stadium": 18.0}
DEFAULT_BUILDING_H = 9.0
MAX_BUILDING_ZONE_M = 3000.0


def _num(v: str) -> Optional[float]:
    m = re.match(r"\s*(\d+(?:[.,]\d+)?)", str(v))
    return float(m.group(1).replace(",", ".")) if m else None


def building_height(tags: dict) -> Tuple[float, bool]:
    """(altezza in m, vera?): «height», poi i piani (3,2 m l'uno), altrimenti
    un'altezza tipica per il tipo di edificio."""
    for k in ("height", "building:height"):
        if k in tags:
            h = _num(tags[k])
            if h is not None:
                if "ft" in str(tags[k]).lower() or "'" in str(tags[k]):
                    h *= 0.3048
                if 1.0 <= h <= 900.0:
                    return h, True
    for k in ("building:levels", "levels"):
        if k in tags:
            lv = _num(tags[k])
            if lv is not None and 0 < lv < 200:
                return lv * 3.2 + 1.0, True
    return BUILDING_H.get(str(tags.get("building", "")), DEFAULT_BUILDING_H), False


def _rings(ways: List[List[Pt]]) -> List[List[Pt]]:
    """Unisce i pezzi di un contorno (le relazioni li danno spezzati)."""
    rings, open_ = [], [list(w) for w in ways if len(w) >= 2]
    while open_:
        cur = open_.pop()
        changed = True
        while changed and cur[0] != cur[-1]:
            changed = False
            for i, w in enumerate(open_):
                if w[0] == cur[-1]:
                    cur += w[1:]
                elif w[-1] == cur[-1]:
                    cur += w[::-1][1:]
                elif w[-1] == cur[0]:
                    cur = w[:-1] + cur
                elif w[0] == cur[0]:
                    cur = w[::-1][:-1] + cur
                else:
                    continue
                open_.pop(i)
                changed = True
                break
        if len(cur) >= 4 and cur[0] == cur[-1]:
            rings.append(cur)
    return rings


def buildings(lat: float, lon: float, size_m: float) -> Tuple[List[dict], int]:
    """(edifici, quanti con l'altezza vera). Ogni edificio: {"h": metri,
    "outer": [contorni in m], "inner": [cortili]}, origine nel luogo e y a nord."""
    if size_m > MAX_BUILDING_ZONE_M + 1:
        raise MapError("Gli edifici si possono mettere solo su zone fino a 3 km di lato: "
                       "da più lontano sarebbero troppo piccoli per stamparli.")
    s, w, n, e = bb = _bbox(lat, lon, size_m)
    q = (f'[out:json][timeout:90];(way["building"]({s},{w},{n},{e});'
         f'relation["building"]["type"="multipolygon"]({s},{w},{n},{e}););out geom;')
    els = _elements("edifici", q, bb, "gli edifici")
    cosl = math.cos(math.radians(lat))

    def xy(g):
        return [(round((pt["lon"] - lon) * 111320.0 * cosl, 3), round((pt["lat"] - lat) * 110540.0, 3))
                for pt in g]

    out, real = [], 0
    for el in els:
        tags = el.get("tags", {})
        if "building" not in tags or tags.get("building") == "no":
            continue
        if el["type"] == "way" and len(el.get("geometry", [])) >= 4:
            outer, inner = [xy(el["geometry"])], []
        elif el["type"] == "relation":
            mem = [m for m in el.get("members", []) if m.get("type") == "way" and m.get("geometry")]
            outer = _rings([xy(m["geometry"]) for m in mem if m.get("role", "outer") in ("outer", "")])
            inner = _rings([xy(m["geometry"]) for m in mem if m.get("role") == "inner"])
            if not outer:
                continue
        else:
            continue
        h, true_h = building_height(tags)
        real += true_h
        out.append({"h": h, "outer": outer, "inner": inner})
    return out, real


# ------------------------------------------------------------ edifici di Microsoft
# Microsoft Global ML Building Footprints: edifici riconosciuti dalle foto
# satellitari (licenza ODbL), divisi in quadrati (quadkey a zoom 9, in Italia
# ~20 MB l'uno). Servono dove in OpenStreetMap le case non sono disegnate.

_ms_index: Dict[str, List[str]] = {}
_COORD0 = re.compile(r'"coordinates":\s*\[\[\[\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)')


def _quadkey(lat: float, lon: float, z: int = 9) -> str:
    lat = max(-85.0, min(85.0, lat))
    x = int((lon + 180) / 360 * 2 ** z)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2 ** z)
    x, y = min(max(x, 0), 2 ** z - 1), min(max(y, 0), 2 ** z - 1)
    return "".join(str(((x >> i) & 1) + 2 * ((y >> i) & 1)) for i in range(z - 1, -1, -1))


def _ms_get(url: str, kind: str, name: str, max_days: float) -> bytes:
    data = _cache_read(kind, name, max_days)
    if data is None:
        with _client() as c:
            r = c.get(url, timeout=120.0)
        if r.status_code != 200:
            raise MapError("Il server degli edifici di Microsoft non risponde.")
        data = r.content
        _cache_write(kind, name, data)
    return data


def _ms_urls(qk: str) -> List[str]:
    if not _ms_index:
        text = _ms_get(MS_LINKS, "microsoft", "dataset-links.csv", 30).decode("utf-8", "replace")
        for line in text.splitlines()[1:]:
            parts = line.split(",")
            if len(parts) >= 3 and parts[2].startswith("https://"):
                _ms_index.setdefault(parts[1], []).append(parts[2])
    return _ms_index.get(qk, [])


def ms_buildings(lat: float, lon: float, size_m: float) -> List[dict]:
    """Edifici di Microsoft nella zona, come buildings(); "h" < 0 se manca l'altezza."""
    import gzip
    s, w, n, e = _bbox(lat, lon, size_m)
    qks = {_quadkey(la, lo) for la in (s, n) for lo in (w, e)}
    cosl = math.cos(math.radians(lat))
    out = []
    for qk in sorted(qks):
        for url in _ms_urls(qk):
            raw = _ms_get(url, "microsoft", f"{qk}_{_key(url)}.csv.gz", MS_CACHE_DAYS)
            for line in gzip.decompress(raw).decode("utf-8", "replace").splitlines():
                m = _COORD0.search(line)
                if not m:
                    continue
                x0, y0 = float(m.group(1)), float(m.group(2))
                if not (w - 0.002 < x0 < e + 0.002 and s - 0.002 < y0 < n + 0.002):
                    continue
                try:
                    f = json.loads(line)
                    rings = f["geometry"]["coordinates"]
                    h = float(f.get("properties", {}).get("height", -1) or -1)
                except (ValueError, KeyError, TypeError):
                    continue
                pts = [[(round((x - lon) * 111320.0 * cosl, 3), round((y - lat) * 110540.0, 3)) for x, y, *_ in r]
                       for r in rings if len(r) >= 4]
                if pts:
                    out.append({"h": h, "outer": pts[:1], "inner": pts[1:]})
    return out


def missing_buildings(osm: List[dict], ms: List[dict], size_m: float) -> List[dict]:
    """Gli edifici di Microsoft che non ci sono già in OpenStreetMap: se il
    centro o metà degli angoli cade su un edificio OSM, è un doppione."""
    from PIL import ImageDraw
    half = size_m / 2 * 1.05
    px = 1.0 if size_m <= 1600 else 2.0                 # metri per pixel
    N = int(2 * half / px) + 1
    img = Image.new("1", (N, N), 0)
    d = ImageDraw.Draw(img)

    def to_px(pts):
        return [((x + half) / px, (half - y) / px) for x, y in pts]
    for b in osm:
        for r in b["outer"]:
            if len(r) >= 3:
                d.polygon(to_px(r), fill=1, outline=1)
    occ = np.asarray(img, bool)

    def taken(x, y):
        c, r = int((x + half) / px), int((half - y) / px)
        return 0 <= r < N and 0 <= c < N and bool(occ[r, c])
    out = []
    for b in ms:
        ring = b["outer"][0][:-1] if b["outer"] and len(b["outer"][0]) > 3 else []
        if not ring:
            continue
        cx = sum(x for x, _ in ring) / len(ring)
        cy = sum(y for _, y in ring) / len(ring)
        if abs(cx) > half or abs(cy) > half:
            continue
        if taken(cx, cy) or sum(taken(x, y) for x, y in ring) * 2 >= len(ring):
            continue
        out.append(b)
    return out


def terrain(place: str, size_km: float, nx: int, ny: int, center: str = "") -> Tuple[np.ndarray, str, List[str]]:
    """Quote (m) della zona attorno al luogo, con le note per l'utente."""
    if not (0.3 <= size_km <= 400):
        raise MapError("La zona va da 0,3 a 400 km di lato.")
    lat, lon, name = locate(place, center)
    el = elevation(lat, lon, size_km * 1000.0, nx, ny)
    lo, hi = float(el.min()), float(el.max())
    notes = [place_note(lat, lon, name, center), f"Quote da {lo:.0f} a {hi:.0f} m.", ATTR_TERRAIN]
    if hi - lo < 15:
        notes.append("La zona è quasi piatta: aumenta l'esagerazione o scegli una zona con colline o montagne.")
    return el, name, notes


def place_note(lat: float, lon: float, name: str, center: str = "") -> str:
    if (center or "").strip():
        return f"Zona scelta sulla mappa («{name}»), centro {lat:.5f}, {lon:.5f}."
    return f"Luogo: {name}."


def short_name(name: str) -> str:
    return name.split(",")[0].strip()[:28]
