import hmac
import os
import secrets
from collections import OrderedDict
from datetime import timedelta
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import get_db
from .models import User, utcnow


router = APIRouter(prefix="/auth")
hasher = PasswordHasher()
_attempts = OrderedDict()
_attempt_lock = Lock()
SESSION = "jobpilot_session"
TTL = timedelta(hours=8)


class Credentials(BaseModel):
    password: SecretStr = Field(min_length=1, max_length=1024)


def _secret():
    key = os.getenv("JWT_SECRET", "")
    if len(key.encode()) < 32:
        raise HTTPException(503, "Configure JWT_SECRET with at least 32 bytes")
    return key


def _origin_tuple(value):
    if not value or any(c.isspace() for c in value):
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.path or parsed.query or parsed.fragment):
            return None
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        return parsed.scheme, parsed.hostname.lower(), port
    except ValueError:
        return None


def _same_origin(request):
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-site request refused")
    configured = os.getenv("JOBPILOT_PUBLIC_ORIGIN", "").strip()
    if configured:
        expected = _origin_tuple(configured)
        if expected is None:
            raise HTTPException(503, "Configure JOBPILOT_PUBLIC_ORIGIN as an exact HTTP(S) origin")
        if origin is not None and _origin_tuple(origin) != expected:
            raise HTTPException(403, "Origin does not match this service")
    elif origin is not None:
        if _origin_tuple(origin) is None or urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower():
            raise HTTPException(403, "Origin does not match this service")


def current_user(request: Request, db: Session = Depends(get_db)):
    key = _secret()
    try:
        token = jwt.decode(request.cookies.get(SESSION, ""), key, algorithms=["HS256"],
                           audience="jobpilot-api", options={"require": ["exp", "sub", "version", "csrf"]})
        user = db.get(User, int(token["sub"]))
    except (jwt.PyJWTError, ValueError, TypeError):
        raise HTTPException(401, "Sign in required") from None
    if user is None or user.session_version != token["version"]:
        raise HTTPException(401, "Session expired")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        _same_origin(request)
        csrf = request.headers.get("x-csrf-token", "")
        if not csrf.isascii() or not hmac.compare_digest(csrf, token["csrf"]):
            raise HTTPException(403, "Invalid CSRF token")
    return user


def _check_rate(key):
    now = monotonic()
    with _attempt_lock:
        bucket = [t for t in _attempts.pop(key, []) if now - t < 300]
        _attempts[key] = bucket
        if len(bucket) >= 8:
            raise HTTPException(429, "Too many login attempts", headers={"Retry-After": "300"})
        bucket.append(now)
        if len(_attempts) > 1024:
            _attempts.popitem(last=False)


@router.post("/login")
def login(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    _same_origin(request)
    key = _secret()
    peer = request.client.host if request.client else "local"
    _check_rate(peer)
    user = db.scalar(select(User).where(User.name == "Owner"))
    password = body.password.get_secret_value()
    if user is None:
        bootstrap = os.getenv("JOBPILOT_PASSWORD", "")
        if len(bootstrap) < 12:
            raise HTTPException(503, "Configure an initial password of at least 12 characters")
        if not hmac.compare_digest(bootstrap.encode(), password.encode()):
            raise HTTPException(401, "Invalid credentials")
        user = User(name="Owner", password_hash=hasher.hash(password))
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            user = db.scalar(select(User).where(User.name == "Owner"))
    try:
        hasher.verify(user.password_hash, password)
    except VerificationError:
        raise HTTPException(401, "Invalid credentials") from None
    with _attempt_lock:
        _attempts.pop(peer, None)
    csrf = secrets.token_urlsafe(32)
    token = jwt.encode({"sub": str(user.id), "aud": "jobpilot-api", "version": user.session_version,
                        "exp": utcnow() + TTL, "csrf": csrf}, key, algorithm="HS256")
    secure = os.getenv("COOKIE_SECURE", "true").lower() != "false"
    options = dict(secure=secure, samesite="strict", path="/", max_age=int(TTL.total_seconds()))
    response.set_cookie(SESSION, token, httponly=True, **options)
    response.set_cookie("csrf_token", csrf, httponly=False, **options)
    return {"id": user.id, "name": user.name}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "name": user.name}


@router.post("/logout")
def logout(response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(update(User).where(User.id == user.id).values(session_version=User.session_version + 1))
    db.commit()
    response.delete_cookie(SESSION, path="/")
    response.delete_cookie("csrf_token", path="/")
    return {"ok": True}
