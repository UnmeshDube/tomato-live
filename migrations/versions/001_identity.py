"""001 identity."""

from alembic import op

revision = "001_identity"
down_revision = None


def upgrade() -> None:
    op.execute("""CREATE SCHEMA tomato""")
    op.execute("""REVOKE ALL ON SCHEMA tomato FROM PUBLIC""")
    op.execute("""CREATE TABLE tomato.users(
id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
email text UNIQUE, password_hash text,
role text NOT NULL CHECK (role IN ('customer','restaurant','rider','admin')),
enabled boolean NOT NULL DEFAULT true,
CHECK ((email IS NULL) = (password_hash IS NULL)))""")


def downgrade() -> None:
    op.execute("""DROP TABLE tomato.users""")
    op.execute("""DROP SCHEMA tomato""")
