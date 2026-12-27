"""007 assignments."""

from alembic import op

revision = "007_assignments"
down_revision = "006_offers"


def upgrade() -> None:
    op.execute("""CREATE TABLE tomato.assignments(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
order_id uuid NOT NULL REFERENCES tomato.orders,rider_id uuid NOT NULL REFERENCES tomato.riders,
offer_id uuid NOT NULL UNIQUE,started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
ended_at timestamptz,end_reason text,start_version bigint NOT NULL,end_version bigint,
FOREIGN KEY(offer_id,order_id,rider_id) REFERENCES tomato.offers(id,order_id,rider_id),
CHECK ((ended_at IS NULL)=(end_version IS NULL)),CHECK(end_version>start_version))""")
    op.execute(
        """CREATE UNIQUE INDEX one_active_assignment ON tomato.assignments(order_id) WHERE ended_at IS NULL"""
    )
    op.execute(
        """CREATE INDEX active_rider ON tomato.assignments(rider_id) WHERE ended_at IS NULL"""
    )


def downgrade() -> None:
    op.execute("""DROP TABLE tomato.assignments""")
