"""Motore laser (fase 2).

Pipeline vettoriale 2D (DXF/SVG) -> G-code laser + invio macchina (dry_run di
default). Post: `laser_post.MakeraLaserPost` (dialetto Makera M321..M325) per
macchine Makera, `laser_post.GrblLaserPost` (Grbl, LightBurn-compatible) per
le altre.

- `pipeline.generate(design_path, machine, operations, tools)`: operazioni
  `engrave_2d` (contorno tale e quale, raggio laser trascurabile) e `profile`
  (taglio laser con offset esterno del kerf = tool.diameter/2). Altri tipi:
  fase 2+.
- `laser_post.GrblLaserPost`: solo per macchine NON Makera; S = potenza %
  (non rpm), niente G94, dwell G4 in millisecondi, fine M5 + M2.
- `laser_post.MakeraLaserPost`: dialetto Makera M321..M325 (M321/M322 in/out
  laser mode, M323/M324 test mode, M325 S0-100 scala potenza modale, M3/M5
  beam, G0 off / G1-G3 on, G4 P=secondi, fine M322 + M30).
- `make_post(machine)`: factory post-processor: MakeraLaserPost se
  postprocessor/gcode_dialect contiene "makera_laser", GrblLaserPost per le
  altre (fase 2b completata; fallback Grbl-laser come post-Makera rimosso).
- `machine.send_gcode`: stesso pattern del CNC (dry_run default, pyserial).

TODO fase 2+: raster (PNG/JPG) -> incisione bitmap, blocco materiali pericolosi
(es. PVC/ABS -> HCl) con avviso, stato live.
"""

from .laser_post import GrblLaserPost
from .machine import send_gcode
from .pipeline import generate, make_post

__all__ = ["GrblLaserPost", "generate", "make_post", "send_gcode"]
