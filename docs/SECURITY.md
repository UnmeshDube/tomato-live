# Authentication

Provision password accounts only through trusted administration. The login path verifies an Argon2id hash outside the database transaction and returns a signed one-hour JWT. The server resolves the enabled account and role on each request, including a second check of token claims against current state. Never accept role selection at login. Authorization for an individual order or rider belongs to its feature.

Use long independent random secrets. Keep the evaluator signing secret only in private settings. Use no live personal data. The API replaces framework validation details with a request ID, never returning input values. Keep SQL parameter logging disabled and avoid query-string credentials. Run with access logging disabled on public services.

Apply `uv run alembic upgrade head` before running the API. The first downgrade removes the identity table and application schema after later revisions have been removed. Preserve needed records first.

## Signed mock events

Run `uv run python -m scripts.sign_payment ORDER_UUID 499` for one synthetic TEST-1 purchase. Immediately send the printed JSON bytes without a trailing newline and the printed X-Signature to the webhook. Never log or commit generated signatures. See the [rejection table](API.md#mock-payment). A new event ID for an already-settled order records an ignored outcome. Reusing a recorded event ID returns 409.

Revision 004 adds the provider event ledger and one refund record per order. Removing this revision erases replay protection and refund evidence. Stop ingress before any rollback.

## Restaurant actions

The order row is locked before deciding whether to accept or cancel. Payment settlement takes that lock first as well. A paid cancellation creates a single mock ledger entry regardless of which operation commits first. An identical order creation retry still reproduces its original PLACED response. Use the order read endpoint for current status.

## Support evidence

The combined support tool uses a READ ONLY transaction. It checks the active customer and order together, reads the latest immutable status event and uses only the current assignment and dispatch round. It returns elapsed times and states without private coordinates. The [delay rules](../ARCHITECTURE.md#proposed-evidence-rules) determine when UNKNOWN is appropriate. Revision 008 retains an operations audit linked to the observed order version. Its downgrade deletes that audit.

## Model boundary

Groq receives one of two canonical questions and empty-argument tool definitions. Server-bound tools alone know the order and user. The free key is optional. Missing keys, invalid responses, quota errors and a four-second timeout route to the same local reads. Only deterministic templates render the result. Admin-only GET /api/support/assessments/{id} exposes the latest 50 recorded assessments, including their evidence and time. No raw user question, model prose or private coordinates are stored.

## Shared limits

ENABLE_RATE_LIMITS is off by default. With it on, authenticated user actions share a fixed UTC minute counter across replicas. An atomic upsert serializes overlapping increments, holding at most three rows per user. The default allowance is 120 actions per minute. Rider location and offer polling have separate buckets with floors of 30 and 90. HTTP 429 includes Retry-After in seconds. Adjacent windows can admit a short burst. Anonymous actor generation, login and signed provider events stay outside per-user limits. Disable the flag before downgrading revision 010, which discards the transient counters.
