"""010 limits."""

from alembic import op

revision = "010_limits"
down_revision = "009_batches"


def upgrade() -> None:
    op.execute("""CREATE TABLE tomato.request_limits(user_id uuid REFERENCES tomato.users,scope text,
window_start timestamptz NOT NULL,hits integer NOT NULL CHECK(hits>0),
PRIMARY KEY(user_id,scope))""")


def downgrade() -> None:
    op.execute("""DROP TABLE tomato.request_limits""")
