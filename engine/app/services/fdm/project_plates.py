"""Progetto con più piatti su più stampanti (2027-01-01). Codice originale.

Richiesta dell'utente: un progetto caricato si stampa su più macchine,
anche diverse (un piatto sulla U1, uno sulla Kobra X, uno sulla A1 mini).
Prima un .3mf con più piatti dava errore: OrcaSlicer li preparava tutti
per la stessa stampante e un lavoro ne tiene uno solo.

- plates(): i piatti di un progetto OrcaSlicer / Bambu Studio / Anycubic /
  Snapmaker (Metadata/model_settings.config), con misure, oggetti,
  filamenti usati davvero e miniatura;
- extract(): un .3mf con UN solo piatto. Restano pezzi, parti, colori
  (anche dipinti), modificatori e impostazioni dei singoli oggetti; le
  impostazioni della stampante di prima no (valgono quelle della nuova).
  I filamenti si rinumerano: un piatto che usa solo il terzo filamento
  del progetto diventa una stampa a un filamento.

Il file ricavato si dichiara di FabCompass, quindi slicer.py lo fa
disporre a OrcaSlicer sul piatto della stampante scelta.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

import numpy as np

from . import overhangs as oh
from .slicer import project_filaments

MODEL_CFG = "Metadata/model_settings.config"
PROJECT_CFG = "Metadata/project_settings.config"
LAYER_GCODE = "Metadata/custom_gcode_per_layer.xml"
# legati al numero d'ordine dell'oggetto nel progetto intero: in un file con
# meno oggetti finirebbero su quello sbagliato
_BY_ORDER = {
    "Metadata/layer_heights_profile.txt": "l'altezza strato variabile",
    "Metadata/layer_config_ranges.xml": "le impostazioni per fasce di altezza",
}
APP = "FabCompass progetto"
MAX_DRAW = 120_000      # triangoli disegnati nella miniatura di riserva

_EXT = re.compile(r'(<metadata\s+key="(?:extruder|[a-z_]+_filament)"\s+value=")(\d+)(")')
_PAINT = re.compile(rb'((?:paint_color|mmu_segmentation)=")([0-9A-Fa-f]+)(")')


class ProjectError(ValueError):
    """Messaggio già pronto per l'utente."""


# ------------------------------------------------------------ pittura

def _walk_paint(code: str, to: Optional[Dict[int, int]], seen: Optional[Set[int]]) -> str:
    """Stringa della pittura (formato in colorsplit.py) letta nodo per nodo:
    raccoglie i filamenti in `seen` e, con `to`, li rinumera."""
    nib = [int(c, 16) for c in reversed(code.strip())]
    out: List[int] = []
    i, left = 0, 1
    while left:
        if i >= len(nib):
            raise ValueError("pittura troncata")
        c = nib[i]
        i += 1
        left -= 1
        if c & 3:                       # diviso: 2, 3 o 4 figli
            out.append(c)
            left += (c & 3) + 1
            continue
        state = c >> 2
        if state == 3:
            n = nib[i]
            i += 1
            if n == 15:
                n = 15 + nib[i]
                i += 1
            state = n + 3
        if seen is not None and state:
            seen.add(state)
        if to is not None:
            state = to.get(state, state)
        if state < 3:
            out.append(state << 2)
        elif state < 18:
            out += [12, state - 3]
        else:
            out += [12, 15, state - 18]
    return "".join("%X" % n for n in reversed(out))


def paint_states(data: bytes) -> Set[int]:
    """Filamenti usati dalla pittura in un modello 3MF."""
    seen: Set[int] = set()
    for code in {m.group(2) for m in _PAINT.finditer(data)}:
        try:
            _walk_paint(code.decode(), None, seen)
        except (ValueError, IndexError):
            continue
    return seen


def remap_paint(data: bytes, to: Dict[int, int]) -> bytes:
    cache: Dict[bytes, bytes] = {}

    def sub(m: "re.Match[bytes]") -> bytes:
        code = m.group(2)
        if code not in cache:
            try:
                cache[code] = _walk_paint(code.decode(), to, None).encode()
            except (ValueError, IndexError):
                cache[code] = code      # pittura rovinata: resta com'era
        return m.group(1) + cache[code] + m.group(3)

    return _PAINT.sub(sub, data)


# ------------------------------------------------------------ lettura

def _meta(text: str, key: str) -> Optional[str]:
    m = re.search(r'<metadata\s+key="%s"\s+value="([^"]*)"' % re.escape(key), text)
    return m.group(1) if m else None


def _unesc(s: str) -> str:
    from html import unescape
    return unescape(s)


class _Project:
    """Le parti del .3mf che servono, lette una volta sola."""

    def __init__(self, src: Union[str, Path, bytes]):
        try:
            self.zf = zipfile.ZipFile(io.BytesIO(src) if isinstance(src, bytes) else src)
            self.names = set(self.zf.namelist())
            self.root_name = oh._root_model(self.zf)
            self.root = self.zf.read(self.root_name)
        except (OSError, KeyError, zipfile.BadZipFile) as exc:
            raise ProjectError("Progetto 3MF non leggibile.") from exc
        self.cfg = (self.zf.read(MODEL_CFG).decode("utf-8", "ignore") if MODEL_CFG in self.names else "")
        self.objects: Dict[str, str] = {
            m.group(1): m.group(0)
            for m in re.finditer(r'<object\s+id="(\d+)".*?</object>', self.cfg, re.S)}
        # <item> della build, nell'ordine del file; instance_id = ennesima
        # copia dello stesso oggetto
        self.items: List[Tuple[str, int, bytes]] = []
        count: Dict[str, int] = {}
        b = re.search(rb"<build\b[^>]*>(.*?)</build>", self.root, re.S)
        for m in re.finditer(rb"<item\b[^>]*?(?:/>|>.*?</item>)", b.group(1) if b else b"", re.S):
            o = re.search(rb'objectid="(\d+)"', m.group(0))
            if o:
                oid = o.group(1).decode()
                self.items.append((oid, count.get(oid, 0), m.group(0)))
                count[oid] = count.get(oid, 0) + 1
        self.blocks: Dict[str, bytes] = {}
        for m in re.finditer(rb"<object\b[^>]*>.*?</object>", self.root, re.S):
            o = re.search(rb'\bid="(\d+)"', m.group(0)[:400])
            if o:
                self.blocks[o.group(1).decode()] = m.group(0)

    def plate_list(self) -> List[Dict[str, Any]]:
        """[{id, name, thumb, items:[posizione in self.items]}], solo i piatti
        con qualcosa sopra. Senza elenco dei piatti: uno con tutto."""
        pos = {(o, n): i for i, (o, n, _x) in enumerate(self.items)}
        out = []
        for m in re.finditer(r"<plate>(.*?)</plate>", self.cfg, re.S):
            body = m.group(1)
            head = body.split("<model_instance>", 1)[0]
            idx = []
            for inst in re.findall(r"<model_instance>(.*?)</model_instance>", body, re.S):
                i = pos.get((_meta(inst, "object_id") or "", int(_meta(inst, "instance_id") or 0)))
                if i is not None and b'printable="0"' not in self.items[i][2]:
                    idx.append(i)
            pid = _meta(head, "plater_id") or str(len(out) + 1)
            if idx:
                out.append({"id": int(pid), "name": _unesc(_meta(head, "plater_name") or "").strip(),
                            "thumb": _meta(head, "thumbnail_file") or f"Metadata/plate_{pid}.png",
                            "items": sorted(idx)})
        if not out:
            idx = [i for i, it in enumerate(self.items) if b'printable="0"' not in it[2]]
            if idx:
                out.append({"id": 1, "name": "", "thumb": "Metadata/plate_1.png", "items": idx})
        return out

    def closure(self, oids: Sequence[str]) -> Tuple[List[str], Set[str]]:
        """(oggetti del modello principale, file dei sotto-modelli) usati."""
        todo, seen, files = list(oids), [], set()
        while todo:
            oid = todo.pop()
            if oid in seen or oid not in self.blocks:
                continue
            seen.append(oid)
            for c in re.findall(rb"<component\b[^>]*>", self.blocks[oid]):
                p = re.search(rb'\bpath="([^"]+)"', c)
                if p:
                    files.add(p.group(1).decode("utf-8", "ignore").lstrip("/"))
                else:
                    o = re.search(rb'objectid="(\d+)"', c)
                    if o:
                        todo.append(o.group(1).decode())
        return seen, files

    def layer_gcode(self, plate_id: int) -> str:
        """Il blocco <plate> dei cambi per strato di questo piatto."""
        if LAYER_GCODE not in self.names:
            return ""
        txt = self.zf.read(LAYER_GCODE).decode("utf-8", "ignore")
        for m in re.finditer(r"<plate>.*?</plate>", txt, re.S):
            if re.search(r'<plate_info\s+id="%d"' % plate_id, m.group(0)) and "<layer " in m.group(0):
                return m.group(0)
        return ""

    def filaments_of(self, plate: Dict[str, Any]) -> List[int]:
        """Numeri (da 1) dei filamenti usati da un piatto."""
        oids = sorted({self.items[i][0] for i in plate["items"]})
        used: Set[int] = set()
        for oid in oids:
            body = self.objects.get(oid, "")
            head, *parts = re.split(r"(?=<part\b)", body)
            own = int(_meta(head, "extruder") or 1) or 1
            solid = [p for p in parts if re.search(r'subtype="(?:normal_part|modifier_part)"', p)]
            if solid:
                used |= {int(_meta(p, "extruder") or 0) or own for p in solid}
            else:
                used.add(own)
            used |= {int(n) for k, n in re.findall(
                r'<metadata\s+key="([a-z_]+_filament)"\s+value="(\d+)"', body) if int(n)}
        roots, files = self.closure(oids)
        for oid in roots:
            used |= paint_states(self.blocks[oid])
        for f in files:
            if f in self.names:
                used |= paint_states(self.zf.read(f))
        # type 2 = cambio filamento a una certa altezza
        for tag in re.findall(r"<layer\b[^>]*>", self.layer_gcode(plate["id"])):
            e = re.search(r'extruder="(\d+)"', tag)
            if 'type="2"' in tag and e and int(e.group(1)):
                used.add(int(e.group(1)))
        return sorted(used)


def _png(data: bytes, size: int = 320) -> bytes:
    from PIL import Image
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    im.thumbnail((size, size))
    bio = io.BytesIO()
    im.save(bio, "PNG", optimize=True)
    return bio.getvalue()


def _draw(shapes: List[Tuple[np.ndarray, str]], size: int = 320) -> bytes:
    """Il piatto visto dall'alto, per i progetti senza miniatura."""
    from PIL import Image, ImageDraw
    total = sum(len(t) for t, _c in shapes)
    step = max(1, -(-total // MAX_DRAW))
    allp = np.concatenate([t.reshape(-1, 3) for t, _c in shapes])
    lo, hi = allp.min(0), allp.max(0)
    k = (size - 16) / max(float((hi - lo)[:2].max()), 1e-6)
    off = (size - (hi - lo)[:2] * k) / 2
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    rows = []
    for t, c in shapes:
        rgb = tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
        rows += [(float(tri[:, 2].max()), rgb, tri) for tri in t[::step]]
    rows.sort(key=lambda r: r[0])
    top = max(float(hi[2] - lo[2]), 1e-6)
    for z, rgb, tri in rows:
        sh = 0.65 + 0.35 * (z - float(lo[2])) / top
        pts = [(float(off[0] + (x - lo[0]) * k), float(size - off[1] - (y - lo[1]) * k)) for x, y, _z in tri]
        dr.polygon(pts, fill=tuple(int(v * sh) for v in rgb) + (255,))
    bio = io.BytesIO()
    im.save(bio, "PNG", optimize=True)
    return bio.getvalue()


def _hex(s: str) -> str:
    return s[:7].upper() if re.match(r"#[0-9A-Fa-f]{6}", s or "") else "#F2F2F2"


def count(src) -> int:
    """Quanti piatti con qualcosa sopra, senza leggere i modelli 3D.
    src: percorso o file aperto. 1 se il file non li elenca."""
    try:
        with zipfile.ZipFile(src) as z:
            cfg = z.read(MODEL_CFG).decode("utf-8", "ignore")
    except (OSError, KeyError, zipfile.BadZipFile):
        return 1
    return max(1, sum("<model_instance>" in b for b in re.findall(r"<plate>(.*?)</plate>", cfg, re.S)))


def plates(path: Union[str, Path]) -> List[Dict[str, Any]]:
    """I piatti del progetto: id, nome, oggetti, misure, filamenti, miniatura
    (bytes PNG o None) e cosa non si può portare su un'altra stampante."""
    pr = _Project(path)
    with pr.zf:
        lst = pr.plate_list()
        if not lst:
            if any(n.lower().endswith(".gcode") for n in pr.names):
                raise ProjectError("Questo file contiene solo la stampa già preparata per una stampante, senza i "
                                   "modelli 3D: serve il progetto originale.")
            raise ProjectError("Nel progetto non ci sono oggetti da stampare.")
        fil = project_filaments(path)
        reader = oh._Reader3mf(pr.zf)
        root = "/" + pr.root_name
        local: Dict[str, np.ndarray] = {}
        out = []
        for pl in lst:
            shapes, names, big = [], {}, [0.0, 0.0]
            for i in pl["items"]:
                oid, _n, xml = pr.items[i]
                if oid not in local:
                    try:
                        local[oid] = reader.triangles(root, oid)
                    except Exception as exc:  # noqa: BLE001 - XML rovinato
                        raise ProjectError("Progetto 3MF non leggibile.") from exc
                tr = re.search(rb'transform="([^"]*)"', xml)
                t = oh._apply(local[oid], oh._matrix(tr.group(1).decode() if tr else None))
                if not len(t):
                    continue
                body = pr.objects.get(oid, "")
                head = body.split("<part", 1)[0]
                ext = int(_meta(head, "extruder") or 1) or 1
                shapes.append((t, _hex(fil[ext - 1]["color"]) if ext <= len(fil) else "#F2F2F2"))
                nm = _unesc(_meta(head, "name") or "").strip() or f"oggetto {oid}"
                names[nm] = names.get(nm, 0) + 1
                d = t.reshape(-1, 3)
                d = d.max(0) - d.min(0)
                big = [max(big[0], float(d[0])), max(big[1], float(d[1]))]
            if not shapes:
                continue
            p = np.concatenate([t.reshape(-1, 3) for t, _c in shapes])
            size = p.max(0) - p.min(0)
            png = None
            try:
                png = _png(pr.zf.read(pl["thumb"])) if pl["thumb"] in pr.names else _draw(shapes)
            except Exception:  # noqa: BLE001 - senza miniatura si va avanti
                pass
            out.append({
                "id": pl["id"], "name": pl["name"],
                "objects": [{"name": k, "count": v} for k, v in names.items()],
                "size_mm": [round(float(v), 1) for v in size],
                "biggest_mm": [round(v, 1) for v in big],
                "filaments": [{"n": n, "color": _hex(fil[n - 1]["color"]) if n <= len(fil) else "#F2F2F2",
                               "type": fil[n - 1]["type"] if n <= len(fil) else ""}
                              for n in pr.filaments_of(pl)],
                "png": png,
                "lost": [what for f, what in _BY_ORDER.items()
                         if f in pr.names and re.search(rb"object", pr.zf.read(f))],
            })
        if not out:
            raise ProjectError("Nel progetto non ci sono oggetti da stampare.")
        return out


# ------------------------------------------------------------ un piatto solo

def extract(path: Union[str, Path], plate_id: int, one_color: bool = False) -> bytes:
    """Il .3mf di un solo piatto, coi filamenti rinumerati da 1.
    one_color: tutto sul primo filamento (stampante a un colore)."""
    pr = _Project(path)
    with pr.zf:
        pl = next((p for p in pr.plate_list() if p["id"] == int(plate_id)), None)
        if pl is None:
            raise ProjectError("Piatto inesistente: riapri il progetto.")
        used = pr.filaments_of(pl)
        fil = project_filaments(path)
        to = {n: (1 if one_color else k + 1) for k, n in enumerate(used)}
        keep = used[:1] if one_color else used
        colors = [_hex(fil[n - 1]["color"]) if n <= len(fil) else "#F2F2F2" for n in keep]
        oids = sorted({pr.items[i][0] for i in pl["items"]}, key=int)
        roots, files = pr.closure(oids)

        # modello principale: solo gli oggetti e le copie di questo piatto
        def obj(m: "re.Match[bytes]") -> bytes:
            o = re.search(rb'\bid="(\d+)"', m.group(0)[:400])
            return remap_paint(m.group(0), to) if o and o.group(1).decode() in roots else b""

        root = re.sub(rb"<object\b[^>]*>.*?</object>", obj, pr.root, flags=re.S)
        items = b"".join(pr.items[i][2] for i in pl["items"])
        root = re.sub(rb"(<build\b[^>]*>).*?(</build>)",
                      lambda m: m.group(1) + items + m.group(2), root, count=1, flags=re.S)
        app = b'<metadata name="Application">' + APP.encode() + b"</metadata>"
        root, n = re.subn(rb'<metadata name="Application">.*?</metadata>', app, root, count=1, flags=re.S)
        if not n:
            root = re.sub(rb"(<model\b[^>]*>)", lambda m: m.group(1) + app, root, count=1, flags=re.S)

        ext = _EXT
        def cfg_sub(text: str) -> str:
            return ext.sub(lambda m: m.group(1) + str(to.get(int(m.group(2)), 1) if int(m.group(2)) else 0)
                           + m.group(3), text)

        seen: Dict[str, int] = {}
        inst = []
        for k, i in enumerate(pl["items"]):
            oid = pr.items[i][0]
            inst.append(f'<model_instance><metadata key="object_id" value="{oid}"/>'
                        f'<metadata key="instance_id" value="{seen.get(oid, 0)}"/>'
                        f'<metadata key="identify_id" value="{k + 1}"/></model_instance>')
            seen[oid] = seen.get(oid, 0) + 1
        model_cfg = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>\n'
                     + "\n".join(cfg_sub(pr.objects[o]) for o in oids if o in pr.objects)
                     + '\n<plate><metadata key="plater_id" value="1"/>' + "".join(inst) + "</plate>\n</config>\n")

        layers = pr.layer_gcode(pl["id"])
        if layers:
            layers = re.sub(r'(<plate_info\s+id=")\d+', r"\g<1>1", layers)
            if one_color:       # niente cambi di filamento, le pause restano
                layers = re.sub(r'<layer\b[^>]*type="2"[^>]*/>', "", layers)
            layers = re.sub(r'(<layer\b[^>]*extruder=")(\d+)',
                            lambda m: m.group(1) + str(to.get(int(m.group(2)), 1)), layers)

        rels_name = re.sub(r"([^/]+)$", r"_rels/\1.rels", pr.root_name)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
            z.writestr("[Content_Types].xml",
                       '<?xml version="1.0" encoding="UTF-8"?>\n'
                       '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                       '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
                       "</Types>\n")
            z.writestr("_rels/.rels",
                       '<?xml version="1.0" encoding="UTF-8"?>\n'
                       '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       f'<Relationship Target="/{pr.root_name}" Id="rel-1" '
                       'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>\n')
            z.writestr(pr.root_name, root)
            subs = sorted(f for f in files if f in pr.names)
            if subs:
                z.writestr(rels_name,
                           '<?xml version="1.0" encoding="UTF-8"?>\n'
                           '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                           + "".join(f'<Relationship Target="/{f}" Id="rel-{k + 1}" '
                                     'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
                                     for k, f in enumerate(subs)) + "</Relationships>\n")
            for f in subs:
                z.writestr(f, remap_paint(pr.zf.read(f), to))
            z.writestr(MODEL_CFG, model_cfg)
            z.writestr(PROJECT_CFG, json.dumps({"filament_colour": colors}, indent=1) + "\n")
            if layers:
                z.writestr(LAYER_GCODE, '<?xml version="1.0" encoding="utf-8"?>\n<custom_gcodes_per_layer>\n'
                           + layers + "\n</custom_gcodes_per_layer>\n")
        return buf.getvalue()
