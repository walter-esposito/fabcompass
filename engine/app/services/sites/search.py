"""Ricerca combinata multi-sito (Snapmaker + MakerOnline + Thingiverse + SVGRepo).

combined_search() interroga tutte le sorgenti in PARALLELO con un solo
client httpx condiviso, mescola i risultati per rango (round-robin:
sp1, mo1, tv1, sr1, sp2, ...) e separa gli errori per sito, cosi' il
guasto di una sorgente non blocca le altre.
"""

from __future__ import annotations

import asyncio

import httpx

from . import makeronline, snapmaker, svgrepo, thingiverse, wikimedia

# Sorgenti (nome, modulo adapter): l'ordine definisce l'interleave
# round-robin e la sequenza delle voci in "errors". Ogni modulo adapter
# espone search(query, limit=..., client=...) che ritorna list[dict].
SOURCES: list[tuple[str, object]] = [
    ("snapmaker", snapmaker),
    ("makeronline", makeronline),
    ("thingiverse", thingiverse),
    ("svgrepo", svgrepo),
    ("wikimedia", wikimedia),
]

# Nomi delle sorgenti nell'ordine di SOURCES (per il contratto HTTP).
SOURCE_NAMES = [name for name, _ in SOURCES]


async def combined_search(
    query: str,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
) -> tuple[list[dict], list[dict]]:
    """Cerca in tutte le sorgenti, ritorna (risultati, errori).

    - `risultati`: item normalizzati mescolati per rango (round-robin),
      al massimo `limit` in totale.
    - `errori`: una voce {source, error} per ogni sorgente fallita
      (o vuota).

    Con `client=None` viene creato e chiuso un client unico condiviso
    da tutte le sorgenti.
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        outcomes = await asyncio.gather(
            *(mod.search(query, limit=limit, client=client)
              for _, mod in SOURCES),
            return_exceptions=True,
        )

        results: list[dict] = []
        errors: list[dict] = []
        lists: list[list[dict]] = []
        for (name, _), res in zip(SOURCES, outcomes):
            if isinstance(res, list):
                lists.append(res)
            else:
                errors.append({"source": name, "error": str(res)})

        # Interleave per rango (round-robin sulle sorgenti riuscite):
        # sp[0], mo[0], tv[0], sr[0], sp[1], ...
        i = 0
        while any(i < len(lst) for lst in lists) and len(results) < limit:
            for lst in lists:
                if len(results) >= limit:
                    break
                if i < len(lst):
                    results.append(lst[i])
            i += 1

        return results[:limit], errors
    finally:
        if own:
            await client.aclose()
