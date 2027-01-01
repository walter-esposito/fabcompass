"""Notifiche push ai telefoni (Web Push), senza librerie in piu' (2027-01-01).

- Testo cifrato per quel telefono: RFC 8291 (aes128gcm). Apple e Google lo
  consegnano ma non possono leggerlo.
- Firma del mittente: VAPID, RFC 8292 (ES256). Nessun account e nessuna
  registrazione: la chiave nasce sul PC dell'utente.

Regole di Apple (iOS 16.4+, pagina sulla schermata Home): firma valida al
massimo 24 ore e non rifatta piu' di una volta l'ora; 404 e 410 = quel
telefono non riceve piu'.
"""

from __future__ import annotations

import base64
import json
import os
import threading
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlsplit

# pagina pubblica del programma: il contatto che la norma chiede nella firma.
# Mai un indirizzo dell'utente.
CONTACT = "https://github.com/walter-esposito/fabcompass"
# solo i servizi dei browser: il motore non spedisce a indirizzi qualsiasi
_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com")
_SUFFIXES = (".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
JWT_LIFE = 12 * 3600
_JWT: Dict[Tuple[str, str], Tuple[float, str]] = {}
_LOCK = threading.Lock()


class PushError(RuntimeError):
    """gone = quel telefono non riceve piu': va tolto."""

    def __init__(self, text: str, gone: bool = False, retry: bool = False):
        super().__init__(text)
        self.gone, self.retry = gone, retry


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def allowed(endpoint: str) -> bool:
    try:
        u = urlsplit(endpoint)
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        return False
    return (u.scheme == "https" and port in (None, 443) and not u.username
            and (host in _HOSTS or host.endswith(_SUFFIXES)))


def _ec():
    from cryptography.hazmat.primitives.asymmetric import ec
    return ec


def new_key() -> str:
    ec = _ec()
    return b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))


def _private(key: str):
    ec = _ec()
    return ec.derive_private_key(int.from_bytes(unb64(key), "big"), ec.SECP256R1())


def _point(private) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def public_key(key: str) -> str:
    return b64(_point(_private(key)))


def check_keys(p256dh: str, auth: str) -> bool:
    ec = _ec()
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(p256dh))
        return len(unb64(auth)) == 16
    except ValueError:      # anche binascii.Error
        return False


def encrypt(text: bytes, p256dh: str, auth: str, *, salt: Optional[bytes] = None,
            sender: Optional[str] = None) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    ec = _ec()
    salt = salt or os.urandom(16)
    me = _private(sender or new_key())
    mine, theirs = _point(me), unb64(p256dh)
    shared = me.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))

    def hkdf(salt_: bytes, secret: bytes, info: bytes, n: int) -> bytes:
        return HKDF(algorithm=SHA256(), length=n, salt=salt_, info=info).derive(secret)
    secret = hkdf(unb64(auth), shared, b"WebPush: info\0" + theirs + mine, 32)
    cek = hkdf(salt, secret, b"Content-Encoding: aes128gcm\0", 16)
    nonce = hkdf(salt, secret, b"Content-Encoding: nonce\0", 12)
    return salt + (4096).to_bytes(4, "big") + bytes([len(mine)]) + mine + AESGCM(cek).encrypt(nonce, text + b"\x02", None)


def authorization(endpoint: str, key: str, now: Optional[float] = None) -> str:
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    from cryptography.hazmat.primitives.hashes import SHA256
    now = time.time() if now is None else now
    u = urlsplit(endpoint)
    aud = f"{u.scheme}://{u.netloc}"
    with _LOCK:
        made, head = _JWT.get((aud, key), (0.0, ""))
        if not head or not 0 <= now - made < JWT_LIFE / 2:
            parts = ({"typ": "JWT", "alg": "ES256"}, {"aud": aud, "exp": int(now + JWT_LIFE), "sub": CONTACT})
            body = ".".join(b64(json.dumps(p, separators=(",", ":")).encode()) for p in parts)
            r, s = decode_dss_signature(_private(key).sign(body.encode(), _ec().ECDSA(SHA256())))
            head = f"vapid t={body}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={public_key(key)}"
            _JWT[(aud, key)] = (now, head)
        return head


def send(sub: Dict[str, Any], message: Dict[str, Any], key: str, client) -> None:
    """Consegna a un telefono, o PushError."""
    import httpx
    if not allowed(sub["endpoint"]):
        raise PushError("indirizzo non riconosciuto", gone=True)
    data = encrypt(json.dumps(message, ensure_ascii=False).encode("utf-8"), sub["p256dh"], sub["auth"])
    try:
        r = client.post(sub["endpoint"], content=data, headers={
            "Authorization": authorization(sub["endpoint"], key), "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream", "TTL": "43200", "Urgency": "high"})
    except httpx.HTTPError as exc:
        raise PushError("il PC non raggiunge internet", retry=True) from exc
    if r.status_code in (404, 410):
        raise PushError("questo telefono non riceve più le notifiche", gone=True)
    if r.status_code >= 400:
        raise PushError(f"consegna rifiutata ({r.status_code})", retry=r.status_code == 429 or r.status_code >= 500)
