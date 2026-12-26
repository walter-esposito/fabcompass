# «Copia un oggetto»: dal video del telefono al pezzo 3D

Pagina `/copia` (PC) e `/m/copia` (telefono). Fase 1: stampa 3D (2026-12-26).
Fase 2 (2026-12-26): CNC e laser, vedi sotto. Mai provati su macchina.

## Come funziona
1. Foglio A4/A3 da stampare (`scan3d/sheet.py`): disegno irregolare fisso, di
   cui si conosce ogni punto in mm. **Non cambiarlo**: i fogli già stampati non
   si riconoscerebbero (c'è un test con l'impronta).
2. `frames.py`: video (PyAV, anche HEVC) → 48 («Veloce») o 80 («Preciso»)
   fotogrammi, il più nitido di ogni tratto, lato lungo 1600 px.
3. `worker.py`: punti SIFT e posizioni della camera con COLMAP. Il confronto dei
   punti è fatto in numpy, solo fra foto che si somigliano: quello di COLMAP
   senza scheda NVIDIA prendeva fino a 5 s a coppia.
4. `align.py`: gli stessi punti SIFT del foglio danno misura, piano e verso.
   Quale foglio (A4 o A3) lo capisce da solo: l'utente non sceglie niente.
   Senza foglio: piano d'appoggio trovato fra i punti; a fine lavoro la pagina
   chiede l'altezza vera.
5. Foto ritagliate sull'oggetto → OpenMVS (superficie, solo processore).
6. `hull.py`: se i particolari sull'oggetto sono pochi (< 1200 punti: liscio,
   lucido, tutto di un colore), la forma dal contorno. Il disegno del foglio è
   noto: dove la foto lo mostra al posto giusto c'è lo sfondo, il resto è
   l'oggetto. Si usa solo se la superficie delle foto manca o non riempie il
   contorno (`_agree`), e la pagina lo dice. Limiti: conche invisibili, cima a
   cupola se non c'è una ripresa bassa, serve il giro dall'alto.
7. `solid.py`: Poisson su griglia con la trasformata di Fourier → solido sempre
   chiuso, base piatta in z = 0.

La ricostruzione gira in un processo a parte, a bassa priorità, una alla volta;
si ferma se il motore si chiude e riparte dal video alla riapertura. Il video si
cancella quando il pezzo è pronto. Dati in `~/.orcaforge/scansioni/<id>`.

COLMAP e OpenMVS si scaricano su richiesta (`optional_models.py`, id `scan3d`).
Linux: serve glibc 2.38 (Ubuntu 24.04), OpenMVS è compilato lì.

## CNC e laser
Sono idee normali (`oggetto`) delle pagine CNC e Laser, con un campo di tipo
`scan`; `scan3d/shape.py` dà le altezze viste da un lato e le sezioni.
- **CNC** (`cnc/scan_piece.py`): rilievo di un lato (profondità schiacciata) o
  intero in due metà divise a metà profondità, piatte dietro. Attorno a ogni metà
  un solco largo due frese; se la tavola è più sottile di mezzo oggetto la copia
  si rimpicciolisce da sola. Sottosquadri pieni.
- **Laser** (`laser/scan_slices.py`): sezioni a metà strato, numero e contorno
  della fetta seguente incisi dove restano coperti, due fori per gli stecchini,
  più fogli se serve («Foglio da preparare»).
- `cnc/relief.py`: dal 2026-12-26 la fresa scende in rapido fin quasi al legno che
  resta (prima piano da sopra il pezzo: tempo doppio). C'è un test che rifà il
  pezzo mossa per mossa e controlla che i rapidi non lo tocchino.

## Foglio dal telefono e dal PC
Nell'app sulla schermata Home dell'iPhone un PDF aperto non ha il menu: si usa
`navigator.share` (`src/saveFile.ts`) con PDF e PNG già scaricati. Nella finestra
installata i link `_blank` non si aprono: `desktopLinks.ts` li manda al browser.

## Altri metodi valutati (2026-12-26)
- **Modelli IA da foto a 3D** (TRELLIS.2, Hunyuan3D, SF3D, TripoSR): inventano
  quello che non vedono e non danno misure; servono 6-29 GB di scheda NVIDIA, e
  la licenza di Hunyuan3D esclude l'Europa.
- **Reti che ricostruiscono da più foto** (MapAnything, LingBot-Map: Apache 2.0;
  DVLT: pesi non commerciali): danno punti, non un pezzo chiuso; pensate per GPU.
- **App del telefono** (KIRI Engine e simili): restano una via, basta importare
  l'STL; ma account, server esterni e limiti del piano gratuito.
- **Sagome (visual hull)**: aggiunte come ripiego, vedi punto 6.
