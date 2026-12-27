"""006 offers."""

from alembic import op

revision = "006_offers"
down_revision = "005_dispatch"


def upgrade() -> None:
    op.execute("""CREATE TABLE tomato.offers(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
order_id uuid NOT NULL REFERENCES tomato.orders,rider_id uuid NOT NULL REFERENCES tomato.riders,
round integer NOT NULL,state text NOT NULL DEFAULT 'PENDING'
CHECK(state IN ('PENDING','ACCEPTED','EXPIRED','REJECTED','INVALIDATED')),
created_at timestamptz NOT NULL,deadline timestamptz NOT NULL CHECK(deadline>created_at),
resolved_at timestamptz,reason text, UNIQUE(order_id,round,rider_id),UNIQUE(id,order_id,rider_id))""")
    op.execute(
        """CREATE UNIQUE INDEX pending_order ON tomato.offers(order_id) WHERE state='PENDING'"""
    )
    op.execute(
        """CREATE INDEX pending_rider ON tomato.offers(rider_id,deadline) WHERE state='PENDING'"""
    )
    op.execute("""CREATE INDEX due_offers ON tomato.offers(deadline) WHERE state='PENDING'""")
    op.execute(
        """CREATE TABLE tomato.worker_heartbeats(id uuid PRIMARY KEY,last_seen timestamptz NOT NULL)"""
    )


def downgrade() -> None:
    op.execute("""DROP TABLE tomato.offers,tomato.worker_heartbeats""")
