"""Generatori del 2026-12-10: ingranaggi, orologio, dado, campionario,
decorazioni, Gridfinity, scatola per l'elettronica, paralume, snodato,
mappe (FDM, laser, CNC). Le mappe usano dati finti: niente rete nei test."""

from __future__ import annotations

import math

import numpy as np
import pytest
import trimesh

from app.services import maps
from app.services.fdm import gears as G
from app.services.fdm import signs3d as S


@pytest.fixture
def no_network(monkeypatch):
    """Luogo, quote e strade finte: una collina gaussiana e una griglia di vie."""
    monkeypatch.setattr(maps, "geocode", lambda place: (45.0, 7.0, "Collina di prova"))

    def elev(lat, lon, size_m, nx, ny):
        yy, xx = np.mgrid[0:ny, 0:nx]
        return (200 + 800 * np.exp(-(((xx - nx / 2) / (nx / 4)) ** 2 + ((yy - ny / 2) / (ny / 4)) ** 2))).astype(np.float32)
    monkeypatch.setattr(maps, "elevation", elev)

    def feats(lat, lon, size_m, small_roads=True):
        h = size_m / 2
        roads = [("residential", [(-h, y), (h, y)]) for y in np.linspace(-h, h, 9)]
        roads += [("primary", [(x, -h), (x, h)]) for x in np.linspace(-h, h, 5)]
        water = [[(-h * 0.3, -h * 0.3), (h * 0.1, -h * 0.3), (h * 0.1, 0), (-h * 0.3, 0)]]
        rivers = [(3.0, [(-h, -h * 0.6), (h, -h * 0.5)])]
        return roads, water, rivers
    monkeypatch.setattr(maps, "features", feats)

    def blds(lat, lon, size_m):
        h = size_m / 2
        out = []
        for i, x in enumerate(np.linspace(-h * 0.8, h * 0.6, 8)):
            for y in np.linspace(-h * 0.8, h * 0.6, 8):
                w = 25.0
                out.append({"h": 6.0 + i * 3, "outer": [[(x, y), (x + w, y), (x + w, y + w), (x, y + w), (x, y)]],
                            "inner": []})
        out.append({"h": 9.0, "outer": [[(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]], "inner": []})  # 1 m2: baracca, non si mette
        return out, 10
    monkeypatch.setattr(maps, "buildings", blds)
    ms = [{"h": -1.0, "outer": [[(300, 300), (320, 300), (320, 320), (300, 320), (300, 300)]], "inner": []},
          {"h": 7.0, "outer": [[(-475, -475), (-460, -475), (-460, -460), (-475, -460), (-475, -475)]], "inner": []}]  # doppione
    monkeypatch.setattr(maps, "ms_buildings", lambda lat, lon, size_m: ms)


def _solid(m):
    return [trimesh.Trimesh(*pt.mesh, process=True) for pt in m.parts]


# ------------------------------------------------------------ ingranaggi


def test_ingranaggi_si_toccano_senza_compenetrarsi():
    """Alla distanza giusta i denti si sfiorano (gioco piccolo) ma non si sovrappongono."""
    import manifold3d as mf
    z1, z2, m = 12, 24, 2.0
    d = G.center_distance(z1, z2, m)
    assert d == pytest.approx(m * (z1 + z2) / 2)
    a = mf.CrossSection([G.gear_outline(z1, m)])
    b = mf.CrossSection([G.gear_outline(z2, m)]).rotate(180 + 180 / z2).translate((d, 0))
    assert (a ^ b).area() < 0.5                       # nessuna compenetrazione
    near = mf.CrossSection([G.gear_outline(z2, m, backlash=0.0)]).offset(0.4, mf.JoinType.Round)
    assert (a ^ near.rotate(180 + 180 / z2).translate((d, 0))).area() > 0.5   # ma sono vicini


def test_ingranaggi_fdm_base_e_cremagliera():
    m = S.build("ingranaggi", {"what": "base"}, preview=True)
    assert len(m.parts) == 3 and all(t.is_watertight for t in _solid(m))
    assert any("Distanza fra i centri" in n for n in m.notes)
    m = S.build("ingranaggi", {"what": "cremagliera"}, preview=True)
    assert len(m.parts) == 2


# ------------------------------------------------------------ oggetti FDM


@pytest.mark.parametrize("kind,params", [
    ("orologio", {"size": 150}), ("dado", {}), ("dado", {"kind": "scritte"}),
    ("decorazione", {"shape": "fiocco"}), ("decorazione", {"shape": "pallina", "text": "Ada"}),
    ("gridfinity", {}), ("gridfinity", {"nx": 2, "ny": 2, "units": 3, "cols": 2, "scoop": "si", "magnets": "si"}),
    ("elettronica", {}), ("elettronica", {"board": "esp32", "port_right": "cavo", "lid_vents": "si"}),
    ("elettronica", {"board": "mia", "pcb_w": 50, "pcb_d": 30}),
    ("paralume", {}), ("paralume", {"pattern": "cuori", "holder": "led"}),
    ("snodato", {}), ("snodato", {"source": "drago", "segments": 10}),
])
def test_idee_fdm_nuove_chiuse(kind, params):
    m = S.build(kind, params, preview=True)
    assert m.parts and all(t.is_watertight for t in _solid(m)), kind
    assert m.notes


@pytest.mark.parametrize("sides", ["4", "8", "10", "12", "20"])
@pytest.mark.parametrize("kind", ["numeri", "immagini", "scritte"])
def test_dadi_con_tante_facce(sides, kind):
    """Ogni dado chiuso, appoggiato su una faccia (z da 0) e alto quanto la misura
    (il d4 un po' meno: la punta e' arrotondata)."""
    m = S.build("dado", {"sides": sides, "kind": kind, "size": 24}, preview=True)
    body, marks = _solid(m)
    assert body.is_watertight and marks.is_watertight and marks.volume > 20
    assert abs(body.bounds[0][2]) < 1e-6
    assert 19 < body.bounds[1][2] <= 24.01


def test_dadi_numeri_opposti_e_d6_uguale_a_prima():
    from app.services.fdm import makers3d as M
    for n in (6, 8, 10, 12, 20):
        faces = M._die_faces(M._die_vertices(n))
        assert len(faces) == n
        nums = M._die_numbers(faces)
        assert sorted(nums) == list(range(1, n + 1))
        for i, f in enumerate(faces):
            j = next(j for j, g in enumerate(faces) if np.dot(g[0], f[0]) < -0.9999)
            assert nums[i] + nums[j] == n + 1
    m = S.build("dado", {"size": 20}, preview=False)      # 6 facce coi puntini: come prima
    assert [round(t.volume, 1) for t in _solid(m)] == [7505.2, 212.4]


def test_dado_immagine_mia_serve_il_file():
    with pytest.raises(ValueError, match="Faccia 3: carica"):
        S.build("dado", {"sides": "8", "kind": "immagini", "icon3": "mia"}, preview=True)


def test_quadrante_polso_sottile_con_foro_e_data():
    """Disco da 28,5 x 0,6 mm; indici a filo nell'ultimo strato; foro e finestra della data passanti."""
    from app.services.fdm.parametric3d import _to_mf
    m = S.build("polso", {"date": "3", "top": "MAKER"}, preview=False)
    dial, ind = _solid(m)
    assert dial.is_watertight and ind.is_watertight
    assert dial.extents[0] == pytest.approx(28.5, abs=0.1) and dial.extents[2] == pytest.approx(0.6, abs=0.01)
    assert ind.bounds[0][2] == pytest.approx(0.4, abs=0.01) and ind.bounds[1][2] == pytest.approx(0.6, abs=0.01)
    # indici e quadrante non si compenetrano: nell'ultimo strato si completano
    sec = _to_mf(m.parts[0].mesh).slice(0.5)
    assert (sec ^ _to_mf(m.parts[1].mesh).slice(0.5)).area() < 0.05
    low = _to_mf(m.parts[0].mesh).slice(0.2)
    disc = math.pi * 14.25 ** 2
    hole = math.pi * 1.25 ** 2
    assert disc - low.area() == pytest.approx(hole + 2.6 * 2.2, rel=0.1)
    # a ore 3 c'è la finestra e non l'indice
    import manifold3d as mf
    box = mf.CrossSection.square((2.6, 2.2)).translate((10.8 - 1.3, -1.1))
    assert (low ^ box).area() < 0.2
    assert (_to_mf(m.parts[1].mesh).slice(0.5) ^ box).area() < 0.01
    # incisi: un pezzo solo, con gli indici scavati
    m = S.build("polso", {"marks": "incisi", "thickness": "0.8"}, preview=True)
    assert len(m.parts) == 1 and _solid(m)[0].extents[2] == pytest.approx(0.8, abs=0.01)


def _logo_b64():
    import base64
    import io

    from PIL import Image, ImageDraw
    im = Image.new("L", (120, 120), 255)
    ImageDraw.Draw(im).polygon([(60, 5), (115, 60), (60, 115), (5, 60)], fill=0)
    b = io.BytesIO()
    im.save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


@pytest.mark.parametrize("decor", ["raggi", "cerchi", "onde", "quadretti", "righe", "immagine"])
def test_quadrante_polso_sfondi(decor):
    """Ogni sfondo scava l'ultimo strato (meno volume del liscio) e resta chiuso;
    nel colore degli indici passa al secondo pezzo."""
    extra = {"decor_img": _logo_b64()} if decor == "immagine" else {}
    plain = _solid(S.build("polso", {}, preview=True))
    m = S.build("polso", {"decor": decor, **extra}, preview=True)
    t = _solid(m)
    assert all(x.is_watertight for x in t)
    assert t[0].volume < plain[0].volume - 1.0
    assert t[1].volume == pytest.approx(plain[1].volume, rel=0.02)
    m = S.build("polso", {"decor": decor, "decor_color": "colore", **extra}, preview=True)
    assert _solid(m)[1].volume > plain[1].volume + 1.0


def test_sfondo_lontano_da_indici_e_foro():
    from app.services.fdm import makers3d as MK
    from app.services.fdm.signs3d import Canvas, dilate
    cv = Canvas(30, 30, 0.05, margin=2)
    p = {"size": 28.5, "style": "bastoncini", "face": "pieno", "hole": 2.5, "date": "3", "date_r": 10.8,
         "decor": "raggi"}
    body, marks, holes, _ = MK.watch_parts(cv, p)
    lines, img = MK.watch_decor(cv, 28.5, p, body, marks, holes, step=1.3, gap=0.5, edge=0.6)
    assert lines and not img.any()
    ink = MK.draw_paths(cv, lines, 0.1)
    assert not (ink & dilate(marks, 0.4, cv.cell)).any()
    assert not (ink & dilate(holes, 0.6, cv.cell)).any()
    assert not (ink & ~body).any()


def test_quadrante_polso_laser():
    from app.main import MACHINES
    from app.services.laser import ideas as LI
    md = MACHINES["mecpow_x5pro"].model_dump()
    prog = LI.build("polso", {"decor": "onde", "date": "3"}, md, "alluminio_anod")
    labels = [getattr(o, "label", "") for o in prog.ops]
    assert labels == ["incisione", "motivo dello sfondo"]              # metallo: niente taglio
    x0, y0, x1, y1 = prog.bounds()
    assert x1 - x0 < 28.5 and y1 - y0 < 28.5
    prog = LI.build("polso", {"decor": "immagine", "decor_img": _logo_b64()}, md, "cartoncino")
    labels = [getattr(o, "label", "") for o in prog.ops]
    assert labels == ["incisione", "taglio"]
    x0, y0, x1, y1 = prog.bounds()
    assert x1 - x0 == pytest.approx(28.5, abs=0.4)


def test_quadrante_polso_cnc_fresa_grande_e_piccola():
    from app.services.cnc import ideas as CI
    from test_cnc_cam import MAKERA
    r = CI.build("polso", {"decor": "raggi", "date": "3"}, MAKERA, "alluminio", 3.175)
    assert [s["tool"] for s in r["steps"]] == ["v", "flat"]
    assert any("crocetta" in n for n in r["notes"]) and any("contorno" in n for n in r["notes"])
    assert any("motivo dello sfondo" in w for w in r["steps"][0]["what"])
    r = CI.build("polso", {"decor": "quadretti", "date": "3"}, MAKERA, "alluminio", 0.8)
    assert not any("crocetta" in n for n in r["notes"])
    assert any("angoli tondi" in n for n in r["notes"])
    assert all(s["stock"][0] < 45 for s in r["steps"])


def test_campionario_ha_cinque_gradini():
    m = S.build("campionario", {}, preview=True)
    v = m.parts[0].mesh[0]
    zs = np.unique(np.round(v[:, 2], 2))
    for z in (0.4, 0.8, 1.2, 1.6, 2.0):
        assert any(abs(zz - z) < 0.05 for zz in zs)


def test_gridfinity_misure_dello_standard():
    m = S.build("gridfinity", {"nx": 2, "ny": 1, "units": 6}, preview=False)
    t = _solid(m)[0]
    w, d, h = t.extents
    assert w == pytest.approx(83.5, abs=0.05) and d == pytest.approx(41.5, abs=0.05)
    assert h == pytest.approx(42.0, abs=0.05)
    # base divisa in pezzi che stanno sul piatto
    m = S.build("gridfinity", {"what": "base", "bx": 7, "by": 3, "bed": 220}, preview=True)
    assert len(m.parts) == 2
    for tm in _solid(m):
        assert max(tm.extents[:2]) <= 220


def test_scatola_elettronica_colonnine_ai_fori_dell_arduino():
    from app.services.fdm import workshop3d as WS
    m = S.build("elettronica", {"board": "uno", "port_left": "nessuna", "vents": "no"}, preview=True)
    import manifold3d as mf
    from app.services.fdm.parametric3d import _to_mf
    sec = _to_mf(m.parts[0].mesh).slice(5.0)          # sezione a 5 mm: colonnine e pareti
    bw, bd, holes = WS.BOARDS["uno"]

    def filled(x, y):
        return (sec ^ mf.CrossSection.square((0.2, 0.2), True).translate((x, y))).area() > 0.03

    for hx, hy in holes:
        x, y = -bw / 2 + hx, -bd / 2 + hy
        # dentro al foro della colonnina c'e' vuoto, appena fuori c'e' plastica
        assert not filled(x, y)
        assert filled(x + 2.2, y)


def test_paralume_portalampada_troppo_largo():
    with pytest.raises(ValueError, match="troppo stretta"):
        S.build("paralume", {"diameter": 60, "top": 40, "holder": "e27"}, preview=True)


def test_snodato_pezzi_separati_dal_gioco():
    """Ogni segmento e' un pezzo a se', a distanza >= ~0,4 mm dagli altri."""
    from scipy import ndimage as ndi
    m = S.build("snodato", {"segments": 6, "eye": "no"}, preview=False)
    view = m.view >= 0
    lab, n = ndi.label(view)
    assert n == 6
    cell = 0.15
    for k in range(1, n + 1):
        grown = ndi.binary_dilation(lab == k, iterations=int(0.3 / cell))
        others = (lab > 0) & (lab != k)
        assert not (grown & others).any()


# ------------------------------------------------------------ mappe


def test_mappa_fdm_dai_dati_finti(no_network):
    m = S.build("mappa", {"width": 80, "exag": 2, "base": 3}, preview=True)
    t = _solid(m)[0]
    assert t.is_watertight
    assert t.extents[0] == pytest.approx(80, abs=0.5)
    assert 3.0 < t.extents[2] <= 3 + 30 + 0.01
    assert any("Collina di prova" in n for n in m.notes)
    m = S.build("mappa", {"width": 80, "shape": "tondo"}, preview=True)
    assert _solid(m)[0].is_watertight


def test_mappa_fdm_con_strade_ed_edifici(no_network):
    """Terreno, edifici, strade e acqua: un pezzo per colore, tutti chiusi e
    dentro il lato scelto; la vista dall'alto e' un'immagine ombreggiata
    (prima, disegnando i triangoli, veniva a righe)."""
    from PIL import Image
    import io
    for shape in ("quadrato", "tondo"):
        m = S.build("mappa", {"width": 100, "size_km": 1.2, "layers": "edifici", "shape": shape},
                    preview=True)
        assert [pt.name for pt in m.parts][1:] == ["Edifici", "Strade", "Acqua"]
        assert [pt.color for pt in m.parts] == [0, 1, 2, 3]
        sol = _solid(m)
        assert all(t.is_watertight for t in sol)
        for t in sol:
            assert t.bounds[0][0] >= -50.01 and t.bounds[1][0] <= 50.01
        assert sol[1].bounds[1][2] > sol[0].bounds[1][2] - 25       # gli edifici stanno sul terreno
        assert any("1 baracche e box" in n for n in m.notes)
        assert any("Edifici da Microsoft dove OpenStreetMap non li ha: 1," in n for n in m.notes)
        assert maps.ATTR_MS in m.notes
        assert any("OpenStreetMap" in n for n in m.notes)
        img = Image.open(io.BytesIO(S.view_png(m)))
        assert img.size == (640, 640)
    m = S.build("mappa", {"width": 100, "size_km": 5, "layers": "strade"}, preview=True)
    assert [pt.name for pt in m.parts][1:] == ["Strade", "Acqua"]
    with pytest.raises(ValueError, match="3 km"):
        S.build("mappa", {"width": 100, "size_km": 5, "layers": "edifici"}, preview=True)


def test_mappa_server_osm_e_copia_su_disco(monkeypatch):
    """Un server che blocca per sempre o risponde con una pagina HTML viene
    saltato; la risposta buona resta su disco e la volta dopo non si va in
    rete (2026-12-13: overpass-api.de aveva bloccato il PC di sviluppo)."""
    import httpx
    calls = []

    class R:
        def __init__(self, code, text):
            self.status_code, self.text = code, text

        def json(self):
            import json
            return json.loads(self.text)

    answers = {
        maps.OVERPASS_SERVERS[0]: R(429, '{"error": "Your queries are permanently banned from overpass-api.de."}'),
        maps.OVERPASS_SERVERS[1]: R(200, "<html>runtime error</html>"),
        maps.OVERPASS_SERVERS[2]: R(200, '{"remark": "runtime error: open64", "elements": []}'),
        maps.OVERPASS_SERVERS[3]: R(200, '{"elements": [{"type": "way", "id": 1}]}'),
    }

    class C:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, data=None, timeout=None):
            calls.append(url)
            return answers[url]
    monkeypatch.setattr(maps, "_client", lambda: C())
    maps.reset_servers()
    assert maps.overpass("query A")["elements"] == [{"type": "way", "id": 1}]
    assert calls == maps.OVERPASS_SERVERS
    calls.clear()
    assert maps.overpass("query A")["elements"][0]["id"] == 1                   # dalla copia
    assert calls == []
    maps.reset_servers()
    maps.overpass("query B")
    assert maps.OVERPASS_SERVERS[0] not in calls                                # il blocco si ricorda
    maps.reset_servers()

    class Off(C):
        def post(self, url, data=None, timeout=None):
            raise httpx.ConnectError("no")
    monkeypatch.setattr(maps, "_client", lambda: Off())
    with pytest.raises(maps.MapError, match="connessione"):
        maps.overpass("query C")
    maps.reset_servers()


def test_mappa_altezza_edifici_e_contorni():
    assert maps.building_height({"building": "yes", "height": "12,5 m"}) == (12.5, True)
    assert maps.building_height({"building": "yes", "building:levels": "3"}) == (pytest.approx(10.6), True)
    assert maps.building_height({"building": "church"}) == (16.0, False)
    assert maps.building_height({"building": "yes", "height": "abc"}) == (maps.DEFAULT_BUILDING_H, False)
    a, b = [(0, 0), (1, 0), (1, 1)], [(1, 1), (0, 1), (0, 0)]
    assert len(maps._rings([a, b])) == 1
    assert maps._rings([a]) == []


def test_mappa_case_piccole_allargate_baracche_fuori():
    import numpy as np
    from app.services.fdm.workshop3d import _buildings
    T = np.full((50, 50), 3.0)
    sq = lambda x, y, s: [(x, y), (x + s, y), (x + s, y + s), (x, y + s), (x, y)]
    blds = [{"h": 9.0, "outer": [sq(-200, -200, 30)], "inner": []},   # palazzo: resta com'e'
            {"h": 6.0, "outer": [sq(0, 0, 6)], "inner": []},          # casetta 36 m2: allargata
            {"h": 3.0, "outer": [sq(200, 200, 3)], "inner": []}]       # box 9 m2: fuori
    solid, skipped, enlarged = _buildings(T, 1.0, 50.0, blds, 0.08, 2.0)
    assert (skipped, enlarged) == (1, 1)
    assert solid is not None and len(solid.decompose()) == 2


def test_mappa_solo_openstreetmap(no_network):
    m = S.build("mappa", {"width": 100, "size_km": 1.2, "layers": "edifici", "b_source": "osm"}, preview=True)
    assert not any("Microsoft" in n for n in m.notes)


def test_mappa_edifici_microsoft_doppioni_e_quadkey():
    sq = lambda x, y, s: [(x, y), (x + s, y), (x + s, y + s), (x, y + s), (x, y)]
    osm = [{"h": 9.0, "outer": [sq(0, 0, 40)], "inner": []}]
    ms = [{"h": 8.0, "outer": [sq(5, 5, 30)], "inner": []},          # stessa casa: doppione
          {"h": -1.0, "outer": [sq(100, 100, 12)], "inner": []},     # manca in OSM: si aggiunge
          {"h": 6.0, "outer": [sq(900, 900, 10)], "inner": []}]      # fuori dalla zona
    assert maps.missing_buildings(osm, ms, 1000) == [ms[1]]
    assert maps._quadkey(42.2901533, 14.1342334) == "120232302"


def test_mappa_cnc_e_laser_dai_dati_finti(no_network):
    from app.main import MACHINES
    from app.services.cnc import ideas as CI
    from app.services.laser import ideas as LI
    from test_cnc_cam import MAKERA
    r = CI.build("mappa", {"width": 100, "depth": 6, "thickness": 12}, MAKERA, "compensato", 3.175)
    assert r["steps"] and any(s["tool"] == "flat" for s in r["steps"])
    md = MACHINES["mecpow_x5pro"].model_dump()
    for shape in ("tondo", "cuore", "quadrato"):
        prog = LI.build("mappa_citta", {"size": 120, "shape": shape, "title": "Casa"}, md, "compensato_3")
        labels = [getattr(o, "label", "") for o in prog.ops]
        assert "incisione" in labels and "taglio" in labels


def test_mappa_luogo_vuoto_e_coordinate():
    with pytest.raises(maps.MapError):
        maps.geocode("  ")
    assert maps.geocode("45.07, 7.68")[:2] == (45.07, 7.68)
    with pytest.raises(maps.MapError, match="fuori dal mondo"):
        maps.geocode("95, 7")


# ------------------------------------------------------------ laser e CNC


@pytest.mark.parametrize("kind,params", [
    ("ingranaggi", {}), ("ingranaggi", {"what": "base"}), ("ingranaggi", {"what": "cremagliera"}),
    ("orologio", {"size": 150, "style": "romani"}), ("decorazione", {"shape": "fiocco"}),
    ("puzzle_nome", {"text": "Ada"}), ("scatola_cerniera", {"width": 80, "depth": 60, "height": 40}),
])
def test_idee_laser_nuove(kind, params):
    from app.main import MACHINES
    from app.services.laser import ideas as LI
    from app.services.laser import raster as R
    md = MACHINES["mecpow_x5pro"].model_dump()
    prog = LI.build(kind, params, md, "compensato_3")
    x0, y0, x1, y1 = prog.bounds()
    assert x1 > x0 and y1 > y0
    gcode, mins = R.program_gcode(prog, md)
    assert mins > 0 and "M5" in gcode


def test_scatola_cerniera_tagli_prima_dei_contorni():
    from app.main import MACHINES
    from app.services.laser import ideas as LI
    md = MACHINES["mecpow_x5pro"].model_dump()
    prog = LI.build("scatola_cerniera", {"width": 80, "depth": 60, "height": 40}, md, "compensato_3")
    labels = [getattr(o, "label", "") for o in prog.ops]
    assert labels.index("cerniera") < labels.index("taglio")


def test_cnc_ingranaggi_modulo_troppo_piccolo_per_la_fresa():
    from app.services.cnc import ideas as CI
    from test_cnc_cam import MAKERA
    with pytest.raises(ValueError, match="troppo stretto"):
        CI.build("ingranaggi", {"module": 2}, MAKERA, "compensato", 3.175)


def test_cnc_intarsio_tassello_entra_nella_tasca():
    from app.services.cnc import ideas as CI
    ctx = CI.Ctx({"bed": {"x": 400, "y": 400}}, 3.175, 60)
    p = CI.parse("intarsio", {"shape": "stella", "size": 70})
    base, plug = CI.build_intarsio(p, ctx)
    pocket = base.ops[0].mask
    assert plug.part.sum() < pocket.sum()
    assert not (plug.part & ~pocket).any()           # il tassello sta tutto dentro la tasca
    with pytest.raises(ValueError, match="più spesso della tasca"):
        CI.build_intarsio(CI.parse("intarsio", {"depth": 6, "insert_th": 6}), ctx)


def test_cnc_orologio_foro_del_perno():
    from app.services.cnc import ideas as CI
    from test_cnc_cam import MAKERA
    r = CI.build("orologio", {"size": 150, "style": "tacche"}, MAKERA, "compensato", 3.175)
    assert [s["tool"] for s in r["steps"]][0] == "v"
    assert math.isclose(r["thickness"], 6.0)


@pytest.mark.parametrize("shape,seed", [("pallina", 1), ("stella", 1), ("albero", 1), ("cuore", 1),
                                        ("fiocco", 1), ("fiocco", 7), ("fiocco", 42)])
def test_decorazione_un_pezzo_solo(shape, seed):
    """L'occhiello tocca la forma: nel cuore e nel fiocco restava staccato
    (cadeva nel vuoto fra due punte, 2026-12-11)."""
    from scipy import ndimage

    from app.services.fdm import makers3d as MK
    for size in (40, 70, 140):
        cv = S.Canvas(size + 18, size + 18, 0.2)
        body = MK.ornament_shape(cv, shape, size, seed)
        ring, hole = MK.ornament_hole(cv, body)
        full = (body | ring) & ~hole
        assert ndimage.label(full)[1] == 1
        assert not (full[0].any() or full[-1].any() or full[:, 0].any() or full[:, -1].any())


@pytest.mark.parametrize("shape", ["pallina", "stella", "albero", "cuore"])
def test_decorazione_nome_tutto_dentro(shape):
    """Il nome (o il disegno) sta tutto dentro la forma, senza lettere
    tagliate dal bordo: prima nel cuore, nella stella e nell'alberello
    usciva (2026-12-13). Se proprio non entra, un errore chiaro."""
    from app.services.fdm import makers3d as MK
    for size, content, extra in ((50, "nome", {"text": "Giulia"}), (50, "nome", {"text": "Alessandro"}),
                                 (90, "nome", {"text": "Giulia"}), (60, "immagine", {})):
        cv = S.Canvas(size + 18, size + 18, 0.2)
        body = MK.ornament_shape(cv, shape, size)
        ring, hole = MK.ornament_hole(cv, body)
        body = (body | ring) & ~hole
        inside = MK.erode(body, 1.5, cv.cell)
        drawn = []
        p = {"shape": shape, "content": content, "face": "arrotondato", **extra}
        img = (lambda q, k: __import__("base64").b64decode(_logo_b64())) if content == "immagine" else None
        real_text, real_img = S.Canvas.text, MK.image_in_box

        def rec(f):
            def g(*a, **k):
                m = f(*a, **k)
                drawn.append(m)
                return m
            return g
        S.Canvas.text, MK.image_in_box = rec(real_text), rec(real_img)
        try:
            ink = MK.ornament_ink(cv, p, body, size, img_bytes=img)
        finally:
            S.Canvas.text, MK.image_in_box = real_text, real_img
        assert ink.sum() > 0
        assert not (drawn[-1] & ~inside).any(), (shape, size, content)
        assert (ink == drawn[-1]).all()
    cv = S.Canvas(58, 58, 0.2)
    body = MK.ornament_shape(cv, shape, 40)
    with pytest.raises(ValueError, match="non entra"):
        MK.ornament_ink(cv, {"shape": shape, "text": "Massimiliano Bartolomeo", "face": "arrotondato"},
                        body, 40)


def test_decorazione_a_testa_in_giu():
    """A testa in giu' il nome sta nei primi strati (a filo, a specchio);
    di serie sta sopra, in rilievo. Anche con un disegno al posto del nome."""
    m = S.build("decorazione", {"shape": "pallina", "text": "Ada"}, preview=True)
    t = _solid(m)
    assert t[1].bounds[0][2] == pytest.approx(3.0, abs=0.01)
    m = S.build("decorazione", {"shape": "pallina", "text": "Ada", "side": "giu"}, preview=True)
    t = _solid(m)
    assert all(x.is_watertight for x in t)
    assert t[1].bounds[1][2] == pytest.approx(0.6, abs=0.01)
    assert t[0].extents[2] == pytest.approx(3.0, abs=0.01)
    m = S.build("decorazione", {"shape": "cuore", "content": "immagine", "image": _logo_b64(),
                                "side": "giu"}, preview=True)
    assert _solid(m)[1].volume > 10
    with pytest.raises(ValueError):
        S.build("decorazione", {"shape": "stella", "content": "immagine"}, preview=True)


def test_decorazione_laser_con_disegno():
    from app.main import MACHINES
    from app.services.laser import ideas as LI
    md = MACHINES["mecpow_x5pro"].model_dump()
    prog = LI.build("decorazione", {"shape": "cuore", "content": "immagine", "image": _logo_b64()},
                    md, "compensato_3")
    assert [getattr(o, "label", "") for o in prog.ops] == ["incisione", "taglio"]


def test_decorazione_cnc():
    """CNC: nome con la V e ritaglio; con la fresa grande gli spazi stretti
    del fiocco restano pieni (avviso); foro del nastrino da 4 mm tagliato."""
    from app.services.cnc import ideas as CI
    from test_cnc_cam import MAKERA
    r = CI.build("decorazione", {"shape": "stella", "text": "Ada", "border": "si"}, MAKERA, "compensato", 3.175)
    assert [s["tool"] for s in r["steps"]] == ["v", "flat"]
    assert not any("crocetta" in n for n in r["notes"])
    r = CI.build("decorazione", {"shape": "fiocco"}, MAKERA, "compensato", 3.175)
    assert any("non entra negli spazi" in n for n in r["notes"])
    r = CI.build("decorazione", {"shape": "fiocco", "size": 150}, MAKERA, "compensato", 6.0)
    assert any("crocetta" in n for n in r["notes"])


# ------------------------------------------------------------ scelta della zona sulla mappa (2026-12-30)


def test_mappa_usa_il_centro_scelto(no_network, monkeypatch):
    """Con la zona scelta sulla mappa valgono quelle coordinate, non il luogo scritto."""
    seen = []
    elev = maps.elevation
    monkeypatch.setattr(maps, "elevation", lambda lat, lon, *a: seen.append((lat, lon)) or elev(lat, lon, *a))
    monkeypatch.setattr(maps, "geocode", lambda place: pytest.fail("il luogo non va cercato di nuovo"))
    m = S.build("mappa", {"width": 80, "place": "Isola d'Elba", "center": "42.77, 10.25"}, preview=True)
    assert seen == [(42.77, 10.25)]
    assert any("Zona scelta sulla mappa («Isola d'Elba»)" in n for n in m.notes)
    from app.services.cnc import ideas as C
    from app.services.laser import ideas as L
    for kinds, k in ((C.KINDS, "mappa"), (L.KINDS, "mappa_citta"), (S.KINDS, "mappa")):
        f = [x for x in kinds[k]["fields"] if x["key"] == "center"]
        assert f and f[0]["hidden"] and f[0]["default"] == ""          # i lavori salvati prima valgono ancora


def test_mappa_centro_sbagliato():
    with pytest.raises(maps.MapError, match="centro della zona"):
        maps.locate("Roma", "boh")
    with pytest.raises(maps.MapError, match="fuori dal mondo"):
        maps.locate("Roma", "99, 7")
    assert maps.locate("", "45.5, -7.25") == (45.5, -7.25, "45.5000, -7.2500")


def test_mappa_tessere(monkeypatch):
    import io

    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), (200, 200, 200)).save(buf, "PNG")
    calls, up = [], [True]

    class C:
        def get(self, url, **kw):
            calls.append(url)
            if not up[0]:
                raise OSError("niente rete")
            return type("R", (), {"status_code": 200, "content": buf.getvalue()})()
    monkeypatch.setattr(maps, "_tiles_client", lambda: C())
    ramp = np.tile(np.arange(256, dtype=np.float32) * 40, (256, 1))
    monkeypatch.setattr(maps, "_tile", lambda z, x, y: ramp)
    assert maps.map_tile(12, 5, 6) == buf.getvalue()
    up[0] = False
    assert maps.map_tile(12, 5, 6) == buf.getvalue() and len(calls) == 1      # dalla copia sul disco
    up[0] = True
    for z in (12, 16):
        a = np.asarray(Image.open(io.BytesIO(maps.map_tile(z, 5, 6, relief=True))))
        assert a.shape == (256, 256, 3)
        assert not np.array_equal(a, np.full_like(a, 200))                     # le ombre ci sono
    up[0] = False
    with pytest.raises(maps.MapError, match="connessione"):
        maps.map_tile(12, 9, 9)
    for bad in ((12, -1, 0), (12, 4096, 0), (25, 0, 0)):
        with pytest.raises(maps.MapError, match="inesistente"):
            maps.map_tile(*bad)
