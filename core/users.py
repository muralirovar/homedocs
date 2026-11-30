"""User accounts: salted password hashes, authenticator (TOTP) secrets, recovery codes, lockout.

Stored in the same SQLite file as the records (table app_users).

Command line (recovery from a lockout; run on the Docker host):
    docker compose exec household-records python -m core.users list
    docker compose exec household-records python -m core.users reset <username>    # new authenticator + recovery codes, unlocks
    docker compose exec household-records python -m core.users delete <username>
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import totp

ITERATIONS = 600_000
MIN_PASSWORD = 12
MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
GENERIC_FAIL = "Invalid username, password or code."


# ----------------------------------------------------------------- passwords
def hash_password(password: str, iterations: int | None = None) -> str:
    iterations = iterations or ITERATIONS
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt_b64, digest_b64 = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = None


def _dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password("not-a-real-password")
    return _DUMMY_HASH


def check_new_password(password: str, username: str = "") -> str | None:
    """Return a problem description, or None when the password is acceptable."""
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters (a short sentence works well)."
    if username and username.lower() in password.lower():
        return "The password must not contain the username."
    if len(set(password)) < 5:
        return "The password is too repetitive."
    return None


def check_username(username: str) -> str | None:
    if not USERNAME_RE.match(username or ""):
        return "Username: 3-32 characters, letters, digits, dot, dash or underscore."
    return None


# ----------------------------------------------------------------- recovery codes
def new_recovery_codes(n: int = 8) -> list[str]:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no look-alike characters
    return ["".join(secrets.choice(alphabet) for _ in range(5)) + "-" + "".join(secrets.choice(alphabet) for _ in range(5))
            for _ in range(n)]


def _norm_recovery(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


def _hash_recovery(code: str) -> str:
    return hashlib.sha256(_norm_recovery(code).encode()).hexdigest()


# ----------------------------------------------------------------- store
class UserStore:
    def __init__(self, db_path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.init()

    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def init(self) -> None:
        with closing(self._conn()) as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS app_users ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "username TEXT NOT NULL UNIQUE COLLATE NOCASE, "
                "password_hash TEXT NOT NULL, totp_secret TEXT NOT NULL, "
                "recovery_hashes TEXT NOT NULL DEFAULT '[]', "
                "last_totp_step INTEGER NOT NULL DEFAULT 0, "
                "failed_attempts INTEGER NOT NULL DEFAULT 0, "
                "locked_until REAL NOT NULL DEFAULT 0, "
                "is_admin INTEGER NOT NULL DEFAULT 0, "
                "created_at TEXT NOT NULL)"
            )
            c.commit()

    # -- queries
    def count(self) -> int:
        with closing(self._conn()) as c:
            return c.execute("SELECT COUNT(*) FROM app_users").fetchone()[0]

    def list(self) -> list[dict]:
        with closing(self._conn()) as c:
            return [dict(r) for r in c.execute(
                "SELECT username, is_admin, created_at, locked_until FROM app_users ORDER BY id")]

    def _get(self, c, username: str):
        return c.execute("SELECT * FROM app_users WHERE username = ?", (username,)).fetchone()

    def exists(self, username: str) -> bool:
        with closing(self._conn()) as c:
            return self._get(c, username) is not None

    def is_admin(self, username: str) -> bool:
        with closing(self._conn()) as c:
            row = self._get(c, username)
            return bool(row and row["is_admin"])

    # -- changes
    def create(self, username: str, password_hash: str, secret: str, recovery_codes: list[str],
               is_admin: bool = False) -> None:
        problem = check_username(username)
        if problem:
            raise ValueError(problem)
        with closing(self._conn()) as c:
            if self._get(c, username):
                raise ValueError("That username already exists.")
            c.execute(
                "INSERT INTO app_users (username, password_hash, totp_secret, recovery_hashes, is_admin, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (username, password_hash, secret, json.dumps([_hash_recovery(x) for x in recovery_codes]),
                 1 if is_admin else 0, datetime.now().isoformat(timespec="seconds")))
            c.commit()

    def delete(self, username: str) -> None:
        with closing(self._conn()) as c:
            row = self._get(c, username)
            if row is None:
                raise ValueError("No such user.")
            if row["is_admin"] and c.execute("SELECT COUNT(*) FROM app_users WHERE is_admin = 1").fetchone()[0] <= 1:
                raise ValueError("You cannot delete the last administrator.")
            c.execute("DELETE FROM app_users WHERE username = ?", (username,))
            c.commit()

    def set_password(self, username: str, password_hash: str) -> None:
        with closing(self._conn()) as c:
            c.execute("UPDATE app_users SET password_hash = ?, failed_attempts = 0, locked_until = 0 "
                      "WHERE username = ?", (password_hash, username))
            c.commit()

    def reset_authenticator(self, username: str, secret: str, recovery_codes: list[str]) -> None:
        with closing(self._conn()) as c:
            if self._get(c, username) is None:
                raise ValueError("No such user.")
            c.execute("UPDATE app_users SET totp_secret = ?, recovery_hashes = ?, last_totp_step = 0, "
                      "failed_attempts = 0, locked_until = 0 WHERE username = ?",
                      (secret, json.dumps([_hash_recovery(x) for x in recovery_codes]), username))
            c.commit()

    def change_password(self, username: str, old_password: str, new_password: str) -> str | None:
        """Return an error message, or None on success."""
        with closing(self._conn()) as c:
            row = self._get(c, username)
        if row is None or not verify_password(old_password, row["password_hash"]):
            return "Current password is wrong."
        problem = check_new_password(new_password, username)
        if problem:
            return problem
        self.set_password(username, hash_password(new_password))
        return None

    # -- sign in
    def authenticate(self, username: str, password: str, code: str, now: float | None = None):
        """Return (ok, message, canonical_username). Password, then authenticator or recovery code."""
        now = time.time() if now is None else now
        username = (username or "").strip()
        with closing(self._conn()) as c:
            row = self._get(c, username)
            if row is None:
                verify_password(password or "", _dummy_hash())  # same cost as a real check
                return False, GENERIC_FAIL, None
            if row["locked_until"] > now:
                minutes = int((row["locked_until"] - now) // 60) + 1
                return False, f"Too many failed attempts. Try again in about {minutes} minute(s).", None

            ok = False
            if verify_password(password or "", row["password_hash"]):
                step = totp.verify(row["totp_secret"], code, now)
                if step is not None:
                    if step > row["last_totp_step"]:  # a code can be used only once
                        c.execute("UPDATE app_users SET last_totp_step = ? WHERE id = ?", (step, row["id"]))
                        ok = True
                else:
                    wanted = _hash_recovery(code)
                    hashes = json.loads(row["recovery_hashes"])
                    if len(_norm_recovery(code)) == 10 and wanted in hashes:
                        hashes.remove(wanted)  # recovery codes are single-use
                        c.execute("UPDATE app_users SET recovery_hashes = ? WHERE id = ?",
                                  (json.dumps(hashes), row["id"]))
                        ok = True

            if ok:
                c.execute("UPDATE app_users SET failed_attempts = 0, locked_until = 0 WHERE id = ?", (row["id"],))
                c.commit()
                return True, "", row["username"]

            failures = row["failed_attempts"] + 1
            locked = 0.0
            if failures >= MAX_FAILURES:
                failures, locked = 0, now + LOCK_SECONDS
            c.execute("UPDATE app_users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
                      (failures, locked, row["id"]))
            c.commit()
            return False, GENERIC_FAIL, None

    def recovery_codes_left(self, username: str) -> int:
        with closing(self._conn()) as c:
            row = self._get(c, username)
            return len(json.loads(row["recovery_hashes"])) if row else 0


# ----------------------------------------------------------------- command line
def _cli(argv: list[str]) -> int:
    data_dir = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
    users = UserStore(data_dir / "home_records.db")
    cmd = argv[0] if argv else "list"
    if cmd == "list":
        for u in users.list():
            locked = " (locked)" if u["locked_until"] > time.time() else ""
            print(f"{u['username']}{' [admin]' if u['is_admin'] else ''}{locked}  created {u['created_at']}")
        if not users.count():
            print("No users yet. Open the web page to create the first account.")
        return 0
    if cmd in ("reset", "delete") and len(argv) == 2:
        name = argv[1]
        try:
            if cmd == "delete":
                users.delete(name)
                print(f"Deleted {name}.")
            else:
                secret, codes = totp.new_secret(), new_recovery_codes()
                users.reset_authenticator(name, secret, codes)
                print(f"New authenticator for {name} (also unlocks the account).")
                print("Manual key :", totp.pretty_secret(secret))
                print("URI        :", totp.provisioning_uri(secret, name))
                print("Recovery codes (shown once):")
                for code in codes:
                    print("  ", code)
        except ValueError as exc:
            print("Error:", exc)
            return 1
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
