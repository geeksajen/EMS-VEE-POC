from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import COOKIE_SECURE
from ..database import get_db
from ..models import SecurityLog, User
from . import service
from .deps import COOKIE, require_admin, signed_in
from .service import AuthError, Role

router = APIRouter(prefix="/api")


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    username: str
    display_name: str
    role: Role
    active: bool
    must_change_password: bool
    created_at: datetime


class LoginRequest(BaseModel):
    username: str = Field(..., max_length=64)
    password: str = Field(..., max_length=256)


class PasswordChange(BaseModel):
    current_password: str = Field(..., max_length=256)
    new_password: str = Field(..., max_length=256)


class UserCreate(BaseModel):
    username: str = Field(..., max_length=64)
    display_name: str = Field("", max_length=128)
    role: Role
    password: str = Field(..., max_length=256)


class UserUpdate(BaseModel):
    display_name: str | None = Field(None, max_length=128)
    role: Role | None = None
    active: bool | None = None


class PasswordReset(BaseModel):
    password: str = Field(..., max_length=256)


# ---- own session ------------------------------------------------------------
@router.post("/auth/login", response_model=UserOut)
def login(req: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    try:
        user, token = service.login(db, req.username, req.password)
    except AuthError as e:
        raise HTTPException(401, str(e)) from e
    response.set_cookie(
        COOKIE, token, max_age=int(service.SESSION_LIFETIME.total_seconds()), httponly=True,
        samesite="strict", secure=COOKIE_SECURE or request.url.scheme == "https", path="/",
    )
    return user


@router.post("/auth/logout")
def logout(response: Response, token: str | None = Cookie(None, alias=COOKIE), db: Session = Depends(get_db)):
    service.logout(db, token)
    response.delete_cookie(COOKIE, path="/")
    return {"status": "ok"}


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(signed_in)):
    return user


@router.post("/auth/password", response_model=UserOut)
def change_password(
    req: PasswordChange, user: User = Depends(signed_in),
    token: str | None = Cookie(None, alias=COOKIE), db: Session = Depends(get_db),
):
    try:
        service.change_password(db, user, req.current_password, req.new_password, token)
    except AuthError as e:
        raise HTTPException(422, str(e)) from e
    return user


# ---- user administration ------------------------------------------------------
def _target(db: Session, username: str) -> User:
    user = db.get(User, username)
    if user is None:
        raise HTTPException(404, "找不到這個帳號")
    return user


@router.get("/users", response_model=list[UserOut])
def list_users(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return list(db.scalars(select(User).order_by(User.active.desc(), User.username)))


@router.post("/users", response_model=UserOut)
def create_user(req: UserCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        return service.create_user(db, req.username, req.display_name, req.role, req.password, admin.username)
    except AuthError as e:
        raise HTTPException(422, str(e)) from e


@router.patch("/users/{username}", response_model=UserOut)
def update_user(username: str, req: UserUpdate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        return service.update_user(db, _target(db, username), admin.username, **req.model_dump())
    except AuthError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/users/{username}/password", response_model=UserOut)
def reset_password(username: str, req: PasswordReset, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _target(db, username)
    if user.username == admin.username:
        raise HTTPException(422, "請用「變更密碼」修改自己的密碼")
    try:
        service.reset_password(db, user, req.password, admin.username)
    except AuthError as e:
        raise HTTPException(422, str(e)) from e
    return user


@router.get("/security-log")
def security_log(limit: int = Query(100, ge=1, le=1000), _: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(SecurityLog).order_by(SecurityLog.log_id.desc()).limit(limit))
    return [{"log_id": r.log_id, "created_at": r.created_at, "event": r.event, "username": r.username,
             "actor_id": r.actor_id, "detail": r.detail} for r in rows]
