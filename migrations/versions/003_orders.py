"""003 orders."""

from alembic import op

revision = "003_orders"
down_revision = "002_actors"


def upgrade() -> None:
    op.execute("""CREATE TABLE tomato.orders(id uuid PRIMARY KEY, customer_id uuid NOT NULL REFERENCES tomato.users,
restaurant_id uuid NOT NULL REFERENCES tomato.restaurants,pickup geography(Point,4326) NOT NULL,
dropoff geography(Point,4326) NOT NULL,total bigint NOT NULL CHECK(total>0),
status text NOT NULL DEFAULT 'PLACED' CHECK(status IN ('PLACED','ACCEPTED','READY','PICKED_UP','DELIVERED','CANCELLED')),
version bigint NOT NULL DEFAULT 0,created_at timestamptz NOT NULL DEFAULT clock_timestamp())""")
    op.execute("""CREATE INDEX customer_orders ON tomato.orders(customer_id,created_at)""")
    op.execute(
        """CREATE INDEX restaurant_orders ON tomato.orders(restaurant_id,status,created_at)"""
    )
    op.execute("""CREATE TABLE tomato.order_items(order_id uuid REFERENCES tomato.orders,sku text,
quantity integer NOT NULL CHECK(quantity>0),unit_price bigint NOT NULL CHECK(unit_price>0),
PRIMARY KEY(order_id,sku))""")
    op.execute("""CREATE TABLE tomato.idempotency_keys(customer_id uuid REFERENCES tomato.users,operation text,key text,
digest text NOT NULL,order_id uuid UNIQUE NOT NULL REFERENCES tomato.orders DEFERRABLE INITIALLY DEFERRED,
response jsonb,http_status integer,PRIMARY KEY(customer_id,operation,key))""")
    op.execute("""CREATE TABLE tomato.payments(order_id uuid PRIMARY KEY REFERENCES tomato.orders,
amount bigint NOT NULL CHECK(amount>0),state text NOT NULL DEFAULT 'PENDING'
CHECK(state IN ('PENDING','FAILED','SUCCEEDED')),settled_at timestamptz)""")
    op.execute("""CREATE TABLE tomato.order_events(order_id uuid REFERENCES tomato.orders,version bigint,
kind text NOT NULL, actor_id uuid REFERENCES tomato.users,facts jsonb NOT NULL,
occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),PRIMARY KEY(order_id,version))""")
    op.execute("""CREATE FUNCTION tomato.deny_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Immutable order history'; END $$""")
    op.execute("""CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON tomato.order_events
FOR EACH ROW EXECUTE FUNCTION tomato.deny_change()""")


def downgrade() -> None:
    op.execute(
        """DROP TABLE tomato.order_events,tomato.payments,tomato.idempotency_keys,tomato.order_items,tomato.orders"""
    )
    op.execute("""DROP FUNCTION tomato.deny_change()""")
