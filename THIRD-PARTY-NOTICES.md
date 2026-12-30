# Crediti e licenze di terze parti

FabCompass è rilasciato con licenza **AGPL-3.0** (vedi [LICENSE](LICENSE)).

FabCompass **non include né ridistribuisce** il codice dei progetti elencati qui
sotto: li usa "a distanza" come programmi separati — OrcaSlicer (o Anycubic
Slicer Next) viene invocato come eseguibile esterno via riga di comando;
Spoolman, Moonraker, PrusaLink, OctoPrint e le stampanti vengono contattati via
REST/HTTP o protocolli di rete. Non c'è linking a queste librerie né copia del
loro codice sorgente, quindi restano opere distinte con le proprie licenze.

Questo file serve a dare credito e a indicare dove trovare ciascun progetto e la
sua licenza. Va installato dall'utente separatamente dove indicato.

## Strumenti di slicing e modellazione (invocati come programma esterno)

| Progetto | Uso in FabCompass | Licenza |
| --- | --- | --- |
| [OrcaSlicer](https://github.com/SoftFever/OrcaSlicer) | Motore di slicing FDM (CLI) | AGPL-3.0 |
| Anycubic Slicer Next | Slicing per stampanti Anycubic chiuse (fork di OrcaSlicer) | AGPL-3.0 |
| [OpenSCAD](https://openscad.org) | Crea l'STL dai file .scad con le misure modificabili (installato a parte dall'utente, non incluso) | GPL-2.0 o successiva |

> I profili macchina in `engine/profiles/` sono scritti da FabCompass e si
> limitano a **richiamare per nome** i preset forniti dallo slicer installato;
> non contengono preset copiati da OrcaSlicer. Dal 28/12/2026 l'installatore
> include a parte (cartella `orca_profiles`) i profili ufficiali delle stampanti
> di OrcaSlicer 2.5.4, AGPL-3.0, raggruppati senza modificarne i valori
> (`engine/scripts/orca_profiles_bundle.py`).

## Controllo stampanti e firmware (contattati via rete)

| Progetto | Uso in FabCompass | Licenza |
| --- | --- | --- |
| [Spoolman](https://github.com/Donkie/Spoolman) | Gestione bobine (REST API) | MIT |
| [Rinkhals](https://github.com/rinkhals-community/Rinkhals) | Firmware open per Anycubic Kobra 3/S1 (abilita Moonraker) | MIT |
| [Moonraker](https://github.com/Arksine/moonraker) / [Klipper](https://github.com/Klipper3d/klipper) | API per stampanti Klipper (es. Snapmaker U1) | GPL-3.0 |
| [PrusaLink](https://github.com/prusa3d/Prusa-Link) | API stampanti Prusa | GPL-3.0 |
| [OctoPrint](https://github.com/OctoPrint/OctoPrint) | API server OctoPrint | AGPL-3.0 |

## Riferimenti concettuali

| Progetto | Uso in FabCompass | Licenza |
| --- | --- | --- |
| [OpenSpindle](https://github.com/openspindle/openspindle) | reference concettuale per framing/protocollo Makera Z1 (z1proto.py, makera_link.py, makera_files.py, makera_play.py, z1_sim.py) | MIT |
| [makera-z1-pendant](https://github.com/jimmyvegas29/makera-z1-pendant) | reference concettuale per il controllo manuale della Z1 (jog a passi con limiti di corsa, G10 L20 con annulla, G53 G0 Z-2, luce/aspirazione, comandi di shell senza "ok", annunci UDP 3333): makera_link.py, machine.py, MachineControl.tsx. Nessun codice copiato | MIT |
| [ha-makera-z1](https://github.com/Kannix2005/ha-makera-z1) | reference concettuale per la telecamera integrata della Z1 (WebSocket :82/ws_video, messaggio "start_stream", un solo spettatore): services/cnc/z1_camera.py. Nessun codice copiato | MIT |
| [z1-macros](https://github.com/blackveilprecision/z1-macros) | reference documentale (firmware-reference: righe da 63 caratteri, M3 senza utensile, limiti M223) per makera_post.py e machine.py. Nessun codice copiato | MIT |
| [cnc-facing](https://github.com/nilsan/cnc-facing) e face-to-thickness di [z1-macros](https://github.com/blackveilprecision/z1-macros) | idee per la spianatura (passate uguali, discese fuori dal pezzo, avviso morsetti): cnc/facing.py e FacingTab.tsx. Nessun codice copiato | MPL-2.0 / MIT |
| [OrcaSlicer — guida alle calibrazioni](https://www.orcaslicer.com/wiki/guides/calibration_guide) | ordine e intervalli delle prove di calibrazione (fdm/calibration.py). Nessun codice copiato | AGPL-3.0 |
| [3d-card](https://github.com/drkostas/3d-card) di Kostas Georgiou (drkostas) | idee per le kit card (attacchi bassi nel piano del telaio, numeri sulla cornice, controllo che ogni pezzo si stacchi intero): fdm/kitcard.py. Nessun codice copiato, modelli originali | MIT |
| [Potrace](https://potrace.sourceforge.net/) e "Center Line Trace" di LightBurn | idee per la vettorizzazione da foto (services/trace.py: contorno e linea centrale). Nessun codice copiato | GPL-2.0+ / proprietario |
| [LEGO.scad](https://github.com/cfinke/LEGO.scad) di Christopher Finke | misure e giochi dei mattoncini a incastro (passo 8 mm, giochi 0,1 e 0,03 mm, tubi e perni sotto): fdm/bricks3d.py, senza codice copiato. Il file LEGO.scad (commit d717ca8) e il catalogo dei suoi esempi sono inclusi in engine/app/services/fdm/lego_scad/ con la licenza originale (LICENSE) e una sola riga modificata (tolleranza di 0,25 mm sui bottoncini dei pezzi tondi 2x2, segnata «FabCompass» nel file): li usa «Pezzi a incastro dal catalogo» (fdm/bricks_catalog.py) tramite OpenSCAD. LEGO è un marchio del LEGO Group; FabCompass non è affiliato | MIT |
| [MakeraZ1Firmware](https://github.com/MakeraInc/MakeraZ1Firmware) | sorgente consultato per verificare il comportamento del firmware (SimpleShell, SpindleControl, Robot, config Z1 Pro). Nessun codice copiato | GPL-3.0 |
| [CarveraFirmware](https://github.com/MakeraInc/CarveraFirmware) (v1.0.9) | sorgente consultato per i comandi di Carvera e Carvera Air (SimpleShell, Kernel, Player, ATCHandler, Laser, config.default e config2.default): cnc/makera_models.py. Nessun codice copiato | GPL-3.0 |
| [MeerK40t](https://github.com/meerk40t/meerk40t), driver balormk (Copyright (c) 2021 meerk40t) | protocollo delle schede galvo JCZ/BJJCZ LMC (EZCAD2): codici dei comandi, pacchetti da 12 byte e da 0xC00, sequenza di avvio, bit della porta per la luce rossa, file di correzione .cor. laser/galvo/jcz.py riscrive da capo questa parte; aggiunti i blocchi di sicurezza di FabCompass | MIT |

## Modelli 3D di terzi (inclusi nel programma)

Acconciature da [vinish.dev](https://vinish.dev/free-3d-models/hairstyles), licenza Creative Commons Attribution 4.0. Crediti originali: `engine/app/services/fdm/hair/CREDITS.json`; script di importazione: `engine/scripts/import_vinish_hair.py`.

| Modello | Uso in FabCompass | Licenza |
| --- | --- | --- |
| "Bob Cut Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/bob-cut.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Buzz Cut Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/buzz-cut.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Curly Afro Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/curly-afro.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Double Braids Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/double-braids.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Long Straight Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/long-straight.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Mohawk Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/mohawk.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Ponytail Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/ponytail.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Short Crop Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/short-crop.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Side Part Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/side-part.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Spiky Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/spiky.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Top Bun Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/top-bun.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Wavy Shoulder Hairstyle" by vinish.dev | capelli del pupazzetto a kit (`engine/app/services/fdm/hair/wavy-shoulder.npz`): modificato, solo i capelli, adattati alla testa del pupazzetto e resi solidi | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Aviator Sunglasses" by vinish.dev | occhiali del pupazzetto a kit (`engine/app/services/fdm/glasses/aviator-sunglasses.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Browline Glasses" by vinish.dev | occhiali del pupazzetto a kit (`engine/app/services/fdm/glasses/browline-glasses.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Cat Eye Sunglasses" by vinish.dev | occhiali del pupazzetto a kit (`engine/app/services/fdm/glasses/cat-eye-sunglasses.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Half-Moon Reading Glasses" by vinish.dev | occhiali del pupazzetto a kit (`engine/app/services/fdm/glasses/half-moon-reading-glasses.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Heart Sunglasses" by vinish.dev | occhiali del pupazzetto a kit (`engine/app/services/fdm/glasses/heart-sunglasses.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Round Wire Glasses" by vinish.dev | occhiali del pupazzetto a kit (`engine/app/services/fdm/glasses/round-wire-glasses.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Sport Wrap Sunglasses" by vinish.dev | occhiali del pupazzetto a kit (`engine/app/services/fdm/glasses/sport-wrap-sunglasses.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Square Sunglasses" by vinish.dev | occhiali del pupazzetto a kit (`engine/app/services/fdm/glasses/square-sunglasses.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Baseball Cap" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/baseball-cap.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Beanie" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/beanie.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Beret" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/beret.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Bowler Hat" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/bowler-hat.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Bucket Hat" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/bucket-hat.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Chef Hat" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/chef-hat.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Cowboy Hat" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/cowboy-hat.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Fedora" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/fedora.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Flat Cap" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/flat-cap.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Straw Sun Hat" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/straw-sun-hat.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Top Hat" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/top-hat.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Witch Hat" by vinish.dev | cappello del pupazzetto a kit (`engine/app/services/fdm/hats/witch-hat.npz`): modificato, adattato alla testa del pupazzetto, ingrossato e reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

Occhiali e cappelli: [vinish.dev, glasses and sunglasses](https://vinish.dev/free-3d-models/glasses-and-sunglasses) e [hats and caps](https://vinish.dev/free-3d-models/hats-and-caps); crediti originali in `glasses/CREDITS.json` e `hats/CREDITS.json`, script `engine/scripts/import_vinish_accessories.py`.
| "Ballet Flat" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/ballet-flat.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Basketball Shoe" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/basketball-shoe.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Canvas High-Top" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/canvas-high-top.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Court Sneaker" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/court-sneaker.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Flip-Flops" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/flip-flops.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Leather Sandal" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/leather-sandal.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Monk Strap Shoe" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/monk-strap-shoe.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Oxford Shoe" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/oxford-shoe.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Penny Loafer" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/penny-loafer.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Running Shoe" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/running-shoe.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Slip-On Shoe" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/slip-on-shoe.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Trail Shoe" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/trail-shoe.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "A-Line Denim Skirt" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/a-line-denim-skirt.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Athletic Shorts" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/athletic-shorts.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Blue Jeans" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/blue-jeans.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Cargo Pants" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/cargo-pants.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Chino Trousers" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/chino-trousers.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Denim Shorts" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/denim-shorts.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Dress Trousers" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/dress-trousers.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Jogger Sweatpants" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/jogger-sweatpants.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Pencil Skirt" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/pencil-skirt.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Pleated Midi Skirt" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/pleated-midi-skirt.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Pleated Plaid Skirt" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/pleated-plaid-skirt.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Wide Leg Trousers" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/wide-leg-trousers.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Blouse" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/blouse.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Cardigan" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/cardigan.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Dress Shirt" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/dress-shirt.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Flannel Shirt" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/flannel-shirt.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Hoodie" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/hoodie.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Polo Shirt" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/polo-shirt.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Rugby Shirt" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/rugby-shirt.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Sports Jersey" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/sports-jersey.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Striped Long Sleeve Tee" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/striped-long-sleeve-tee.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Sweater" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/sweater.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "T-Shirt" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/t-shirt.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Turtleneck" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/turtleneck.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Floral Sundress" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/floral-sundress.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Knit Sweater Dress" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/knit-sweater-dress.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Little Black Dress" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/little-black-dress.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Polka Dot Swing Dress" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/polka-dot-swing-dress.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Satin Slip Dress" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/satin-slip-dress.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Shirt Dress" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/shirt-dress.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Wrap Dress" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/wrap-dress.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Double Breasted Pinstripe Suit" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/double-breasted-pinstripe-suit.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Firefighter Turnout Gear" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/firefighter-turnout-gear.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Marching Band Uniform" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/marching-band-uniform.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Mechanic Coveralls" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/mechanic-coveralls.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Security Guard Uniform" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/security-guard-uniform.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Two Piece Business Suit" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/two-piece-business-suit.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| "Waiter Uniform" by vinish.dev | vestito/scarpe del pupazzetto a kit (`engine/app/services/fdm/clothes/waiter-uniform.npz`, nuvola di punti): modificato, adattato al corpo del pupazzetto, maniche tolte, reso solido | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

Vestiti e scarpe: vinish.dev ([shirts and tops](https://vinish.dev/free-3d-models/shirts-and-tops), [pants, shorts and skirts](https://vinish.dev/free-3d-models/pants-shorts-and-skirts), [dresses](https://vinish.dev/free-3d-models/dresses), [suits and uniforms](https://vinish.dev/free-3d-models/suits-and-uniforms), [shoes](https://vinish.dev/free-3d-models/shoes)); crediti in `clothes/CREDITS.json`, script `engine/scripts/import_vinish_clothes.py`.

Libreria nella pagina Cerca: i modelli di [vinish.dev](https://vinish.dev/free-3d-models/categories) (CC BY 4.0) si scaricano dal sito quando l'utente li sceglie; il credito va nel lavoro.

## Principali librerie software

Il backend e il frontend usano librerie open con licenze permissive; ognuna
mantiene la propria licenza, consultabile nei rispettivi pacchetti.

- **Backend (Python):** FastAPI, Starlette, Uvicorn, Pydantic, httpx,
  paho-mqtt, ezdxf — licenze MIT/BSD/Apache-2.0; Pillow (lettura foto
  PNG/JPEG per litofanie e foto a strati) — licenza HPND (MIT-CMU).
- **Anycubic in LAN (Kobra X):** [cryptography](https://github.com/pyca/cryptography)
  — licenza Apache-2.0 oppure BSD-3-Clause. Il client è scritto per
  FabCompass a partire dal protocollo documentato da progetti della community
  con licenza MIT: [anycubic-lan](https://github.com/Nino6689/anycubic-lan)
  (Nino Bondonno), [kobra-x-mcp](https://github.com/fralapo/kobra-x-mcp)
  (fralapo) e [kobrax_plugin](https://github.com/NokoLiko/kobrax_plugin)
  (Nico). Nessun certificato o file di Anycubic è incluso.
- **Ritaglio del soggetto dalle foto (sagome, formine):** onnxruntime —
  licenza MIT; modelli U²-Net (`u2net_human_seg`, `u2netp`, pesi del
  progetto [U-2-Net](https://github.com/xuebinqin/U-2-Net), Apache-2.0)
  scaricati una volta dalle release di [rembg](https://github.com/danielgatis/rembg)
  (MIT) in `~/.orcaforge/models`: girano sul PC, la foto non viene inviata.
- **Timelapse in video MP4:** [PyAV](https://github.com/PyAV-Org/PyAV) —
  licenza BSD-3-Clause, con le librerie di [FFmpeg](https://ffmpeg.org) e
  l'encoder H.264 [x264](https://www.videolan.org/developers/x264.html)
  incluse come DLL separate (GPL-2.0-or-later, compatibile con l'AGPL-3.0 di
  FabCompass; sorgenti sui rispettivi siti e nel progetto PyAV).
- **Laser galvo via USB:** [pyusb](https://github.com/pyusb/pyusb) — licenza
  BSD-3-Clause; [libusb-package](https://github.com/pyocd/libusb-package) —
  Apache-2.0, che contiene la libreria [libusb](https://libusb.info)
  (LGPL-2.1, collegata dinamicamente come DLL separata).
- **Rilievo da foto (profondità stimata):** modello
  [Depth Anything V2 Small](https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf)
  (Apache-2.0; le versioni Base e Large, non commerciali, NON sono usate),
  conversione ONNX int8 di [onnx-community](https://huggingface.co/onnx-community/depth-anything-v2-small)
  (Apache-2.0), scaricata una volta in `~/.orcaforge/models` e usata sul PC.
  Idea del rilievo e dell'oggetto 3D da foto presa da
  [Modelado](https://github.com/alegauss/modelado) (Apache-2.0): nessun codice
  copiato, il motore è scritto da capo in Python.
- **Oggetto 3D da foto (sperimentale, facoltativo):** modello
  [TripoSR](https://huggingface.co/stabilityai/TripoSR) (Stability AI e Tripo
  AI, licenza MIT), nella conversione ONNX (encoder int8 + decoder) pubblicata
  da Modelado su [alegauss/modelado-models](https://huggingface.co/alegauss/modelado-models)
  (ogni modello con la licenza di origine). Scaricato SOLO se l'utente lo
  chiede (434 MB), verificato con lo SHA-256, rimovibile dall'app; gira sul PC.
  Superficie estratta con manifold3d (Apache-2.0).
- **Copia un oggetto con un video (facoltativo):**
  [COLMAP](https://github.com/colmap/colmap) 4.2.1 (BSD-3-Clause, ETH Zurich e
  UNC Chapel Hill), pacchetto Python ufficiale `pycolmap`, per le posizioni
  della camera, e [OpenMVS](https://github.com/cdcseacave/openMVS) 2.4.0
  (AGPL-3.0, cDc e collaboratori) per la superficie. Pacchetti originali degli
  autori, NON inclusi nell'installatore: scaricati da PyPI e GitHub SOLO se
  l'utente lo chiede (46 MB su Windows, 204 MB su Linux), verificati con lo
  SHA-256, rimovibili dall'app; girano sul PC. Foglio, misure e chiusura del
  solido (Poisson su griglia, dall'idea di Kazhdan e Hoppe) sono scritti da capo.
- **Foto rimessa di fronte e immagine da descrizione (facoltativo):** modello
  [FLUX.2 [klein] 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B)
  (Black Forest Labs, Apache-2.0) quantizzato GGUF Q4_0 da
  [leejet/FLUX.2-klein-4B-GGUF](https://huggingface.co/leejet/FLUX.2-klein-4B-GGUF)
  (Apache-2.0), con il suo VAE, e
  [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B) (Alibaba Qwen, Apache-2.0)
  GGUF Q4_K_M da [unsloth/Qwen3-4B-GGUF](https://huggingface.co/unsloth/Qwen3-4B-GGUF)
  per leggere il testo; eseguiti dal programma
  [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) (MIT,
  build ufficiale Vulkan/Metal della release master-1127-79dc7ca). Scaricati
  SOLO se l'utente lo chiede (~5,2 GB), versioni fissate, verificati con lo
  SHA-256, rimovibili dall'app; girano sul PC (la foto non esce di casa).
- **Idee della scheda "Idee da stampare":** generi comuni (insegne neon,
  targhe, formine, timbri...), ispirati a cataloghi di generatori online
  come printaro-tools.com: codice e disegni originali, niente copiato.
- **Controllo errori con la fotocamera:** rete neurale del progetto
  [Obico](https://github.com/TheSpaghettiDetective/obico-server) (AGPL-3.0),
  file `model-weights-5a6b1be1fa.onnx` scaricato su richiesta dell'utente da
  obico.io e verificato con lo SHA-256 pubblicato nel repository (gira sul
  PC con onnxruntime). Il repository non indica una licenza separata per i
  pesi del modello: da verificare prima di distribuirli insieme all'app.
  Decodifica dell'uscita scritta seguendo `ml_api/lib/onnx.py`.
- **Dividere i modelli grandi (fori per i perni):** manifold3d — licenza
  Apache-2.0.
- **Font delle scritte (Biglietto/Portachiavi):** Lilita One, Archivo Black,
  Bebas Neue, Pacifico, Black Ops One (Google Fonts) — SIL Open Font
  License 1.1; file e licenze in `engine/app/services/fdm/fonts/`.
- **Frontend (JavaScript/TypeScript):** React, Vite, React Router, three.js,
  React Three Fiber, i18next / react-i18next — licenza MIT; TypeScript —
  Apache-2.0.
- **Desktop e mobile:** Tauri — licenza MIT / Apache-2.0; Capacitor — MIT.
- **Collegamento USB (Grbl) e upload dei file:** pyserial — BSD-3-Clause;
  python-multipart — Apache-2.0.
- **Calcolo (griglie, distanze, filtri):** NumPy, SciPy — licenza BSD-3-Clause;
  trimesh e svgpathtools — MIT; segno — BSD; FullControl — GPL-3.0
  (compatibile con la AGPL-3.0 di FabCompass).
- **Mappe in rilievo e mappe della città:** dati © OpenStreetMap e
  collaboratori, licenza ODbL (luoghi da Nominatim, mappa per scegliere la zona
  da tile.openstreetmap.org, strade, acqua ed edifici
  da Overpass API o dagli estratti di [Geofabrik](https://download.geofabrik.de)
  se scarichi la mappa della nazione); quote del terreno dalle Terrain Tiles
  di Mapzen/AWS Open Data. I file .osm.pbf si leggono con protobuf (Google,
  licenza BSD-3-Clause). Dove OpenStreetMap non ha gli edifici si usano quelli
  di [Microsoft Global ML Building Footprints](https://github.com/microsoft/GlobalMLBuildingFootprints),
  licenza ODbL.
- **Installatore Windows:** il motore è impacchettato con
  [PyInstaller](https://pyinstaller.org) (GPL-2.0 con eccezione per i
  programmi impacchettati, che restano sotto la loro licenza); l'installatore
  è fatto con NSIS (licenza zlib) tramite Tauri.

L'elenco completo e aggiornato delle dipendenze dirette è in
`engine/requirements*.txt` e `frontend/package.json`.
