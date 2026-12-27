import asyncio
import time
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, SecretStr

from app.core.http import Body, Problem
from app.core.settings import Settings
from app.infrastructure.db import Database, one
from app.modules.limits import enforce

router = APIRouter(prefix="/api/auth", tags=["identity"])
hasher = PasswordHasher()


class Login(Body):
    email: str = Field(min_length=3, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=256)


@dataclass(frozen=True)
class Actor:
    id: UUID
    role: str
    exp: int

    def require(self, *roles: str) -> None:
        if self.role not in roles:
            raise Problem(403, "FORBIDDEN", "This role cannot perform this action.")


def issue(s: Settings, user: UUID, role: str) -> str:
    """Sign only server-resolved identities."""
    now = int(time.time())
    return jwt.encode(
        {
            "sub": str(user),
            "role": role,
            "iat": now,
            "exp": now + s.token_seconds,
            "iss": "tomato-live",
            "aud": "tomato-api",
        },
        s.jwt_secret_key.get_secret_value(),
        algorithm="HS256",
    )


def unauthorized() -> Problem:
    return Problem(401, "UNAUTHORIZED", "Valid credentials required.")


@router.post("/login")
async def login(body: Login, request: Request, db: Database) -> dict[str, object]:
    async with db.connect() as c:
        user = await one(
            c, "SELECT * FROM users WHERE email=$1 AND enabled", body.email.strip().lower()
        )
    if not user:
        raise unauthorized()
    try:
        await asyncio.to_thread(
            hasher.verify, user["password_hash"], body.password.get_secret_value()
        )
    except (VerificationError, InvalidHashError) as exc:
        raise unauthorized() from exc
    settings: Settings = request.app.state.settings
    return {
        "access_token": issue(settings, user["id"], user["role"]),
        "token_type": "bearer",
        "expires_in": settings.token_seconds,
    }


async def authenticate(
    request: Request,
    db: Database,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> Actor:
    if not credentials:
        raise unauthorized()
    s: Settings = request.app.state.settings
    try:
        claims = jwt.decode(
            credentials.credentials,
            s.jwt_secret_key.get_secret_value(),
            algorithms=["HS256"],
            issuer="tomato-live",
            audience="tomato-api",
            options={"require": ["iat", "exp", "sub", "role"]},
        )
        user_id = UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError) as exc:
        raise unauthorized() from exc
    async with db.connect() as c:
        user = await one(c, "SELECT role FROM users WHERE id=$1 AND enabled", user_id)
    if not user or user["role"] != claims["role"]:
        raise unauthorized()
    if s.enable_rate_limits:
        await enforce(db, user_id, request.url.path, s.rate_limit_per_minute)
    return Actor(user_id, user["role"], int(claims["exp"]))


Principal = Annotated[Actor, Depends(authenticate)]


@router.get("/me")
async def me(actor: Principal) -> dict[str, str]:
    return {"id": str(actor.id), "role": actor.role}
