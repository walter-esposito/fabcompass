"""Pacchetto adapter siti 3D (Snapmaker + MakerOnline) + ricerca combinata.

Pubblico:
- SiteError, fetch_json, fetch_raw, download_to_file: base HTTP condivisa
- snapmaker: search(), detail()
- makeronline: search(), detail(), download_url()
- combined_search(): ricerca multi-sito parallela con errori separati
"""

from . import makeronline, makerworld, snapmaker
from .base import SiteError, download_to_file, fetch_json, fetch_raw
from .search import combined_search

__all__ = [
    "SiteError",
    "combined_search",
    "download_to_file",
    "fetch_json",
    "fetch_raw",
    "makeronline",
    "makerworld",
    "snapmaker",
]
