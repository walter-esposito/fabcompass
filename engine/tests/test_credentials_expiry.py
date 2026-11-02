"""Scadenza dei token JWT (MakerOnline): letta dal payload per avvisare."""

import base64
import json

from fastapi.testclient import TestClient

from app import main as main_mod
from app.services import credentials as creds


def _jwt(payload):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'HS512'})}.{enc(payload)}.firma"


def test_scadenza_dal_payload():
    tok = _jwt({"exp": 1_000_000 + 10 * 86400})
    assert creds.jwt_expiry(tok) == 1_000_000 + 10 * 86400
    info = creds.expiry_info(tok, now=1_000_000)
    assert info == {"expires_at": 1_000_000 + 864000, "days_left": 10, "expired": False}
    assert creds.expiry_info(tok, now=2_000_000)["expired"] is True


def test_token_non_jwt_nessuna_scadenza():
    assert creds.jwt_expiry("abc123") is None
    assert creds.expiry_info("a.b.c") == {}


def test_api_espone_solo_la_scadenza():
    tok = _jwt({"exp": 4_102_444_800})  # 2100
    with TestClient(main_mod.app) as client:
        client.post("/api/credentials/makeronline_token", json={"value": tok})
        st = {c["name"]: c for c in client.get("/api/credentials").json()["credentials"]}
    mo = st["makeronline_token"]
    assert mo["expires_at"] == 4_102_444_800 and mo["expired"] is False
    assert tok not in json.dumps(st)
