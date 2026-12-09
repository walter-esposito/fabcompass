# Foto → stampa 3D (litofania, foto a strati, colore)

Analisi del 2026-11-15 e stato di avanzamento. Scheda **Stampa 3D → Foto**
(frontend `features/fdm/PhotoGenerator.tsx`, engine `services/fdm/photo3d.py`).

## Stato

| Fase | Contenuto | Stato |
|---|---|---|
| 1 | Litofania (piatta in piedi/sdraiata, curva, lampada a cilindro) + JPEG + bobina chiara da Spoolman | **FATTA** (2026-11-15) |
| 2 | Foto a strati in scala di grigi (2–4 filamenti, cambi per altezza) + bobine da Spoolman | **FATTA** (2026-11-15) |
| 2b | **Litofania a colori** CMY + bianco (4 filamenti, in controluce) + bobine da Spoolman | **FATTA** (2026-11-15) |
| 3 | Foto a colori «a mosaico» (foto ridotta ai colori delle bobine, stampata piatta a filo) | FATTO (2026-11-21) |
| 4 | Foto a colori a strati CMY + bianco **da guardare con la luce normale** (non in controluce), con calibrazione della trasparenza dei filamenti | FATTO (2026-11-21) |
| 5 | Colori misti / sfumature (FullSpectrum, ora dentro OrcaSlicer 2.5) | FATTO (2026-11-21), scheda Stampa |

**Fase 5 (2026-11-21).** OrcaSlicer 2.5.0 (novembre 2026) ha portato il «color
mixing» nella versione ufficiale (PR 15347, da BambuStudio/FullSpectrum),
anche da riga di comando. FabCompass lo usa in `fdm/mixcolor.py`: il modello
(STL/OBJ) diventa un 3MF con il pezzo su uno slot filamento **virtuale**
(`filament_is_mixed`, `filament_mixed_components` "1,2",
`filament_mixed_sublayer_ratios`, `filament_mixed_gradient` +
`_range`), più `enable_mixed_color_sublayer` nel processo. Verificato con
slicing reale su U1: misto 50% = strati alterni T0/T1; sfumatura 90%→10%
= rosso 84% in basso, 17% in cima (spessore dei sotto-strati). Il colore
si mescola sulle pareti; la faccia in cima mostra l'ultimo strato.
Serve una stampante con più testine (o AMS, con tanto spreco).

Fasi 3 e 4 (2026-11-21, `engine/app/services/fdm/photo_color.py`):

- **Mosaico**: k-means in Lab sui colori della foto (o le bobine di Spoolman con l'errore
  medio minore, scelta golosa + scambi); tasselli di 0,4–0,8 mm, filtro di moda 3x3 che toglie
  i tasselli isolati (o puntinatura Floyd-Steinberg); lastra = primo colore, gli altri colori
  sono parti a voxel profonde 0,6 mm nella faccia; faccia sul piatto (a specchio) di default.
  Slice reale U1: T0-T3 solo nei primi 3 strati, poi solo la lastra.
- **CMY + bianco a luce normale**: base bianca 1 mm, poi per pixel strati di ciano, magenta e
  giallo (0,08 mm). Modello per strato: copertura a = 1 - 0,05^(h/TD), filtro (C/255)^(2h/TD),
  colore = a*C + (1-a)*sotto*filtro. Per pixel la combinazione di strati (gradini fitti vicino
  a zero) piu' vicina in Lab. TD misurato con la stampa di prova: 3 file di 12 gradini + blocco
  pieno, l'utente scrive il primo gradino uguale al blocco (TD = gradino x 0,08), ricordato nel
  browser. Limite noto: i colori molto chiari e poco saturi finiscono nel bianco (il primo
  strato e' gia' un salto). Non ancora stampato: verificato con slice reale U1.

## 1. Litofania (fatta)

- La foto diventa una lastra di spessore variabile: nero → `max_t` (3 mm),
  bianco → `min_t` (0,8 mm). In controluce si vede la foto.
- Forme:
  - **piatta**: in piedi con piedino d'appoggio (più dettaglio, consigliata) o sdraiata;
  - **curva**: arco, 120° di default;
  - **lampada**: cilindro chiuso ad anello, la larghezza è la circonferenza.
- Cornice opzionale di 3 mm allo spessore massimo; negativo; autocontrasto.
- Mesh: griglia sull'immagine (passo 0,25 mm, al massimo 250k punti) →
  «foglio» chiuso (superficie in rilievo, fondo, pareti), vettoriale con
  numpy. Orientamento delle facce verificato col volume con segno; i test
  controllano che ogni lato sia condiviso da 2 triangoli opposti.
- Stampa:
  - 3MF assemblato (un oggetto, `--arrange`);
  - impostazioni imposte allo slicer (`process_overrides.process_set`):
    `layer_height 0.12`, `sparse_infill_density 100%`, `wall_loops 3`.
- Verifica: slice reale su Kobra X, 637 strati da 0,12 mm, riempimento 100%.
- Anteprima:
  - modello leggero (STL binario, 25k punti);
  - immagine simulata in controluce (trasmissione ~ e^(−1,3·t));
  - grammi stimati (PLA 1,24 g/cm³).

## 2. Foto a strati in scala di grigi (fatta)

- Tecnica «alla HueForge»: rilievo sdraiato, più alto dove la foto è
  chiara; il filamento cambia a quote precise, dal più scuro al più chiaro.
- Un solo modello 3D. I cambi sono scritti nel 3MF in
  `Metadata/custom_gcode_per_layer.xml` (formato Bambu/Orca).
- **Verificato con la CLI di OrcaSlicer 2.4.2 (Kobra X)**:
  - `type="2"` (tool change, mode `MultiAsSingle`) → T1/T2 esattamente
    sullo strato la cui cima è `top_z`;
  - cambio a mano → `type="1"` (pausa → `machine_pause_gcode`, M600 sulla
    Kobra X) con **un solo** filamento nel progetto, mode `SingleExtruder`;
  - con più filamenti nel progetto le pause vengono ignorate, e il tipo 0
    («color change») non scrive niente perché `color_change_gcode` è vuoto
    nei profili.
- Quote:
  - base del primo colore 0,6 mm, altezza massima 2,4 mm;
  - strati da 0,12 mm con primo strato da 0,2 mm;
  - le quote si allineano alla cima degli strati (`photo3d.color_bands` /
    `layer_changes`).
- Simulazione: ogni colore copre quello sotto in proporzione allo spessore
  (`td` = 1,5 mm, stima).
- Il 3MF scrive anche `Metadata/project_settings.config` con i colori dei
  filamenti: ora arrivano nel G-code (prima erano tutti #FFFFFF). Vale
  anche per QR/Biglietto/Portachiavi.

## 2b. Litofania a colori CMY + bianco (fatta)

- Stampata sdraiata. Sul piatto c'è una **zona colore** di 3 fasce da
  `layers` strati (0,1 mm, primo strato 0,2): ciano, poi magenta, poi
  giallo. Sopra c'è la litofania bianca (spessore da K = 1 − max(R,G,B)).
- Separazione per pixel (griglia 0,4 mm ≈ ugello):
  - K va nello spessore del bianco;
  - C, M e Y «puliti» = (1 − canale − K) / (1 − K);
  - strati del colore = round(valore × layers);
  - intensità: Tenui 3, Normali 5, Carichi 7 strati.
- Geometria:
  - il bianco è una lastra piena da 0 alla cima (parte 1);
  - ciano, magenta e giallo sono solidi a **voxel** (`photo3d.voxel_mesh`:
    facce solo verso voxel vuoti, nodi condivisi, chiusi) DENTRO la lastra
    (parti 2-4);
  - le sovrapposizioni le risolve OrcaSlicer (vince la parte successiva).
- **Verificato con slice reale (Kobra X)**:
  - T1 da 0,2 a 0,6 mm, T2 da 0,7 a 1,1, T3 da 1,2 a 1,6, sopra solo T0;
  - strato 0,1 mm, riempimento 100%;
  - colori `#FFFFFF;#00AEEF;#EC008C;#FFF200` nel G-code.
- Serve una stampante a 4 colori: il cambio a mano non è proponibile,
  perché ci sono cambi a ogni strato della zona colore.
- Simulazione: la luce della litofania bianca moltiplicata per i filtri
  dei colori scelti. È approssimata: la resa vera dipende dalla
  trasparenza dei filamenti.
- Spoolman: `suggest_cmyw` propone le bobine più vicine a bianco, ciano,
  magenta e giallo.

## Spoolman: bobine consigliate (fatto per 1, 2 e 2b)

`GET /api/fdm/photo/suggest?mode=litofania|strati&colors=N&grams=...`
legge le bobine da Spoolman, se collegato nella pagina Magazzino:

- **litofania**: la più vicina al bianco (chiara e neutra), preferendo il
  PLA e quelle che bastano;
- **strati**: N bobine dalla più scura alla più chiara, grigi neutri
  preferiti, stesso materiale quando possibile;
- per ogni bobina segnala «potrebbe non bastare» confrontando i grammi
  stimati per colore con quelli rimasti.

Limiti noti:

- Spoolman non sa quale bobina è montata in quale slot: FabCompass propone,
  l'utente carica.
- Spoolman non ha un campo nativo per la trasparenza (TD): FabCompass crea
  il campo aggiuntivo del filamento `td` (float, mm) la prima volta che
  salva un valore (2026-11-21). La stampa di prova CMY lo scrive sulle
  bobine scelte con «Proponi le bobine da Spoolman» + «Usa questi colori»;
  la volta dopo, scegliendo le stesse bobine, i TD arrivano da soli.

## 3–5. Foto a colori (in arrivo): analisi

**FullSpectrum** (colori misti alternando strati sottili di filamenti
diversi):

- nato come fork AGPL-3.0 di Snapmaker Orca (ratdoux/OrcaSlicer-FullSpectrum),
  integrato in Snapmaker Orca dalla 2.3.3;
- le fonti non lo danno nell'OrcaSlicer ufficiale (2.4.2) che usiamo;
- le fonti descrivono solo l'uso con l'interfaccia grafica, non da riga di
  comando;
- il formato dei «mixed filaments» nel 3MF non è documentato (si
  ricaverebbe dal sorgente AGPL, ma è fragile a ogni loro rilascio);
- rende davvero su cambio-testina (Snapmaker U1), con strati da
  0,08–0,12 mm e filamenti semitrasparenti; su AMS o cambio filamento
  spreca molto filamento e tempo (Hackaday: 19 h su MMU contro meno di
  7 h su cambio-testina).

**Conclusione: FullSpectrum oggi non si integra nella preparazione automatica.**

Strade in ordine di priorità:

- **Fase 3, mosaico.**
  - Come: la foto viene ridotta (k-means nello spazio Lab) ai colori delle
    bobine scelte da Spoolman, cioè la combinazione con l'errore minore;
    ogni colore diventa una parte a filo nella faccia, come le scritte del
    portachiavi (`inlay`), anche con la faccia sul piatto (`face_down`).
  - Pro: robusto, funziona su tutte le multicolore.
  - Resa: illustrazione/poster, non fotografica.
- **Fase 4, CMY + bianco a strati.**
  - Come: stessa macchina della fase 2 (cambi per altezza), ma per pixel
    serve un'altezza per colore. Si farebbe con parti per fascia o
    cercando un ordine di strati comune; va calibrato con la TD reale dei
    filamenti (stampa di prova a gradini da misurare).
  - Resa: più vicina a una foto.
- **Fase 5, esportazione per Snapmaker Orca.**
  - Come: un 3MF con le definizioni dei filamenti misti, da aprire e
    affettare in Snapmaker Orca.
  - Quando: solo se la fase 4 non basta e per chi ha la U1.
  - Strumenti di terzi («Spectrum Forge», «Paint Forge») sono servizi a
    pagamento: non integrati.

## TODO

- [x] Fase 3: mosaico a colori + scelta dei colori dalle bobine con
      anteprima dell'errore.
- [x] Fase 4: CMY + bianco a strati + stampa di calibrazione TD (TD
      salvato nel browser e, con Spoolman, sul filamento: campo `td`).
- [x] Fase 5: colori misti e sfumature con OrcaSlicer 2.5 (scheda Stampa).
- [ ] Colori misti dentro i generatori (vaso sfumato, mosaico con colori
      misti sui bordi).
- [ ] Litofania: forme «cuore»/«ovale», base luminosa (portalampada LED)
      come pezzo aggiuntivo.
- [ ] Foto a strati: TD per filamento (oggi una stima unica di 1,5 mm),
      quote dei cambi scelte a mano dall'utente.
- [ ] Verifica su stampa reale (non ancora stampato: verifiche fatte su
      geometria e slice reale OrcaSlicer).

Fonti dell'analisi:

- [Snapmaker blog](https://www.snapmaker.com/blog/four-filaments-a-full-spectrum-of-color/)
- [Forum Snapmaker](https://forum.snapmaker.com/t/getting-started-with-full-spectrum-slicing/42105)
- [Repository FullSpectrum](https://github.com/ratdoux/OrcaSlicer-FullSpectrum)
- [Hackaday](https://hackaday.com/2026/03/17/fullspectrum-is-like-hueforge-for-3d-models-but-bring-your-toolchanger/)
- [All3DP](https://all3dp.com/4/new-orca-slicer-fork-unlocks-virtual-color-printing-for-any-3d-printer/)
