"""Ricerca combinata multi-sito (Snapmaker + MakerOnline).

combined_search() interroga entrambi i siti in PARALLELO con un solo
client httpx condiviso, mescola i risultati per rango (round-robin:
sp1, mo1, sp2, mo2, ...) e separa gli errori per sito, cosi' il guasto
di un sito non blocca l'altro.
"""

from __future__ import annotations

import asyncio

import httpx

from . import makeronline, snapmaker


async def combined_search(
    query: str,
    limit: int = 20,
    client: httpx.AsyncClient | None = None,
) -> tuple[list[dict], list[dict]]:
    """Cerca in Snapmaker e MakerOnline, ritorna (risultati, errori).

    - `risultati`: item normalizzati mescolati per rango (round-robin),
      al massimo `limit` in totale.
    - `errori`: una voce {source, error} per ogni sito fallito (o vuota).

    Con `client=None` viene creato e chiuso un client unico condiviso
    da entrambi i siti.
    """
    own = client is None
    if own:
        client = httpx.AsyncClient()
    try:
        snap_res, mo_res = await asyncio.gather(
            snapmaker.search(query, limit=limit, client=client),
            makeronline.search(query, limit=limit, client=client),
            return_exceptions=True,
        )

        results: list[dict] = []
        errors: list[dict] = []
        snap_list = snap_res if isinstance(snap_res, list) else []
        mo_list = mo_res if isinstance(mo_res, list) else []
        if not isinstance(snap_res, list):
            errors.append({"source": "snapmaker", "error": str(snap_res)})
        if not isinstance(mo_res, list):
            errors.append({"source": "makeronline", "error": str(mo_res)})

        # Interleave per rango: sp[0], mo[0], sp[1], mo[1], ...
        i = 0
        while (i < len(snap_list) or i < len(mo_list)) and len(results) < limit:
            if i < len(snap_list):
                results.append(snap_list[i])
            if i < len(mo_list) and len(results) < limit:
                results.append(mo_list[i])
            i += 1

        return results[:limit], errors
    finally:
        if own:
            await client.aclose()
