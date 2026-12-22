"""Accounts, passwords and sessions.

* Passwords are stored as salted scrypt hashes, session tokens as SHA-256
  hashes, so a copy of the database does not let anyone sign in.
* Accounts are deactivated, never deleted: audit rows refer to usernames, and a
  freed username could otherwise be taken by somebody else.
* Every password somebody else has seen (generated or set by an admin) must be
  changed at the next login, so an audit row can be tied to one person.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import timedelta
from enum import Enum

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import AuthSession, SecurityLog, User, utcnow

SESSION_LIFETIME = timedelta(hours=12)
MIN_PASSWORD_LENGTH = 10
USERNAME_RE = re.compile(r"[a-z0-9][a-z0-9._@-]{1,63}")  # no ":", so "system:..." actors cannot be imitated

MAX_FAILURES = 5
FAILURE_WINDOW_S = 300


class Role(str, Enum):
    VIEWER = "viewer"        # read only
    OPERATOR = "operator"    # + health checks, imports, validation, estimation, edits
    ADMIN = "admin"          # + users, deleting health checks, resetting the data


ROLE_RANK = {Role.VIEWER.value: 0, Role.OPERATOR.value: 1, Role.ADMIN.value: 2}


class AuthError(Exception):
    """Message is safe to show to the user."""


# ---- passwords ----------------------------------------------------------------
def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=5, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${_scrypt(password, salt).hex()}"


def verify_password(password: str, stored: str) -> bool:
    _, salt, digest = stored.split("$")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), bytes.fromhex(digest))


_DUMMY_HASH = hash_password(secrets.token_hex(16))  # keeps unknown usernames as slow as known ones


def check_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"密碼至少需要 {MIN_PASSWORD_LENGTH} 個字元")
    if len(password) > 256:
        raise AuthError("密碼太長")


# ---- failed login throttle (per process) --------------------------------------
_failures: dict[str, list[float]] = {}
_failures_lock = threading.Lock()


def _recent_failures(username: str) -> int:
    limit = time.monotonic() - FAILURE_WINDOW_S
    with _failures_lock:
        for name in [n for n, ts in _failures.items() if ts[-1] < limit]:
            del _failures[name]
        return sum(1 for t in _failures.get(username, []) if t >= limit)


def _add_failure(username: str) -> None:
    with _failures_lock:
        _failures.setdefault(username, []).append(time.monotonic())


def clear_failures(username: str) -> None:
    with _failures_lock:
        _failures.pop(username, None)


# ---- log ------------------------------------------------------------------------
def log_event(db: Session, event: str, username: str, actor: str, detail: str = "") -> None:
    db.add(SecurityLog(event=event, username=username[:64], actor_id=actor[:64], detail=detail))


# ---- login / sessions -------------------------------------------------------------
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii", "replace")).hexdigest()


def login(db: Session, username: str, password: str) -> tuple[User, str]:
    username = username.strip().lower()
    if _recent_failures(username) >= MAX_FAILURES:
        raise AuthError("登入失敗次數過多，請 5 分鐘後再試")
    user = db.get(User, username)
    ok = verify_password(password, user.password_hash if user else _DUMMY_HASH)
    if not (ok and user and user.active):
        _add_failure(username)
        log_event(db, "LOGIN_FAILED", username, username)
        db.commit()
        raise AuthError("帳號或密碼錯誤")
    clear_failures(username)
    db.execute(delete(AuthSession).where(AuthSession.expires_at < utcnow()))
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(token_hash=_token_hash(token), username=username, expires_at=utcnow() + SESSION_LIFETIME))
    log_event(db, "LOGIN", username, username)
    db.commit()
    return user, token


def session_user(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    s = db.get(AuthSession, _token_hash(token))
    if s is None or s.expires_at < utcnow():
        return None
    user = db.get(User, s.username)
    return user if user and user.active else None


def logout(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == _token_hash(token)))
        db.commit()


def _end_sessions(db: Session, username: str, keep_token: str | None = None) -> None:
    stmt = delete(AuthSession).where(AuthSession.username == username)
    if keep_token:
        stmt = stmt.where(AuthSession.token_hash != _token_hash(keep_token))
    db.execute(stmt)


def change_password(db: Session, user: User, current: str, new: str, token: str | None) -> None:
    if _recent_failures(user.username) >= MAX_FAILURES:
        raise AuthError("嘗試次數過多，請 5 分鐘後再試")
    if not verify_password(current, user.password_hash):
        _add_failure(user.username)
        raise AuthError("目前密碼不正確")
    check_new_password(new)
    if new == current:
        raise AuthError("新密碼不能和目前密碼相同")
    user.password_hash = hash_password(new)
    user.must_change_password = False
    _end_sessions(db, user.username, keep_token=token)
    log_event(db, "PASSWORD_CHANGED", user.username, user.username)
    db.commit()


# ---- administration -----------------------------------------------------------------
def create_user(db: Session, username: str, display_name: str, role: Role, password: str, actor: str) -> User:
    username = username.strip().lower()
    if not USERNAME_RE.fullmatch(username):
        raise AuthError("帳號需為 2 到 64 個字元，只能用英文、數字和 . _ @ -")
    if db.get(User, username):
        raise AuthError("這個帳號已經存在")
    check_new_password(password)
    user = User(username=username, display_name=display_name.strip() or username, role=role.value,
                password_hash=hash_password(password), must_change_password=True, active=True)
    db.add(user)
    log_event(db, "USER_CREATED", username, actor, f"role={role.value}")
    db.commit()
    return user


def update_user(
    db: Session, user: User, actor: str, *,
    display_name: str | None = None, role: Role | None = None, active: bool | None = None,
) -> User:
    loses_admin = (role is not None and role != Role.ADMIN) or active is False
    if user.role == Role.ADMIN.value and user.active and loses_admin:
        admins = db.scalar(select(func.count()).select_from(User).where(User.role == Role.ADMIN.value, User.active))
        if admins <= 1:
            raise AuthError("至少要保留一個啟用中的管理員")
    if display_name is not None and display_name.strip():
        user.display_name = display_name.strip()
    if role is not None and role.value != user.role:
        log_event(db, "ROLE_CHANGED", user.username, actor, f"{user.role} -> {role.value}")
        user.role = role.value
    if active is not None and active != user.active:
        log_event(db, "USER_ACTIVATED" if active else "USER_DEACTIVATED", user.username, actor)
        user.active = active
        _end_sessions(db, user.username)
    db.commit()
    return user


def reset_password(db: Session, user: User, password: str, actor: str) -> None:
    check_new_password(password)
    user.password_hash = hash_password(password)
    user.must_change_password = True
    _end_sessions(db, user.username)
    clear_failures(user.username)
    log_event(db, "PASSWORD_RESET", user.username, actor)
    db.commit()


def bootstrap_admin(db: Session, password: str | None = None) -> str | None:
    """Create the first account. Returns its one-time password, or None if accounts exist."""
    if db.scalar(select(User).limit(1)) is not None:
        return None
    password = password or secrets.token_urlsafe(12)
    create_user(db, "admin", "管理員", Role.ADMIN, password, actor="system:bootstrap")
    return password
