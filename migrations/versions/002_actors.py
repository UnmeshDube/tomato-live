"""002 actors."""

from alembic import op

revision = "002_actors"
down_revision = "001_identity"


def upgrade() -> None:
    op.execute("""CREATE TABLE tomato.restaurants(id uuid PRIMARY KEY REFERENCES tomato.users,
pickup geography(Point,4326) NOT NULL)""")
    op.execute("""CREATE TABLE tomato.menu_items(restaurant_id uuid REFERENCES tomato.restaurants,
sku text NOT NULL,unit_price bigint NOT NULL CHECK(unit_price>0),
active boolean NOT NULL DEFAULT true,PRIMARY KEY(restaurant_id,sku))""")
    op.execute("""CREATE TABLE tomato.riders(id uuid PRIMARY KEY REFERENCES tomato.users,
capacity integer NOT NULL CHECK(capacity>0),available boolean NOT NULL DEFAULT true,
active_count integer NOT NULL DEFAULT 0 CHECK(active_count BETWEEN 0 AND capacity),
occupancy_version bigint NOT NULL DEFAULT 0)""")
    op.execute("""CREATE TABLE tomato.rider_locations(rider_id uuid PRIMARY KEY REFERENCES tomato.riders,
position geography(Point,4326) NOT NULL, received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
sequence bigint,observed_at timestamptz)""")
    op.execute("""CREATE INDEX rider_position ON tomato.rider_locations USING gist(position)""")


def downgrade() -> None:
    op.execute(
        """DROP TABLE tomato.rider_locations,tomato.riders,tomato.menu_items,tomato.restaurants"""
    )
