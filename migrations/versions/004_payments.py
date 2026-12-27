"""004 payments."""

from alembic import op

revision = "004_payments"
down_revision = "003_orders"


def upgrade() -> None:
    op.execute("""CREATE TABLE tomato.payment_events(id text PRIMARY KEY,order_id uuid NOT NULL REFERENCES tomato.payments,
type text NOT NULL,amount bigint NOT NULL CHECK(amount>0),outcome text NOT NULL CHECK(outcome IN ('applied','ignored')),
received_at timestamptz NOT NULL DEFAULT clock_timestamp())""")
    op.execute("""CREATE UNIQUE INDEX one_settlement ON tomato.payment_events(order_id)
WHERE type='payment.succeeded' AND outcome='applied'""")
    op.execute("""CREATE TABLE tomato.refund_actions(order_id uuid PRIMARY KEY REFERENCES tomato.payments,
amount bigint NOT NULL CHECK(amount>0),recorded_at timestamptz NOT NULL DEFAULT clock_timestamp())""")


def downgrade() -> None:
    op.execute("""DROP TABLE tomato.refund_actions,tomato.payment_events""")
