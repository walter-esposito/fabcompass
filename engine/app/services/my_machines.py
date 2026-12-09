"""Le macchine dell'utente (pagina Profili → «Le tue macchine»).

FabCompass conosce molti profili di serie (Kobra, Genmitsu, Mecpow…), ma
l'utente vuole vedere solo le sue: quelle aggiunte, quelle collegate e
quelle scelte (2026-12-02). File: config.MY_MACHINES_PATH = {"ids": [...]}.
Se il file non c'è ancora, chi chiama passa l'elenco iniziale (aggiunte +
collegate) e viene salvato.
"""

import json
from typing import Iterable, List, Optional

from .. import config


def _path():
    return config.MY_MACHINES_PATH


def exists() -> bool:
    return _path().is_file()


def load() -> Optional[List[str]]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ids = data.get("ids") if isinstance(data, dict) else None
    return [str(i) for i in ids] if isinstance(ids, list) else None


def save(ids: Iterable[str]) -> List[str]:
    out: List[str] = []
    for i in ids:
        if i and i not in out:
            out.append(str(i))
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"ids": out}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return out


def add(machine_id: str, initial: Iterable[str] = ()) -> List[str]:
    cur = load()
    if cur is None:
        cur = list(initial)
    if machine_id not in cur:
        cur.append(machine_id)
    return save(cur)


def remove(machine_id: str, initial: Iterable[str] = ()) -> List[str]:
    cur = load()
    if cur is None:
        cur = list(initial)
    return save([i for i in cur if i != machine_id])
