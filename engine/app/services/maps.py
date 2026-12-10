"""Dati per le mappe (2026-12-10): luogo -> coordinate, quote del terreno,
strade e acqua. Usato dalla mappa in rilievo (FDM e CNC) e dalla mappa
della citta' (laser).

Servizi pubblici e gratuiti, chiamati solo quando l'utente genera una
mappa e solo con il luogo scritto e il riquadro da scaricare (niente dati
personali, User-Agent dell'app):
- Nominatim (OpenStreetMap) per trovare il luogo, al massimo 1 richiesta al
  secondo come chiede la loro policy;
- tessere «Terrarium» delle quote (Mapzen/AWS Open Data, pubbliche);
- Overpass API per strade, fiumi e laghi (dati © OpenStreetMap, ODbL:
  l'attribuzione va nelle note).
"""

from __future__ import annotations

import io
import math
import re
import threading
import time
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image

from .sites.base import USER_AGENT

NOMINATIM = "https://nominatim.openstreetmap.org/search"
TERRARIUM = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
OVERPASS = "https://overpass-api.de/api/interpreter"
OVERPASS_ALT = "https://overpass.kumi.systems/api/interpreter"
ATTRIBUTION = "Strade e acqua: © OpenStreetMap e collaboratori (licenza ODbL)."
ATTR_TERRAIN = "Luogo trovato con OpenStreetMap; quote del terreno da Mapzen/AWS Terrain Tiles."

_lock = threading.Lock()
_last_nominatim = [0.0]
_geo_cache: Dict[str, Tuple[float, float, str]] = {}
_tile_cache: Dict[Tuple[int, int, int], np.ndarray] = {}

Pt = Tuple[float, float]


def _client():
    import httpx
    return httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=30.0, follow_redirects=True)


class MapError(ValueError):
    pass


def geocode(place: str) -> Tuple[float, float, str]:
    """«Roma», «Monte Bianco», «Via Roma 1, Torino» o «45.07, 7.68»."""
    q = (place or "").strip()
    if not q:
        raise MapError("Scrivi il luogo (una città, una montagna, un indirizzo) o le coordinate.")
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*[,; ]\s*(-?\d+(?:\.\d+)?)\s*", q)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        if not (-85 <= lat <= 85 and -180 <= lon <= 180):
            raise MapError("Coordinate fuori dal mondo: scrivi latitudine, longitudine (es. 45.07, 7.68).")
        return lat, lon, f"{lat:.4f}, {lon:.4f}"
    key = q.lower()
    if key in _geo_cache:
        return _geo_cache[key]
    with _lock:
        wait = 1.1 - (time.time() - _last_nominatim[0])
        if wait > 0:
            time.sleep(wait)
        _last_nominatim[0] = time.time()
        try:
            with _client() as c:
                r = c.get(NOMINATIM, params={"q": q, "format": "json", "limit": 1})
        except Exception:
            raise MapError("Non riesco a cercare il luogo: controlla la connessione a internet.") from None
    if r.status_code != 200:
        raise MapError("La ricerca del luogo non risponde, riprova fra un minuto.")
    js = r.json()
    if not js:
        raise MapError(f"Non trovo «{q}»: prova a scriverlo in un altro modo (es. «Torino, Italia»).")
    res = float(js[0]["lat"]), float(js[0]["lon"]), str(js[0].get("display_name", q))
    _geo_cache[key] = res
    return res


# ------------------------------------------------------------ quote


def _tile(z: int, x: int, y: int) -> np.ndarray:
    k = (z, x, y)
    if k not in _tile_cache:
        try:
            with _client() as c:
                r = c.get(TERRARIUM.format(z=z, x=x, y=y))
        except Exception:
            raise MapError("Non riesco a scaricare le quote del terreno: controlla la connessione.") from None
        if r.status_code != 200:
            raise MapError("Il server delle quote del terreno non risponde, riprova fra poco.")
        a = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), np.float32)
        _tile_cache[k] = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
        if len(_tile_cache) > 200:
            _tile_cache.pop(next(iter(_tile_cache)))
    return _tile_cache[k]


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


def features(lat: float, lon: float, size_m: float, small_roads: bool = True
             ) -> Tuple[List[Tuple[str, List[Pt]]], List[List[Pt]], List[Tuple[float, List[Pt]]]]:
    """(strade [(tipo, punti in m)], laghi/mare [poligoni in m], fiumi [(larghezza, punti)]),
    con l'origine nel luogo e y verso nord."""
    half = size_m / 2 * 1.05
    dlat = half / 110540.0
    dlon = half / (111320.0 * math.cos(math.radians(lat)))
    s, w, n, e = lat - dlat, lon - dlon, lat + dlat, lon + dlon
    hw = '"highway"' if small_roads else '"highway"~"motorway|trunk|primary|secondary|tertiary|residential|unclassified|living_street|pedestrian"'
    q = (f'[out:json][timeout:40];(way[{hw}]({s},{w},{n},{e});'
         f'way["natural"="water"]({s},{w},{n},{e});way["waterway"~"river|canal"]({s},{w},{n},{e}););'
         'out geom;')
    data, status = None, 0
    for url in (OVERPASS, OVERPASS_ALT):
        try:
            with _client() as c:
                r = c.post(url, data={"data": q}, timeout=60.0)
            status = r.status_code
            if status == 200:
                data = r.json()              # a volte un server occupato risponde 200 con una pagina HTML
                break
        except Exception:
            pass
        time.sleep(2.0)
    if data is None:
        if status in (400, 413):
            raise MapError("Il server delle strade ha rifiutato la richiesta: prova una zona più piccola.")
        if status == 0:
            raise MapError("Non riesco a scaricare le strade: controlla la connessione.")
        raise MapError("Il server delle strade è occupato: riprova fra un minuto.")
    cosl = math.cos(math.radians(lat))

    def xy(g):
        return [((pt["lon"] - lon) * 111320.0 * cosl, (pt["lat"] - lat) * 110540.0) for pt in g]

    roads, water, rivers = [], [], []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        if el["type"] == "way" and "geometry" in el:
            pts = xy(el["geometry"])
            if "highway" in tags:
                kind = tags["highway"].replace("_link", "")
                if kind in ROAD_W:
                    roads.append((kind, pts))
            elif tags.get("natural") == "water" and len(pts) > 3:
                water.append(pts)
            elif tags.get("waterway") in ("river", "canal"):
                rivers.append((3.0 if tags["waterway"] == "river" else 1.5, pts))
    return roads, water, rivers


def terrain(place: str, size_km: float, nx: int, ny: int) -> Tuple[np.ndarray, str, List[str]]:
    """Quote (m) della zona attorno al luogo, con le note per l'utente."""
    if not (0.3 <= size_km <= 400):
        raise MapError("La zona va da 0,3 a 400 km di lato.")
    lat, lon, name = geocode(place)
    el = elevation(lat, lon, size_km * 1000.0, nx, ny)
    lo, hi = float(el.min()), float(el.max())
    notes = [f"Luogo: {name}.", f"Quote da {lo:.0f} a {hi:.0f} m.", ATTR_TERRAIN]
    if hi - lo < 15:
        notes.append("La zona è quasi piatta: aumenta l'esagerazione o scegli una zona con colline o montagne.")
    return el, name, notes


def short_name(name: str) -> str:
    return name.split(",")[0].strip()[:28]
