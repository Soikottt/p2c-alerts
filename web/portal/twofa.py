"""Two-step login (authenticator app code, RFC 6238), recovery codes, and the "sign out everywhere" switch.

State lives in its own table `user_security`, made the first time it is used (CREATE TABLE IF NOT EXISTS).
The secret of the authenticator app is stored encrypted (Fernet) with a key made from DJANGO_SECRET_KEY (or TWOFA_KEY).
Recovery codes are stored only as hashes.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import struct
import time

import db  # main project
from django.conf import settings

ISSUER = "P2C Alert Center"
STEP = 30
DIGITS = 6
GLOBAL = "*"                      # the "sign out every staff login" switch
_ready = False


def ensure():
    global _ready
    if _ready:
        return
    db.x("""CREATE TABLE IF NOT EXISTS user_security (
              user_name TEXT PRIMARY KEY,
              totp_secret TEXT,
              totp_pending TEXT,
              totp_enabled BOOLEAN NOT NULL DEFAULT FALSE,
              last_counter BIGINT NOT NULL DEFAULT 0,
              recovery JSONB NOT NULL DEFAULT '[]'::jsonb,
              valid_from BIGINT NOT NULL DEFAULT 0,
              known_addresses JSONB NOT NULL DEFAULT '[]'::jsonb,
              updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
    _ready = True


def _again(fn):
    """If the table is missing (it was dropped), make it again and try once more."""
    def run(*a, **kw):
        global _ready
        try:
            return fn(*a, **kw)
        except Exception as e:
            if type(e).__name__ not in ("ProgrammingError", "UndefinedTable"):
                raise
            _ready = False
            return fn(*a, **kw)
    run.__name__ = fn.__name__
    return run


def _k(name):
    return (name or "").strip().casefold()[:100]


@_again
def _row(name):
    ensure()
    return db.q1("SELECT * FROM user_security WHERE user_name=:n", n=_k(name))


@_again
def _touch(name):
    ensure()
    db.x("INSERT INTO user_security (user_name) VALUES (:n) ON CONFLICT (user_name) DO NOTHING", n=_k(name))


# ---- encryption of the secret --------------------------------------------------------------------------------------
def _fernet():
    from cryptography.fernet import Fernet
    seed = os.environ.get("TWOFA_KEY") or settings.SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("p2c-2fa|" + seed).encode()).digest()))


def _seal(secret):
    return _fernet().encrypt(secret.encode()).decode()


def _open(token):
    try:
        return _fernet().decrypt(token.encode()).decode()
    except Exception:
        return None                   # key changed or data damaged: the person uses a recovery code


# ---- the one-time codes --------------------------------------------------------------------------------------------
def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def code_at(secret, counter):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITS)
    return str(number).zfill(DIGITS)


def _match(secret, code, now=None, after=0):
    """The counter that matches (this 30 seconds, one before or one after), only if it is newer than `after`. Else None."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) != DIGITS:
        return None
    now_counter = int((now or time.time()) // STEP)
    for counter in (now_counter, now_counter - 1, now_counter + 1):
        if counter > after and hmac.compare_digest(code_at(secret, counter), code):
            return counter
    return None


def uri(name, secret):
    from urllib.parse import quote
    return (f"otpauth://totp/{quote(ISSUER)}:{quote(name)}?secret={secret}&issuer={quote(ISSUER)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP}")


def qr_data_uri(text):
    try:
        import segno
        return segno.make(text, error="m").svg_data_uri(scale=5, border=2, dark="#111111")
    except Exception:
        return ""


def pretty(secret):
    return " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))


# ---- state -----------------------------------------------------------------------------------------------------------
def _forget():
    global _ready
    _ready = False


def enabled(name):
    try:
        row = _row(name)
    except Exception:
        _forget()
        return False
    return bool(row and row["totp_enabled"] and row["totp_secret"])


@_again
def start_setup(name):
    """Makes a new secret (not active yet) and returns it."""
    _touch(name)
    secret = new_secret()
    db.x("UPDATE user_security SET totp_pending=:s, updated_at=NOW() WHERE user_name=:n", s=_seal(secret), n=_k(name))
    return secret


@_again
def pending_secret(name):
    row = _row(name)
    return _open(row["totp_pending"]) if row and row["totp_pending"] else None


@_again
def finish_setup(name, code):
    """The person typed the first code from the app: switch two-step login on. Returns the recovery codes, or None."""
    secret = pending_secret(name)
    counter = _match(secret, code) if secret else None
    if not counter:
        return None
    codes = _make_recovery()
    db.x("UPDATE user_security SET totp_secret=:s, totp_pending=NULL, totp_enabled=TRUE, last_counter=:c, recovery=CAST(:r AS jsonb), "
         "updated_at=NOW() WHERE user_name=:n", s=_seal(secret), c=counter, r=json.dumps([_hash(c) for c in codes]), n=_k(name))
    return codes


@_again
def check_code(name, code):
    """A correct app code that was not used before. Each code works once."""
    row = _row(name)
    if not row or not row["totp_enabled"] or not row["totp_secret"]:
        return False
    secret = _open(row["totp_secret"])
    counter = _match(secret, code, after=int(row["last_counter"])) if secret else None
    if not counter:
        return False
    won = db.q1("UPDATE user_security SET last_counter=:c WHERE user_name=:n AND last_counter < :c RETURNING 1 AS x", c=counter, n=_k(name))
    return bool(won)


def _hash(code):
    return hashlib.sha256(("p2c-rc|" + _norm(code)).encode()).hexdigest()


def _norm(code):
    return "".join(ch for ch in str(code or "").lower() if ch.isalnum())


def _make_recovery(count=8):
    return [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(count)]


@_again
def use_recovery(name, code):
    """A recovery code works once. Returns True and removes it."""
    row = _row(name)
    if not row or not row["totp_enabled"] or len(_norm(code)) != 12:
        return False
    wanted = _hash(code)
    keep, hit = [], False
    for h in (row["recovery"] or []):
        if not hit and hmac.compare_digest(h, wanted):
            hit = True
        else:
            keep.append(h)
    if hit:
        db.x("UPDATE user_security SET recovery=CAST(:r AS jsonb), updated_at=NOW() WHERE user_name=:n", r=json.dumps(keep), n=_k(name))
    return hit


@_again
def recovery_left(name):
    row = _row(name)
    return len(row["recovery"] or []) if row else 0


@_again
def new_recovery(name):
    codes = _make_recovery()
    db.x("UPDATE user_security SET recovery=CAST(:r AS jsonb), updated_at=NOW() WHERE user_name=:n", r=json.dumps([_hash(c) for c in codes]), n=_k(name))
    return codes


@_again
def disable(name):
    _touch(name)
    db.x("UPDATE user_security SET totp_secret=NULL, totp_pending=NULL, totp_enabled=FALSE, recovery='[]'::jsonb, last_counter=0, "
         "updated_at=NOW() WHERE user_name=:n", n=_k(name))


# ---- sign out everywhere -------------------------------------------------------------------------------------------
@_again
def valid_from(name):
    """Logins made before this time (seconds) are no longer valid. 0 = no limit."""
    try:
        ensure()
        rows = db.q("SELECT valid_from FROM user_security WHERE user_name IN (:a, :g)", a=_k(name), g=GLOBAL)
    except Exception:
        _forget()
        return 0
    return max([int(r["valid_from"]) for r in rows] or [0])


@_again
def revoke(name):
    _touch(name)
    now = int(time.time())
    db.x("UPDATE user_security SET valid_from=:t, updated_at=NOW() WHERE user_name=:n", t=now, n=_k(name))
    return now


def revoke_all_staff():
    return revoke(GLOBAL)


def revoke_all_managers():
    return revoke("managers*")


@_again
def managers_valid_from():
    try:
        ensure()
        row = db.q1("SELECT valid_from FROM user_security WHERE user_name='managers*'")
    except Exception:
        _forget()
        return 0
    return int(row["valid_from"]) if row else 0


# ---- new addresses ---------------------------------------------------------------------------------------------------
@_again
def new_address(name, address):
    """True when this person logs in from an address not seen before (the first login ever is not 'new')."""
    try:
        ip = ipaddress.ip_address(address)
        net = ipaddress.ip_network(f"{ip}/{24 if ip.version == 4 else 48}", strict=False)
        mark = hashlib.sha256(("p2c-ip|" + str(net)).encode()).hexdigest()[:16]
    except ValueError:
        return False
    _touch(name)
    row = _row(name)
    known = list(row["known_addresses"] or [])
    if mark in known:
        return False
    known = (known + [mark])[-20:]
    db.x("UPDATE user_security SET known_addresses=CAST(:k AS jsonb) WHERE user_name=:n", k=json.dumps(known), n=_k(name))
    return len(known) > 1
