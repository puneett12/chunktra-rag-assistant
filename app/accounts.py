"""Accounts and logins, in one small database file (data/accounts/, ignored by git).

Passwords are stored as scrypt hashes, and the login tickets kept in browsers as
SHA-256 hashes, so the file alone lets nobody in.

An account has a role: the id of a user in data/users.yaml, which says what that
role may see. New accounts are guests. An admin changes roles on the website; the
first admin is made here:

    python -m app.accounts access someone@example.com admin
    python -m app.accounts list
    python -m app.accounts invite       (a sign-up code, for INVITE_ONLY=true)
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace

from app.config import settings
from app.users import GUEST, load_users

SESSION_DAYS = 14
MIN_PASSWORD, MAX_PASSWORD = 10, 200
INVITE_DAYS = 14
MAX_TRIES, TRIES_WINDOW = 10, 15 * 60      # wrong passwords for one email, in seconds

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    password TEXT, google_id TEXT UNIQUE, role TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY, expires INTEGER NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS invites (code TEXT PRIMARY KEY, expires INTEGER NOT NULL);
"""


class AccountError(ValueError):
    """Something the person can put right. The message is safe to show them."""


class WrongLogin(AccountError):
    pass


class TooManyTries(AccountError):
    pass


class EmailTaken(AccountError):
    pass


class InviteNeeded(AccountError):
    def __init__(self):
        super().__init__("Sign-up needs an invite code, and that one is not valid. "
                         "Each code works once.")


@dataclass(frozen=True)
class Account:
    id: str
    email: str
    name: str
    role: str
    has_password: bool = True      # False: they log in with Google


@contextmanager
def _db():
    path = settings.accounts_path
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # owner-only from the moment it exists
    os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
    db = sqlite3.connect(path, timeout=10)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
        with db:            # saves at the end, or undoes everything on an error
            yield db
    finally:
        db.close()


def _account(row: sqlite3.Row | None) -> Account | None:
    return Account(row["id"], row["email"], row["name"], row["role"],
                   row["password"] is not None) if row else None


# --- passwords ----------------------------------------------------------------

# slow on purpose, so only two at once: guesses must not take the whole computer
_hashing = threading.Semaphore(2)


def _scrypt(password: str, salt: bytes) -> bytes:
    with _hashing:
        return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5)


def _hash(password: str) -> str:
    salt = os.urandom(16)
    return f"{salt.hex()}${_scrypt(password, salt).hex()}"


def _matches(password: str, saved: str | None) -> bool:
    # without a saved password do the same work, so timing does not show who has an account
    salt, expected = (saved or f"{'00' * 16}${'00' * 64}").split("$")
    same = hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), bytes.fromhex(expected))
    return same and saved is not None


_tries: dict[str, list[float]] = {}
_tries_lock = threading.Lock()


def _count_try(email: str) -> None:
    """Counted before checking the password, so parallel guesses all count."""
    now = time.monotonic()
    with _tries_lock:
        for key in [k for k, times in _tries.items() if now - times[-1] > TRIES_WINDOW]:
            del _tries[key]
        recent = [t for t in _tries.get(email, []) if now - t < TRIES_WINDOW]
        if len(recent) >= MAX_TRIES:
            raise TooManyTries("Too many tries. Wait 15 minutes, then try again.")
        _tries[email] = [*recent, now]


# --- invites ------------------------------------------------------------------

def _invite_hash(code: str) -> str:
    return hashlib.sha256(re.sub(r"[\s-]", "", code).lower().encode()).hexdigest()


def new_invite() -> str:
    """A code that lets one person sign up, within INVITE_DAYS."""
    code = secrets.token_hex(8)
    now = int(time.time())
    with _db() as db:
        db.execute("DELETE FROM invites WHERE expires <= ?", (now,))
        db.execute("INSERT INTO invites VALUES (?, ?)",
                   (_invite_hash(code), now + INVITE_DAYS * 86400))
    return "-".join(code[i:i + 4] for i in range(0, 16, 4))


def _check_invite(invite: str) -> None:
    """Cheap, and before the slow hashing of a password. _insert() has the last word."""
    if not settings.invite_only:
        return
    with _db() as db:
        if not db.execute("SELECT 1 FROM invites WHERE code = ? AND expires > ?",
                          (_invite_hash(invite), int(time.time()))).fetchone():
            raise InviteNeeded()


# --- signing up and in --------------------------------------------------------

def _clean_email(email: str) -> str:
    email = email.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise AccountError("Enter a valid email address.")
    return email


def _insert(email: str, name: str, password: str | None, google_id: str | None,
            invite: str = "") -> Account:
    account = Account(f"acct-{secrets.token_hex(8)}", email, name, GUEST, password is not None)
    try:
        with _db() as db:
            # with the account or not at all: a taken email does not use up the code,
            # and two people cannot use one code at the same moment
            if settings.invite_only and not db.execute(
                    "DELETE FROM invites WHERE code = ? AND expires > ?",
                    (_invite_hash(invite), int(time.time()))).rowcount:
                raise InviteNeeded()
            db.execute("INSERT INTO accounts VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (account.id, email, name, password, google_id, account.role,
                        int(time.time())))
    except sqlite3.IntegrityError:
        raise EmailTaken("That email already has an account. Log in instead.") from None
    return account


def _clean_name(name: str) -> str:
    name = " ".join(name.split())
    if not 1 <= len(name) <= 80:
        raise AccountError("Enter your name, up to 80 characters.")
    return name


def _check_new_password(password: str) -> None:
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise AccountError(f"Use a password of {MIN_PASSWORD} to {MAX_PASSWORD} characters.")


def sign_up(name: str, email: str, password: str, invite: str = "") -> Account:
    name, email = _clean_name(name), _clean_email(email)
    _check_new_password(password)
    _check_invite(invite)
    return _insert(email, name, _hash(password), None, invite)


def log_in(email: str, password: str) -> Account:
    email = email.strip().lower()[:254]
    _count_try(email)
    with _db() as db:
        row = db.execute("SELECT * FROM accounts WHERE email = ?", (email,)).fetchone()
    # the same words for a wrong email and a wrong password
    if not _matches(password[:MAX_PASSWORD + 1], row["password"] if row else None):
        raise WrongLogin("That email or password is not right.")
    with _tries_lock:
        _tries.pop(email, None)
    return _account(row)


def google_log_in(google_id: str, email: str, name: str) -> Account:
    """The account for a Google identity, made on first use.

    Never joined to an account that already has this email: nobody checked that
    whoever made that one owns the address, and they would still have its password.
    When sign-up needs an invite, Google only lets in people who already have an account.
    """
    with _db() as db:
        row = db.execute("SELECT * FROM accounts WHERE google_id = ?", (google_id,)).fetchone()
    if row:
        return _account(row)
    email = _clean_email(email)
    return _insert(email, " ".join(name.split())[:80] or email.split("@")[0], None, google_id)


# --- sessions -----------------------------------------------------------------

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(account: Account) -> str:
    """A new random ticket for the browser to keep."""
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with _db() as db:
        db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                   (_token_hash(token), now + SESSION_DAYS * 86400, account.id))
    return token


def find_session(token: str | None) -> Account | None:
    if not token:
        return None
    with _db() as db:
        return _account(db.execute(
            "SELECT a.* FROM accounts a JOIN sessions s ON s.account_id = a.id "
            "WHERE s.token = ? AND s.expires > ?", (_token_hash(token), int(time.time()))).fetchone())


def end_session(token: str | None) -> None:
    if token:
        with _db() as db:
            db.execute("DELETE FROM sessions WHERE token = ?", (_token_hash(token),))


# --- changing an account ------------------------------------------------------

def rename(account: Account, name: str) -> Account:
    name = _clean_name(name)
    with _db() as db:
        db.execute("UPDATE accounts SET name = ? WHERE id = ?", (name, account.id))
    return replace(account, name=name)


def _set_password(account_id: str, password: str) -> None:
    """Also logs the account out everywhere: an old ticket may be the reason."""
    hashed = _hash(password)
    with _db() as db:
        db.execute("UPDATE accounts SET password = ? WHERE id = ?", (hashed, account_id))
        db.execute("DELETE FROM sessions WHERE account_id = ?", (account_id,))


def change_password(account: Account, current: str, new: str) -> None:
    """Asks for the current one, so an unattended browser is not enough."""
    if not account.has_password:
        raise AccountError("You log in with Google, so there is no password to change.")
    _check_new_password(new)
    try:
        log_in(account.email, current)
    except WrongLogin:
        # not a failed login: the person is still logged in
        raise AccountError("Your current password is not right.") from None
    _set_password(account.id, new)


def find(account_id: str) -> Account | None:
    with _db() as db:
        return _account(db.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone())


def everyone() -> list[Account]:
    with _db() as db:
        return [_account(r) for r in db.execute("SELECT * FROM accounts ORDER BY created, email")]


def reset_password(account: Account) -> str:
    """A new random password, returned once and never stored in the clear."""
    if not account.has_password:
        raise AccountError("They log in with Google, so there is no password to reset.")
    password = secrets.token_urlsafe(12)
    _set_password(account.id, password)
    with _tries_lock:
        _tries.pop(account.email, None)
    return password


# --- access -------------------------------------------------------------------

def set_role(email: str, role: str) -> Account:
    """Takes effect on that person's next request."""
    roles = load_users(settings.users_path)
    if role not in roles:
        raise AccountError(f"Unknown access '{role}'. Choose from: {', '.join(roles)}.")
    with _db() as db:
        db.execute("UPDATE accounts SET role = ? WHERE email = ?", (role, email.strip().lower()))
        row = db.execute("SELECT * FROM accounts WHERE email = ?",
                         (email.strip().lower(),)).fetchone()
    if not row:
        raise AccountError(f"No account for {email}. Sign up on the website first.")
    return _account(row)


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[0] == "access":
        try:
            account = set_role(argv[1], argv[2])
        except AccountError as e:
            print(e, file=sys.stderr)
            return 1
        print(f"{account.email} now has {account.role} access.")
        return 0
    if argv == ["list"]:
        for a in everyone():
            print(f"{a.email:40} {a.role:8} {'password' if a.has_password else 'Google'}")
        return 0
    if argv == ["invite"]:
        print(f"{new_invite()}\nGood for one person, for {INVITE_DAYS} days.")
        return 0
    print("Usage: python -m app.accounts access EMAIL ROLE\n"
          "       python -m app.accounts invite\n"
          "       python -m app.accounts list", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
