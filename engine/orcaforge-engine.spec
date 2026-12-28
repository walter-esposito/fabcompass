# -*- mode: python ; coding: utf-8 -*-
# Motore di FabCompass come programma a se' (beta, 2026-11-30).
#
#   cd frontend && npm run build          (la pagina: frontend/dist)
#   cd engine && .venv\Scripts\python -m PyInstaller orcaforge-engine.spec --noconfirm
#
# Esce engine/dist/orcaforge-engine/ (cartella, avvio veloce: niente
# scompattamento a ogni apertura). Tauri la mette nell'installatore.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_delvewheel_libs_directory, collect_submodules

HERE = Path(SPECPATH)
UI = HERE.parent / "frontend" / "dist"
if not (UI / "index.html").is_file():
    raise SystemExit("Manca frontend/dist: prima esegui «npm run build» in frontend.")
if not (HERE / "orca_profiles" / "VERSIONE").is_file():
    raise SystemExit("Mancano i profili di OrcaSlicer: esegui «python scripts/orca_profiles_bundle.py» in engine.")

datas = [
    (str(HERE / "profiles"), "profiles"),
    (str(HERE / "orca_profiles"), "orca_profiles"),
    (str(HERE / "app" / "services" / "fdm" / "fonts"), "app/services/fdm/fonts"),
    (str(HERE / "app" / "services" / "fdm" / "hair"), "app/services/fdm/hair"),
    (str(HERE / "app" / "services" / "fdm" / "glasses"), "app/services/fdm/glasses"),
    (str(HERE / "app" / "services" / "fdm" / "hats"), "app/services/fdm/hats"),
    (str(HERE / "app" / "services" / "fdm" / "clothes"), "app/services/fdm/clothes"),
    (str(HERE / "app" / "services" / "fdm" / "lego_scad"), "app/services/fdm/lego_scad"),
    (str(HERE / "app" / "services" / "connections" / "certs"), "app/services/connections/certs"),
    (str(UI), "ui"),
]
binaries = []
# app: molte importazioni sono dentro le funzioni (from .services import …)
hiddenimports = collect_submodules("app") + [
    "uvicorn.logging", "uvicorn.loops.auto", "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.auto", "uvicorn.protocols.http.h11_impl", "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets.auto", "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan.on", "multipart", "python_multipart",
    # mappe della nazione (services/maps_local.py): protobuf col motore in C
    "google.protobuf.descriptor_pool", "google.protobuf.message_factory", "google._upb._message",
    # «Copia un oggetto»: pycolmap si scarica a parte e si importa da
    # ~/.orcaforge/models; queste le usa lui e PyInstaller non può saperlo
    "numpy.typing", "concurrent.futures", "textwrap", "enum", "ctypes", "platform", "sqlite3",
]
# librerie con file dati o librerie native proprie
for pkg in ("manifold3d", "onnxruntime", "trimesh", "ezdxf", "svgpathtools", "fullcontrol", "segno", "paho",
            "usb", "libusb_package", "av"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
# PyAV (timelapse MP4): su Windows le DLL di FFmpeg stanno in site-packages/av.libs
# (delvewheel); su Linux PyInstaller trova da solo le .so collegate
WIN = sys.platform == "win32"
if WIN:
    datas, binaries = collect_delvewheel_libs_directory("av", datas=datas, binaries=binaries)

a = Analysis(
    [str(HERE / "orcaforge_engine.py")],
    pathex=[str(HERE)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "_pytest", "py_spy", "tkinter", "matplotlib", "IPython", "PyInstaller"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="orcaforge-engine",
    console=False,          # nessuna finestra nera: lo avvia la finestra di FabCompass
    icon=str(HERE.parent / "frontend" / "src-tauri" / "icons" / "icon.ico") if WIN else None,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="orcaforge-engine", upx=False)
