"""Export colori per i generatori FDM (QR 3D / Biglietto / Portachiavi).

Modulo 100% originale, solo standard library (zipfile, zlib, struct, io) e
deterministico (stesso input -> stessi byte, senza timestamp). Due funzioni
pubbliche:

- write_3mf: produce un 3MF multi-colore valido (zip) per OrcaSlicer.
  Ogni oggetto in ingresso e' la base con i suoi rilievi e un indice di
  materiale proprio; ogni triangolo porta l'indice di materiale per faccia
  (attributi p1/p2/p3 E pid1/pid2/pid3, tutti uguali all'indice
  dell'oggetto, a beneficio dei viewer). Per lo slice multi-materiale il
  3MF include DUE parti per-oggetto: Metadata/Slic3r_PE_model.config
  (reader lineare PrusaSlicer, src/libslic3r/Format/3mf.cpp: volume di
  triangoli + estruttore) e Metadata/model_settings.config (layout
  Bambu/OrcaSlicer: <object> con estruttore 1-based e <part> intero): la
  via di slice reale di OrcaSlicer v2.4.2 (CLI) usa quest'ultima
  (verificato con slice reale: T0/T1 nel G-code); la prima resta per
  compatibilita' con le reader di linea PrusaSlicer.

- write_png: writer PNG RGB puro (zlib+struct) per rasterizzare disegni 2D
  (matrici QR / testo font 5x7) in modalita' "flat" (senza rilievo).

Contratto di write_3mf (tuple ESTESA, 4 campi):
    objects: list di (name, mat_index, vertices, triangles)
      name        str            nome dell'oggetto (visibile nel 3MF)
      mat_index   int            indice di materiale 0-based (deve stare in colors)
      vertices    list[(x,y,z)]  gia' in mm
      triangles   list[(i,j,k)]  indici 0-based sui vertici
    colors: dict[int, str]  indice di materiale -> "#rrggbb"
"""

from __future__ import annotations

import io
import json
import struct
import zipfile
import zlib

# --- costanti 3MF ---
_M3MF_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
_REL_3DMODEL = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
_CT_DEFAULT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
_CT_3DMODEL = "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"
# data zip fissa: rende l'output byte-deterministico (mai timestamp correnti)
_FIXED_DT = (1980, 1, 1, 0, 0, 0)
_HEX = "0123456789abcdefABCDEF"


def _esc(s: str) -> str:
    """Escaping XML minimale per attributi (& < > ")."""
    return (s.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;").replace('"', "&quot;"))


def _f(v: float) -> str:
    """Coordinata 3MF: 4 decimali, deterministica."""
    return f"{float(v):.4f}"


def _valid_hex(s: str) -> bool:
    """True se s e' un colore "#rrggbb" (6 cifre esadecimali)."""
    if not isinstance(s, str) or len(s) != 7 or s[0] != "#":
        return False
    return all(c in _HEX for c in s[1:])


def _is_int(v) -> bool:
    """True se v e' un int vero (bool escluso: in Python e' sottomulticlasse)."""
    return isinstance(v, int) and not isinstance(v, bool)


def weld_mesh(verts, tris, ndigits: int = 4) -> tuple[list, list]:
    """Unisce i vertici coincidenti (arrotondati a ndigits decimali) e
    scarta i triangoli degeneri.

    Le mesh lette da STL sono una "zuppa" di triangoli (3 vertici propri
    per facet, nessun lato condiviso): come parte di un 3MF OrcaSlicer non
    le ricuce e dei rilievi stampava solo il primo strato (scritte quasi
    sparite, verificato con slice reale v2.4.2). Con i vertici condivisi
    la mesh e' chiusa e si affetta come l'STL."""
    index: dict = {}
    out_v: list = []
    out_t: list = []
    for tri in tris:
        ids = []
        for i in tri:
            x, y, z = verts[i]
            key = (round(x, ndigits), round(y, ndigits), round(z, ndigits))
            j = index.get(key)
            if j is None:
                j = index[key] = len(out_v)
                out_v.append((x, y, z))
            ids.append(j)
        if len(set(ids)) == 3:
            out_t.append(tuple(ids))
    return out_v, out_t


def write_3mf(objects: list[tuple[str, int, list, list]],
              colors: dict[int, str],
              assembly_name: str | None = None, copies: int = 1,
              layer_changes: list[tuple[float, int]] | None = None,
              manual_change: bool = False,
              project_extra: dict | None = None) -> bytes:
    """Costruisce i byte di un file 3MF multi-colore (zip) deterministico.

    objects: lista di (name, mat_index, vertices, triangles), gia' in mm;
    mat_index e' l'indice di materiale (0-based) di quell'oggetto e deve
    esistere in colors. colors: indice di materiale -> "#rrggbb".

    assembly_name: se dato, gli oggetti diventano le PARTI di un unico
    oggetto (layout Bambu/OrcaSlicer: oggetto con <components> verso
    3D/Objects/object_1.model + un <part> per parte, ognuno col proprio
    estruttore, in model_settings.config). Serve ai generatori (base +
    rilievi): con oggetti separati OrcaSlicer appoggia OGNI oggetto sul
    piatto e li dispone a parte, cosi' i rilievi finivano a z=0 accanto
    alla base (verificato con slice reale v2.4.2); come parti di un
    oggetto restano dove sono (rilievi sopra la base).
    copies (solo con assembly_name): numero di copie identiche del pezzo
    sullo stesso piatto, 1..50; ogni copia e' un oggetto a se' (affiancate
    in fila, poi OrcaSlicer le ridispone con --arrange).
    layer_changes (solo con assembly_name): cambi filamento per altezza,
    [(top_z, filamento 1-based)] -> Metadata/custom_gcode_per_layer.xml
    (cambio testina; manual_change=True: pausa della stampante per il
    cambio a mano, con un solo filamento nel progetto).
    In assembly scrive anche Metadata/project_settings.config con i colori
    dei filamenti (arrivano nel G-code e nel conteggio dei filamenti).
    project_extra (solo con assembly_name): chiavi in piu' per
    project_settings.config (es. colori misti di OrcaSlicer 2.5:
    filament_is_mixed / filament_mixed_components / ..., vedi mixcolor.py).
    Alza ValueError su: objects vuota, colors non valido (non dict / vuoto /
    chiave non int / colore non #rrggbb), mat_index mancante o negativo,
    indici di triangolo negativi o fuori range.
    """
    # --- validazione objects ---
    if not isinstance(objects, (list, tuple)) or len(objects) == 0:
        raise ValueError("objects: serve almeno un oggetto")

    # --- validazione colors ---
    if not isinstance(colors, dict) or len(colors) == 0:
        raise ValueError("colors: serve un dict non vuoto")
    for k, v in colors.items():
        if not _is_int(k):
            raise ValueError("colors: le chiavi devono essere int (indice)")
        if k < 0:
            raise ValueError("colors: indice di materiale negativo")
        if not _valid_hex(v):
            raise ValueError(f"colors: valore non #rrggbb: {v!r}")

    # --- pre-elabora e valida gli oggetti ---
    objs: list[tuple[str, int, list, list]] = []
    for o in objects:
        try:
            name, mat_index, verts, tris = o
        except Exception as e:
            raise ValueError(
                "object: tuple attesa (name, mat_index, vertices, triangles)"
            ) from e
        if not isinstance(name, str):
            raise ValueError("object: name deve essere str")
        if not _is_int(mat_index) or mat_index < 0:
            raise ValueError("object: mat_index deve essere int >= 0")
        if mat_index not in colors:
            raise ValueError(
                f"object: mat_index {mat_index} non presente in colors"
            )
        if not isinstance(verts, (list, tuple)) or len(verts) == 0:
            raise ValueError("object: vertices deve essere una lista non vuota")
        for (x, y, z) in verts:
            if not all(_is_num(c) for c in (x, y, z)):
                raise ValueError("object: vertice deve essere (x,y,z) numerico")
        n = len(verts)
        if not isinstance(tris, (list, tuple)):
            raise ValueError("object: triangles deve essere una lista")
        for t in tris:
            try:
                i, j, k = t
            except Exception as e:
                raise ValueError("object: triangolo deve essere (i,j,k)") from e
            for idx in (i, j, k):
                if not _is_int(idx):
                    raise ValueError("object: indice di triangolo non int")
                if idx < 0 or idx >= n:
                    raise ValueError("object: indice di triangolo fuori range")
        objs.append((name, mat_index, verts, tris))

    if not _is_int(copies) or not 1 <= copies <= 50:
        raise ValueError("copies deve essere un intero tra 1 e 50")
    if copies > 1 and assembly_name is None:
        raise ValueError("copies > 1 richiede assembly_name")
    for z, ext in layer_changes or []:
        if not _is_num(z) or z <= 0 or not _is_int(ext) or ext < 1:
            raise ValueError("layer_changes: servono (quota > 0, filamento >= 1)")
        if ext - 1 not in colors:
            raise ValueError(f"layer_changes: filamento {ext} senza colore")
    if assembly_name is not None:
        return _write_3mf_assembly(
            [(nm, mi, *weld_mesh(v, t)) for nm, mi, v, t in objs],
            colors, assembly_name, copies, layer_changes or [], manual_change, project_extra)

    # --- [Content_Types].xml ---
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        f'  <Default Extension="rels" ContentType="{_CT_DEFAULT_RELS}"/>\n'
        f'  <Override PartName="/3D/3dmodel.model" ContentType="{_CT_3DMODEL}"/>\n'
        '</Types>\n'
    )

    # --- _rels/.rels ---
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        f'  <Relationship Id="rel-1" Type="{_REL_3DMODEL}" '
        f'Target="3D/3dmodel.model"/>\n'
        '</Relationships>\n'
    )

    # --- 3D/3dmodel.model ---
    p: list[str] = []
    p.append('<?xml version="1.0" encoding="UTF-8"?>')
    p.append(f'<model unit="millimeter" xml:lang="en-US" xmlns="{_M3MF_NS}">')
    p.append('  <metadata name="Application">FabCompass</metadata>')
    p.append('  <resources>')
    for idx in sorted(colors):
        p.append(
            f'    <basematerial id="{idx}" name="Color_{idx}" '
            f'color="{_esc(colors[idx])}"/>'
        )
    p.append('  </resources>')
    for oid, (name, mat_index, verts, tris) in enumerate(objs):
        p.append(f'  <object id="{oid}" type="model" name="{_esc(name)}">')
        p.append('    <mesh>')
        p.append('      <vertices>')
        for (x, y, z) in verts:
            p.append(f'        <vertex x="{_f(x)}" y="{_f(y)}" z="{_f(z)}"/>')
        p.append('      </vertices>')
        p.append('      <triangles>')
        for (i, j, k) in tris:
            p.append(
                f'        <triangle v1="{i}" v2="{j}" v3="{k}" '
                f'p1="{mat_index}" p2="{mat_index}" p3="{mat_index}" '
                f'pid1="{mat_index}" pid2="{mat_index}" pid3="{mat_index}"/>'
            )
        p.append('      </triangles>')
        p.append('    </mesh>')
        p.append('  </object>')
    p.append('  <build>')
    for oid in range(len(objs)):
        p.append(f'    <item objectid="{oid}"/>')
    p.append('  </build>')
    p.append('</model>')
    model_xml = "\n".join(p) + "\n"

    # --- Metadata/Slic3r_PE_model.config (per oggetto, letta da OrcaSlicer) ---
    # La reader 3MF di OrcaSlicer (src/libslic3r/Format/3mf.cpp, costante
    # MODEL_CONFIG_FILE) individua questa entry per nome di entry zip, senza
    # registrazione in [Content_Types].xml, e la usa per il multi-materiale:
    # un <object> per oggetto con l'id CHE DEVE COINCIDERE con l'<'object id>
    # del modello core (ricerca per id), un <volume> con firstid/lastid che
    # copre tutti i triangoli dell'oggetto (obbligatorio: senza volumi
    # l'oggetto viene scartato) e <metadata key="extruder"> con
    # l'estruttore 1-based (mat_index + 1). Il basematerial per faccia
    # (ColorExtension) non e' letto dalla reader 3MF core di OrcaSlicer.
    q: list[str] = []
    q.append('<?xml version="1.0" encoding="UTF-8"?>')
    q.append('<config>')
    for oid, (name, mat_index, _verts, tris) in enumerate(objs):
        q.append(f' <object id="{oid}">')
        q.append(f'  <metadata type="object" key="name" value="{_esc(name)}"/>')
        q.append(f'  <metadata type="object" key="extruder" value="{mat_index + 1}"/>')
        q.append(f'  <volume firstid="0" lastid="{len(tris) - 1}">')
        q.append('   <mesh edges_fixed="0" degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>')
        q.append('  </volume>')
        q.append(' </object>')
    q.append('</config>')
    model_config_xml = "\n".join(q) + "\n"

    # --- Metadata/model_settings.config (layout Bambu/OrcaSlicer) ---
    # La via di slice reale di OrcaSlicer v2.4.2 (CLI) legge QUESTA parte
    # (layout Bambu, verificata su file multi-materiale funzionanti e sul
    # binario v2.4.2): un <object> per oggetto con l'id CHE DEVE COINCIDERE
    # con l'<'object id> del modello core, <metadata key="extruder"> con
    # l'estruttore 1-based (mat_index + 1) e un <part> che copre l'intero
    # oggetto (matrix identita'). Senza di essa tutti gli oggetti vanno
    # sull'estruttore 1 (slice mono-materiale, verificato).
    r: list[str] = []
    r.append('<?xml version="1.0" encoding="UTF-8"?>')
    r.append('<config>')
    for oid, (name, mat_index, _verts, _tris) in enumerate(objs):
        r.append(f'  <object id="{oid}">')
        r.append(f'    <metadata key="name" value="{_esc(name)}"/>')
        r.append(f'    <metadata key="extruder" value="{mat_index + 1}"/>')
        r.append('    <part id="1" subtype="normal_part">')
        r.append('      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 1"/>')
        r.append('      <mesh_stat edges_fixed="0" degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>')
        r.append('    </part>')
        r.append('  </object>')
    r.append('  <plate>')
    r.append('    <metadata key="plater_id" value="1"/>')
    r.append('  </plate>')
    r.append('</config>')
    bambu_config_xml = "\n".join(r) + "\n"

    # --- zip deterministico (data fissa, compressione fissa) ---
    buf = io.BytesIO()
    entries = [
        ("[Content_Types].xml", content_types.encode("utf-8")),
        ("_rels/.rels", rels.encode("utf-8")),
        ("3D/3dmodel.model", model_xml.encode("utf-8")),
        ("Metadata/Slic3r_PE_model.config",
         model_config_xml.encode("utf-8")),
        ("Metadata/model_settings.config",
         bambu_config_xml.encode("utf-8")),
    ]
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=9, allowZip64=False) as z:
        for name, data in entries:
            zi = zipfile.ZipInfo(filename=name, date_time=_FIXED_DT)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0
            z.writestr(zi, data)
    return buf.getvalue()


_P_NS = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
_SUB_MODEL = "3D/Objects/object_1.model"
_IDENT = "1 0 0 0 1 0 0 0 1 0 0 0"


def _mesh_xml(p: list[str], mat_index: int, verts: list, tris: list,
              indent: str) -> None:
    """Appende a p il blocco <mesh> (vertici + triangoli col materiale)."""
    p.append(f'{indent}<mesh>')
    p.append(f'{indent}  <vertices>')
    for (x, y, z) in verts:
        p.append(f'{indent}    <vertex x="{_f(x)}" y="{_f(y)}" z="{_f(z)}"/>')
    p.append(f'{indent}  </vertices>')
    p.append(f'{indent}  <triangles>')
    for (i, j, k) in tris:
        p.append(
            f'{indent}    <triangle v1="{i}" v2="{j}" v3="{k}" '
            f'p1="{mat_index}" p2="{mat_index}" p3="{mat_index}" '
            f'pid1="{mat_index}" pid2="{mat_index}" pid3="{mat_index}"/>'
        )
    p.append(f'{indent}  </triangles>')
    p.append(f'{indent}</mesh>')


def _copy_name(name: str, k: int, copies: int) -> str:
    """Nome dell'oggetto della copia k (invariato con una sola copia)."""
    return name if copies == 1 else f"{name} {k + 1}"


def _write_3mf_assembly(objs: list[tuple[str, int, list, list]],
                        colors: dict[int, str], assembly_name: str,
                        copies: int = 1,
                        layer_changes: list[tuple[float, int]] = (),
                        manual_change: bool = False,
                        project_extra: dict | None = None) -> bytes:
    """3MF con UN oggetto composto da piu' parti (layout Bambu/OrcaSlicer).

    - 3D/Objects/object_1.model: una mesh per parte (id 1..N);
    - 3D/3dmodel.model: oggetto id N+1 con <components> verso le parti
      (p:path), unico <item> della build;
    - Metadata/model_settings.config: <object id=N+1> con un <part> per
      parte (id = id della mesh, estruttore 1-based = mat_index + 1).
    Verificato con OrcaSlicer v2.4.2 CLI: parti alla quota originale,
    T0 sulla base e T1 sui rilievi.
    Con copies > 1: le mesh sono ripetute per ogni copia (id distinti,
    copia k parte j -> k*n + j + 1) e ci sono copies oggetti composti,
    ognuno con il suo <item> spostato in X di (larghezza + 5 mm).
    """
    xs = [v[0] for _nm, _mi, vs, _t in objs for v in vs]
    step = (max(xs) - min(xs)) + 5.0 if xs else 0.0
    groups = [(_copy_name(assembly_name, k, copies), objs, (k * step, 0.0)) for k in range(copies)]
    return _write_groups(groups, colors, layer_changes, manual_change, project_extra)


def _write_groups(groups: list, colors: dict[int, str],
                  layer_changes: list[tuple[float, int]] = (),
                  manual_change: bool = False,
                  project_extra: dict | None = None,
                  object_settings: list | None = None) -> bytes:
    """Scrittura comune: groups = [(nome oggetto, parti, (dx, dy))], ogni
    gruppo un oggetto composto con le sue parti [(nome, materiale,
    vertici, triangoli)], spostato di (dx, dy) nella build."""
    sizes = [len(g[1]) for g in groups]
    first = [sum(sizes[:k]) for k in range(len(groups))]   # id mesh = first[k] + j + 1
    top0 = sum(sizes) + 1
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        f'  <Default Extension="rels" ContentType="{_CT_DEFAULT_RELS}"/>\n'
        f'  <Default Extension="model" ContentType="{_CT_3DMODEL}"/>\n'
        '</Types>\n'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        f'  <Relationship Id="rel-1" Type="{_REL_3DMODEL}" '
        f'Target="/3D/3dmodel.model"/>\n'
        '</Relationships>\n'
    )
    model_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        f'  <Relationship Id="rel-1" Type="{_REL_3DMODEL}" '
        f'Target="/{_SUB_MODEL}"/>\n'
        '</Relationships>\n'
    )

    s: list[str] = ['<?xml version="1.0" encoding="UTF-8"?>',
                    f'<model unit="millimeter" xml:lang="en-US" xmlns="{_M3MF_NS}">',
                    '  <resources>']
    for idx in sorted(colors):
        s.append(f'    <basematerial id="{idx}" name="Color_{idx}" '
                 f'color="{_esc(colors[idx])}"/>')
    for k, (_gname, parts, _off) in enumerate(groups):
        for j, (name, mat_index, verts, tris) in enumerate(parts):
            s.append(f'    <object id="{first[k] + j + 1}" type="model" name="{_esc(name)}">')
            _mesh_xml(s, mat_index, verts, tris, "      ")
            s.append('    </object>')
    s += ['  </resources>', '  <build/>', '</model>']
    sub_xml = "\n".join(s) + "\n"

    t: list[str] = ['<?xml version="1.0" encoding="UTF-8"?>',
                    f'<model unit="millimeter" xml:lang="en-US" xmlns="{_M3MF_NS}" '
                    f'xmlns:p="{_P_NS}" requiredextensions="p">',
                    '  <metadata name="Application">FabCompass</metadata>',
                    '  <metadata name="BambuStudio:3mfVersion">1</metadata>',
                    '  <resources>']
    for k, (gname, parts, _off) in enumerate(groups):
        t += [f'    <object id="{top0 + k}" type="model" name="{_esc(gname)}">',
              '      <components>']
        for j in range(len(parts)):
            t.append(f'        <component p:path="/{_SUB_MODEL}" objectid="{first[k] + j + 1}" '
                     f'transform="{_IDENT}"/>')
        t += ['      </components>', '    </object>']
    t += ['  </resources>', '  <build>']
    for k, (_gname, _parts, (dx, dy)) in enumerate(groups):
        tr = _IDENT if (dx, dy) == (0.0, 0.0) else f"1 0 0 0 1 0 0 0 1 {dx:.3f} {dy:.3f} 0"
        if dy == 0.0 and dx != 0.0:
            tr = f"1 0 0 0 1 0 0 0 1 {dx:.3f} 0 0"     # come prima (file identici)
        t.append(f'    <item objectid="{top0 + k}" transform="{tr}" printable="1"/>')
    t += ['  </build>', '</model>']
    model_xml = "\n".join(t) + "\n"

    r: list[str] = ['<?xml version="1.0" encoding="UTF-8"?>', '<config>']
    for k, (gname, parts, _off) in enumerate(groups):
        r += [f'  <object id="{top0 + k}">',
              f'    <metadata key="name" value="{_esc(gname)}"/>',
              f'    <metadata key="extruder" value="{parts[0][1] + 1}"/>']
        # impostazioni del solo oggetto (2026-12-10, prova dei supporti:
        # una distanza diversa per ogni mensolina; la CLI le rispetta)
        for key, val in ((object_settings or [])[k:k + 1] or [{}])[0].items():
            r.append(f'    <metadata key="{_esc(str(key))}" value="{_esc(str(val))}"/>')
        for j, (name, mat_index, _v, _t) in enumerate(parts):
            r += [f'    <part id="{first[k] + j + 1}" subtype="normal_part">',
                  f'      <metadata key="name" value="{_esc(name)}"/>',
                  '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>',
                  f'      <metadata key="extruder" value="{mat_index + 1}"/>',
                  '    </part>']
        r.append('  </object>')
    r += ['  <plate>', '    <metadata key="plater_id" value="1"/>']
    for k in range(len(groups)):
        r += ['    <model_instance>',
              f'      <metadata key="object_id" value="{top0 + k}"/>',
              '      <metadata key="instance_id" value="0"/>',
              f'      <metadata key="identify_id" value="{k + 1}"/>',
              '    </model_instance>']
    r += ['  </plate>', '</config>']
    settings_xml = "\n".join(r) + "\n"

    buf = io.BytesIO()
    entries = [
        ("[Content_Types].xml", content_types),
        ("_rels/.rels", rels),
        ("3D/3dmodel.model", model_xml),
        ("3D/_rels/3dmodel.model.rels", model_rels),
        (_SUB_MODEL, sub_xml),
        ("Metadata/model_settings.config", settings_xml),
        # colori dei filamenti del progetto (prima arrivavano tutti #FFFFFF)
        ("Metadata/project_settings.config", json.dumps(
            # cambio a mano: un solo filamento (con piu' filamenti
            # OrcaSlicer ignora le pause per strato, verificato)
            {"filament_colour": [colors[k].upper() for k in sorted(colors)]
             [:1 if (manual_change and layer_changes) else None],
             **(project_extra or {})},
            indent=1) + "\n"),
    ]
    if layer_changes:
        # cambio a mano = PAUSA (type 1 -> machine_pause_gcode del profilo,
        # es. M600 sulla Kobra X); il tipo "color change" (0) con la CLI
        # 2.4.2 non scrive nulla (color_change_gcode vuoto). Verificato.
        typ, gc, mode = (("1", "", "SingleExtruder") if manual_change
                         else ("2", "tool_change", "MultiAsSingle"))
        lc = ['<?xml version="1.0" encoding="utf-8"?>', '<custom_gcodes_per_layer>',
              '<plate>', '<plate_info id="1"/>']
        for z, ext in sorted(layer_changes):
            lc.append(f'<layer top_z="{z:g}" type="{typ}" extruder="{1 if manual_change else ext}" '
                      f'color="{_esc(colors[ext - 1].upper())}" extra="" gcode="{gc}"/>')
        lc += [f'<mode value="{mode}"/>', '</plate>', '</custom_gcodes_per_layer>']
        entries.append(("Metadata/custom_gcode_per_layer.xml", "\n".join(lc) + "\n"))
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=9, allowZip64=False) as z:
        for name, data in entries:
            zi = zipfile.ZipInfo(filename=name, date_time=_FIXED_DT)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0
            z.writestr(zi, data.encode("utf-8"))
    return buf.getvalue()


def write_3mf_plate(groups: list, colors: dict[int, str],
                    layer_changes: list[tuple[float, int]] | None = None,
                    manual_change: bool = False,
                    object_settings: list | None = None) -> bytes:
    """Piatto con oggetti DIVERSI (2026-12-06, fdm/plate.py): groups =
    [(nome, parti, (x, y))], parti = [(nome, materiale, vertici,
    triangoli)] gia' in mm; ogni gruppo e' un oggetto composto (le parti
    restano alla loro quota) spostato in (x, y)."""
    if not groups:
        raise ValueError("il piatto è vuoto")
    if not isinstance(colors, dict) or not colors or not all(_valid_hex(v) for v in colors.values()):
        raise ValueError("colors: serve un dict di colori #rrggbb")
    clean = []
    for name, parts, (x, y) in groups:
        ps = []
        for pn, mi, v, tr in parts:
            if mi not in colors:
                raise ValueError(f"materiale {mi} senza colore")
            ps.append((pn, mi, *weld_mesh(v, tr)))
        if not ps:
            raise ValueError(f"{name}: oggetto vuoto")
        clean.append((name, ps, (float(x), float(y))))
    return _write_groups(clean, colors, layer_changes or [], manual_change,
                         object_settings=object_settings)


def upgrade_legacy_3mf(data: bytes) -> bytes | None:
    """3MF a colori scritto da FabCompass PRIMA del 2026-11-14 (base e
    rilievi come oggetti separati, senza <components>) -> stesso contenuto
    come UN oggetto con parti (write_3mf con assembly_name). None se il
    file non e' di quel tipo (file di altri programmi: mai toccati).
    Serve ai file gia' scaricati: con oggetti separati lo slicer appoggia
    i rilievi sul piatto accanto alla base."""
    import xml.etree.ElementTree as ET
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            root = ET.fromstring(z.read("3D/3dmodel.model"))
    except (zipfile.BadZipFile, KeyError, ET.ParseError):
        return None
    ns = "{" + _M3MF_NS + "}"
    app = [m.text for m in root.findall(f"{ns}metadata")
           if m.get("name") == "Application"]
    if app != ["FabCompass"] or root.find(f".//{ns}components") is not None:
        return None
    colors: dict[int, str] = {}
    for bm in root.iter(f"{ns}basematerial"):
        try:
            colors[int(bm.get("id"))] = bm.get("color")
        except (TypeError, ValueError):
            return None
    objs: list[tuple[str, int, list, list]] = []
    for ob in root.iter(f"{ns}object"):
        verts = [(float(v.get("x")), float(v.get("y")), float(v.get("z")))
                 for v in ob.iter(f"{ns}vertex")]
        tris_el = list(ob.iter(f"{ns}triangle"))
        tris = [(int(t.get("v1")), int(t.get("v2")), int(t.get("v3")))
                for t in tris_el]
        if not verts or not tris:
            continue
        mat = int(tris_el[0].get("p1") or 0)
        objs.append((ob.get("name") or f"part{len(objs) + 1}", mat, verts, tris))
    if len(objs) < 2 or not colors:
        return None
    try:
        return write_3mf(objs, colors, assembly_name="FabCompass")
    except ValueError:
        return None


def _is_num(v) -> bool:
    """True se v e' un numero (int/float, bool escluso)."""
    return (isinstance(v, (int, float)) and not isinstance(v, bool))


# --- PNG ---
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    """Un chunk PNG: len(4 BE) + tipo + dati + CRC32(tipo+dati)."""
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def write_png(pixels: list[list[tuple[int, int, int]]],
              width: int, height: int) -> bytes:
    """Costruisce i byte di un PNG RGB (colortype 2), filtro 0 per riga.

    pixels: lista di righe (alto->basso, riga-major), ogni riga con `width`
    pixel (r,g,b) in 0..255; `height` deve essere len(pixels). IDAT compresso
    con zlib livello 9, CRC32 per chunk. Alza ValueError su dimensioni non
    coerenti, pixel non a 3 componenti o componenti fuori da 0..255.
    """
    if not _is_int(width) or not _is_int(height) or width < 1 or height < 1:
        raise ValueError("width/height: int >= 1")
    if not isinstance(pixels, (list, tuple)) or len(pixels) != height:
        raise ValueError("pixels: numero di righe diverso da height")
    for row in pixels:
        if not isinstance(row, (list, tuple)) or len(row) != width:
            raise ValueError("pixels: larghezza della riga diversa da width")
        for px in row:
            if not isinstance(px, (list, tuple)) or len(px) != 3:
                raise ValueError("pixel: servono 3 componenti RGB")
            for c in px:
                if not _is_int(c) or not (0 <= c <= 255):
                    raise ValueError("pixel: componente RGB int in 0..255")

    # IHDR: w, h, bitdepth=8, colortype=2 (RGB), comp=0, filter=0, interlace=0
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)

    # payload: per ogni riga un byte filtro (0) + 3 byte per pixel
    raw = bytearray()
    for row in pixels:
        raw.append(0)
        for (r, g, b) in row:
            raw.append(r)
            raw.append(g)
            raw.append(b)
    idat = zlib.compress(bytes(raw), 9)

    return (_PNG_MAGIC
            + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", idat)
            + _png_chunk(b"IEND", b""))