"""009 batches."""

from alembic import op

revision = "009_batches"
down_revision = "008_support"


def upgrade() -> None:
    op.execute("""ALTER TABLE tomato.assignments ADD COLUMN batch_id uuid, ADD COLUMN stop_number integer,
ADD CHECK((batch_id IS NULL)=(stop_number IS NULL)),ADD CHECK(stop_number IN (1,2)),
ADD UNIQUE(batch_id,stop_number)""")


def downgrade() -> None:
    op.execute("""ALTER TABLE tomato.assignments DROP COLUMN batch_id,DROP COLUMN stop_number""")
