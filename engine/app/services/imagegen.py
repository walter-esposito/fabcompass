"""Immagini con FLUX.2 [klein] 4B sul PC (2026-11-24), modello facoltativo
"imagegen" (services/optional_models.py), eseguito da stable-diffusion.cpp.

Due usi, pensati per "Oggetto 3D da foto" (TripoSR ricostruisce bene solo
soggetti ripresi di fronte, interi, su fondo semplice):
- frontal(foto): la stessa cosa della foto, girata verso la camera, intera,
  su fondo bianco (la foto di lato faceva uscire un occhio diverso dall'altro);
- from_text(descrizione): un'immagine nuova da una frase ("gufo stilizzato").

Il programma (build Vulkan) sceglie da solo la scheda video, anche da 2 GB
(carica il modello a pezzi): sul PC di sviluppo (NVIDIA T500) 45-60 s a
immagine; solo processore ~9 min. Se la scheda video fallisce si riprova
sul processore."""

from __future__ import annotations

import hashlib
import io
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from PIL import Image

from . import optional_models as OM
from .fdm import cutout

MODEL = "imagegen"
SIZE = 512
STEPS = 4
TIMEOUT_S = 40 * 60

FRONT_PROMPT = ("the same object as in the reference image, turned to face the camera directly, "
                "symmetrical front view, whole object fully visible, centered, same colors and details, "
                "plain white background, soft even studio lighting, no shadows")
TEXT_STYLE = (", a single object, collectible figurine, whole object fully visible, front view, centered, "
              "simple clear shapes and flat colors, plain white background, soft even studio lighting")
# Stile dell'immagine da descrizione secondo il campo che la riceve
# (2026-11-25: l'aiuto con l'IA anche sotto le altre foto dell'app):
# (inizio della frase, fine della frase)
TEXT_STYLES = {
    # oggetto 3D da foto: una figurina intera, di fronte
    "oggetto": ('an object described in Italian or English as: "{d}"', TEXT_STYLE),
    # sagoma: il soggetto intero e ben staccato dallo sfondo (con "fondo bianco" un
    # astronauta usciva a linee bianche su bianco: niente da ritagliare)
    "sagoma": ('the subject described in Italian or English as: "{d}"',
               ", a single subject, whole body fully visible from head to toe, front view, centered, "
               "full color cartoon illustration with solid saturated colors and a bold dark outline, "
               "plain uniform light gray background, the subject stands out clearly from the background"),
    # formine, timbri, stencil, loghi: le parti scure diventano forma o buchi
    "disegno": ('a simple drawing of what is described in Italian or English as: "{d}"',
                ", bold solid black shapes and thick clean black lines on a pure white background, "
                "flat 2D icon style, high contrast, no gray, no shading, no text, single centered design, "
                "whole design fully visible with white margin"),
    # litofanie, foto incise, rilievi, puzzle: una bella foto
    "foto": ('a photograph of what is described in Italian or English as: "{d}"',
             ", realistic photo, sharp focus, soft even lighting, good contrast, clear details, "
             "subject well centered and fully in frame"),
}

_LOCK = threading.Lock()
_CACHE: "OrderedDict[str, bytes]" = OrderedDict()


def _need() -> None:
    if not OM.ready(MODEL):
        raise ValueError("Questa funzione è facoltativa: prima scarica il modello "
                         "(pulsante «Scarica il modello»).")


def _exe() -> Path:
    """sd-cli estratto dallo zip scaricato (una volta)."""
    name = OM.files(MODEL)[0][0]
    dest = cutout.MODELS_DIR / OM.MODELS[MODEL]["dirs"][0]
    exe_name = "sd-cli.exe" if sys.platform.startswith("win") else "sd-cli"
    found = list(dest.rglob(exe_name)) if dest.exists() else []
    if not found:
        tmp = dest.with_name(dest.name + ".tmp")
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(OM.path(MODEL, name)) as z:
            root = tmp.resolve()
            for m in z.infolist():
                target = (tmp / m.filename).resolve()
                if root not in target.parents and target != root:
                    raise ValueError("Archivio del programma non valido.")
            z.extractall(tmp)
        shutil.rmtree(dest, ignore_errors=True)
        tmp.replace(dest)
        found = list(dest.rglob(exe_name))
        if not found:
            raise ValueError("Programma per le immagini non trovato nell'archivio scaricato.")
        if not sys.platform.startswith("win"):
            for f in found[0].parent.iterdir():
                f.chmod(f.stat().st_mode | 0o111)
    return found[0]


def _square_png(data: bytes, side: int = 1024) -> bytes:
    """Foto -> PNG RGB quadrata su fondo bianco (lato <= side)."""
    im = Image.open(io.BytesIO(data))
    im = im.convert("RGBA")
    w, h = im.size
    s = max(w, h)
    canvas = Image.new("RGBA", (s, s), (255, 255, 255, 255))
    canvas.alpha_composite(im, ((s - w) // 2, (s - h) // 2))
    canvas = canvas.convert("RGB")
    if s > side:
        canvas = canvas.resize((side, side), Image.LANCZOS)
    buf = io.BytesIO()
    canvas.save(buf, "PNG")
    return buf.getvalue()


def generate(prompt: str, ref: Optional[bytes] = None, seed: int = 42) -> bytes:
    """PNG 512x512 da FLUX.2 klein (4 passi); ref = immagine da modificare."""
    _need()
    key = hashlib.sha1(prompt.encode() + b"\0" + (ref or b"") + str(seed).encode()).hexdigest()
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    with _LOCK:
        exe = _exe()
        with tempfile.TemporaryDirectory(prefix="orcaforge-img-") as td:
            out = Path(td) / "out.png"
            cmd = [str(exe),
                   "--diffusion-model", str(OM.path(MODEL, OM.files(MODEL)[1][0])),
                   "--llm", str(OM.path(MODEL, OM.files(MODEL)[2][0])),
                   "--vae", str(OM.path(MODEL, OM.files(MODEL)[3][0])),
                   "-p", prompt, "--cfg-scale", "1.0", "--steps", str(STEPS),
                   "-W", str(SIZE), "-H", str(SIZE), "-s", str(int(seed)), "-o", str(out)]
            if ref is not None:
                rp = Path(td) / "ref.png"
                rp.write_bytes(_square_png(ref))
                cmd += ["-r", str(rp)]
            log = ""
            # prima con la scheda video (scelta dal programma), poi solo processore
            for extra in ([], ["--backend", "cpu"]):
                out.unlink(missing_ok=True)
                try:
                    r = subprocess.run(cmd + extra, cwd=td, capture_output=True, timeout=TIMEOUT_S,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    log = (r.stdout + r.stderr).decode("utf-8", "replace")
                except subprocess.TimeoutExpired:
                    log = "tempo scaduto"
                    continue
                if r.returncode == 0 and out.exists() and out.stat().st_size > 0:
                    break
            if not out.exists() or out.stat().st_size == 0:
                last = [ln for ln in log.splitlines() if ln.strip()][-3:]
                raise ValueError("Non sono riuscito a creare l'immagine. " + " | ".join(last)[-300:])
            png = out.read_bytes()
    _CACHE[key] = png
    while len(_CACHE) > 6:
        _CACHE.popitem(last=False)
    return png


def frontal(photo: bytes, seed: int = 42) -> bytes:
    """La stessa cosa della foto, di fronte, intera, su fondo bianco."""
    return generate(FRONT_PROMPT, ref=photo, seed=seed)


def from_text(description: str, seed: int = 42, style: str = "oggetto") -> bytes:
    """Immagine nuova da una descrizione (anche in italiano), nello stile
    che serve al campo che la riceve (TEXT_STYLES)."""
    if style not in TEXT_STYLES:
        raise ValueError("Stile dell'immagine sconosciuto.")
    d = " ".join(description.split())[:400].replace('"', "'")
    if not d:
        raise ValueError("Scrivi cosa vuoi ottenere, per esempio «un gufo stilizzato».")
    # il modello capisce meglio l'inglese: "un gufo stilizzato" da solo usciva
    # un pinguino; dirgli che la frase può essere in italiano basta (2026-11-24)
    head, tail = TEXT_STYLES[style]
    return generate(head.format(d=d) + tail, seed=seed)


# Pupazzetto da foto (2026-12-01): la persona della foto diventa una
# figurina di vinile con la testa grande, intera e di fronte, poi TripoSR.
# Provato su persone generate: senza dettagli il modello piccolo perde la
# persona (un uomo e' diventato una donna, niente occhiali ne' barba); se si
# nominano "barba o occhiali, se ci sono" li mette a tutti. Quindi i
# dettagli li sceglie l'utente (pulsanti) e si nominano SOLO quelli scelti.
FIGURINE_PROMPT = (
    "Turn the person in the reference image into a cute stylized vinyl toy figure that clearly looks like them: "
    "same face, same hairstyle, same hair length and hair color, same skin tone, same clothes and colors.{extra} "
    "Figure style: oversized head about as big as the body, small simple body, standing straight on both feet, "
    "whole figure fully visible from head to feet, front view, centered, large simple dark eyes, smooth matte "
    "plastic, simple clean shapes, plain white background, soft even studio lighting, no shadows")

FIGURINE_DETAILS = {
    "chi": {"donna": "a woman", "uomo": "a man", "bambina": "a little girl", "bambino": "a little boy",
            "ragazza": "a teenage girl", "ragazzo": "a teenage boy"},
    "capelli": {"corti": "short hair", "medi": "medium length hair", "lunghi": "long loose hair",
                "coda": "long hair tied in a ponytail", "raccolti": "hair tied up in a bun",
                "ricci": "curly hair", "calvo": "bald head, no hair"},
    "colore": {"neri": "black", "castani": "brown", "biondi": "blonde", "rossi": "red", "grigi": "gray",
               "bianchi": "white"},
    "barba": {"no": "", "corta": "a short beard", "lunga": "a long beard", "baffi": "a mustache"},
    "occhiali": {"no": "", "si": "glasses"},
}


def figurine_details(d: Optional[dict]) -> str:
    """Dettagli scelti dall'utente -> frase inglese (solo quelli scelti:
    nominare "barba" o "occhiali" li fa comparire)."""
    d = d or {}
    for k, v in d.items():
        if k == "altro":
            continue
        if k not in FIGURINE_DETAILS or (v and v not in FIGURINE_DETAILS[k]):
            raise ValueError(f"Dettaglio non valido: {k}")
    who = FIGURINE_DETAILS["chi"].get(d.get("chi") or "", "a person")
    with_ = []
    hair = FIGURINE_DETAILS["capelli"].get(d.get("capelli") or "")
    col = FIGURINE_DETAILS["colore"].get(d.get("colore") or "")
    if hair and d.get("capelli") != "calvo":
        with_.append(f"{col} {hair}".strip() if col else hair)
    elif hair:
        with_.append(hair)
    elif col:
        with_.append(f"{col} hair")
    for k in ("barba", "occhiali"):
        x = FIGURINE_DETAILS[k].get(d.get(k) or "")
        if x:
            with_.append(x)
    out = f" Details: {who}" + (" with " + ", ".join(with_) if with_ else "") + "."
    extra = " ".join(str(d.get("altro") or "").split())[:200].replace('"', "'")
    if extra:
        out += f' Also, described in Italian or English: "{extra}".'
    return out if (d.get("chi") or with_ or extra) else ""


def figurine(photo: bytes, details: Optional[dict] = None, seed: int = 42) -> bytes:
    """La persona della foto come pupazzetto con la testa grande."""
    return generate(FIGURINE_PROMPT.format(extra=figurine_details(details)), ref=photo, seed=seed)


# Foto «a fumetto» per i mattoncini (2026-12-09, idea dell'utente): la stessa
# foto ridisegnata a zone di colore piatte e bordi netti, cosi' ogni
# bottoncino cade su un colore pieno. Si nominano gli accessori colorati
# perche' il modello piccolo tende a spegnerli (le cuffie arancioni).
CARTOON_PROMPT = (
    "Redraw the reference image as a clean flat cartoon illustration with the same composition, framing "
    "and subject: same face, same expression, same hairstyle, same clothes and accessories. Large areas of "
    "solid flat color, bold clean dark outlines, no gradients, no texture, no photo noise, at most two tones "
    "per area. Keep the original colors but make them clear and vivid; every colored object (clothes, "
    "headphones, glasses, hats, toys) keeps its own distinct color. Simple plain background in one soft color. "
    # 2026-12-09: a 48 bottoncini la bocca usciva un trattino; chiedere un
    # contorno spesso sulla bocca faceva comparire baffi che non c'erano;
    # la bocca grande e aperta era troppo: sorriso sottile ma pieno di colore
    "The picture will be shrunk to a small mosaic, so if there is a face draw the mouth so it is easy to read: "
    "a natural smile with fairly thin lips, not a big open mouth: a clear solid red or pink smile line, "
    "a bit thicker than the eyebrows, as wide as in the photo. Do not add anything that "
    "is not in the reference image: no extra facial hair, no extra accessories; keep every accessory complete.")


def cartoon(photo: bytes, seed: int = 42) -> bytes:
    """La foto ridisegnata a fumetto (colori pieni, bordi netti)."""
    return generate(CARTOON_PROMPT, ref=photo, seed=seed)


def timed(fn, *args, **kw):
    t = time.time()
    png = fn(*args, **kw)
    return png, time.time() - t
