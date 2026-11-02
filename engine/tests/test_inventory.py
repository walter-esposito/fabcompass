"""Magazzino: scorte di materiali e utensili (CRUD, avviso scorta bassa)."""

import pytest
from fastapi.testclient import TestClient

from app import config
from app import main as main_mod
from app.services import inventory as inv


@pytest.fixture(autouse=True)
def _isola(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "INVENTORY_PATH", tmp_path / "inventory.json")


@pytest.fixture()
def client():
    with TestClient(main_mod.app) as c:
        yield c


def test_ciclo_completo(client):
    assert client.get("/api/inventory").json() == {"materials": [], "tools": []}
    # aggiungi un materiale
    r = client.post("/api/inventory/materials", json={
        "name": "Compensato pioppo", "kind": "legno", "process": "cnc",
        "thickness_mm": 5, "quantity": 8, "unit": "fogli", "low_at": 2,
        "location": "Scaffale 1"})
    assert r.status_code == 200
    item = r.json()
    assert item["id"] and item["quantity"] == 8.0 and item["thickness_mm"] == 5
    # aggiungi un utensile
    t = client.post("/api/inventory/tools", json={
        "name": "Fresa piana 3mm", "type": "endmill", "diameter_mm": 3,
        "process": "cnc", "quantity": 4, "low_at": 1}).json()
    inv_all = client.get("/api/inventory").json()
    assert len(inv_all["materials"]) == 1 and len(inv_all["tools"]) == 1
    # modifica quantità
    up = client.patch(f"/api/inventory/materials/{item['id']}", json={"quantity": 1}).json()
    assert up["quantity"] == 1.0 and up["name"] == "Compensato pioppo"  # campi non toccati restano
    # elimina
    assert client.delete(f"/api/inventory/tools/{t['id']}").json() == {"ok": True}
    assert client.get("/api/inventory").json()["tools"] == []


def test_nome_obbligatorio_e_categoria(client):
    assert client.post("/api/inventory/materials", json={"quantity": 3}).status_code == 422
    assert client.post("/api/inventory/sconosciuta", json={"name": "x"}).status_code == 422
    assert client.patch("/api/inventory/tools/inesistente", json={"quantity": 1}).status_code == 404


def test_persistenza(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "INVENTORY_PATH", tmp_path / "inv.json")
    inv.add("tools", {"name": "Punta 2mm", "diameter_mm": 2, "quantity": 10})
    assert inv.all_items()["tools"][0]["name"] == "Punta 2mm"
    # id/category nei campi vengono ignorati
    it = inv.add("materials", {"name": "MDF", "id": "FORZATO", "category": "x"})
    assert it["id"] != "FORZATO" and "category" not in it
