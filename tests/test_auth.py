import asyncpg
import jwt
from fastapi import FastAPI
from httpx import AsyncClient

from app.modules.auth import hasher


async def test_auth(client: AsyncClient, app: FastAPI, migrated: str) -> None:
    conn = await asyncpg.connect(migrated)
    try:
        account = {"email": "demo@example.test", "password": "synthetic-password"}
        await conn.execute(
            """INSERT INTO tomato.users(email,password_hash,role)
            VALUES ($1,$2,'customer')""",
            account["email"],
            hasher.hash(account["password"]),
        )
        assert (await client.get("/ready")).status_code == 200
        assert (await client.get("/docs")).status_code == 200
        assert (await client.get("/api/auth/me")).status_code == 401
        for bad in [{"role": "admin"}, {"password": ""}]:
            response = await client.post("/api/auth/login", json=account | bad)
            assert response.status_code == 422
            assert response.headers["x-request-id"] == response.json()["error"]["request_id"]
            assert account["password"] not in response.text
        assert (
            await client.post("/api/auth/login", json=account | {"password": "wrong"})
        ).status_code == 401
        login = await client.post("/api/auth/login", json=account)
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert (await client.get("/api/auth/me", headers=headers)).json()["role"] == "customer"
        secret = app.state.settings.jwt_secret_key.get_secret_value()
        claims = jwt.decode(token, secret, algorithms=["HS256"], audience="tomato-api")
        cases: list[dict[str, object]] = [
            {"exp": 1},
            {"aud": "other"},
            {"iss": "other"},
            {"role": "admin"},
        ]
        for changes in cases:
            altered = jwt.encode(claims | changes, secret, algorithm="HS256")
            assert (
                await client.get("/api/auth/me", headers={"Authorization": "Bearer " + altered})
            ).status_code == 401
        await conn.execute("UPDATE tomato.users SET enabled=false WHERE email=$1", account["email"])
        assert (await client.get("/api/auth/me", headers=headers)).status_code == 401
    finally:
        await conn.close()
