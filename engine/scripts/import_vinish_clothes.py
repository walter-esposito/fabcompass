"""Vestiti e scarpe dei modelli di vinish.dev (CC BY 4.0) per il pupazzetto.

    https://vinish.dev/free-3d-models/shirts-and-tops
    https://vinish.dev/free-3d-models/pants-shorts-and-skirts
    https://vinish.dev/free-3d-models/dresses
    https://vinish.dev/free-3d-models/suits-and-uniforms
    https://vinish.dev/free-3d-models/shoes

I file: https://models.vinish.dev/<cartella>/<nome>.glb.

    cd engine
    .venv/Scripts/python.exe scripts/import_vinish_clothes.py <cartella con le sottocartelle cl_*>

Di ogni capo si tiene solo una nuvola di punti della superficie ESTERNA (i
materiali "..._In" sono la fodera interna), in metri, Y in alto, davanti +Z,
col COLORE di ogni punto (texture e materiali: quadri, righe, suole, lacci;
2026-12-03): basta per montarlo sul pupazzetto (che lo rende solido) e
dipingerlo come il modello.
Licenza: CC BY 4.0, credito di ogni file in clothes/CREDITS.json; FabCompass
li modifica (adattati al corpo del pupazzetto, maniche tolte, resi solidi).
"""

import json
import struct
import sys
from pathlib import Path

import numpy as np
import trimesh

OUT = Path(__file__).resolve().parents[1] / "app" / "services" / "fdm" / "clothes"
# tipo di capo per cartella; abiti troppo larghi o con lo strascico esclusi
KIND = {"cl_shoes": "shoes", "cl_pants-shorts-and-skirts": "bottom", "cl_shirts-and-tops": "top",
        "cl_dresses": "dress", "cl_suits-and-uniforms": "suit"}
SKIP = {"mermaid-gown", "red-evening-gown", "tulle-ball-gown", "wedding-gown", "boho-maxi-dress",
        "chef-uniform", "pilot-uniform", "school-uniform"}
N_PTS = 90000
# tessuti a motivo: il pupazzetto li DIPINGE proiettando la texture sul suo
# capo (quadri dritti e grandi abbastanza da stamparsi); seguendo le pieghe
# del modello i quadri della flanella venivano macchie (2026-12-03)
PATTERNS = ("Flannel_Red", "Dots_Red", "Plaid", "Floral")


# flanella: la texture del modello (quadri scozzesi marroni, rossi e crema)
# sul pupazzetto diventava un groviglio di righe; la rifaccio a quadri rossi
# e neri netti, due colori, uno per filamento (2026-12-03)
BUFFALO = {"Flannel_Red": ((160, 20, 24), (24, 20, 22))}   # rosso: dopo lo schiarimento resta rosso, non arancio


def buffalo_check(c1, c2, n=128):
    """Texture a scacchi c1/c2: 2x2 quadri per ripetizione."""
    i = (np.arange(n) * 2 // n)
    sel = (i[:, None] + i[None, :]) % 2 == 0
    return np.where(sel[..., None], np.array(c1, np.uint8), np.array(c2, np.uint8))


def apply_buffalo(d: dict, mat_name: str) -> dict:
    """Quadri semplici al posto della texture: colori dei punti del motivo a
    metà fra i due (il k-means trova così i due colori)."""
    c1, c2 = BUFFALO[mat_name]
    d = dict(d)
    d["tex"] = buffalo_check(c1, c2)
    c = d["c"].copy()
    idx = np.nonzero(d["pat"])[0]
    c[idx] = np.where((np.arange(len(idx)) % 2 == 0)[:, None], np.array(c1, np.uint8), np.array(c2, np.uint8))
    d["c"] = c
    d["even"] = np.bool_(True)      # quadri uguali: il pupazzetto non li allarga
    return d


# fiori: quelli del modello (piccoli, di tanti colori) sul pupazzetto erano
# macchie; li rifaccio grandi e semplici, cinque petali e il centro
# (fondo, petali, centro) (2026-12-03)
FLOWERS = {"Floral": ((236, 186, 70), (205, 35, 60), (250, 246, 236))}


def simple_flowers(base, petal, centre, n=128):
    """Texture: due fiori a cinque petali per ripetizione, sfalsati."""
    yy, xx = (np.mgrid[0:n, 0:n] + 0.5) / n
    out = np.empty((n, n, 3), np.uint8)
    out[:] = base
    for cx, cy in ((0.25, 0.25), (0.75, 0.75)):
        dx = (xx - cx + 0.5) % 1.0 - 0.5
        dy = (yy - cy + 0.5) % 1.0 - 0.5
        for k in range(5):
            a = 2 * np.pi * k / 5
            m = (dx - 0.1 * np.cos(a)) ** 2 + (dy - 0.1 * np.sin(a)) ** 2 < 0.075 ** 2
            out[m] = petal
        out[dx ** 2 + dy ** 2 < 0.05 ** 2] = centre
    return out


def apply_flowers(d: dict, mat_name: str) -> dict:
    base, petal, centre = FLOWERS[mat_name]
    d = dict(d)
    d["tex"] = simple_flowers(base, petal, centre)
    c = d["c"].copy()
    idx = np.nonzero(d["pat"])[0]
    k = np.arange(len(idx)) % 10
    c[idx] = np.where((k < 6)[:, None], np.array(base, np.uint8),
                      np.where((k < 9)[:, None], np.array(petal, np.uint8), np.array(centre, np.uint8)))
    d["c"] = c
    return d


def _lin(c):
    c = np.asarray(c, np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _srgb(c):
    c = np.clip(c, 0, 1)
    return np.round(255 * np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)).astype(np.uint8)


def _sample(g, n):
    """n punti della superficie di g e il loro colore (sRGB)."""
    pts, fi = trimesh.sample.sample_surface(g, n, seed=1)
    mat = getattr(g.visual, "material", None)
    fac = getattr(mat, "baseColorFactor", None)
    fac = np.ones(3) if fac is None else np.asarray(fac, np.float64)[:3] / 255.0   # lineare
    tex = getattr(mat, "baseColorTexture", None)
    uv = getattr(g.visual, "uv", None)
    if tex is not None and uv is not None and len(uv):
        bary = trimesh.triangles.points_to_barycentric(g.triangles[fi], pts)
        tuv = (uv[g.faces[fi]] * bary[:, :, None]).sum(1)
        im = np.asarray(tex.convert("RGB"))
        h, w = im.shape[:2]
        x = np.mod(np.floor(tuv[:, 0] * w), w).astype(int)
        y = np.mod(np.floor((1 - tuv[:, 1]) * h), h).astype(int)
        col = _lin(im[y, x]) * fac
    else:
        col = np.tile(fac, (len(pts), 1))
    return pts, _srgb(col)


def _inner(mat: str) -> bool:
    return mat.endswith("_In") or mat.startswith(("Lining", "Insole"))


def _credit(f: Path) -> str:
    b = f.read_bytes()
    ln = struct.unpack("<I", b[12:16])[0]
    return json.loads(b[20:20 + ln])["asset"]["copyright"]


def main(src: Path):
    OUT.mkdir(parents=True, exist_ok=True)
    credits, index = {}, {}
    for sub, kind in KIND.items():
        for f in sorted((src / sub).glob("*.glb")):
            n = f.stem
            if n in SKIP:
                continue
            sc = trimesh.load(str(f))
            # fuori fodere e solette: stanno dentro, ma i loro punti
            # coloravano di bianco l'apertura delle scarpe
            parts = [g for g in sc.dump()
                     if not _inner(getattr(getattr(g.visual, "material", None), "name", "") or "")]
            area = sum(float(g.area) for g in parts)
            got = [_sample(g, max(50, int(N_PTS * g.area / area))) for g in parts]
            pts = np.vstack([a for a, _c in got])
            cols = np.vstack([c for _a, c in got])
            extra = {}
            pat = [g for g in parts if getattr(g.visual.material, "name", "") in PATTERNS]
            if pat:
                gp = max(pat, key=lambda g: g.area)
                mat = gp.visual.material
                fac = getattr(mat, "baseColorFactor", None)
                fac = np.ones(3) if fac is None else np.asarray(fac, np.float64)[:3] / 255.0
                tex = np.asarray(mat.baseColorTexture.convert("RGB").resize((128, 128)))
                uv = gp.visual.uv
                # lato di una ripetizione della texture sul capo vero (m)
                tile = float(np.sqrt(gp.area / max(np.ptp(uv[:, 0]) * np.ptp(uv[:, 1]), 1e-6)))
                flags = np.concatenate([np.full(max(50, int(N_PTS * g.area / area)), g is gp) for g in parts])
                extra = {"tex": _srgb(_lin(tex) * fac), "pat": flags, "tile": np.float32(tile)}
                if mat.name in FLOWERS:
                    bf = apply_flowers(dict(extra, c=cols), mat.name)
                    cols = bf.pop("c")
                    extra = bf
                if mat.name in BUFFALO:
                    bf = apply_buffalo(dict(extra, c=cols), mat.name)
                    cols = bf.pop("c")
                    extra = bf
            np.savez_compressed(OUT / f"{n}.npz", p=pts.astype(np.float16), c=cols, **extra)
            credits[n] = _credit(f)
            wx = float(np.abs(pts[:, 0]).max())
            # altezza delle spalle: il punto più alto in cui il BUSTO (senza le
            # maniche, che nei modelli scendono inclinate) è largo quasi quanto
            # il massimo
            sh = float(pts[:, 1].max()) - 0.06
            if kind in ("top", "suit", "dress"):
                torso = np.abs(pts[:, 0]) < 0.24
                y0 = pts[:, 1].max() * (0.6 if kind == "dress" else 0.0)   # vestiti: la gonna è più larga
                ys = np.linspace(max(pts[:, 1].min(), y0), pts[:, 1].max(), 60)
                wid = np.array([np.abs(pts[torso & (np.abs(pts[:, 1] - y) < 0.01), 0]).max(initial=0) for y in ys])
                full = ys[wid >= 0.85 * wid.max()]
                if len(full):
                    sh = float(full.max())
            index[n] = {"kind": kind, "top": float(pts[:, 1].max()), "wx": wx, "sh": sh}
            print(kind, n, credits[n])
    (OUT / "CREDITS.json").write_text(json.dumps(credits, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "INDEX.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
