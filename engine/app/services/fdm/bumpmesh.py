"""Bump mesh nativo: sposta i vertici di un mesh lungo le normali secondo
una texture in rilievo (lookalike originale del browser tool BumpMesh).

Modulo 100% originale, deterministico, senza dipendenze: legge mesh STL
ASCII, STL binary e OBJ (parse minimale in pure python), calcola le
normali per vertice (somma delle normali dei triangoli incidenti) e
sposta ogni vertice lungo la propria normale di height * s, dove s e' il
valore della texture in [0,1] campionato in coordinate 3D (proiezione
triplanar pesata per componenti della normale, oppure planar XY).
L'output e' un STL ASCII ("solid orcaforge_bump") con normali ricalcolate
per ogni triangolo in uscita, formattato a 3 decimali: stesso input ->
stesso output byte per byte.

Texture ammesse (tutte periodiche di periodo 1):
- "griglia": nervature in rilievo, somma di due sinusoidi positive^4;
- "scacchi": scacchiera binaria da floor(u) + floor(v);
- "punti": punto per cella, cono rovesciato centrato nella cella.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import List, Optional, Tuple

Vec3 = Tuple[float, float, float]
Tri = Tuple[int, int, int]

_STL_BIN_HEADER_LEN = 80    # header STL binary (80 byte, testo arbitrario)
_STL_BIN_COUNT_LEN = 4      # uint32 LE: numero di facet
_STL_BIN_FACET_LEN = 50     # 12 float32 (normale + 3 vertici) + uint16
_STL_BIN_FACET_FLOATS = 12  # 3 normale + 9 vertici (i 2 byte attr. scartati)

_ALLOWED_TEXTURES = ("griglia", "scacchi", "punti")
_ALLOWED_PROJECTIONS = ("planar", "triplanar")


# ---------------------------------------------------------------------------
# vettoriale minimale (3 componenti)
# ---------------------------------------------------------------------------

def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _unit_or_z(n: Vec3) -> Vec3:
    """Normalizza; se il vettore e' (quasi) nullo mantiene (0, 0, 1)."""
    L = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2])
    if L < 1e-12:
        return (0.0, 0.0, 1.0)
    return (n[0] / L, n[1] / L, n[2] / L)


# ---------------------------------------------------------------------------
# letture mesh (STL ASCII, STL binary, OBJ)
# ---------------------------------------------------------------------------

def _binary_stl_count(data: bytes) -> Optional[int]:
    """Numero di facet se i dati sono coerenti come STL binary, else None.

    Coerenza: dimensione esatta = 84 + 50 * count (header 80 byte +
    uint32 LE count + 50 byte per facet), conteggio preso a offset 80
    (stesso criterio di slicer.is_binary_stl, ma sui byte).
    """
    n = len(data)
    head = _STL_BIN_HEADER_LEN + _STL_BIN_COUNT_LEN
    if n < head or (n - head) % _STL_BIN_FACET_LEN:
        return None
    count = struct.unpack_from("<I", data, _STL_BIN_HEADER_LEN)[0]
    if n != head + _STL_BIN_FACET_LEN * count:
        return None
    return count


def _parse_stl_ascii(text: str) -> Tuple[List[Vec3], List[Tri]]:
    """STL ASCII: tutti i vertex delle facet, senza deduplicazione (i
    triangoli per-facet sono (0,1,2), (3,4,5), ... come nei STL reali).
    """
    verts: List[Vec3] = []
    tris: List[Tri] = []
    facet: Optional[List[Vec3]] = None

    def _close(f: List[Vec3]) -> None:
        if len(f) != 3:
            raise ValueError(f"STL ASCII: facet con {len(f)} vertex (attesi 3)")
        base = len(verts)
        verts.extend(f)
        tris.append((base, base + 1, base + 2))

    for line in text.splitlines():
        parts = line.strip().split()
        if not parts:
            continue
        kw = parts[0].lower()
        if kw in ("solid", "endsolid", "outer", "use"):
            continue
        if kw == "facet":
            if facet is not None:
                _close(facet)  # "endfacet" omesso: chiudi quella in corso
            facet = []
        elif kw == "vertex":
            if facet is None:
                raise ValueError("STL ASCII: vertex fuori da una facet")
            if len(parts) < 4:
                raise ValueError("STL ASCII: riga 'vertex' incompleta")
            try:
                xyz = (float(parts[1]), float(parts[2]), float(parts[3]))
            except ValueError:
                raise ValueError(
                    f"STL ASCII: coordinate vertex non valide: {' '.join(parts[1:4])!r}"
                ) from None
            facet.append(xyz)
        elif kw == "endfacet":
            if facet is None:
                raise ValueError("STL ASCII: 'endfacet' senza facet")
            _close(facet)
            facet = None
        # "endloop" e le altre righe strutturali: ignorate
    if facet is not None:
        _close(facet)  # file chiuso senza 'endfacet': accetta se valida
    if not tris:
        raise ValueError("STL ASCII non valido: nessuna facet trovata")
    return verts, tris


def _parse_stl_binary(data: bytes, count: int) -> Tuple[List[Vec3], List[Tri]]:
    """STL binary in pure python (struct): 12 float32 per facet (normale +
    3 vertici); i 2 byte attribute byte sono scartati dal passo di 50.
    """
    verts: List[Vec3] = []
    tris: List[Tri] = []
    fmt = f"<{_STL_BIN_FACET_FLOATS}f"
    head = _STL_BIN_HEADER_LEN + _STL_BIN_COUNT_LEN
    for i in range(count):
        off = head + i * _STL_BIN_FACET_LEN
        vals = struct.unpack_from(fmt, data, off)
        for k in range(3):
            # float32 -> float64 (conversione esatta); vertici dopo la normale
            verts.append((vals[3 + 3 * k], vals[4 + 3 * k], vals[5 + 3 * k]))
        tris.append((3 * i, 3 * i + 1, 3 * i + 2))
    return verts, tris


def _parse_obj(text: str) -> Tuple[List[Vec3], List[Tri]]:
    """OBJ minimale: righe 'v x [y [z]]' (z default 0) e 'f a b c'
    (1-based, riferimenti faccia-vertice 'a', 'a/b', 'a//c', 'a/b/c' gestiti
    prendendo la prima componente); facce con >3 vertici -> ventaglio.
    Tutte le altre righe (vn, vt, o, g, usemtl, commenti) sono ignorate.
    """
    verts: List[Vec3] = []
    faces: List[Tuple[int, ...]] = []
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "v":
            try:
                x = float(parts[1])
                y = float(parts[2])
                z = float(parts[3]) if len(parts) > 3 else 0.0
            except (IndexError, ValueError):
                raise ValueError(
                    f"OBJ: riga 'v' non valida: {' '.join(parts[1:4])!r}"
                ) from None
            verts.append((x, y, z))
        elif parts[0] == "f":
            if len(parts) < 4:
                raise ValueError("OBJ: faccia 'f' con meno di 3 riferimenti")
            idx: List[int] = []
            for tok in parts[1:]:
                try:
                    idx.append(int(tok.split("/")[0]))
                except ValueError:
                    raise ValueError(
                        f"OBJ: riferimento faccia non valido: {tok!r}"
                    ) from None
            faces.append(tuple(i - 1 for i in idx))
    if not verts:
        raise ValueError("OBJ non valido: nessun vertice 'v'")
    if not faces:
        raise ValueError("OBJ non valido: nessuna faccia 'f'")
    tris: List[Tri] = []
    for f in faces:
        for i in range(1, len(f) - 1):
            tri = (f[0], f[i], f[i + 1])
            for j in tri:
                if not (0 <= j < len(verts)):
                    raise ValueError(
                        f"OBJ: indice faccia {j + 1} fuori range "
                        f"(vertici: {len(verts)})"
                    )
            tris.append(tri)
    return verts, tris


def load_mesh(data: bytes) -> Tuple[List[Vec3], List[Tri]]:
    """Legge una mesh dai byte: STL ASCII, STL binary o OBJ.

    Ritorna (vertici, triangoli): i triangoli sono triple di indici 0-based
    sui vertici. Per gli STL ogni facet porta i suoi 3 vertici (nessuna
    deduplicazione: indici per-facet (0,1,2), (3,4,5), ...). Per gli STL
    binary la rilevazione e' per coerenza dimensionale (84 + 50 * count ==
    dimensione), quindi un binary col token "solid" nell'header resta
    rilevato come binary.

    ValueError con messaggio leggibile se il formato e' sconosciuto o i
    dati sono corrotti.
    """
    if not data:
        raise ValueError("dati vuoti: nessun mesh da leggere")
    # latin-1 non fallisce mai: i formati testuali (STL ASCII, OBJ) restano
    # leggibili anche con byte non ASCII nei commenti/nomi
    text = data.decode("latin-1")
    # 1) STL ASCII: primo token "solid" (fallback al binary se il parse
    #    testuale non produce facet, es. header binary che inizia "solid")
    if text.lstrip().lower().startswith("solid"):
        try:
            return _parse_stl_ascii(text)
        except ValueError:
            count = _binary_stl_count(data)
            if count is not None:
                return _parse_stl_binary(data, count)
            raise
    # 2) STL binary: coerenza dimensione = 84 + 50 * count
    count = _binary_stl_count(data)
    if count is not None:
        return _parse_stl_binary(data, count)
    # 3) OBJ: testo con righe 'v' e 'f'
    return _parse_obj(text)


# ---------------------------------------------------------------------------
# texture e parametri
# ---------------------------------------------------------------------------

def texel(texture: str, u: float, v: float) -> float:
    """Valore della texture in [0, 1] alle coordinate senza dimensioni (u, v).

    Tutte le texture sono periodiche di periodo 1 e deterministiche.
    ValueError se la texture non e' tra griglia|scacchi|punti.
    """
    if texture == "griglia":
        # nervature in rilievo: due sinusoidi positive elevate alla quarta,
        # sommate e troncate a 1.0 (il picco massimo resta 1.0)
        a = max(0.0, math.sin(2.0 * math.pi * u)) ** 4
        b = max(0.0, math.sin(2.0 * math.pi * v)) ** 4
        return min(1.0, a + b)
    if texture == "scacchi":
        # scacchiera binaria: cella ON/OFF da floor(u) + floor(v)
        return float((int(math.floor(u)) + int(math.floor(v))) % 2)
    if texture == "punti":
        # un punto per cella: cono rovesciato centrato in (0.5, 0.5)
        cu = u - math.floor(u)  # parte frazionaria (0 <= cu < 1, anche per u < 0)
        cv = v - math.floor(v)
        d = math.hypot(cu - 0.5, cv - 0.5)
        return max(0.0, 1.0 - 3.0 * d)
    raise ValueError(
        f"texture non valida: {texture!r} (ammesse: {', '.join(_ALLOWED_TEXTURES)})"
    )


@dataclass
class BumpParams:
    """Parametri del bump mesh (height in mm, scale in unita' texture/mm)."""

    texture: str = "griglia"      # griglia|scacchi|punti
    height: float = 1.0           # spostamento massimo in mm (deve essere > 0)
    scale: float = 0.02           # unita' texture per mm (deve essere > 0)
    projection: str = "triplanar" # planar|triplanar


# ---------------------------------------------------------------------------
# costruzione dello STL in rilievo
# ---------------------------------------------------------------------------

def _sample(p: BumpParams, pos: Vec3, nrm: Vec3) -> float:
    """s in [0, 1]: valore texture secondo la proiezione (u = x, v = y, w = z)."""
    x, y, z = pos
    nx, ny, nz = nrm
    if p.projection == "triplanar":
        # media pesata delle tre proiezioni per componente della normale;
        # nrm e' unitaria, quindi il denominatore e' >= 1/sqrt(3) > 0
        den = abs(nx) + abs(ny) + abs(nz)
        s = (abs(nx) * texel(p.texture, y * p.scale, z * p.scale)
             + abs(ny) * texel(p.texture, z * p.scale, x * p.scale)
             + abs(nz) * texel(p.texture, x * p.scale, y * p.scale))
        return s / den
    # planar: proiezione sul piano XY
    return texel(p.texture, x * p.scale, y * p.scale)


MAX_TRIANGLES = 120000   # tetto della suddivisione (file e tempi gestibili)
_MIN_EDGE = 0.25          # lato minimo utile (mm): sotto, l'ugello non lo vede


def _weld(verts: List[Vec3], tris: List[Tri]) -> Tuple[List[Vec3], List[Tri]]:
    """Unisce i vertici coincidenti (4 decimali), scarta i degeneri."""
    index: dict = {}
    out_v: List[Vec3] = []
    out_t: List[Tri] = []
    for t in tris:
        ids = []
        for i in t:
            x, y, z = verts[i]
            k = (round(x, 4), round(y, 4), round(z, 4))
            j = index.get(k)
            if j is None:
                j = index[k] = len(out_v)
                out_v.append(verts[i])
            ids.append(j)
        if len(set(ids)) == 3:
            out_t.append((ids[0], ids[1], ids[2]))
    return out_v, out_t


def _area(verts: List[Vec3], tris: List[Tri]) -> float:
    tot = 0.0
    for a, b, c in tris:
        n = _cross(_sub(verts[b], verts[a]), _sub(verts[c], verts[a]))
        tot += math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2) / 2.0
    return tot


def _max_edge(verts: List[Vec3], tris: List[Tri], p: BumpParams) -> float:
    """Lato massimo voluto: 1/6 del periodo della texture, ma non tanto
    piccolo da superare MAX_TRIANGLES (stima: triangolo ~0.43 l^2)."""
    edge = max(_MIN_EDGE, (1.0 / p.scale) / 6.0)
    by_cap = math.sqrt(_area(verts, tris) / (0.43 * MAX_TRIANGLES))
    return max(edge, by_cap)


def _subdivide(verts: List[Vec3], tris: List[Tri],
               max_edge: float) -> Tuple[List[Vec3], List[Tri]]:
    """Divide a meta' i lati piu' lunghi di max_edge (punto medio condiviso
    tra i due triangoli del lato: la mesh resta chiusa, niente
    T-junction) e ritriangola ogni triangolo secondo i lati divisi.
    Ripete finche' serve o fino a MAX_TRIANGLES."""
    verts = list(verts)
    lim2 = max_edge * max_edge
    for passo in range(16):
        if passo and len(tris) * 4 > MAX_TRIANGLES:
            break   # il prossimo passo (fino a x4) supererebbe il tetto
        mids: dict = {}

        def mid(i: int, j: int) -> Optional[int]:
            k = (i, j) if i < j else (j, i)
            if k in mids:
                return mids[k]
            a, b = verts[i], verts[j]
            if (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2 <= lim2:
                mids[k] = None
                return None
            mids[k] = len(verts)
            verts.append(((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0,
                          (a[2] + b[2]) / 2.0))
            return mids[k]

        new: List[Tri] = []
        changed = False
        for t in tris:
            v = list(t)
            m = [mid(v[0], v[1]), mid(v[1], v[2]), mid(v[2], v[0])]
            n = sum(x is not None for x in m)
            if n == 0:
                new.append(t)
                continue
            changed = True
            if n == 3:
                a, b, c = v
                ab, bc, ca = m
                new += [(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)]
                continue
            # ruota cosi' che il primo lato (v0,v1) sia diviso
            r = next(i for i in range(3) if m[i] is not None
                     and (n == 1 or m[(i + 1) % 3] is not None))
            a, b, c = v[r], v[(r + 1) % 3], v[(r + 2) % 3]
            m1, m2 = m[r], m[(r + 1) % 3]
            if n == 1:
                new += [(a, m1, c), (m1, b, c)]
            else:   # lati a-b e b-c divisi
                new += [(m1, b, m2), (a, m1, m2), (a, m2, c)]
        tris = new
        if not changed or len(tris) > MAX_TRIANGLES:
            break
    return verts, tris


def build_bumped_stl(data: bytes, p: BumpParams) -> str:
    """Costruisce l'STL ASCII in rilievo da una mesh STL/OBJ in byte.

    Passi: (1) validazione parametri, (2) load_mesh, (3) normali per
    vertice (somma delle normali cross dei triangoli incidenti,
    normalizzate; vertici a normale nulla mantengono (0,0,1); per gli STL
    ogni indice e' proprio di una sola facet, quindi la somma cade su quella
    singola normale), (4) spostamento new_pos = pos + nrm * (height * s)
    con s dalla texture, (5) output ASCII STL a 3 decimali con normale
    ricalcolata per ogni triangolo in uscita. Deterministico: stesso input
    -> stesso output byte per byte.

    ValueError: texture/projection non ammesse, height o scale <= 0, mesh
    vuota, formato non riconosciuto/corrotto.
    """
    if p.texture not in _ALLOWED_TEXTURES:
        raise ValueError(
            f"texture non valida: {p.texture!r} "
            f"(ammesse: {', '.join(_ALLOWED_TEXTURES)})"
        )
    if p.projection not in _ALLOWED_PROJECTIONS:
        raise ValueError(
            f"projection non valida: {p.projection!r} "
            f"(ammesse: {', '.join(_ALLOWED_PROJECTIONS)})"
        )
    if p.height <= 0:
        raise ValueError("height deve essere > 0")
    if p.scale <= 0:
        raise ValueError("scale deve essere > 0")

    verts, tris = load_mesh(data)
    if not tris:
        raise ValueError("mesh vuota: nessun triangolo da spostare")
    # Vertici condivisi (gli STL hanno 3 vertici propri per facet: spostati
    # ognuno con la normale della sua faccia, la mesh si apriva) e lati
    # suddivisi fino a una frazione del periodo della texture (su facce
    # grandi, es. un cubo, prima il rilievo non compariva affatto).
    verts, tris = _weld(verts, tris)
    verts, tris = _subdivide(verts, tris, _max_edge(verts, tris, p))

    # normali per vertice: somma delle normali (cross) dei triangoli
    # incidenti sull'indice
    acc: List[Vec3] = [(0.0, 0.0, 0.0) for _ in verts]
    for (a, b, c) in tris:
        n = _cross(_sub(verts[b], verts[a]), _sub(verts[c], verts[a]))
        for i in (a, b, c):
            acc[i] = _add(acc[i], n)
    nrm = [_unit_or_z(v) for v in acc]

    # spostamento di ogni vertice lungo la propria normale
    out: List[Vec3] = []
    for i, pos in enumerate(verts):
        d = p.height * _sample(p, pos, nrm[i])
        out.append(_add(pos, (nrm[i][0] * d, nrm[i][1] * d, nrm[i][2] * d)))

    # output ASCII STL: normale ricalcolata per triangolo in uscita
    lines = ["solid orcaforge_bump"]
    for (a, b, c) in tris:
        n = _unit_or_z(_cross(_sub(out[b], out[a]), _sub(out[c], out[a])))
        lines.append(f"  facet normal {n[0]:.3f} {n[1]:.3f} {n[2]:.3f}")
        lines.append("  outer loop")
        for i in (a, b, c):
            x, y, z = out[i]
            lines.append(f"  vertex {x:.3f} {y:.3f} {z:.3f}")
        lines.append("  endloop")
        lines.append("  endfacet")
    lines.append("endsolid orcaforge_bump")
    return "\n".join(lines) + "\n"
