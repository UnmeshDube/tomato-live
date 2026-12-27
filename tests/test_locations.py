import asyncpg
from httpx import AsyncClient

from app.modules.locations import CANDIDATES, RANK
from tests.helpers import NEAR, actors, auth, create_order


async def test_location_ownership_and_freshness(client: AsyncClient, migrated: str) -> None:
    p = await actors(client, 3)
    r = p["riders"]
    oid = await create_order(client, p)
    url = f"/api/riders/{r[0]['id']}/location"
    h = auth(r[0])
    assert (await client.post(url, headers=auth(r[1]), json=NEAR)).status_code == 404
    assert (await client.post(url, headers=h, json=NEAR | {"lat": 100})).status_code == 422
    for seq, code in [(2, 200), (1, 409), (2, 409), (3, 200)]:
        assert (
            await client.post(url, headers=h, json=NEAR | {"sequence": seq})
        ).status_code == code
    c = await asyncpg.connect(migrated, server_settings={"search_path": "tomato,public"})
    try:
        loc = await c.fetchrow(
            """SELECT ST_X(position::geometry) x,ST_Y(position::geometry) y
            FROM rider_locations WHERE rider_id=$1""",
            r[0]["id"],
        )
        assert loc and (loc["x"], loc["y"]) == (NEAR["lng"], NEAR["lat"])
        ids = [a["id"] for a in r]
        await c.execute(
            "UPDATE rider_locations SET position=(SELECT pickup FROM orders WHERE id=$1) WHERE rider_id=ANY($2::uuid[])",
            oid,
            ids,
        )
        query = CANDIDATES + " AND r.id=ANY($4::uuid[])" + RANK
        ranked = await c.fetch(query, oid, 3000, 60, ids)
        assert [str(i["id"]) for i in ranked] == sorted(ids)
        await c.execute("UPDATE riders SET available=false WHERE id=$1", ids[0])
        await c.execute(
            "UPDATE rider_locations SET received_at=clock_timestamp()-interval '60 seconds' WHERE rider_id=$1",
            ids[1],
        )
        assert len(await c.fetch(query, oid, 3000, 60, ids)) == 1
        await c.execute(
            "UPDATE rider_locations SET position=ST_MakePoint(0,0)::geography WHERE rider_id=$1",
            ids[2],
        )
        assert not await c.fetch(query, oid, 3000, 60, ids)
        assert await c.fetch("EXPLAIN (ANALYZE, BUFFERS) " + query, oid, 3000, 60, ids)
    finally:
        await c.close()
