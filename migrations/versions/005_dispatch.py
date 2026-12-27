"""005 dispatch."""

from alembic import op

revision = "005_dispatch"
down_revision = "004_payments"


def upgrade() -> None:
    op.execute("""SELECT pgmq.create('tomato_dispatch')""")
    op.execute("""CREATE TABLE tomato.dispatch_state(
order_id uuid PRIMARY KEY REFERENCES tomato.orders,
generation bigint NOT NULL DEFAULT 0,round integer NOT NULL DEFAULT 1,
phase text NOT NULL CHECK(phase IN ('QUEUED','OFFERED','ASSIGNED','PARKED','CLOSED')),
empty_rounds integer NOT NULL DEFAULT 0,failures integer NOT NULL DEFAULT 0,
next_due_at timestamptz,reason text,updated_at timestamptz NOT NULL DEFAULT clock_timestamp())""")
    op.execute("""CREATE INDEX dispatch_due ON tomato.dispatch_state(phase,next_due_at)""")


def downgrade() -> None:
    op.execute("""SELECT pgmq.drop_queue('tomato_dispatch')""")
    op.execute("""DROP TABLE tomato.dispatch_state""")
