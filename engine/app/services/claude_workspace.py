"""«Disegna un pezzo con Claude Code» (2026-11-29).

Idea dal video «Come far progettare a Claude Code i pezzi da stampare in
3D» (Thehandymandad): Claude Code + OpenSCAD + un file CLAUDE.md con la
«carta d'identita'» della stampante. Qui FabCompass prepara la cartella e
scrive il CLAUDE.md con i dati VERI delle stampanti dell'utente (piatto,
ugello, qualita' disponibili) e, invece di aprire lo slicer, fa preparare
la stampa a FabCompass (POST /api/fdm/jobs): l'utente la ritrova con
anteprima, grammi e checklist. Nessuna IA dentro FabCompass: Claude Code e'
dell'utente (serve un abbonamento Claude a pagamento), OpenSCAD e' gratuito.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import List, Optional

MARKER = "<!-- scritto da FabCompass: rigeneralo da FabCompass se cambi stampanti -->"
FOLDER = "Pezzi su misura"
FILE = "CLAUDE.md"


# laser e CNC (2026-11-30): ognuno nella sua cartella col suo CLAUDE.md
AREAS = {"fdm": FOLDER, "laser": "Disegni laser", "cnc": "Disegni CNC"}


def folder(export_dir: Path, area: str = "fdm") -> Path:
    return export_dir / AREAS.get(area, FOLDER)


def _fmt(v) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return (f"{f:g}").replace(".", ",")


def _quality_lines(presets: List[str]) -> List[str]:
    """Poche qualita' utili (non tutte le 14 della U1): bozza, standard,
    resistente, fine."""
    import re

    def layer(p: str) -> float:
        m = re.match(r"\s*(\d+(?:\.\d+)?)", p)
        return float(m.group(1)) if m else 0.2

    # per ogni nome, la qualita' con lo strato piu' vicino a quello giusto:
    # "0.08mm Standard" della Kobra X e' lentissima, "0.20 Standard" no
    want = (("Standard", 0.20), ("Strength", 0.20), ("Draft", 0.28), ("Fine", 0.12))
    picked: List[str] = []
    for w, h in want:
        cands = [p for p in presets if w.lower() in p.lower() and "extra" not in p.lower()
                 and p not in picked and 0.1 <= layer(p) <= 0.3]
        if cands:
            picked.append(min(cands, key=lambda p: abs(layer(p) - h)))
    if len(picked) < 2:
        for p in sorted(presets, key=lambda p: abs(layer(p) - 0.2)):
            if p not in picked and 0.1 <= layer(p) <= 0.3:
                picked.append(p)
            if len(picked) >= 3:
                break
    return picked or presets[:3]


def build(machines: List[dict], presets: dict, engine_url: str, ui_url: str,
          openscad: Optional[str], material: str = "PLA") -> str:
    today = _dt.date.today().isoformat()
    first = machines[0]["id"] if machines else "fdm_generic"
    L: List[str] = [
        "# CLAUDE.md — la carta d'identità delle mie stampanti 3D",
        "",
        MARKER,
        f"Scritto da FabCompass il {today}. Se cambi stampanti, rigeneralo da FabCompass",
        "(Stampa 3D → Stampa un modello → «Non hai il modello? Fallo disegnare a Claude Code»).",
        "",
        "## Le mie stampanti",
    ]
    for m in machines:
        bed = m.get("bed") or {}
        noz = (m.get("nozzle") or {}).get("diameter", 0.4)
        L.append(f"- **{m.get('name')}** (in FabCompass: `{m['id']}`): piatto {_fmt(bed.get('x'))} × "
                 f"{_fmt(bed.get('y'))} × {_fmt(bed.get('z'))} mm, ugello {_fmt(noz)} mm")
        q = _quality_lines(presets.get(m["id"]) or [])
        if q:
            L.append("  - qualità che puoi scegliere (`process_preset`): " + "; ".join(f"`{x}`" for x in q))
    L += [
        f"- Se non ti dico quale, usa la **{machines[0].get('name') if machines else 'stampante generica'}**.",
        f"- Materiale che uso di solito: {material}.",
        "",
        "## I programmi sul mio computer",
        (f"- OpenSCAD: chiamalo semplicemente `openscad` (quando lavori da FabCompass è già nel PATH); "
         f"se il comando non c'è, il percorso completo è `{openscad}`" if openscad else
         "- OpenSCAD: NON ancora installato. Dimmi di scaricarlo da https://openscad.org/downloads.html "
         "(gratuito) e fermati finché non l'ho installato."),
        f"- FabCompass (prepara la stampa, ha già i profili delle mie stampanti): motore su `{engine_url}`.",
        "- Non serve aprire altri slicer: la stampa la prepara FabCompass.",
        "",
        "## Come lavori",
        "- Tutte le misure sono in millimetri.",
        "- I pezzi si fanno sempre in OpenSCAD, con tutte le misure scritte come variabili in cima al file, "
        "con un nome chiaro (larghezza, profondita, altezza, spessore_pareti…), così si possono cambiare in un "
        "secondo. Metti un commento accanto a ogni variabile che dice cos'è: FabCompass lo mostra come etichetta.",
        "- Ogni pezzo in una sua sottocartella con un nome chiaro (per esempio `vite-m8/vite-m8.scad`).",
        "- Se mi servono incastri o pezzi che entrano in qualcosa, lascia 0,2 mm di gioco per lato, salvo che ti "
        "dica diversamente.",
        "- Pareti mai sotto 1,2 mm. Niente parti a sbalzo oltre 45 gradi se si possono evitare. Il pezzo deve "
        "appoggiare bene sul piatto e starci dentro.",
        "- Se una misura non te l'ho data, chiedimela: non inventarla.",
        "",
        "## Prima di dirmi che è pronto",
        "1. Genera l'STL: `openscad -o pezzo.stl pezzo.scad`.",
        "2. Fai un'immagine e guardala: `openscad -o pezzo.png --imgsize=900,700 --viewall --autocenter "
        "pezzo.scad`. Se qualcosa non torna, correggilo.",
        "3. Controlla che il file sia chiuso, senza buchi, e che le misure siano quelle che ti ho dato.",
        "",
        "## La stampa (la prepara FabCompass)",
        "Scegli tu le impostazioni in base a cosa deve fare il pezzo: qualità (`process_preset`, fra quelle "
        "sopra) e supporti (`supports`: `auto`, `on` o `off`). Dimmi in una riga cosa hai scelto e perché.",
        "",
        "Poi fai preparare la stampa a FabCompass (deve essere aperto):",
        "```",
        f'curl -s -F "file=@pezzo.stl" -F "machine_id={first}" "{engine_url}/api/fdm/jobs?supports=auto&process_preset=NOME%20QUALITA"',
        "```",
        "Risponde con un JSON: il campo `id` è il lavoro. Controlla ogni 5 secondi "
        f"`curl -s {engine_url}/api/fdm/jobs/ID` finché `status` è `ready` (pronto) o `error` (leggi `error` e "
        "correggi). Di solito ci vogliono da 20 secondi a qualche minuto.",
        "",
        f"Quando è pronto dimmi di aprire **{ui_url}/fdm?job=ID**: lì vedo l'anteprima, i grammi, il costo e la "
        "checklist, e la mando io alla stampante.",
        "",
        "**Non mandare mai in stampa da solo**: non usare gli indirizzi `/send`, `/queue` o simili di FabCompass. "
        "Solo `/api/fdm/jobs` per preparare.",
        "",
        "## Pezzi per il laser o la CNC",
        "Se ti chiedo un pezzo da tagliare o incidere (laser o CNC), fallo 2D in OpenSCAD e salva l'SVG in mm: "
        "`openscad -o pezzo.svg pezzo.scad`. Poi dimmi di aprirlo in FabCompass: Laser → «Dal tuo disegno», "
        "oppure CNC.",
        "",
        "## Misure da cambiare dopo",
        "Il file `.scad` lo posso aprire anche io in FabCompass (Stampa un modello): mi mostra le variabili in "
        "cima al file come caselle e posso cambiarle senza richiedertelo.",
    ]
    return "\n".join(L) + "\n"


def build_flat(area: str, machines: List[dict], engine_url: str, openscad: Optional[str]) -> str:
    """CLAUDE.md per i disegni 2D del laser o della CNC (2026-11-30)."""
    laser = area == "laser"
    today = _dt.date.today().isoformat()
    what = "laser" if laser else "CNC (fresatrice)"
    L: List[str] = [
        f"# CLAUDE.md — i miei disegni per il {what}",
        "",
        MARKER,
        f"Scritto da FabCompass il {today}: lo riscrive da solo ogni volta che chiedi un disegno da FabCompass.",
        "",
        "## Le mie macchine",
    ]
    for m in machines:
        bed = m.get("bed") or {}
        L.append(f"- **{m.get('name')}**: area di lavoro {_fmt(bed.get('x'))} × {_fmt(bed.get('y'))} mm")
    if not machines:
        L.append("- (nessuna macchina configurata: tieni il disegno entro 200 × 200 mm)")
    L += [
        "",
        "## I programmi sul mio computer",
        (f"- OpenSCAD: chiamalo semplicemente `openscad` (quando lavori da FabCompass è già nel PATH); "
         f"se il comando non c'è, il percorso completo è `{openscad}`" if openscad else
         "- OpenSCAD: NON ancora installato. Dimmi di scaricarlo da https://openscad.org/downloads.html "
         "(gratuito) e fermati finché non l'ho installato."),
        f"- FabCompass: motore su `{engine_url}`. È FabCompass che poi prepara il lavoro per la macchina.",
        "",
        "## Come lavori",
        "- Tutte le misure sono in millimetri. Il disegno è **2D** (square, circle, polygon, text, offset…): "
        "niente linear_extrude.",
        "- Le misure come variabili in cima al file, con un nome chiaro e un commento accanto che dice cos'è.",
        "- Ogni disegno in una sua sottocartella con un nome chiaro senza spazi (per esempio "
        "`targa-cane/targa-cane.scad`).",
        "- Le linee da **tagliare** (contorno del pezzo e fori) e quelle da **incidere** (scritte, decorazioni) "
        "vanno separate. Nel file metti in cima `parte = 0; // 0 = tutto, 1 = da tagliare, 2 = da incidere` "
        "e in fondo:",
        "```",
        "module taglio() { /* contorno e fori */ }",
        "module incisione() { /* scritte e decorazioni */ }",
        "if (parte == 1) taglio();",
        "else if (parte == 2) incisione();",
        "else { taglio(); incisione(); }",
        "```",
        "- Per le scritte usa `text(..., font=\"Liberation Sans:style=Bold\", halign=\"center\", valign=\"center\")`.",
        "- Metti `$fn = 64;` in cima al file: cerchi e angoli arrotondati vengono lisci.",
    ]
    if laser:
        L += [
            "- Il laser brucia circa 0,15 mm di materiale: per gli incastri (scatole, pezzi da infilare) metti "
            "una variabile `gioco = 0.1` e chiedimi lo spessore del materiale.",
            "- Scritte da incidere alte almeno 4 mm; linee sottili almeno 0,5 mm se devono restare in piedi.",
            "- Per le scatole con incastri a dita FabCompass ha già un generatore (Laser → Idee → Scatola): "
            "se mi serve solo una scatola, dimmelo.",
        ]
    else:
        L += [
            "- La fresa è tonda: gli angoli interni non possono essere più stretti del suo raggio. Usa "
            "`fresa = 3.175; // diametro della fresa` e arrotonda gli angoli interni con "
            "`offset(r=-fresa/2) offset(delta=fresa/2)` applicato al pezzo intero (fori compresi).",
            "- Fori almeno 0,5 mm più grandi della fresa; pezzi distanti fra loro almeno 2 volte la fresa.",
            "- Scritte da incidere alte almeno 6 mm, con tratti larghi almeno quanto la fresa da incisione.",
            "- Chiedimi lo spessore del materiale se il pezzo deve incastrarsi in qualcosa.",
        ]
    L += [
        "- Se una misura non te l'ho data, chiedimela: non inventarla.",
        "",
        "## Prima di dirmi che è pronto",
        "1. Esporta le due parti (salta quella che non c'è):",
        "   `openscad -D parte=1 -o taglio.svg pezzo.scad` e `openscad -D parte=2 -o incisione.svg pezzo.scad`",
        "2. Fai unire e controllare il disegno a FabCompass (le parti sono relative a questa cartella):",
        "```",
        f'curl -s "{engine_url}/api/claude/drawing?area={area}&out=nome/nome.svg&cut=nome/taglio.svg&engrave=nome/incisione.svg"',
        "```",
        "   Risponde con le misure, il numero di forme e gli avvisi, e crea `nome/nome.png`: la foto del "
        "disegno come lo vede la macchina (rosso = taglio, blu = incisione). **Guardala** e correggi se "
        "qualcosa non torna; leggi gli avvisi.",
        "3. Quando è giusto, scrivi su una riga da sola `ORCAFORGE_DRAWING=nome/nome.svg`.",
        "",
        "Potenza, velocità, profondità e la fresa li sceglie la persona in FabCompass nei passi successivi: "
        "tu puoi solo consigliarli in una riga. **Non comandare mai la macchina** e non usare altri indirizzi "
        "di FabCompass oltre a `/api/claude/drawing`.",
    ]
    return "\n".join(L) + "\n"


def write(target: Path, text: str) -> dict:
    """Scrive CLAUDE.md; se c'era una versione modificata a mano la tiene
    come CLAUDE.md.bak (mai persa)."""
    target.mkdir(parents=True, exist_ok=True)
    f = target / FILE
    backup = None
    if f.exists():
        old = f.read_text(encoding="utf-8", errors="replace")
        if old != text:
            backup = target / (FILE + ".bak")
            backup.write_text(old, encoding="utf-8")
    f.write_text(text, encoding="utf-8")
    return {"path": str(target), "file": str(f), "backup": str(backup) if backup else None}
