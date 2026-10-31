"""FDM (fase 3): OrcaSlicer CLI come motore di slicing in headless.

Pubblico: find_slicer, run_slicer, FdmSlicerError, generate, parse_gcode.
"""

from .pipeline import generate, parse_gcode
from .slicer import FdmSlicerError, build_cli_args, find_slicer, run_slicer

__all__ = [
    "FdmSlicerError",
    "build_cli_args",
    "find_slicer",
    "run_slicer",
    "generate",
    "parse_gcode",
]