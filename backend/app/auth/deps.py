"""FastAPI dependencies: who is calling, and may they do this?"""
from __future__ import annotations

from fastapi import Cookie, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from .service import ROLE_RANK, Role, session_user

COOKIE = "ems_vee_session"


def signed_in(token: str | None = Cookie(None, alias=COOKIE), db: Session = Depends(get_db)) -> User:
    """Any valid session, even one that still has to change its password."""
    user = session_user(db, token)
    if user is None:
        raise HTTPException(401, "請先登入")
    return user


def current_user(user: User = Depends(signed_in)) -> User:
    if user.must_change_password:
        raise HTTPException(403, "請先變更密碼")
    return user


def _require(role: Role):
    def check(user: User = Depends(current_user)) -> User:
        if ROLE_RANK[user.role] < ROLE_RANK[role.value]:
            raise HTTPException(403, "你的帳號沒有執行這個動作的權限")
        return user
    return check


require_operator = _require(Role.OPERATOR)
require_admin = _require(Role.ADMIN)
