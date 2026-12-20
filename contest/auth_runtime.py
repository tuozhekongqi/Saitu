"""Portable authentication module for Saitu V2.2 (AUTH-22)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time

SCRYPT_N = 2**17
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 256 * 1024 * 1024
SCRYPT_DKLEN = 32
SESSION_TTL = 43200
MAX_USER_LEN = 64
MAX_ROLE_LEN = 64
MIN_PASS_LEN = 12
MAX_PASS_LEN = 128
MAX_TOKEN_LEN = 256
_DUMMY_SALT = b"\x00" * 16
_DUMMY_HASH = b"\x00" * SCRYPT_DKLEN


def _validate_bound(value: object, max_len: int, field: str) -> str:
    if (not isinstance(value, str) or not (1 <= len(value) <= max_len)
            or value.strip() != value or not value.isprintable()):
        raise ValueError(f"invalid {field}")
    return value


def _hash_password(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=SCRYPT_DKLEN,
    )


def _token_digest(token: object) -> bytes | None:
    if not isinstance(token, str) or not (1 <= len(token) <= MAX_TOKEN_LEN):
        return None
    return hashlib.sha256(token.encode("utf-8")).digest()


def install(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS auth_users ("
        "id TEXT PRIMARY KEY, "
        "username TEXT NOT NULL UNIQUE, "
        "pw_salt BLOB NOT NULL, "
        "pw_hash BLOB NOT NULL, "
        "role TEXT NOT NULL, "
        "created_at INTEGER NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS auth_sessions ("
        "token_hash BLOB PRIMARY KEY, "
        "user_id TEXT NOT NULL REFERENCES auth_users(id) ON DELETE CASCADE, "
        "expires_at INTEGER NOT NULL, "
        "created_at INTEGER NOT NULL)"
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id)")


def register(db: sqlite3.Connection, username: str, password: str, role: str) -> str:
    uname = _validate_bound(username, MAX_USER_LEN, "username")
    rname = _validate_bound(role, MAX_ROLE_LEN, "role")
    if not isinstance(password, str) or not (MIN_PASS_LEN <= len(password) <= MAX_PASS_LEN):
        raise ValueError("invalid password")
    uid = secrets.token_hex(16)
    salt = secrets.token_bytes(16)
    pw_hash = _hash_password(password, salt)
    try:
        db.execute(
            "INSERT INTO auth_users (id, username, pw_salt, pw_hash, role, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (uid, uname, salt, pw_hash, rname, int(time.time())),
        )
    except sqlite3.IntegrityError:
        raise ValueError("username already exists") from None
    return uid


def login(db: sqlite3.Connection, username: str, password: str) -> str:
    if (
        not isinstance(username, str)
        or not (1 <= len(username) <= MAX_USER_LEN)
        or username.strip() != username
        or not isinstance(password, str)
        or not (1 <= len(password) <= MAX_PASS_LEN)
    ):
        raise PermissionError("authentication failed")
    row = db.execute("SELECT id, pw_salt, pw_hash FROM auth_users WHERE username = ?", (username,)).fetchone()
    salt = row[1] if row is not None else _DUMMY_SALT
    expected = row[2] if row is not None else _DUMMY_HASH
    ok = hmac.compare_digest(_hash_password(password, salt), expected)
    if row is None or not ok:
        raise PermissionError("authentication failed")
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now,))
    db.execute(
        "INSERT INTO auth_sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (hashlib.sha256(token.encode("utf-8")).digest(), row[0], now + SESSION_TTL, now),
    )
    return token


def actor(db: sqlite3.Connection, token: str) -> dict[str, str]:
    digest = _token_digest(token)
    if digest is None:
        raise PermissionError("invalid session")
    row = db.execute(
        "SELECT u.id, u.role FROM auth_sessions s JOIN auth_users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ?",
        (digest, int(time.time())),
    ).fetchone()
    if row is None:
        raise PermissionError("invalid session")
    return {"id": str(row[0]), "role": str(row[1])}


def logout(db: sqlite3.Connection, token: str) -> None:
    digest = _token_digest(token)
    if digest is not None:
        db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (digest,))


def set_role(db: sqlite3.Connection, username: str, role: str) -> None:
    uname = _validate_bound(username, MAX_USER_LEN, "username")
    rname = _validate_bound(role, MAX_ROLE_LEN, "role")
    row = db.execute("SELECT id FROM auth_users WHERE username = ?", (uname,)).fetchone()
    if row is None:
        raise ValueError("user not found")
    db.execute("UPDATE auth_users SET role = ? WHERE id = ?", (rname, row[0]))
    db.execute("DELETE FROM auth_sessions WHERE user_id = ?", (row[0],))
