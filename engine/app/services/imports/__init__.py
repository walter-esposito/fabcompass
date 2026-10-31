"""Pacchetto import progetto (wave 1B): walker G-code NC + bbox STL.

Pubblico: parse_nc (preview dry-run da file G-code NC), stl_bbox (bounding
box di un STL ascii/binary). Usati da app.main per l'endpoint
POST /api/imports/prepare.
"""

from .bbox_stl import stl_bbox
from .nc_parse import parse_nc

__all__ = ["parse_nc", "stl_bbox"]