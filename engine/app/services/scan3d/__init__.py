"""«Copia un oggetto» (2026-12-26): dal video del telefono al pezzo 3D.

- sheet.py   il foglio da stampare e mettere sotto l'oggetto
- frames.py  video -> fotogrammi nitidi
- align.py   foglio o piano d'appoggio -> misure in mm e verso l'alto
- solid.py   superficie aperta -> solido chiuso con la base piatta
- worker.py  tutta la catena, in un processo a parte
- store.py   scansioni salvate, avvio e stato

Motori: COLMAP (BSD-3, posizioni della camera) e OpenMVS (AGPL-3.0,
superficie), scaricati solo se l'utente li attiva (optional_models "scan3d").
"""
