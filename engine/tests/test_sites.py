"""Sites (wave F): /api/sites/search + /api/sites/{source}/{id} + /load.

Test offline: nessun accesso di rete (adapter e download monkeypatchati;
l'unico adapter REALE usato e' snapmaker.detail su httpx.MockTransport,
per la regressione point A). Copre:
- search (6 sorgenti: snapmaker/makeronline/thingiverse/svgrepo/
  wikimedia/makerworld):
  200 interleave round-robin + errors vuoti / 400 query < 2 caratteri
  (contratto client: e' 400 e non 422) / 502 tutte le sorgenti fallite
  (detail col motivo per sito);
- detail: 200 shape / 404 sorgente sconosciuta / 422 id non valido
  (ValueError adapter) / 404 progetto inesistente (SiteError 404) /
  502 altro SiteError;
- load: 202 FDM (source dict da detail + notes "Cercato da <source>",
  staging DESIGNS_DIR/imp_<job_id>/, worker READY) / 201 laser SVG
  (file SVGRepo/Thingiverse: download_url REALE dell'adapter, pipeline
  laser REALE) / 502 MakerOnline 401 /
  404 macchina ignota (prima di toccare il sito) / 400 file_id assente /
  400 nessun file compatibile col processo;
- .cnc in /api/imports/prepare: 201 ready via parse_nc (tools +
  dimensioni; il file resta as-is con i marcatori @MKR);
- point A: snapmaker.detail espone l'URL di download nel file dict.
"""

import asyncio
import io
import time
import zipfile
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.services.sites import base as sites_base
from app.services.sites import makeronline as sites_makeronline
from app.services.sites import makerworld as sites_makerworld
from app.services.sites import snapmaker as sites_snapmaker
from app.services.sites import svgrepo as sites_svgrepo
from app.services.sites import thingiverse as sites_thingiverse
from app.services.sites import wikimedia as sites_wikimedia
from app.services.sites.base import SiteError


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """TestClient con cartelle job isolate (stesso pattern di test_imports)."""
    monkeypatch.setattr(main_mod, "GCODE_DIR", tmp_path / "gcode")
    monkeypatch.setattr(main_mod, "DESIGNS_DIR", tmp_path / "designs")
    (tmp_path / "gcode").mkdir()
    (tmp_path / "designs").mkdir()
    with TestClient(main_mod.app) as c:
        yield c


def _sp_result(i: int) -> dict:
    return {
        "source": "snapmaker", "id": str(100 + i), "title": f"SP {i}",
        "author": None, "thumbnail": None, "license": None,
        "kind": "3d_model", "downloads": None,
        "url": f"https://space.snapmaker.com/en/model/{100 + i}",
    }


def _mo_result(i: int) -> dict:
    return {
        "source": "makeronline", "id": str(200 + i), "title": f"MO {i}",
        "author": "Mario", "thumbnail": None,
        "license": "Standard Digital File License", "kind": "3d_model",
        "downloads": 5,
        "url": f"https://www.makeronline.com/model/{200 + i}.html",
    }


def _tv_result(i: int) -> dict:
    return {
        "source": "thingiverse", "id": str(300 + i), "title": f"TV {i}",
        "author": None, "thumbnail": None, "license": None,
        "kind": "laser_vector", "downloads": None,
        "url": f"https://www.thingiverse.com/thing:{300 + i}",
    }


def _sr_result(i: int) -> dict:
    return {
        "source": "svgrepo",
        "id": f"https://www.svgrepo.com/download/{400 + i}/clamp.svg",
        "title": f"SR {i}", "author": None, "thumbnail": None,
        "license": None, "kind": "laser_vector", "downloads": None,
        "url": f"https://www.svgrepo.com/download/{400 + i}/clamp.svg",
    }


def _mw_result(i: int) -> dict:
    return {
        "source": "makerworld",
        "id": str(900 + i),
        "title": f"MW {i}", "author": "Marta", "thumbnail": None,
        "license": None, "kind": "3d_model", "downloads": None,
        "url": f"https://makerworld.com/en/models/{900 + i}-mw-{i}",
    }


def test_search_200_interleaved_400_502(client, monkeypatch):
    async def sp_search(query, limit=20, client=None):
        return [_sp_result(i) for i in range(3)]

    async def mo_search(query, limit=20, client=None):
        return [_mo_result(i) for i in range(2)]

    async def tv_search(query, limit=20, client=None):
        return [_tv_result(0)]

    async def sr_search(query, limit=20, client=None):
        return [_sr_result(0)]

    async def wm_search(query, limit=20, client=None):
        return []

    async def mw_search(query, limit=20, client=None):
        # makerworld e' l'ultima sorgente in SOURCES: i suoi item
        # entrano nell'interleave per ultimi.
        return [_mw_result(i) for i in range(2)]

    monkeypatch.setattr(sites_wikimedia, "search", wm_search)
    monkeypatch.setattr(sites_makerworld, "search", mw_search)
    monkeypatch.setattr(sites_snapmaker, "search", sp_search)
    monkeypatch.setattr(sites_makeronline, "search", mo_search)
    monkeypatch.setattr(sites_thingiverse, "search", tv_search)
    monkeypatch.setattr(sites_svgrepo, "search", sr_search)

    # 200: 6 sorgenti mescolate per rango (sp1, mo1, tv1, sr1, mw1,
    # sp2, mo2, mw2, sp3; wikimedia vuota).
    resp = client.get("/api/sites/search", params={"q": "clamp"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["query"] == "clamp"
    assert [r["source"] for r in body["results"]] == [
        "snapmaker", "makeronline", "thingiverse", "svgrepo",
        "makerworld", "snapmaker", "makeronline", "makerworld",
        "snapmaker",
    ]
    assert body["errors"] == []

    # query < 2 caratteri -> 400 (contratto client, non 422).
    assert client.get("/api/sites/search", params={"q": "x"}).status_code == 400

    # Tutte le sorgenti fallite -> 502 col dettaglio per sito.
    async def fail_sp(query, limit=20, client=None):
        raise SiteError("HTTP 500 su snapmaker", status=500)

    async def fail_mo(query, limit=20, client=None):
        raise SiteError("timeout dopo 12s su makeronline")

    async def fail_tv(query, limit=20, client=None):
        raise SiteError("HTTP 500 su thingiverse", status=500)

    async def fail_sr(query, limit=20, client=None):
        raise SiteError("HTTP 500 su svgrepo", status=500)

    async def fail_wm(query, limit=20, client=None):
        raise SiteError("HTTP 500 su wikimedia", status=500)

    async def fail_mw(query, limit=20, client=None):
        raise SiteError("HTTP 500 su makerworld", status=500)

    monkeypatch.setattr(sites_wikimedia, "search", fail_wm)
    monkeypatch.setattr(sites_makerworld, "search", fail_mw)

    async def fail_vd(query, limit=20, client=None, page=1, folder=None):
        raise SiteError("HTTP 500 su vinish", status=500)
    from app.services.sites import vinish as sites_vinish_
    monkeypatch.setattr(sites_vinish_, "search", fail_vd)

    monkeypatch.setattr(sites_snapmaker, "search", fail_sp)
    monkeypatch.setattr(sites_makeronline, "search", fail_mo)
    monkeypatch.setattr(sites_thingiverse, "search", fail_tv)
    monkeypatch.setattr(sites_svgrepo, "search", fail_sr)
    from app.services.sites import search as sites_search
    sites_search.reset_state()  # la ricerca "clamp" di prima e' in cache
    resp = client.get("/api/sites/search", params={"q": "clamp"})
    assert resp.status_code == 502, resp.text
    detail = resp.json()["detail"]
    assert "nessuna sorgente raggiungibile" in detail
    for s in ("snapmaker", "makeronline", "thingiverse", "svgrepo",
              "wikimedia", "makerworld"):
        assert s in detail


def test_detail(client, monkeypatch):
    detail = {
        "source": "snapmaker", "id": "42", "title": "Clamp v7",
        "author": "Mario", "license": "Uso personale, non commerciale",
        "description": "Un clamp", "tags": ["clamp"],
        "url": "https://space.snapmaker.com/en/model/42",
        "files": [{"id": "42", "name": "clamp.3mf", "size": None,
                   "format": "3mf",
                   "url": "https://cdn.snapmaker.com/models/clamp.3mf"}],
    }

    async def ok_detail(model_id, client=None):
        return detail

    monkeypatch.setattr(sites_snapmaker, "detail", ok_detail)

    # 200: shape del detail (metadati + files).
    resp = client.get("/api/sites/snapmaker/42")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["title"] == "Clamp v7" and body["id"] == "42"
    assert body["files"][0]["name"] == "clamp.3mf"

    # Sorgente sconosciuta -> 404 (thingiverse/svgrepo sono note).
    assert client.get("/api/sites/makersite/1").status_code == 404

    # id non valido per la sorgente (adapter ValueError) -> 422.
    async def bad_detail(model_id, client=None):
        raise ValueError("id non numerico")

    monkeypatch.setattr(sites_snapmaker, "detail", bad_detail)
    resp = client.get("/api/sites/snapmaker/abc")
    assert resp.status_code == 422, resp.text
    assert "id non valido per snapmaker" in resp.json()["detail"]

    # Progetto inesistente (SiteError 404) -> 404.
    async def nf_detail(model_id, client=None):
        raise SiteError("HTTP 404 su detail", status=404)

    monkeypatch.setattr(sites_snapmaker, "detail", nf_detail)
    assert client.get("/api/sites/snapmaker/999").status_code == 404

    # Altro SiteError -> 502 (detail dell'errore).
    async def err_detail(model_id, client=None):
        raise SiteError("HTTP 500 su detail", status=500)

    monkeypatch.setattr(sites_snapmaker, "detail", err_detail)
    resp = client.get("/api/sites/snapmaker/42")
    assert resp.status_code == 502, resp.text
    assert "HTTP 500" in resp.json()["detail"]


def _minimal_3mf() -> bytes:
    """3MF minimo valido (Content_Types + rels + modello 1 triangolo)."""
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
        'content-types">'
        '<Default Extension="rels" ContentType="application/vnd.'
        'openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" ContentType="application/vnd.ms-'
        'package.3dmanufacturing-3dmodel+xml"/></Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/'
        '2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://'
        'schemas.microsoft.com/3dmanufacturing/2013/01/3d"/>'
        "</Relationships>"
    )
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<model unit="millimeter" xmlns="http://schemas.microsoft.com/'
        '3dmanufacturing/core/2015/02"><resources><object id="1" '
        'type="model"><mesh><vertices><vertex x="0" y="0" z="0"/>'
        '<vertex x="10" y="0" z="0"/><vertex x="0" y="10" z="0"/>'
        "</vertices><triangles><triangle v1=\"0\" v2=\"1\" v3=\"2\"/>"
        "</triangles></mesh></object></resources>"
        '<build><item objectid="1"/></build></model>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)
    return buf.getvalue()

def test_load_snapmaker_fdm_202(client, monkeypatch, tmp_path):
    detail = {
        "source": "snapmaker", "id": "42", "title": "Clamp v7",
        "author": "Mario", "license": "Uso personale, non commerciale",
        "description": "Un clamp", "tags": ["clamp", "legno"],
        "url": "https://space.snapmaker.com/en/model/42",
        "files": [{"id": "42", "name": "clamp.3mf", "size": None,
                   "format": "3mf",
                   "url": "https://cdn.snapmaker.com/models/clamp.3mf"}],
    }

    async def ok_detail(model_id, client=None):
        return detail

    monkeypatch.setattr(sites_snapmaker, "detail", ok_detail)

    # Download offline: scrive il 3MF in staging (niente rete).
    written = {}

    async def fake_download(client, url, dest, **kwargs):
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = _minimal_3mf()
        dest.write_bytes(data)
        written["url"] = url
        return len(data)

    monkeypatch.setattr(sites_base, "download_to_file", fake_download)

    # Slicer dry-run: niente OrcaSlicer, worker deterministico.
    gcode = tmp_path / "gcode" / "load_fake.nc"

    def fake_generate(dest, machine, *args, **kwargs):
        gcode.write_text("G28\nG1 X0.0 Y0.0 Z0.2 F1000\n", encoding="utf-8")
        return {"gcode_path": str(gcode),
                "preview": {"paths": [], "layers": []}}

    monkeypatch.setattr(main_mod.fdm_pipeline, "generate", fake_generate)

    resp = client.post(
        "/api/sites/snapmaker/42/load",
        json={"machine_id": "bambu_lab_a1_mini"},
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["process"] == "fdm"
    job = body["job"]
    assert job["process"] == "fdm" and job["status"] == "draft"
    assert job["machine_id"] == "bambu_lab_a1_mini"
    assert job["name"] == "Clamp v7"
    assert "preview" not in job and "error" not in job
    # File scaricato in staging DESIGNS_DIR/imp_<job_id>/ (3MF valido).
    p = Path(job["design_file"])
    assert p.parent.name.startswith("imp_")
    assert p.name == "clamp.3mf"
    zf = zipfile.ZipFile(p)
    assert zf.testzip() is None
    assert "3D/3dmodel.model" in zf.namelist()
    assert written["url"] == "https://cdn.snapmaker.com/models/clamp.3mf"
    # source = dict metadati della pipeline imports (da detail)...
    assert job["source"]["url"] == detail["url"]
    assert job["source"]["title"] == "Clamp v7"
    assert job["source"]["tags"] == ["clamp", "legno"]
    # ...e la sorgente resta identificata in notes.
    assert job["notes"]["instructions"] == "Cercato da snapmaker: Clamp v7"
    # 3MF: dimensioni non derivabili (solo .stl le espone).
    assert job["dimensions"] is None
    # Il worker porta il job a READY (slicer dry-run).
    deadline = time.monotonic() + 10
    last = {}
    while time.monotonic() < deadline:
        last = client.get(f"/api/fdm/jobs/{job['id']}").json()
        if last.get("status") in ("ready", "error"):
            break
        time.sleep(0.2)
    assert last.get("status") == "ready", last
    assert last.get("source", {}).get("title") == "Clamp v7"


def test_load_makeronline_401(client, monkeypatch):
    detail = {
        "source": "makeronline", "id": "55", "title": "Base v1",
        "author": "Luca", "license": "Standard Digital File License",
        "description": "", "tags": [],
        "url": "https://www.makeronline.com/model/55.html",
        "files": [{"id": "777", "name": "base.3mf", "size": 1234,
                   "format": "3mf"}],
    }

    async def ok_detail(model_id, client=None):
        return detail

    async def auth_denied(file_id, client=None):
        raise SiteError("HTTP 401 su get-download-url", status=401)

    monkeypatch.setattr(sites_makeronline, "detail", ok_detail)
    monkeypatch.setattr(sites_makeronline, "download_url", auth_denied)

    # 502 (mai 401 al client): detail con URL del progetto + pagina Importa.
    resp = client.post(
        "/api/sites/makeronline/55/load",
        json={"machine_id": "bambu_lab_a1_mini"},
    )
    assert resp.status_code == 502, resp.text
    msg = resp.json()["detail"]
    assert "401" in msg
    assert "Scarica da https://www.makeronline.com/model/55.html" in msg
    assert "Importa" in msg


def test_load_404_macchina_ignota(client):
    # Macchina ignota -> 404 PRIMA di toccare il sito (nessun patch
    # dell'adapter: se venisse chiamato esploderebbe o darebbe 502).
    resp = client.post(
        "/api/sites/snapmaker/42/load",
        json={"machine_id": "no_such_machine"},
    )
    assert resp.status_code == 404, resp.text
    assert "machine not found" in resp.json()["detail"]


def test_load_400_file_id_sconosciuto(client, monkeypatch):
    detail = {
        "source": "snapmaker", "id": "42", "title": "Clamp v7",
        "author": None, "license": None, "description": "", "tags": [],
        "url": "https://space.snapmaker.com/en/model/42",
        "files": [{"id": "42", "name": "clamp.3mf", "size": None,
                   "format": "3mf",
                   "url": "https://cdn.snapmaker.com/models/clamp.3mf"}],
    }

    async def ok_detail(model_id, client=None):
        return detail

    monkeypatch.setattr(sites_snapmaker, "detail", ok_detail)

    resp = client.post(
        "/api/sites/snapmaker/42/load",
        json={"machine_id": "bambu_lab_a1_mini", "file_id": "999"},
    )
    assert resp.status_code == 400, resp.text
    assert "file_id non presente nel progetto" in resp.json()["detail"]


def test_load_400_nessun_file_compatibile(client, monkeypatch):
    # Progetto con solo .3mf + macchina CNC -> nessun file compatibile.
    detail = {
        "source": "makeronline", "id": "55", "title": "Base v1",
        "author": "Luca", "license": "Standard Digital File License",
        "description": "", "tags": [],
        "url": "https://www.makeronline.com/model/55.html",
        "files": [{"id": "777", "name": "base.3mf", "size": 1234,
                   "format": "3mf"}],
    }

    async def ok_detail(model_id, client=None):
        return detail

    monkeypatch.setattr(sites_makeronline, "detail", ok_detail)

    resp = client.post(
        "/api/sites/makeronline/55/load",
        json={"machine_id": "makera_z1pro"},
    )
    assert resp.status_code == 400, resp.text
    assert "nessun file compatibile con il processo 'cnc'" in \
        resp.json()["detail"]


def test_prepare_cnc_extension(client):
    """.cnc accettato in /api/imports/prepare (CNC): 201 ready via
    parse_nc; il file resta as-is (marcatori @MKR inclusi), tools e
    dimensioni dal G-code."""
    nc = (";@MKR|Project: Edge clamps v7\n"
          ";@MKR|Material: 6061 Aluminum\n"
          "G90\nG21\nM7\nG0 X0 Y0\nG1 X10 Y0 F100\nT1\nG1 X20 Y0\n"
          "T2\nG1 X30 Y0\nM2\n").encode("utf-8")
    data = {"machine_id": "makera_z1pro",
            "instructions": "Progetto @MKR Edge clamps v7"}
    files = [("files", ("clamps.cnc", nc, "text/plain"))]
    resp = client.post("/api/imports/prepare", data=data, files=files)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["process"] == "cnc" and body["status"] == "ready"
    assert body["design_file"].endswith("clamps.cnc")
    assert body["gcode_path"] == body["design_file"]
    # NC as-is: i marcatori @MKR restano nel file in staging.
    p = Path(body["design_file"])
    assert p.read_bytes() == nc
    # Tools in ordine di apparizione e dimensioni dall'X/Y assoluti.
    assert body["tools"] == ["T1", "T2"]
    d = body["dimensions"]
    assert d["width_mm"] == 30.0 and d["depth_mm"] == 0.0
    assert d["fits_bed"] is True
    # Note dall'istruzione fornita (l'engine non parsia i commenti @MKR).
    assert "@MKR" in body["notes"]["instructions"]


def test_snapmaker_detail_file_url_point_a():
    """Point A: detail() espone l'URL di download (CDN) nel file dict.
    Adapter REALE su httpx.MockTransport (niente rete). Shape detail
    confermata live (nuova API api-models.snapmaker.com): files da
    printProfiles[] (fileUrl/fileName/fileSize), tags lista,
    copyright.name."""
    file_url = ("https://models.snapmaker.com/models/download/snapmaker/"
                "model-file/20261001/42/clamp.3mf")
    payload = {
        "code": 200, "msg": "success",
        "data": {
            "id": "42",
            "title": "Clamp v7",
            "creatorName": "Mario",
            "description": "Desc",
            "tags": ["clamp", "legno"],
            "copyright": {"id": 8, "name": "Licenza Snapmaker"},
            "printProfiles": [
                {"id": "9001", "title": "1 plate",
                 "fileUrl": file_url,
                 "fileName": "clamp.3mf", "fileSize": 45678},
            ],
        }
    }
    transport = httpx.MockTransport(
        lambda r: httpx.Response(200, json=payload)
    )

    async def run():
        async with httpx.AsyncClient(transport=transport) as c:
            return await sites_snapmaker.detail(42, client=c)

    d = asyncio.run(run())
    f = d["files"][0]
    assert f["url"] == file_url
    assert f["name"] == "clamp.3mf"
    assert f["format"] == "3mf"
    assert f["size"] == 45678
    assert d["tags"] == ["clamp", "legno"]
    assert d["license"] == "Licenza Snapmaker"
    assert d["author"] == "Mario"
    assert d["id"] == "42"


def _minimal_svg() -> bytes:
    """SVG minimo con un path chiuso (quadrato 20x20 mm): svgpathtools lo
    converte in contorni e la pipeline laser in G-code (offline)."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" '
        'viewBox="0 0 20 20">'
        '<path d="M0,0 L20,0 L20,20 L0,20 Z" fill="none"/>'
        "</svg>\n"
    ).encode("utf-8")


def test_load_svgrepo_laser_svg_201(client, monkeypatch):
    """SVGRepo -> laser (E2E offline): detail mockato (la cache in-process
    dell'adapter non si popola in test), download_url REALE dell'adapter
    (URL svg diretta, nessuna rete), download in staging finto, pipeline
    laser REALE -> 201 READY con G-code (M3/M5)."""
    detail = {
        "source": "svgrepo",
        "id": "https://www.svgrepo.com/download/1001/flower.svg",
        "title": "Flower Outline", "author": None, "license": None,
        "description": None, "tags": ["flower"],
        "url": "https://www.svgrepo.com/download/1001/flower.svg",
        "files": [
            {"id": "https://www.svgrepo.com/download/1001/flower.svg",
             "name": "flower.svg", "size": None, "format": "svg",
             "svg": "https://www.svgrepo.com/download/1001/flower.svg",
             "url": "https://www.svgrepo.com/download/1001/flower.svg"},
        ],
    }

    async def ok_detail(rid, client=None):
        return detail

    monkeypatch.setattr(sites_svgrepo, "detail", ok_detail)

    written = {}

    async def fake_download(client, url, dest, **kwargs):
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = _minimal_svg()
        dest.write_bytes(data)
        written["url"] = url
        return len(data)

    monkeypatch.setattr(sites_base, "download_to_file", fake_download)

    svg_id = quote(detail["id"], safe="")
    resp = client.post(
        f"/api/sites/svgrepo/{svg_id}/load",
        json={"machine_id": "mecpow_x5pro"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["process"] == "laser"
    job = body["job"]
    assert job["status"] == "ready"
    assert job["machine_id"] == "mecpow_x5pro"
    assert job["name"] == "Flower Outline"
    # download_url REALE dell'adapter: URL svg diretta del file.
    assert written["url"] == detail["files"][0]["svg"]
    # Staging DESIGNS_DIR/imp_<job_id>/ con il nome file della sorgente.
    p = Path(job["design_file"])
    assert p.parent.name.startswith("imp_")
    assert p.name == "flower.svg"
    # G-code laser REALE (pipeline): laser on/off Grbl (M3/M5).
    gcode = Path(job["gcode_path"]).read_text(encoding="utf-8")
    assert "M3" in gcode and "M5" in gcode
    # Metadati sorgente + note.
    assert job["source"]["title"] == "Flower Outline"
    assert job["notes"]["instructions"] == "Cercato da svgrepo: Flower Outline"


def test_load_thingiverse_laser_svg_201(client, monkeypatch):
    """Thingiverse -> laser (E2E offline): detail mockato, download_url
    REALE dell'adapter (campo download_url del file, nessuna rete),
    download in staging finto, pipeline laser REALE -> 201 READY."""
    svg = "https://cdn.thingiverse.com/assets/2026/1/2/502.svg"
    detail = {
        "source": "thingiverse", "id": "12345",
        "title": "Laser Cut Flower", "author": "alice", "license": "CC0",
        "description": "Un fiore da tagliare al laser.",
        "tags": ["laser", "cut"],
        "url": "https://www.thingiverse.com/thing:12345",
        "files": [
            {"id": "502", "name": "flower.svg", "size": None,
             "format": "svg", "download_url": svg, "url": svg},
        ],
    }

    async def ok_detail(rid, client=None):
        return detail

    monkeypatch.setattr(sites_thingiverse, "detail", ok_detail)

    written = {}

    async def fake_download(client, url, dest, **kwargs):
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = _minimal_svg()
        dest.write_bytes(data)
        written["url"] = url
        return len(data)

    monkeypatch.setattr(sites_base, "download_to_file", fake_download)

    resp = client.post(
        "/api/sites/thingiverse/12345/load",
        json={"machine_id": "mecpow_x5pro"},
    )
    assert resp.status_code == 201, resp.text
    job = resp.json()["job"]
    assert job["status"] == "ready"
    assert job["machine_id"] == "mecpow_x5pro"
    assert job["name"] == "Laser Cut Flower"
    # download_url REALE dell'adapter: campo download_url del file.
    assert written["url"] == svg
    assert Path(job["design_file"]).name == "flower.svg"
    gcode = Path(job["gcode_path"]).read_text(encoding="utf-8")
    assert "M3" in gcode and "M5" in gcode
    assert job["notes"]["instructions"] == \
        "Cercato da thingiverse: Laser Cut Flower"


# ---------------------------------------------------------------------------
# Supporti FDM (campo "supports" nel body): process_overrides (wave F1)
# ---------------------------------------------------------------------------


def test_load_snapmaker_fdm_supports(client, monkeypatch, tmp_path):
    """sitesLoad FDM con "supports" nel body: job.process_overrides forma
    esatta per on/off/auto (offline); senza campo, campo assente; valore
    fuori dominio -> 422."""
    detail = {
        "source": "snapmaker", "id": "42", "title": "Clamp v7",
        "author": "Mario", "license": "Uso personale, non commerciale",
        "description": "Un clamp", "tags": ["clamp"],
        "url": "https://space.snapmaker.com/en/model/42",
        "files": [{"id": "42", "name": "clamp.3mf", "size": None,
                   "format": "3mf",
                   "url": "https://cdn.snapmaker.com/models/clamp.3mf"}],
    }

    async def ok_detail(model_id, client=None):
        return detail

    monkeypatch.setattr(sites_snapmaker, "detail", ok_detail)

    async def fake_download(client, url, dest, **kwargs):
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = _minimal_3mf()
        dest.write_bytes(data)
        return len(data)

    monkeypatch.setattr(sites_base, "download_to_file", fake_download)

    gcode = tmp_path / "gcode" / "load_supports.gcode"

    def fake_generate(dest, machine, *args, **kwargs):
        gcode.write_text("G28\nG1 X0.0 Y0.0 Z0.2 F1000\n", encoding="utf-8")
        return {"gcode_path": str(gcode),
                "preview": {"paths": [], "layers": []}}

    monkeypatch.setattr(main_mod.fdm_pipeline, "generate", fake_generate)

    def load(supports=None):
        body = {"machine_id": "bambu_lab_a1_mini"}
        if supports is not None:
            body["supports"] = supports
        return client.post("/api/sites/snapmaker/42/load", json=body)

    resp = load("on")
    assert resp.status_code == 202, resp.text
    assert resp.json()["job"]["process_overrides"] == {
        "supports": "on", "enable_support": True, "support_type": "normal"}
    assert load("off").json()["job"]["process_overrides"] == {
        "supports": "off", "enable_support": False, "support_type": None}
    assert load("auto").json()["job"]["process_overrides"] == {
        "supports": "auto", "enable_support": None, "support_type": None}
    # Senza "supports" nel body: campo assente (job nato senza parametri).
    assert "process_overrides" not in load(None).json()["job"]
    # Valore fuori dominio -> 422 (contratto client wave F1).
    assert load("no").status_code == 422


def test_load_cnc_supports_ignored(client, monkeypatch):
    """CNC: "supports" nel body e' ignorato (niente process_overrides nel
    job; il file NC resta as-is)."""
    nc = b"G90\nT1\nG0 X0 Y0\nG1 X10 Y0\nM30\n"
    detail = {
        "source": "snapmaker", "id": "43", "title": "Piano",
        "author": None, "license": None, "description": "", "tags": [],
        "url": "https://space.snapmaker.com/en/model/43",
        "files": [{"id": "43", "name": "piano.nc", "size": len(nc),
                   "format": "nc",
                   "url": "https://cdn.snapmaker.com/models/piano.nc"}],
    }

    async def ok_detail(model_id, client=None):
        return detail

    async def fake_download(client, url, dest, **kwargs):
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(nc)
        return len(nc)

    monkeypatch.setattr(sites_snapmaker, "detail", ok_detail)
    monkeypatch.setattr(sites_base, "download_to_file", fake_download)

    resp = client.post(
        "/api/sites/snapmaker/43/load",
        json={"machine_id": "makera_z1pro", "supports": "on"},
    )
    assert resp.status_code == 201, resp.text
    job = resp.json()["job"]
    assert job["status"] == "ready"
    assert "process_overrides" not in job


# ---------------------------------------------------------------------------
# 2026-11-01: download che segue i redirect + apertura nelle pagine guidate
# ---------------------------------------------------------------------------


def test_download_segue_redirect_e_rifiuta_html(tmp_path):
    """Regressione: Snapmaker risponde 301 verso il CDN; senza
    follow_redirects si salvava la pagina "301 Moved Permanently" come .3mf
    (OrcaSlicer: "Loading of a model file failed")."""
    real = b"PK\x03\x04 finto 3mf"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/file.3mf":
            return httpx.Response(301, headers={"location": "https://cdn.example/real.3mf"},
                                  text="<html>301 Moved Permanently</html>")
        if request.url.path == "/real.3mf":
            return httpx.Response(200, content=real,
                                  headers={"content-type": "application/octet-stream"})
        if request.url.path == "/login.stl":
            return httpx.Response(200, text="<html>accedi</html>",
                                  headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404)

    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            n = await sites_base.download_to_file(c, "https://site.example/file.3mf",
                                                  tmp_path / "a.3mf")
            with pytest.raises(SiteError, match="pagina web"):
                await sites_base.download_to_file(c, "https://site.example/login.stl",
                                                  tmp_path / "b.stl")
            return n

    assert asyncio.run(main()) == len(real)
    assert (tmp_path / "a.3mf").read_bytes() == real


def _mixed_detail():
    return {
        "source": "snapmaker", "id": "777", "title": "Insegna", "author": "Ada",
        "license": "CC BY", "description": None, "tags": [],
        "url": "https://space.snapmaker.com/en/model/777",
        "files": [
            {"id": "1", "name": "insegna.stl", "size": 10, "format": "stl",
             "url": "https://cdn.example/insegna.stl"},
            {"id": "2", "name": "insegna.dxf", "size": 10, "format": "dxf",
             "url": "https://cdn.example/insegna.dxf"},
        ],
    }


def test_sites_file_apre_nella_pagina_guidata(client, monkeypatch):
    async def ok_detail(rid, client=None):
        return _mixed_detail()

    async def fake_download(client, url, dest, **kwargs):
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(b"contenuto di " + url.encode())
        return 1

    monkeypatch.setattr(sites_snapmaker, "detail", ok_detail)
    monkeypatch.setattr(sites_base, "download_to_file", fake_download)

    # CNC senza file_id: sceglie il DXF (non l'STL)
    r = client.get("/api/sites/snapmaker/777/file", params={"process": "cnc"})
    assert r.status_code == 200, r.text
    assert r.content == b"contenuto di https://cdn.example/insegna.dxf"
    assert 'filename="insegna.dxf"' in r.headers["content-disposition"]
    from urllib.parse import unquote
    import json as _json
    meta = _json.loads(unquote(r.headers["x-orcaforge-meta"]))
    assert meta == {"source": "snapmaker", "title": "Insegna", "author": "Ada",
                    "license": "CC BY", "url": "https://space.snapmaker.com/en/model/777"}

    # stampa 3D: l'STL
    r = client.get("/api/sites/snapmaker/777/file", params={"process": "fdm"})
    assert r.status_code == 200
    assert r.content.endswith(b"insegna.stl")

    # STL scelto esplicitamente per la CNC: 400 con spiegazione per principianti
    r = client.get("/api/sites/snapmaker/777/file", params={"process": "cnc", "file_id": "1"})
    assert r.status_code == 400
    assert "serve un disegno 2D" in r.json()["detail"]

    r = client.get("/api/sites/snapmaker/777/file", params={"process": "boh"})
    assert r.status_code == 422
    # il dettaglio resta raggiungibile (la rotta /file non lo cattura)
    assert client.get("/api/sites/snapmaker/777").status_code == 200


def test_svgrepo_429_messaggio_chiaro():
    def handler(request):
        return httpx.Response(429, text="<!DOCTYPE html><html>rate limited</html>")

    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await sites_svgrepo.search("gear", client=c)

    with pytest.raises(SiteError, match="limitando le richieste"):
        asyncio.run(main())


def test_download_rifiuta_risposte_che_non_sono_il_file(tmp_path):
    """Snapmaker Space senza login risponde 200 con "URL expired" o
    "Missing ..." in text/plain: non va salvato come modello."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/scaduto.3mf":
            return httpx.Response(200, text="URL expired",
                                  headers={"content-type": "text/plain;charset=UTF-8"})
        if request.url.path == "/finto.3mf":
            return httpx.Response(200, content=b"not a zip at all",
                                  headers={"content-type": "application/octet-stream"})
        return httpx.Response(200, text="<svg xmlns='http://www.w3.org/2000/svg'/>",
                              headers={"content-type": "text/plain"})

    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            for name in ("scaduto.3mf", "finto.3mf"):
                with pytest.raises(SiteError, match="non ha consegnato il file") as exc:
                    await sites_base.download_to_file(c, f"https://s.example/{name}",
                                                      tmp_path / name)
                assert exc.value.status == 403
                assert not (tmp_path / name).exists()
            # un SVG piccolo servito come text/plain e' valido (contiene <svg)
            n = await sites_base.download_to_file(c, "https://s.example/icona.svg",
                                                  tmp_path / "icona.svg")
            return n > 0 and (tmp_path / "icona.svg").exists()

    assert asyncio.run(main())
