"""Miniature delle scelte del pupazzetto a kit (frontend/public/figure/).

Per ogni scelta (capelli, barba, occhiali, occhi, bocca...) costruisce lo
stesso pupazzetto di prova, disegnato qui (nessuna foto di persone vere),
cambiando solo quella parte, e salva il primo piano della testa (o la figura
intera per collo, maniche e sotto).

    cd engine
    .venv/Scripts/python.exe scripts/make_figure_thumbs.py [chiave ...]
"""

import base64
import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
only = set(a for a in sys.argv[1:] if "=" not in a)
only_vals = set(a.split("=",1)[1] for a in sys.argv[1:] if "=" in a)
sys.argv = sys.argv[:1]

import make_recipe_thumbs as T                       # noqa: E402
from app.services import depth as D                  # noqa: E402
from app.services.fdm import cutout                  # noqa: E402
from app.services.fdm import figure_kit as K         # noqa: E402
from app.services.fdm import signs3d as S            # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "figure"
SIZE = 160

SKIN, HAIR, SHIRT, PANTS, SHOE, EYE = (242, 196, 160), (90, 50, 30), (40, 150, 90), (40, 60, 150), (40, 40, 40), (0, 0, 0)


def figurina(beard: bool = False) -> Image.Image:
    im = Image.new("RGB", (300, 600), "white")
    d = ImageDraw.Draw(im)
    d.ellipse((70, 20, 230, 200), fill=SKIN)
    d.chord((70, 20, 230, 200), 180, 360, fill=HAIR)
    d.ellipse((115, 120, 135, 140), fill=EYE)
    d.ellipse((165, 120, 185, 140), fill=EYE)
    if beard:                                           # barba scura sul mento
        d.chord((70, 20, 230, 200), 25, 155, fill=(35, 25, 20))
    d.rectangle((140, 195, 160, 215), fill=SKIN)
    d.rectangle((100, 210, 200, 390), fill=SHIRT)
    d.rectangle((70, 220, 92, 360), fill=SKIN)
    d.rectangle((208, 220, 230, 360), fill=SKIN)
    d.rectangle((70, 210, 230, 228), fill=SHIRT)
    d.rectangle((105, 390, 145, 560), fill=PANTS)
    d.rectangle((155, 390, 195, 560), fill=PANTS)
    d.rectangle((100, 560, 148, 580), fill=SHOE)
    d.rectangle((152, 560, 200, 580), fill=SHOE)
    return im


IMGS = {}


def _b64(im) -> str:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


for _beard in (False, True):
    _im = figurina(_beard)
    IMGS[_b64(_im)] = (_im, (np.asarray(_im) < 245).any(-1))


def _mask(data, mode="auto"):
    im, mk = IMGS[base64.b64encode(data).decode()]
    return mk, im, "modello"


cutout.subject_mask = _mask
B64, B64_BEARD = list(IMGS)


def _no_depth(_im):
    raise RuntimeError("niente profondità per le miniature")


D.estimate = _no_depth
K.STEP_PREVIEW = 0.4                                  # dettagli sottili (stanghette) visibili

BASE = {"image": B64, "height": 80, "base": "piatto", "chi": "uomo", "capelli": "corti", "barba": "no",
        "occhiali": "no", "sotto": "pantaloni", "maniche": "corte"}
FACE = ("capelli", "barba", "guance", "cappello", "occhiali", "occhi", "sopracciglia", "bocca", "naso", "orecchie", "forma_testa")
BODY = ("collo", "maniche", "sotto")
CHOICES = {
    "capelli": [v for v in K.HAIR if v != "auto"],
    "barba": [v for v in K.BEARD if v != "auto"],
    "guance": list(K.CHEEKS),
    "cappello": list(K.HATS),
    "maglia_m": ["no"] + [n for n, v in K.clothes_index().items() if v["kind"] in ("top", "dress", "suit")],
    "sotto_m": ["no"] + [n for n, v in K.clothes_index().items() if v["kind"] == "bottom"],
    "scarpe_m": ["no"] + [n for n, v in K.clothes_index().items() if v["kind"] == "shoes"],
    "occhiali": [v for v in K.GLASSES if v != "auto"],
    "occhi": list(K.EYES), "sopracciglia": list(K.BROWS), "bocca": list(K.MOUTH),
    "naso": list(K.NOSE), "orecchie": list(K.EARS),
    "forma_testa": ["tonda", "normale", "squadrata"],
    "collo": [v for v in K.NECK if v != "auto"],
    "maniche": ["lunghe", "corte"],
    "sotto": ["pantaloni", "pantaloncini", "gonna", "vestito"],
}
# per far vedere bene la parte: orecchie e naso senza capelli che coprono
EXTRA = {"orecchie": {"capelli": "rasati"}, "sopracciglia": {"capelli": "rasati"}, "barba": {"image": B64_BEARD},
         "guance": {"image": B64_BEARD, "barba": "corta", "capelli": "rasati"}}
# vestiti: inquadratura sulla parte che cambia (frazioni dell'altezza)
BODY_CROP = {"collo": (0.22, 0.6), "maniche": (0.25, 0.75), "sotto": (0.45, 1.0),
             "maglia_m": (0.2, 0.85), "sotto_m": (0.45, 1.0), "scarpe_m": (0.78, 1.0)}


def render(params: dict, key: str) -> Image.Image:
    m = S.build("pupazzetto", params, preview=True)
    parts = [(np.asarray(pt.mesh[0], float)[np.asarray(pt.mesh[1], int)], T.hexrgb(m.colors[pt.color]))
             for pt in m.parts]
    az = -60 if key == "orecchie" else (-40 if key == "naso" else -18)
    big = T.render3d(parts, az, 6, out_size=(900, 1200)).convert("RGBA")
    bb = big.getbbox()
    if key in FACE:
        h = int((bb[3] - bb[1]) * 0.4)
        crop = big.crop((bb[0], bb[1], bb[2], bb[1] + h))
    else:
        f0, f1 = BODY_CROP[key]
        hh = bb[3] - bb[1]
        crop = big.crop((bb[0], bb[1] + int(hh * f0), bb[2], bb[1] + int(hh * f1)))
    w, h = crop.size
    side = max(w, h)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.alpha_composite(crop, ((side - w) // 2, (side - h) // 2))
    return sq.resize((SIZE, SIZE), Image.LANCZOS)


# vestiti dei modelli: la foto del capo da vinish.dev (CC BY 4.0), che si
# riconosce subito; sul pupazzetto di prova pantaloni e scarpe sembravano
# tutti uguali (2026-12-03)
VINISH_FOLDER = {"shoes": "shoes", "bottom": "pants-shorts-and-skirts", "top": "shirts-and-tops",
                 "dress": "dresses", "suit": "suits-and-uniforms"}


def buffalo_photo(im: Image.Image) -> Image.Image:
    """Flanella: sul pupazzetto è a quadri rossi e neri (vedi
    import_vinish_clothes.BUFFALO); la foto la ricoloro uguale, tenendo le
    ombre della foto."""
    from PIL import ImageFilter
    import import_vinish_clothes as I
    c1, c2 = (np.array(c, np.float32) for c in I.BUFFALO["Flannel_Red"])
    a = np.asarray(im, np.float32)
    lum = a[..., :3].mean(-1)
    blur = np.asarray(Image.fromarray(lum.astype(np.uint8)).filter(ImageFilter.GaussianBlur(25)), np.float32)
    shade = np.clip(blur / max(float(np.percentile(blur[a[..., 3] > 0], 90)), 1.0), 0.35, 1.15)[..., None]
    bb = im.getbbox()
    cell = max(4, (bb[2] - bb[0]) // 9)
    yy, xx = np.mgrid[0:a.shape[0], 0:a.shape[1]]
    sel = ((xx // cell + yy // cell) % 2 == 0)[..., None]
    rgb = np.where(sel, c1 * 1.25, c2 + 10) * shade
    out = a.copy()
    out[..., :3] = np.clip(rgb, 0, 255)
    return Image.fromarray(out.astype(np.uint8), "RGBA")


def model_thumb(slug: str) -> Image.Image:
    import io
    import httpx
    kind = K.clothes_index()[slug]["kind"]
    url = f"https://models.vinish.dev/{VINISH_FOLDER[kind]}/{slug}.webp"
    r = httpx.get(url, timeout=30, headers={"User-Agent": "FabCompass"})
    r.raise_for_status()
    im = Image.open(io.BytesIO(r.content)).convert("RGBA")
    if slug == "flannel-shirt":
        im = buffalo_photo(im)
    crop = im.crop(im.getbbox())
    w, h = crop.size
    side = int(max(w, h) * 1.08)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.alpha_composite(crop, ((side - w) // 2, (side - h) // 2))
    return sq.resize((SIZE, SIZE), Image.LANCZOS)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for key, vals in CHOICES.items():
        if only and key not in only:
            continue
        for v in vals:
            if only_vals and v not in only_vals:
                continue
            if key.endswith("_m") and v != "no":
                im = model_thumb(v)
            else:
                params = dict(BASE, **EXTRA.get(key, {}), **{key: v})
                im = render(params, key)
            path = OUT / f"{key}-{v}.webp"
            im.save(path, "WEBP", quality=85)
            print(path.name, flush=True)


if __name__ == "__main__":
    main()
