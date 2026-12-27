from typing import Any

from httpx import AsyncClient

type Actors = dict[str, list[dict[str, Any]]]
NEAR = {"lat": 16.8524, "lng": 74.5815}


async def actors(
    client: AsyncClient,
    riders: int = 2,
    restaurants: int = 1,
    customers: int = 2,
    capacity: int = 2,
) -> Actors:
    res = await client.post(
        "/api/eval/actors",
        json={
            "near": NEAR,
            "riders": riders,
            "customers": customers,
            "restaurants": restaurants,
            "rider_capacity": capacity,
        },
    )
    assert res.status_code == 200, res.text
    result: Actors = res.json()
    return result


def auth(user: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": "Bearer " + user["token"]}
