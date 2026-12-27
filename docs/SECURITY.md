# Authentication

Provision password accounts only through trusted administration. The login path verifies an Argon2id hash outside the database transaction and returns a signed one-hour JWT. The server resolves the enabled account and role on each request, including a second check of token claims against current state. Never accept role selection at login. Authorization for an individual order or rider belongs to its feature.

Use long independent random secrets. Keep the evaluator signing secret only in private settings. Use no live personal data. The API replaces framework validation details with a request ID, never returning input values. Keep SQL parameter logging disabled and avoid query-string credentials. Run with access logging disabled on public services.

Apply `uv run alembic upgrade head` before running the API. The first downgrade removes the identity table and application schema after later revisions have been removed. Preserve needed records first.
