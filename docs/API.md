# Tomato Live | API contract for review

**Status • approved baseline.** The ten methods and paths below, required headers, order fields and evaluator shapes are fixed by the assessment. Additional fields, examples, role policy, status codes and helper endpoints are design choices subject to any official fixtures. No version prefix. JSON successes have no wrapper. Interactive documentation at `/docs`, schema at `/openapi.json`.

## Evaluator routes

| Method | Exact path | Authority | Proposed success |
|---|---|---|---|
| POST | `/api/orders` | Customer, required `Idempotency-Key` | 201 original order, same response on an identical retry |
| POST | `/api/orders/{id}/status` | Authorized state change under the matrix below | 200 updated order |
| GET | `/api/orders/{id}` | Owning customer or restaurant, assigned rider during delivery, admin | 200 current order |
| POST | `/api/riders/{id}/location` | Same rider | 200 server receipt time |
| GET | `/api/riders/{id}/offers` | Same rider | 200 actionable offers only |
| POST | `/api/riders/{id}/offers/{offerId}/accept` | Same rider and addressed offer | 200 assignment result, empty request body |
| GET | `/api/orders/{id}/track` | Owning customer | 200 authenticated event stream |
| POST | `/api/payments/webhook` | Mock provider, required `X-Signature` | 200 verified event outcome |
| POST | `/api/support/ask` | Owning customer | 200 grounded answer and routing mode |
| POST | `/api/eval/actors` | Isolated synthetic assessment only | 200 generated actors, 404 when disabled |

All order objects include `id`, `status` and integer `total`. Project only fields the caller needs. The assigned rider can see their own delivery details. No API grants another customer access. IDs are opaque strings. Short example IDs stand for generated UUIDs. Use UTC ISO 8601 timestamps.

## Identity and errors

Proposed `POST /api/auth/login` takes `{"email":"customer@example.test","password":"<local-test-password>"}` and returns `{"access_token":"<jwt>","token_type":"bearer","expires_in":3600}`. Use [Argon2id](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html) for password accounts and [verify JWTs](https://www.rfc-editor.org/rfc/rfc8725.html) using a pinned algorithm, signature, issuer, audience, subject, role and expiry. Match an enabled account and current role. No client-selected role or public admin provisioning.

Use `Authorization: Bearer <jwt>` on protected calls, including a streaming HTTP client for SSE. Never place tokens in URLs. The webhook has its own authentication. Admin can inspect orders and restricted operations evidence, redrive parked dispatch via the operator command and cancel through READY. Admin cannot impersonate a rider, settle a payment or advance fulfillment.

```json
{"error":{"code":"INVALID_ORDER_TRANSITION","message":"This order cannot be picked up yet.","details":{},"request_id":"req_example"}}
```

Use this shape even for validation failures. Map missing/invalid credentials to 401, forbidden roles to 403, unknown or out-of-scope objects to 404, state conflicts to 409 and invalid bodies to 422. Omit input values from diagnostic details. Exclude credentials, raw bodies, customer addresses and precise coordinates from logs.

## First order with generated actors

Enable `ENABLE_EVAL_ENDPOINTS` only in an isolated assessment environment containing synthetic data. Default false. The example requests one actor of each type so the response shows the complete result.

```json
{"riders":1,"restaurants":1,"customers":1,"near":{"lat":16.8524,"lng":74.5815},"rider_capacity":2}
```

```json
{"riders":[{"id":"r1","token":"<rider-jwt>","capacity":2}],"restaurants":[{"id":"s1","token":"<restaurant-jwt>"}],"customers":[{"id":"c1","token":"<customer-jwt>"}]}
```

Generate the exact requested counts, including 100 riders, 10 restaurants and 200 customers when requested. Never return admins. Initialize riders available with fresh nearby locations. Give each restaurant a pickup point and menu. The customer can call the proposed `GET /api/restaurants/{id}/menu` to get `{"items":[{"sku":"TEST-1","unit_price":499}]}`.

Send the following to `POST /api/orders` with the customer's bearer token and `Idempotency-Key: demo-001`. All amounts use INR paise. The synthetic test item costs ₹4.99.

```json
{"restaurant_id":"s1","items":[{"sku":"TEST-1","quantity":1}],"delivery_location":{"lat":16.853,"lng":74.582}}
```

```json
{"id":"order1","status":"PLACED","total":499}
```

Require one or more unique active SKUs from that restaurant, positive integer quantities, finite coordinates in range and a nonblank key of at most 128 characters. Reject client prices, customer IDs and totals. Compute the sum of quantity times stored price with overflow checks. No fees in the mock total. A missing key gives 400 `IDEMPOTENCY_KEY_REQUIRED`. Reusing a key with different input gives 409 `IDEMPOTENCY_CONFLICT`. A later replay still returns the original PLACED response. Use GET for live state.


## Mock payment

Use the local signer with the configured private test secret. Sign the exact bytes transmitted. The evaluator header format is `X-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256>`. The signed input is the exact timestamp bytes followed by a dot and the unmodified body.

```json
{"id":"evt_1","type":"payment.succeeded","data":{"order_id":"order1","amount":499}}
```

```json
{"id":"evt_1","outcome":"applied"}
```

Proposed types are `payment.succeeded` and `payment.failed`. Require a nonempty event ID, a known order and a positive integer amount exactly equal to the total. A failed event cannot reverse success. An authenticated new ID representing an already applied success or an obsolete failure is recorded with outcome `ignored` and HTTP 200. A paid cancellation always records one refund action, including late settlement.

| HTTP | Code | Condition |
|---|---|---|
| 400 | MALFORMED_SIGNATURE | Duplicate, malformed or missing timestamp/signature fields in a supplied header |
| 401 | INVALID_SIGNATURE | Missing header or failed signature verification |
| 401 | SIGNATURE_EXPIRED | More than 300 seconds in either direction |
| 404 | ORDER_NOT_FOUND | Unknown order after successful verification |
| 409 | EVENT_REPLAYED | Previously recorded provider ID |
| 409 | AMOUNT_MISMATCH | Amount differs from trusted order total |
| 422 | INVALID_PAYMENT_EVENT | Unsupported type, invalid JSON or wrong payload shape |

## Fulfillment and cancellation

Send only the requested target to the status route, for example `{"status":"ACCEPTED"}`. Check actor, ownership, current status and payment/assignment under lock. All unlisted transitions, including skips, reversals and terminal changes, are denied. An invalid transition gives 409 `INVALID_ORDER_TRANSITION`. Unpaid restaurant acceptance gives 409 `PAYMENT_REQUIRED`.

| Current | Target | Authorized principal and effect |
|---|---|---|
| PLACED | ACCEPTED | Owning restaurant after payment success |
| ACCEPTED | READY | Owning restaurant. Queue dispatch in the same transaction. |
| READY | PICKED_UP | Assigned rider only |
| PICKED_UP | DELIVERED | Assigned rider only. Close assignment and release one slot. |
| PLACED | CANCELLED | Owning customer, owning restaurant or admin |
| ACCEPTED or READY | CANCELLED | Owning restaurant or admin. Invalidate work, close any assignment, release once and record a refund if paid. |

## Rider flow

1. Post `{"lat":16.8524,"lng":74.5815,"sequence":1}` every five seconds. Only latitude and longitude are required. Optional `sequence` is a nonnegative integer. Optional `observed_at` is UTC. Reject non-increasing supplied markers relative to previously stored markers with 409 `STALE_LOCATION`. Preserve last known markers when omitted. For unmarked pings only server receipt order is known. Latitude must be within ±90 and longitude within ±180. Return `{"received_at":"2026-12-27T09:00:00Z"}`.
2. List eligible, still-pending offers. A rider silent for 60 seconds, unavailable or full sees an empty list. Require an unassigned READY order, a rider still within the pickup radius and a deadline strictly in the future.
3. Accept using the exact `offerId` path with no body. Return the same assignment ID and its current order status on a retry, without reactivating a closed assignment. A new claim at or past 30 seconds fails with 409 `OFFER_EXPIRED`. Other conflicts include `RIDER_OFFLINE`, `RIDER_FULL`, `RIDER_INELIGIBLE` and `OFFER_UNAVAILABLE`.
4. Proposed additional `POST /api/riders/{id}/offers/{offerId}/reject` requires the addressed rider and a pending offer. Return 204 after resolving it and queuing another attempt. An ignored offer times out automatically. Both rejection and acceptance recheck the deadline after locking.

Offer list and accepted assignment examples follow in order.

```json
{"offers":[{"offer_id":"o1","order_id":"order1"}]}
```

```json
{"assignment_id":"a1","offer_id":"o1","order_id":"order1","order_status":"READY"}
```

## Tracking and support

Return `text/event-stream` after authorization with caching and proxy buffering disabled where supported. The initial event is a snapshot. Subsequent event names are `status`, `assignment`, `location`, `eta`, `heartbeat` and `terminal`. A resync sends a new snapshot. Status and terminal events include an order object. Location updates expose only the authorized delivery's current rider position. Never include other customers' stops. Stop on terminal state, disconnect or token expiry.

```text
event: snapshot
data: {"order":{"id":"order1","status":"READY","total":499},"version":5,"assignment_id":null,"location":null,"eta_minutes":null}

event: assignment
data: {"order_id":"order1","version":6,"assignment_id":"a1"}

event: eta
data: {"order_id":"order1","eta_minutes":14}

```

A customer asks about their own order. The same endpoint supports “Where is my order?” and “Why is it late?” The example illustrates fallback without enough evidence to attribute a delay.

```json
{"order_id":"order1","question":"Why is it late?"}
```

```json
{"order_id":"order1","answer":"The restaurant has your order ready. No rider has accepted yet. I can’t confirm a delay or estimate arrival yet.","reason":"UNKNOWN","eta_minutes":null,"mode":"fallback"}
```

Proposed modes are `groq` for a valid model-selected tool and `fallback` for deterministic local routing. Both run the same authorized Python tools. See the [evidence rules](../ARCHITECTURE.md) for when an explanation is justified.

**Operational additions.** `GET /health` returns 200 for a live process. `GET /ready` returns 200 when required dependencies are accessible, otherwise 503. Restrict detailed queue, worker and support diagnostics to operations. No secrets in public checks.

### Streaming implementation

The API registers a per-client, single-bit dirty flag before the first database read. A second read covers a newly assigned rider. Each process listens on one dedicated session. Signals never include coordinates. On missed versions or reconnect, the stream sends a current snapshot. The 15-second heartbeat checks for lost notifications and offline riders. A 10-second write deadline limits slow clients. Each subscriber currently performs its own short read on wake-up. Pool size stays bounded, but busy orders with many viewers may benefit from shared reads later.

ETA uses the remaining great-circle legs at 20 km/h plus two minutes before pickup. The pickup transition stores the then-current estimate as a fixed delay benchmark. A missing or stale position and multiple active deliveries without a route sequence produce a null estimate.

### OpenAPI verification

The generated schema marks both required headers, displays the payment body and declares the tracking response as text/event-stream. Payment verification still reads raw bytes before JSON validation. Order creation, reads and transitions use the same explicit id, status and integer total response model.
