"""Motore laser (fase 2).

Pipeline vettoriale 2D (DXF/SVG) -> G-code Grbl laser (LightBurn-compatible) +
invio macchina (dry_run di default).

- `pipeline.generate(design_path, machine, operations, tools)`: operazioni
  `engrave_2d` (contorno tale e quale, raggio laser trascurabile) e `profile`
  (taglio laser con offset esterno del kerf = tool.diameter/2). Altri tipi:
  fase 2+.
- `laser_post.GrblLaserPost`: S = potenza % (non rpm), niente G94, dwell G4 in
  millisecondi, fine M5 + M2.
- `make_post(machine)`: factory post-processor; fallback Makera laser
  (M321..M325) -> output provvisorio Grbl-laser con nota nel G-code (fase 2b).
- `machine.send_gcode`: stesso pattern del CNC (dry_run default, pyserial).

TODO fase 2+: raster (PNG/JPG) -> incisione bitmap, blocco materiali pericolosi
(es. PVC/ABS -> HCl) con avviso, stato live.
"""

from .laser_post import GrblLaserPost
from .machine import send_gcode
from .pipeline import generate, make_post

__all__ = ["GrblLaserPost", "generate", "make_post", "send_gcode"]
