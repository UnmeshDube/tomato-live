"""008 support."""

from alembic import op

revision = "008_support"
down_revision = "007_assignments"


def upgrade() -> None:
    op.execute("""CREATE TABLE tomato.delay_assessments(
id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,order_id uuid NOT NULL REFERENCES tomato.orders,
version bigint NOT NULL,reason text NOT NULL,evidence jsonb NOT NULL,
assessed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
FOREIGN KEY(order_id,version) REFERENCES tomato.order_events(order_id,version))""")
    op.execute("""CREATE INDEX delay_by_order ON tomato.delay_assessments(order_id,assessed_at)""")


def downgrade() -> None:
    op.execute("""DROP TABLE tomato.delay_assessments""")
