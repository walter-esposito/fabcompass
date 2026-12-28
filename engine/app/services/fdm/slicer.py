"""Driver OrcaSlicer CLI (fase 3 FDM).

OrcaSlicer (AGPL-3.0) e' invocato come processo esterno in headless (CLI) e
mantenuto come componente separato per rispetto del copyleft.

Dialetto CLI OrcaSlicer v2.4.2 (verificato dal sorgente, repo OrcaSlicer/
OrcaSlicer, src/libslic3r/PrintConfig.cpp + tests/cli):

    orca-slicer [OPTIONS] [file.3mf/file.stl ...]

- --datadir <dir>          data directory per i settaggi (isolata per job);
- --load-settings "m;p"    machine.json;process.json (separati da ";");
- --slice 0                slice di tutte le plates (0=tutte, i=plate i);
- --outputdir <dir>        output directory: il G-code va in <dir>/plate_N.gcode;
- file di input POSIZIONALE (.3mf / .stl / .obj; .ply best-effort).

Exit code: 0=ok, -2=params non validi, -100=errore slicing (modulo 256).
Su Windows i codici negativi arrivano come unsigned int (es. -14 ->
4294967282): run_slicer li normalizza in firmati 32-bit
(_signed_return_code) e mappa i codici noti in messaggi azionabili
(_EXIT_CODE_MESSAGES).
result.json viene scritto SOLO su Linux: su Windows ci si affida all'exit
code e ai log. I preset "standalone" caricati con --load-settings
funzionano con un datadir vuoto a patto che il process esponga in
"compatible_printers" il valore di "inherits" della machine: la CLI
v2.4.2 fa un check di compatibilita' process<->printer
(src/OrcaSlicer.cpp, "process not compatible with printer") e
altrimenti esce con CLI_PROCESS_NOT_COMPATIBLE = -17. --slice e'
headless: su Windows non serve QT_QPA_PLATFORM=offscreen (verificato).
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from . import presets

# Righe finali tenute nel messaggio di errore.
_TAIL_LINES = 20

# Messaggio standard "slicer assente" (visibile come job.error in UI).
NOT_FOUND_MSG = (
    "OrcaSlicer non trovato. Installalo da GitHub releases oppure "
    "imposta la variabile ORCASLICER_PATH (o search_paths nel profilo)."
)

# Template di default: unica copia in code (NON e' duplicata nei profili
# macchina; un profilo puo' comunque sovrascriverlo con slicer.cli_args).
_DEFAULT_CLI_ARGS = [
    "--datadir", "{datadir}",
    "--load-settings", "{machine_json};{process_json}",
    "--slice", "0",
    "--outputdir", "{output}",
    "{input}",
]

# Placeholder del template cli_args. La sostituzione e' single-pass per
# parte del template: i valori inseriti NON vengono ri-scannati, cosi' un
# path di input che contiene un token (es. "x{output}y.stl") resta
# letterale e non viene ri-sostituito.
_PH = re.compile(r"\{(input|output|datadir|machine_json|process_json)\}")

# Exit code OrcaSlicer noti (valori firmati 32-bit) -> messaggi
# azionabili in italiano. Su Windows la CLI restituisce l'unsigned int
# (es. -14 -> 4294967282): si normalizza con _signed_return_code prima
# della mappa (vedi run_slicer).
_EXIT_CODE_MESSAGES = {
    -8: "OrcaSlicer ha rilevato errori nel modello (es. mesh aperta o normali invertite)",
    -10: "il modello (o una prime tower embedded nel file) non sta nel bed: verifica le dimensioni e le impostazioni embedded del 3mf",
    -14: "impossibile caricare il file di input (formato non supportato)",
    -17: "profilo di processo non compatibile con la macchina",
    -18: "il progetto contiene impostazioni non valide per questa versione di OrcaSlicer",
    -24: "il progetto e' stato salvato con una versione piu' recente dello slicer",
    -100: "il primo strato e' vuoto: il pezzo non poggia sul piatto con una faccia piatta. Attiva i supporti o giralo su un lato piatto",
}


# "raft_first_layer_expansion: -1 not in range [0, 3.40282e+38]" (exit -18)
_OUT_OF_RANGE = re.compile(
    r"^\s*([A-Za-z0-9_]+): (\S+) not in range \[([-+0-9.eE]+), ([-+0-9.eE]+)\]", re.M)


def _clamp_value(v: str, lo: float, hi: float) -> str:
    try:
        x = float(v)
    except ValueError:
        return v
    if lo <= x <= hi:
        return v
    return _g(min(max(x, lo), hi))


def fix_3mf_ranges(src: Union[str, Path], dst: Union[str, Path], log: str) -> bool:
    """Copia il .3mf in dst riportando dentro i limiti le impostazioni che
    OrcaSlicer rifiuta (righe "chiave: v not in range [lo, hi]" del log),
    sia nelle impostazioni del progetto sia in quelle dei singoli oggetti.
    False se nel log non c'e' niente da sistemare o il file non si apre."""
    import zipfile
    bad = {m.group(1): (float(m.group(3)), float(m.group(4)))
           for m in _OUT_OF_RANGE.finditer(log)}
    if not bad:
        return False
    try:
        zin = zipfile.ZipFile(src)
    except (OSError, zipfile.BadZipFile):
        return False
    changed = False
    with zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename.lower().endswith(".config"):
                text = data.decode("utf-8", errors="replace")
                new = text
                if info.filename.lower().endswith("project_settings.config"):
                    try:
                        cfg = json.loads(text)
                    except ValueError:
                        cfg = None
                    if isinstance(cfg, dict):
                        for k, (lo, hi) in bad.items():
                            v = cfg.get(k)
                            if isinstance(v, list):
                                cfg[k] = [_clamp_value(str(x), lo, hi) for x in v]
                            elif v is not None:
                                cfg[k] = _clamp_value(str(v), lo, hi)
                        new = json.dumps(cfg, ensure_ascii=False, indent=4)
                else:
                    for k, (lo, hi) in bad.items():
                        new = re.sub(
                            r'(key="%s"\s+value=")([^"]*)(")' % re.escape(k),
                            lambda m: m.group(1) + _clamp_value(m.group(2), lo, hi) + m.group(3),
                            new)
                if new != text:
                    changed = True
                    data = new.encode("utf-8")
            zout.writestr(info, data)
    return changed


def _signed_return_code(rc: int) -> int:
    """Normalizza l'exit code a 32-bit firmato (rc > 2**31 -> rc -= 2**32).

    Windows restituisce il codice di uscita come unsigned int, quindi i
    codici negativi di OrcaSlicer appaiono come numeri grandi (es. -14
    -> 4294967282); senza la normalizzazione la mappa dei codici noti
    (_EXIT_CODE_MESSAGES) non scatterebbe mai.
    """
    return rc - 2**32 if rc > 2**31 else rc


class FdmSlicerError(RuntimeError):
    """Errore OrcaSlicer: binario assente, exit code non zero, timeout,
    oppure G-code non prodotto. Il testo include il tail del log."""


def _field(machine, key: str, default):
    """Legge un campo dal profilo: funziona sia su MachineProfile (pydantic,
    extra="allow") sia su dict grezzo."""
    if machine is None:
        return default
    if isinstance(machine, dict):
        v = machine.get(key)
    else:
        v = getattr(machine, key, None)
    return default if v is None else v


def _slicer_cfg(machine) -> Dict[str, Any]:
    cfg = _field(machine, "slicer", {})
    return cfg if isinstance(cfg, dict) else {}


def _bed(machine) -> Dict[str, Any]:
    bed = _field(machine, "bed", {})
    return bed if isinstance(bed, dict) else {}


def _nozzle(machine) -> Dict[str, Any]:
    nz = _field(machine, "nozzle", {})
    return nz if isinstance(nz, dict) else {}


def _name(machine) -> str:
    n = _field(machine, "name", None)
    return str(n) if n else "FabCompass FDM"


def _machine_preset_name(machine) -> str:
    """Nome del preset machine.

    Lo riutilizziamo sia come "inherits" della machine sia come voce di
    "compatible_printers" del process: la CLI v2.4.2 confronta i due
    valori e, se "compatible_printers" non lo contiene, esce con
    CLI_PROCESS_NOT_COMPATIBLE (-17) senza dettagli
    (src/OrcaSlicer.cpp, check di compatibilita' process/printer dopo
    --load-settings).
    """
    return f"{_name(machine)} (FabCompass)"


def _g(v: float) -> str:
    """Formatto compatto per i preset JSON (%g: 220.0 -> 220)."""
    return "%g" % v


def _expand(p: str) -> str:
    # Espande %LOCALAPPDATA% (Windows) e $VAR (POSIX) + ~.
    return os.path.expandvars(os.path.expanduser(p))


def _exe_candidates(base: str, exe: str, only_exe: bool = False) -> List[str]:
    """Candidati eseguibile in `base`, deduplicati nello stesso ordine.

    Oltre a `exe` (+ variante .exe su Windows) include i nomi noti di
    OrcaSlicer v2.4.2: `orca-slicer`/`orca-slicer.exe` (build portatile)
    e `OrcaSlicer.exe` (installer).
    """
    win = platform.system() == "Windows"
    names = [exe]
    if win and not exe.lower().endswith(".exe"):
        names.append(exe + ".exe")
    if not only_exe:
        names.append("orca-slicer")
        if win:
            names += ["orca-slicer.exe", "OrcaSlicer.exe"]
    cands: List[str] = []
    seen = set()
    for n in names:
        key = n.lower() if win else n
        if key in seen:
            continue
        seen.add(key)
        cands.append(str(Path(base) / n))
    return cands


def _mac_candidates(exe: str, only_exe: bool = False) -> List[str]:
    """Programmi del Mac: <nome>.app in Applicazioni (di tutti o dell'utente)."""
    names = [exe] if only_exe else [exe, "OrcaSlicer"]
    return [str(root / f"{n}.app" / "Contents" / "MacOS" / n)
            for n in dict.fromkeys(names) for root in (Path("/Applications"), Path.home() / "Applications")]


def find_slicer(machine) -> Optional[str]:
    """Trova l'eseguibile OrcaSlicer.

    L'env può puntare all'eseguibile oppure alla cartella che lo contiene;
    i nomi candidati includono orca-slicer.exe (portatile) e OrcaSlicer.exe
    (installer). Ordine: machine.slicer.env (default ORCASLICER_PATH) ->
    machine.slicer.search_paths (con espansione %ENV%) -> PATH (shutil.which
    su exe, poi orca-slicer, poi OrcaSlicer). Ritorna il percorso completo
    oppure None.

    slicer.required=true (es. Kobra X -> Anycubic Slicer Next): solo
    quell'eseguibile, niente ripiego su OrcaSlicer (i profili della
    macchina esistono solo nello slicer del produttore).
    """
    cfg = _slicer_cfg(machine)
    exe = cfg.get("executable") or "OrcaSlicer"
    only = bool(cfg.get("required"))

    env_val = os.environ.get(cfg.get("env") or "ORCASLICER_PATH")
    if env_val:
        val = _expand(env_val)
        if Path(val).is_file():
            # L'env punta direttamente all'eseguibile: restituirlo subito
            # (semantica "path all'exe", la piu' usata).
            return val
        for cand in _exe_candidates(val, exe, only):
            if Path(cand).is_file():
                return cand

    for sp in cfg.get("search_paths") or []:
        for cand in _exe_candidates(_expand(str(sp)), exe, only):
            if Path(cand).is_file():
                return cand

    if platform.system() == "Darwin":
        for cand in _mac_candidates(exe, only):
            if Path(cand).is_file():
                return cand

    # Fallback PATH, deduplicato se exe e' gia' uno dei nomi noti.
    names = [exe] if only else [exe, "orca-slicer", "OrcaSlicer"]
    win = platform.system() == "Windows"
    seen = set()
    for n in names:
        key = n.lower() if win else n
        if key in seen:
            continue
        seen.add(key)
        found = shutil.which(n)
        if found:
            return found
    return None


def _machine_preset(machine) -> Dict[str, Any]:
    """machine.json minimale per --load-settings.

    Pattern "standalone" verificato nei test ufficiali OrcaSlicer
    (tests/cli) e in v2.4.2: type/from/name + area stampabile.
    "inherits" e' il "lineage" usato dal check di compatibilita'
    process/printer (vedi _machine_preset_name). Gli altri valori di
    default vengono dalle definizioni di OrcaSlicer stessa.
    """
    bed = _bed(machine)
    x = float(bed.get("x") or 220)
    y = float(bed.get("y") or 220)
    z = float(bed.get("z") or 250)
    d = float(_nozzle(machine).get("diameter") or 0.4)
    mname = _machine_preset_name(machine)
    return {
        "type": "machine",
        "from": "User",
        "name": mname,
        "inherits": mname,
        "printable_area": [f"0x0", f"{_g(x)}x0", f"{_g(x)}x{_g(y)}", f"0x{_g(y)}"],
        "printable_height": _g(z),
        "layer_change_gcode": "G92 E0",
        "nozzle_diameter": [_g(d)],
    }


def _adapt_for_cli_25(m_preset: Dict[str, Any]) -> None:
    """OrcaSlicer 2.5+ (profili impacchettati in .opc): la CLI risolve
    "inherits" cercando il genitore fra i profili installati nel datadir
    ("can not resolve preset ...: Preset was not found in the loaded
    bundle", exit -5) e il datadir di un job e' vuoto. I nostri preset
    sono gia' appiattiti: niente inherits, il nome resta quello che sta
    in compatible_printers del processo (il controllo -17 confronta il
    nome). printer_extruder_id (tabella varianti Standard/High Flow per
    testina) manda in crash la CLI 2.5.1 sulla Snapmaker U1 (0xC0000005,
    trovato per bisezione delle chiavi): senza, il G-code e' uguale a
    quello della 2.3.1 (strati, temperature, testine T0-T3).
    La 2.3.1 invece VUOLE inherits (senza: -17): per questo solo qui."""
    m_preset.pop("inherits", None)
    m_preset.pop("printer_extruder_id", None)


def _process_preset(machine,
                    process_overrides: Optional[Dict[str, Any]] = None
                    ) -> Dict[str, Any]:
    """process.json minimale; extra opzionali da machine.slicer.process
    (es. {"layer_height": "0.2"}) — valori sempre come stringa.

    "compatible_printers" deve contenere "inherits" della machine,
    altrimenti la CLI v2.4.2 esce con CLI_PROCESS_NOT_COMPATIBLE (-17).

    `process_overrides` (Job.process_overrides, None se il job e' nato
    senza parametri supporti): override supporti on/off/auto applicati
    DOPO gli extra del profilo (il job vince) e PRIMA di serializzare il
    preset (formato stringhe: vedi _apply_support_overrides).
    """
    extra = _slicer_cfg(machine).get("process") or {}
    preset: Dict[str, Any] = {
        "type": "process",
        "from": "User",
        "name": f"{_name(machine)} - processo default",
        "compatible_printers": [_machine_preset_name(machine)],
    }
    preset.update({str(k): str(v) for k, v in dict(extra).items()})
    _apply_support_overrides(preset, process_overrides)
    _apply_process_set(preset, process_overrides)
    return preset


# Impostazioni di serie per ogni stampa, sopra al profilo della stampante.
# wipe_tower_bridging: la torre di spurgo è fatta di fasce piene (lo spurgo
# del cambio colore) sopra una griglia rada. Col valore del profilo (10 mm)
# ogni fascia piena faceva un ponte di 9,5 mm sul vuoto e la torre si
# sfaldava salendo: provato sulla U1 il 2026-12-02 (pupazzetto a 4 colori).
# Con 3 mm le linee sotto distano 2,7 mm: +0,3 g e +30 s su 3 ore.
PROCESS_DEFAULTS: Dict[str, str] = {"wipe_tower_bridging": "3"}


def _apply_process_set(preset: Dict[str, Any],
                       process_overrides: Optional[Dict[str, Any]]) -> None:
    """Impostazioni di processo imposte dal generatore (es. foto:
    layer_height 0.12, sparse_infill_density 100%): process_overrides
    ["process_set"] = {chiave OrcaSlicer: valore stringa}.

    Prima delle impostazioni del job mette quelle di serie di FabCompass
    (PROCESS_DEFAULTS), che il job può sempre cambiare."""
    preset.update(PROCESS_DEFAULTS)
    for k, v in ((process_overrides or {}).get("process_set") or {}).items():
        preset[str(k)] = str(v)


def _apply_support_overrides(preset: Dict[str, Any],
                             process_overrides: Optional[Dict[str, Any]]
                             ) -> None:
    """Applica gli override supporti (Job.process_overrides) al process
    preset, PRIMA della serializzazione in process.json.

    Formato verificato empiricamente su OrcaSlicer 2.4.2: le chiavi del
    process preset prendono STRINGHE (non int/bool):
    - supports="on"    -> {"enable_support": "1",
                           "support_type": "normal"|"tree"};
    - supports="off"   -> {"enable_support": "0"};
    - supports="auto" (o process_overrides=None) -> nessuna modifica al
      preset (restano i default del profilo).
    """
    if not process_overrides:
        return
    mode = process_overrides.get("supports")
    if mode == "on":
        preset["enable_support"] = "1"
        # "normal"/"tree" da soli OrcaSlicer li legge come "(manual)": solo
        # dove l'utente ha dipinto i supporti, quindi nessun supporto su un
        # modello normale (verificato nel G-code il 2026-12-10). Servono le
        # forme "(auto)".
        kind = str(process_overrides.get("support_type") or "normal")
        preset["support_type"] = kind if "(" in kind else f"{kind}(auto)"
    elif mode == "off":
        preset["enable_support"] = "0"
    # "auto": nessuna modifica (default del profilo).


def build_cli_args(
    machine,
    input_path: Union[str, Path],
    out_dir: Union[str, Path],
    datadir: Union[str, Path],
    machine_json: Union[str, Path],
    process_json: Union[str, Path],
) -> List[str]:
    """Espande il template cli_args del profilo.

    Placeholder: {input}, {output}, {datadir}, {machine_json},
    {process_json} (sostituzione letterale, nessun formattatore). La
    sostituzione e' single-pass per parte del template: i valori inseriti,
    che possono contenere a loro volta un token (es. un path di input),
    non vengono mai ri-sostituiti.
    """
    tmpl = _slicer_cfg(machine).get("cli_args") or _DEFAULT_CLI_ARGS
    mapping = {
        "{input}": str(input_path),
        "{output}": str(out_dir),
        "{datadir}": str(datadir),
        "{machine_json}": str(machine_json),
        "{process_json}": str(process_json),
    }
    out: List[str] = []
    for part in tmpl:
        out.append(_PH.sub(lambda m: mapping["{" + m.group(1) + "}"], str(part)))
    return out


def _tail(text: str, lines: int = _TAIL_LINES) -> str:
    return "\n".join((text or "").strip().splitlines()[-lines:])


def _plate_num(name: str) -> int:
    """Numero di plate estratto dal nome file (plate_2.gcode -> 2).

    Chiave di ordinamento naturale: plate_2 viene prima di plate_10
    (l'ordinamento lessicografico farebbe l'opposto). Nome senza cifre -> 0.
    """
    m = re.search(r"\d+", name)
    return int(m.group()) if m else 0


def _select_gcode(out_dir: Path) -> str:
    """Seleziona il .gcode prodotto in out_dir (gestione multi-plate).

    Con --slice 0 OrcaSlicer scrive plate_1.gcode .. plate_N.gcode:
    - 1 file   -> il path di quel file;
    - N > 1    -> FdmSlicerError che elenca le plates (il job gestisce
                  un'unica plate: va selezionata in OrcaSlicer);
    - 0 file   -> FdmSlicerError "non ha prodotto .gcode" (il chiamante
                  aggiunge il tail del log).

    L'ordinamento dei candidati e' naturale sul numero di plate (vedi
    _plate_num), non lessicografico.
    """
    cands = list(out_dir.glob("*.gcode"))
    if not cands:
        raise FdmSlicerError(
            f"OrcaSlicer ha terminato con esito ok ma non ha prodotto .gcode "
            f"in {out_dir}."
        )
    cands.sort(key=lambda p: (_plate_num(p.name), p.name))
    if len(cands) == 1:
        return str(cands[0])
    names = ", ".join(p.name for p in cands)
    # quanti pezzi stanno sul primo piatto (copie dei generatori): nomi
    # degli oggetti nel G-code del piatto 1
    try:
        head = cands[0].read_text(encoding="utf-8", errors="replace")
        fit = len(set(re.findall(
            r"^(?:EXCLUDE_OBJECT_DEFINE NAME=(\S+)|; (?:start )?printing object (.+))",
            head, re.M)))
    except OSError:
        fit = 0
    hint = (f" Sul piatto ne stanno {fit}: riduci le copie a {fit} o meno."
            if fit > 0 else " Riduci le copie o i pezzi.")
    raise FdmSlicerError(
        "I pezzi non stanno tutti sul piatto: OrcaSlicer li ha divisi su "
        f"{len(cands)} piatti.{hint} (Dettaglio: {len(cands)} plates "
        f"({names}); il job gestisce un'unica plate.)"
    )


# STL binary (formato piu' comune nei file 3D reali): header 80 byte +
# uint32 little-endian n_facets + 50 byte per facet (normal 3*float32 +
# 3 vertici 3*float32 + attribute uint16). OrcaSlicer CLI v2.4.2 NON
# carica i STL binary (exit -14, "Loading of a file model failed"): si
# rilevano e si convertono in ASCII in pure python (struct) prima di
# passare il path a OrcaSlicer (vedi run_slicer).
_STL_BIN_HEADER_LEN = 80
_STL_BIN_FACET_LEN = 50


def is_binary_stl(path: Union[str, Path]) -> bool:
    """Rileva se un file .stl e' BINARY.

    E' binary se la dimensione del file e' coerente con il conteggio
    facet dell'header: 84 + 50 * n_facets == dimensione (80-byte header
    + 4-byte uint32 LE + 50 byte per facet). File troppo corto o con
    dimensione incoerente (corrotto) -> False: viene passato a
    OrcaSlicer invariato, come prima di questo fix.
    """
    try:
        size = Path(path).stat().st_size
    except OSError:
        return False
    if size < _STL_BIN_HEADER_LEN + 4:
        return False
    try:
        with Path(path).open("rb") as f:
            f.seek(_STL_BIN_HEADER_LEN)
            raw = f.read(4)
    except OSError:
        return False
    if len(raw) < 4:
        return False
    n_facets = struct.unpack("<I", raw)[0]
    return size == _STL_BIN_HEADER_LEN + 4 + _STL_BIN_FACET_LEN * n_facets


def convert_binary_stl_to_ascii(src: Union[str, Path],
                                dst: Union[str, Path]) -> Path:
    """Converte un STL BINARY in STL ASCII in pure python (struct).

    Il file ASCII (destinazione `dst`, scelta dal chiamante in una
    posizione opportuna: la job dir) usa il formato testuale classico:
    "solid orcaforge_converted" + per ogni facet "facet normal x y z /
    outer loop / 3 x vertex x y z / endloop / endfacet" +
    "endsolid orcaforge_converted". I float32 sono letti in
    little-endian e scritti col formato %.9g (il float32 ha ~7 cifre
    significative: esatto per la conversione verso il testo).
    L'attribute byte (uint16) di ogni facet viene letto e scartato.
    Ritorna il path del file ASCII scritto.
    """
    src, dst = Path(src), Path(dst)
    with src.open("rb") as f:
        f.seek(_STL_BIN_HEADER_LEN)
        (n_facets,) = struct.unpack("<I", f.read(4))
        data = f.read(_STL_BIN_FACET_LEN * n_facets)
    lines = ["solid orcaforge_converted"]
    for i in range(n_facets):
        # 12 float32 (normal + 3 vertici) + 1 uint16 (attribute, scartato)
        vals = struct.unpack(
            "<12fH", data[i * _STL_BIN_FACET_LEN:(i + 1) * _STL_BIN_FACET_LEN])
        nx, ny, nz = vals[0:3]
        lines.append(f"  facet normal {nx:.9g} {ny:.9g} {nz:.9g}")
        lines.append("    outer loop")
        for j in range(3):
            x, y, z = vals[3 + 3 * j:6 + 3 * j]
            lines.append(f"      vertex {x:.9g} {y:.9g} {z:.9g}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append("endsolid orcaforge_converted")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dst


def is_orcaforge_3mf(path: Union[str, Path]) -> bool:
    """True se il .3mf e' stato scritto da FabCompass (metadata
    Application = FabCompass nel modello principale): i generatori lo
    centrano sull'origine, quindi va disposto sul piatto dallo slicer."""
    import zipfile

    path = Path(path)
    if path.suffix.lower() != ".3mf":
        return False
    try:
        with zipfile.ZipFile(path) as z:
            head = z.read("3D/3dmodel.model")[:4096].decode("utf-8", "ignore")
    except (OSError, KeyError, zipfile.BadZipFile):
        return False
    return bool(re.search(
        r'<metadata name="Application">\s*FabCompass', head))


def project_filaments(path: Union[str, Path]) -> List[Dict[str, str]]:
    """Filamenti di un progetto .3mf (OrcaSlicer/Bambu Studio/Snapmaker
    Orca): [{color, type}] da Metadata/project_settings.config, almeno
    quanti ne usano gli oggetti (metadata "extruder" in
    model_settings.config). [] per STL/OBJ o 3mf senza impostazioni."""
    import zipfile

    path = Path(path)
    if path.suffix.lower() != ".3mf":
        return []
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            cfg = (json.loads(z.read("Metadata/project_settings.config"))
                   if "Metadata/project_settings.config" in names else {})
            ms = (z.read("Metadata/model_settings.config").decode("utf-8", "ignore")
                  if "Metadata/model_settings.config" in names else "")
    except (OSError, ValueError, zipfile.BadZipFile):
        return []
    colors = cfg.get("filament_colour") if isinstance(cfg, dict) else None
    types = cfg.get("filament_type") if isinstance(cfg, dict) else None
    colors = colors if isinstance(colors, list) else []
    types = types if isinstance(types, list) else []
    used = [int(n) for n in re.findall(r'key="extruder" value="(\d+)"', ms)]
    count = max([len(colors), max(used, default=0)])
    return [
        {"color": str(colors[i]) if i < len(colors) else "#FFFFFF",
         "type": str(types[i]) if i < len(types) else ""}
        for i in range(count)
    ]


def project_printer(src) -> Dict[str, str]:
    """Stampante e profilo per cui e' stato preparato un progetto .3mf
    (OrcaSlicer / Bambu Studio / Anycubic Slicer Next / Snapmaker Orca),
    da Metadata/project_settings.config. {} se il file non li dichiara
    (STL, 3MF di FabCompass o di altri programmi). src: percorso o file
    aperto (seekable), letto senza caricarlo tutto in memoria."""
    import zipfile

    try:
        with zipfile.ZipFile(src) as z:
            cfg = json.loads(z.read("Metadata/project_settings.config"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return {}
    if not isinstance(cfg, dict):
        return {}
    out = {}
    for key in ("printer_settings_id", "printer_model", "print_settings_id", "layer_height"):
        v = cfg.get(key)
        if isinstance(v, list):
            v = v[0] if v else ""
        if isinstance(v, str) and v.strip():
            out[key] = v.strip()[:120]
    return out if ("printer_settings_id" in out or "printer_model" in out) else {}


def _list_field(cfg: Dict[str, str], key: str, numbers: bool = False) -> List[str]:
    """Valori per filamento: separati da ";" (stringhe) o "," (quantita',
    es. "filament used [g] = 1.20, 3.40")."""
    raw = cfg.get(key, "")
    sep = r"[;,]" if numbers else ";"
    return [v.strip().strip('"') for v in re.split(sep, raw)] if raw else []


def gcode_config(gcode_path: Union[str, Path]) -> Dict[str, str]:
    """Commenti "; chiave = valore" del G-code OrcaSlicer (blocco CONFIG e
    riepilogo): impostazioni effettive usate per lo slicing."""
    cfg: Dict[str, str] = {}
    with open(gcode_path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("; ") and " = " in line:
                key, _, value = line[2:].partition(" = ")
                cfg.setdefault(key.strip(), value.strip())
    return cfg


def gcode_filaments(gcode_path: Union[str, Path]) -> List[Dict[str, Any]]:
    """Filamenti del G-code (blocco CONFIG di OrcaSlicer): uno per indice
    T, con materiale, colore, profilo e grammi; used=False se il file non
    lo usa (grammi 0) -> da non abbinare a nessuna bobina."""
    cfg = gcode_config(gcode_path)
    types = _list_field(cfg, "filament_type")
    colors = _list_field(cfg, "filament_colour")
    names = _list_field(cfg, "filament_settings_id")
    grams = _list_field(cfg, "filament used [g]", numbers=True)
    out: List[Dict[str, Any]] = []
    for i in range(max(len(types), len(colors))):
        try:
            g = float(grams[i]) if i < len(grams) else 0.0
        except ValueError:
            g = 0.0
        color = colors[i] if i < len(colors) else ""
        out.append({
            "index": i,
            "type": types[i] if i < len(types) else "",
            "color": color[:7] if color.startswith("#") else None,
            "preset": names[i] if i < len(names) else "",
            "grams": round(g, 2),
            # un solo filamento: e' quello usato anche se il conteggio manca
            "used": g > 0 or len(types) == 1,
        })
    return out


def run_slicer(
    machine,
    input_path: Union[str, Path],
    work_dir: Union[str, Path],
    timeout: Optional[float] = None,
    process_overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Esegue OrcaSlicer in headless.

    work_dir e' la cartella-job: contiene machine.json/process.json, il
    datadir isolato e la sottocartella out/ (destinazione --outputdir).

    STL binary: OrcaSlicer CLI v2.4.2 NON carica i STL binary (exit -14,
    "Loading of a file model failed"; gli STL ASCII funzionano) e molti
    file 3D reali sono binary. Se l'input e' un .stl binary, viene
    convertito in ASCII in pure python (struct) nella job dir
    (<stem>_ascii.stl) e a OrcaSlicer si passa il path convertito;
    .3mf/.obj/.ply e gli STL ASCII restano invariati (nessuna
    conversione). Un file corrotto (dimensione incoerente) e' passato
    invariato, come prima di questo fix.

    Exit code: i codici non zero vengono normalizzati in firmati 32-bit
    (_signed_return_code) e quelli noti mappati in messaggi azionabili
    (_EXIT_CODE_MESSAGES); gli altri restano col messaggio generico col
    codice (ormai firmato).

    Ritorna {"gcode_path": str, "stdout_tail": str, "stderr_tail": str}.
    Raise FdmSlicerError se lo slicer e' assente, esce con codice non zero,
    va in timeout, non produce il .gcode oppure ne produce piu' di uno
    (multi-plate: il job gestisce un'unica plate).
    """
    exe = find_slicer(machine)
    if exe is None:
        cfg = _slicer_cfg(machine)
        if cfg.get("required"):
            app = cfg.get("app") or cfg.get("executable")
            raise FdmSlicerError(
                f"Per {_name(machine)} serve {app} (contiene il profilo ufficiale "
                f"della stampante): installalo da {cfg.get('download_url') or 'sito del produttore'} "
                "e riprova.")
        raise FdmSlicerError(NOT_FOUND_MSG)

    work_dir = Path(work_dir)
    out_dir = work_dir / "out"
    datadir = work_dir / "datadir"
    for d in (work_dir, out_dir, datadir):
        d.mkdir(parents=True, exist_ok=True)
    # OrcaSlicer 2.5: la CLI scorre <datadir>/system per risolvere i preset
    # e senza la cartella esce con -5 ("can not resolve preset ...
    # datadir\system"). Vuota basta: i preset arrivano gia' appiattiti.
    (datadir / "system").mkdir(exist_ok=True)

    machine_json = work_dir / "machine.json"
    process_json = work_dir / "process.json"
    filament_json: Optional[Path] = None
    filament_files: List[Path] = []
    system = _slicer_cfg(machine).get("system")
    if isinstance(system, dict) and system.get("machine"):
        # Profili ufficiali del produttore (presets.py): procedura di
        # avvio, limiti e temperature corretti per la stampante.
        root = presets.resources_dir(exe)
        if root is None:
            raise FdmSlicerError(
                "profili ufficiali di OrcaSlicer non trovati (cartella "
                "resources/profiles accanto a orca-slicer): reinstalla OrcaSlicer"
            )
        ov = process_overrides or {}
        try:
            m_preset, p_preset, f_preset = presets.build_system_presets(
                root, system, ov.get("process_preset"), ov.get("filament_preset"))
        except presets.PresetError as exc:
            raise FdmSlicerError(str(exc)) from exc
        _apply_support_overrides(p_preset, process_overrides)
        _apply_process_set(p_preset, process_overrides)
        # Calibrazioni salvate per questa stampante e questo filamento
        # (calibration.py), poi le impostazioni imposte dal job (prove).
        from . import calibration
        fname = ov.get("filament_preset") or system.get("filament") or ""
        mid = getattr(machine, "id", None) or (machine.get("id") if isinstance(machine, dict) else None)
        if mid:
            saved = calibration.get_saved(mid, fname)
            # in una prova il valore che si sta provando non conta (il
            # flusso invece si moltiplica sul valore gia' calibrato)
            skip = {"temperatura": "temperature", "pa": "pressure_advance",
                    "retrazione": "retraction_length",
                    "rapida": "retraction_length"}.get((ov.get("calib") or {}).get("test"))
            saved.pop(skip, None)
            f_preset.update(calibration.filament_overrides(saved))
            # distanza dei supporti dalla prova (profilo di processo): la
            # prova stessa e le impostazioni imposte dal job vincono
            # (nella prova della distanza non conta quella salvata; in quella
            # dell'interfaccia la distanza salvata sì, la spaziatura no)
            ctest = (ov.get("calib") or {}).get("test")
            if ctest not in ("supporti", "rapida"):
                for k, v in calibration.process_overrides_saved(saved).items():
                    if ctest == "interfaccia" and k == "support_interface_spacing":
                        continue
                    if k not in (ov.get("process_set") or {}):
                        p_preset[k] = v
        for k, v in (ov.get("filament_set") or {}).items():
            f_preset[str(k)] = v
        # Progetto multicolore: la CLI vuole un profilo filamento per ogni
        # filamento del progetto ("filament_is_support's count 1 not equal
        # to filament_colour's size 2", exit -5): stesso profilo scelto,
        # col colore del progetto.
        mc = project_filaments(input_path)
        filament_files = []
        # supporto in un altro filamento: il secondo col suo profilo
        sup_preset = None
        if ov.get("support_filament") and len(mc) >= 2:
            try:
                sup_preset = presets.build_system_presets(root, system, None, ov["support_filament"])[2]
            except presets.PresetError as exc:
                raise FdmSlicerError(str(exc)) from exc
        for i, pf in enumerate(mc or [{}]):
            fp = dict(sup_preset if (sup_preset is not None and i == 1) else f_preset)
            if pf.get("color"):
                fp["filament_colour"] = [pf["color"]]
            fpath = work_dir / (f"filament_{i + 1}.json" if mc else "filament.json")
            fpath.write_text(json.dumps(fp, ensure_ascii=False, indent=2), encoding="utf-8")
            filament_files.append(fpath)
        filament_json = filament_files[0]
    else:
        m_preset = _machine_preset(machine)
        p_preset = _process_preset(machine, process_overrides)
    # Dove spurgare al cambio colore: scelta dell'utente per questa
    # stampante (purge.py); le impostazioni imposte dal job vincono.
    from . import purge
    mid_ = getattr(machine, "id", None) or (machine.get("id") if isinstance(machine, dict) else None)
    job_set = (process_overrides or {}).get("process_set") or {}
    for k, v in purge.process_keys(purge.get(mid_ or "")).items():
        if k not in job_set:
            p_preset[k] = v
    if presets.packaged_profiles(exe):
        _adapt_for_cli_25(m_preset)
    machine_json.write_text(json.dumps(m_preset, ensure_ascii=False, indent=2), encoding="utf-8")
    process_json.write_text(json.dumps(p_preset, ensure_ascii=False, indent=2), encoding="utf-8")

    # STL binary -> ASCII (vedi docstring): la conversione avviene nella
    # job dir, accanto a machine.json/process.json e out/; gli altri
    # formati e gli STL ASCII restano invariati (nessuna conversione).
    in_path = Path(input_path)
    if in_path.suffix.lower() == ".stl" and is_binary_stl(in_path):
        input_path = convert_binary_stl_to_ascii(
            in_path, work_dir / (in_path.stem + "_ascii.stl"))

    cfg = _slicer_cfg(machine)
    t = float(timeout if timeout is not None else (cfg.get("timeout") or 600))
    args = build_cli_args(machine, input_path, out_dir, datadir, machine_json, process_json)
    if filament_json is not None and "--load-settings" in args:
        i = args.index("--load-settings") + 2
        args[i:i] = ["--load-filaments", ";".join(str(f) for f in filament_files)]
    # Modelli singoli (STL/OBJ/PLY): al centro del piatto. OrcaSlicer lo fa
    # da solo, Anycubic Slicer Next no (il cubo finiva nell'angolo 0,0).
    # I progetti .3mf restano dove li ha messi l'utente; quelli generati da
    # FabCompass (portachiavi/QR/biglietto a colori) sono centrati
    # sull'origine e senza arrange finirebbero mezzi fuori dal piatto
    # ("Nothing to be sliced" sulla Kobra X).
    if (Path(input_path).suffix.lower() != ".3mf"
            or is_orcaforge_3mf(input_path)) and "--arrange" not in args \
            and str(input_path) in args:
        i = args.index(str(input_path))
        args[i:i] = ["--arrange", "1"]
    # Niente rotazioni automatiche: di default OrcaSlicer gira i pezzi
    # sul piatto (insegne e targhe uscivano a 90 gradi o storte di 6,
    # scritte di traverso nell'anteprima e sullo schermo della stampante).
    # Solo nella forma "=0": "--allow-rotations 0" legge 0 come un file.
    if str(input_path) in args and not any(a.startswith("--allow-rotations") for a in args):
        i = args.index("--arrange") if "--arrange" in args else args.index(str(input_path))
        args[i:i] = ["--allow-rotations=0"]
    def _call(cmd_args: List[str]) -> "subprocess.CompletedProcess[str]":
        try:
            # utf-8 con sostituzione: i nomi dei progetti (es. "Norée") nel
            # log non devono far cadere la lettura dell'output (cp1252).
            return subprocess.run(
                [exe] + cmd_args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=t,
                cwd=str(work_dir),
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise FdmSlicerError(
                f"OrcaSlicer in timeout dopo {t:g} s (timeout nel profilo macchina, slicer.timeout)."
            ) from exc

    proc = _call(args)
    # Si riprova una volta per ciascun problema noto, soprattutto dei
    # progetti .3mf scaricati (MakerWorld, Printables), sistemando una
    # copia del file o le impostazioni.
    is_3mf = Path(input_path).suffix.lower() == ".3mf"
    support_mode = (process_overrides or {}).get("supports")
    for _ in range(3):
        rc = _signed_return_code(proc.returncode)
        out = (proc.stdout or "") + (proc.stderr or "")
        if (rc == -100 and "empty first layer" in out and support_mode != "off"
                and str(p_preset.get("enable_support")) != "1"):
            # il pezzo poggia su una punta o una curva (es. Benchy a
            # fette in piedi): senza supporti il primo strato e' vuoto.
            # Con i supporti scelti "automatici" li si accende.
            p_preset["enable_support"] = "1"
            p_preset["support_type"] = "tree(auto)"
            process_json.write_text(json.dumps(p_preset, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
        elif not is_3mf:
            break
        elif (rc == -24 and str(input_path) in args
              and "--allow-newer-file=1" not in args):
            # salvato con un Bambu Studio/OrcaSlicer piu' recente
            i = args.index(str(input_path))
            args[i:i] = ["--allow-newer-file=1"]
        elif rc == -18 and _OUT_OF_RANGE.search(out) and str(input_path) in args:
            # impostazione fuori dai limiti di questa versione (es.
            # raft_first_layer_expansion -1 = "automatico" in Bambu)
            fixed = work_dir / ("fixed_" + Path(input_path).name)
            if not fix_3mf_ranges(input_path, fixed, out):
                break
            args[args.index(str(input_path))] = str(fixed)
            input_path = fixed
        else:
            break
        proc = _call(args)

    stdout_tail = _tail(proc.stdout)
    stderr_tail = _tail(proc.stderr)
    if proc.returncode != 0:
        rc = _signed_return_code(proc.returncode)
        known = _EXIT_CODE_MESSAGES.get(rc)
        head = (
            f"OrcaSlicer fallito (exit code {rc}): {known}"
            if known is not None
            else f"OrcaSlicer fallito (exit code {rc})"
        )
        raise FdmSlicerError(
            f"{head}\n{stderr_tail or stdout_tail}"
        )

    try:
        gcode_path = _select_gcode(out_dir)
    except FdmSlicerError as exc:
        raise FdmSlicerError(
            f"{exc}\nLog (tail): {stdout_tail or stderr_tail}"
        ) from exc
    # La CLI non disegna le miniature (niente OpenGL): senza, lo schermo
    # della stampante (Snapmaker U1) mostra un'immagine qualsiasi.
    from .thumbnails import safe_add_thumbnails
    safe_add_thumbnails(gcode_path)
    return {"gcode_path": gcode_path, "stdout_tail": stdout_tail, "stderr_tail": stderr_tail}
