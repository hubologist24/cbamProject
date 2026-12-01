"""Minimal single-tenant auth: PBKDF2 password hashes + HMAC-signed bearer tokens (no extra deps)."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from fastapi import Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from .db import get_db
from .models import User

SECRET = os.getenv("APP_SECRET", "dev-only-change-me").encode()
TOKEN_TTL = 12 * 3600
ROLE_RANK = {"viewer": 0, "analyst": 1, "admin": 2}


def hash_password(pw: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000)
    return f"pbkdf2${salt}${dk.hex()}"


def check_password(pw: str, stored: str) -> bool:
    _, salt, _h = stored.split("$")
    return hmac.compare_digest(hash_password(pw, salt), stored)


def make_token(user_id: int) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"uid": user_id, "exp": int(time.time()) + TOKEN_TTL}).encode())
    sig = hmac.new(SECRET, body, hashlib.sha256).hexdigest()
    return f"{body.decode()}.{sig}"


def read_token(token: str) -> int | None:
    try:
        body, sig = token.rsplit(".", 1)
        if not hmac.compare_digest(sig, hmac.new(SECRET, body.encode(), hashlib.sha256).hexdigest()):
            return None
        data = json.loads(base64.urlsafe_b64decode(body))
        return data["uid"] if data["exp"] > time.time() else None
    except Exception:
        return None


def current_user(authorization: str = Header(default=""), token: str = Query(default=""),
                 db: Session = Depends(get_db)) -> User:
    # ?token= is accepted so PDF/JSON downloads can be plain links
    uid = read_token(authorization.removeprefix("Bearer ").strip() or token)
    user = db.get(User, uid) if uid else None
    if not user:
        raise HTTPException(401, "Not authenticated")
    return user


def require(role: str):
    def dep(user: User = Depends(current_user)) -> User:
        if ROLE_RANK[user.role] < ROLE_RANK[role]:
            raise HTTPException(403, f"Requires role '{role}' (you are '{user.role}')")
        return user
    return dep


def actor(user: User) -> str:
    return f"user:{user.email} ({user.role})"
