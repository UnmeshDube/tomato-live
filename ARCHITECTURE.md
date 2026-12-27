# Tomato Live | Architecture for approval

**Approved design.** This is the planned implementation of decisions D1–D7 in the [review plan](docs/IMPLEMENTATION_PLAN.md). The [wire contract](docs/API.md) separates required behavior from inferred fields. See the implementation plan and commit history for verified progress.

## 1. One application, two processes

```mermaid
flowchart LR
    Clients["Customers, restaurants, riders"] -->|HTTPS and SSE| API["Railway API · FastAPI"]
    Mock["Mock provider"] -->|Signed bytes| API
    API -->|Short transactions| DB[("Supabase PostgreSQL + PostGIS")]
    API -->|Send inside READY transaction| Q["pgmq · logged queue"]
    Q -->|Visibility lease| W["Railway worker · asyncio"]
    W -->|Lock, recheck, write| DB
    W -->|Retry or acknowledge| Q
    DB -->|Opaque wake-ups| L["Dedicated LISTEN session"]
    L --> API
    API -->|Redacted intent only| G["Groq · free tool selection"]
    subgraph Supabase
        DB
        Q
    end
```

The queue and tables share the same database. The API only requests dispatch by sending to pgmq. The worker independently consumes jobs, checks due offers, reports health and handles recovery. A slow request, a dropped HTTP connection or an API restart cannot own the lifetime of a dispatch job. Use one Docker image with two start commands. No in-request matching, framework background jobs, Redis, Celery or separate scheduler.

| Boundary | Proposed ownership |
|---|---|
| `app/core` | Pydantic v2 Settings, validated configuration, JWT verification, error codes, request IDs and redaction |
| `app/infrastructure` | SQLAlchemy 2 async sessions over asyncpg, pgmq functions, LISTEN connection, Groq async adapter and health probes |
| `app/modules` | auth, evaluation, orders, payments, riders, locations, dispatch, tracking and support. HTTP handlers validate inputs and present results. One service owns each transaction. Shared operations accept its session and never commit independently. |
| `app/workers` | asyncio consumer, due scan, retry and recovery. No public worker port. |
| Alembic and Compose | Reproducible PostgreSQL with matching PostGIS and pgmq versions, role grants and migrations. Run migrations once before rollout. |

**Connection budget.** Start with one API process with pool size 4, one worker with pool size 2, no overflow and one dedicated session per API process for LISTEN. Budget `5 × API processes + 2 × workers` plus migration, administration and provider headroom. Verify against actual server and pooler limits, including overlapping releases. Use [direct or session connections](https://supabase.com/docs/guides/database/connecting-to-postgres) for the listener. Check driver compatibility before using transaction pooling for query traffic. Never pin a query transaction to a stream, queue wait or Groq call.

**Isolation.** Private schema for business data. Separate schema owner/migrator and least-privilege runtime grants. Keep queues and tables inaccessible to anonymous Data API clients. Explicitly test extension activation and function permissions locally, in CI and on Supabase. Avoid separate per-feature services because order, payment, assignment and queue writes often need a single commit.

## 2. Proposed relational model

Use opaque UUIDs for domain IDs, text for external event IDs, UTC `timestamptz` for instants and bounded positive `bigint` paise for money. Use foreign keys and checked values for states. Core relationships are shown below. The table adds audit and operational details.

```mermaid
erDiagram
    USERS ||--o| RIDERS : has
    USERS ||--o| RESTAURANTS : manages
    USERS ||--o{ ORDERS : places
    RESTAURANTS ||--o{ MENU_ITEMS : prices
    RESTAURANTS ||--o{ ORDERS : prepares
    ORDERS ||--|{ ORDER_ITEMS : contains
    ORDERS ||--|| IDEMPOTENCY_KEYS : created_by
    ORDERS ||--|| PAYMENTS : expects
    PAYMENTS ||--o{ PAYMENT_EVENTS : receives
    PAYMENTS ||--o| REFUND_ACTIONS : requires
    RIDERS ||--o| RIDER_LOCATIONS : reports
    ORDERS ||--o| DISPATCH_STATE : schedules
    ORDERS ||--o{ OFFERS : generates
    RIDERS ||--o{ OFFERS : receives
    OFFERS ||--o| ASSIGNMENTS : becomes
    ORDERS ||--o{ ASSIGNMENTS : retains
    RIDERS ||--o{ ASSIGNMENTS : carries
    ORDERS ||--|{ ORDER_EVENTS : records
    ORDERS ||--o{ DELAY_ASSESSMENTS : explains
```

| Relation | Essential fields and constraints |
|---|---|
| `users` | PK id, unique normalized login when present, password hash for login accounts, role and enabled flag. Evaluation accounts can be token-only. |
| `restaurants`, `menu_items` | Restaurant PK references user id. Store pickup point. Menu PK (restaurant_id, sku), price and active flag. |
| `riders`, `rider_locations` | Rider PK references user id. Store available, capacity > 0, active_count between 0 and capacity, occupancy_version. Latest position PK rider_id, geography(Point,4326), received_at, optional sequence and observed_at. GiST on position. |
| `orders`, `order_items` | Order PK id, customer_id, restaurant_id, pickup and drop-off snapshots, status, total, created_at, event_version. Index customer/time and restaurant/status/time. Lines keyed by (order_id, sku) hold quantity and unit price at creation. |
| `idempotency_keys` | PK (customer_id, operation, key), normalized request digest, unique order_id, original HTTP status and response. Complete within the creation transaction. Retain for the assessment lifetime. |
| `payments`, `payment_events`, `refund_actions` | Payment PK order_id, state, expected amount and winning provider event. Event PK provider_event_id, order_id, type, amount, outcome and receipt time. One applied success per order via partial unique index. Refund PK order_id, amount, cause and recorded_at. |
| `dispatch_state` | PK order_id, generation, round, phase, attempt count, next_due_at and last reason. Index due work and parked failures. Advance generation when scheduling a successor or invalidating work. |
| `offers` | PK id, order_id, rider_id, round, state, created_at, deadline, resolved_at and reason. Unique (order_id, round, rider_id) for candidate rotation and (id, order_id, rider_id) for the assignment reference. Partial unique on order_id for PENDING. Partial pending indexes on deadline and (rider_id, deadline). |
| `assignments` | PK id, unique offer_id, order_id, rider_id, started_at, ended_at, end_reason, start_version and end_version. Composite FK back to the matching offer identity. Partial unique on order_id where ended_at is null. Index active by rider. Preserve closed rows. |
| `order_events` | PK (order_id, version). Append-only kind, old/new state when applicable, principal or system actor, occurred_at and typed, redacted facts. Include creation, status, payment, dispatch evidence, assignment and release. Deny runtime update and delete. |
| `delay_assessments`, `worker_heartbeats` | Assessment id, order_id, observed version, reason, evidence and time for admin review. Worker id, last_seen and last successful poll. Expose backlog, oldest job and parked count separately. |

Keep capacity fixed for the initial assessment. Increment the rider's occupancy version under the same lock at every claim and release. Record that version on the assignment. Sorting a rider's start and end changes by version reconstructs every committed occupancy change even when timestamps tie. Check that the sequence stays within bounds, each offer produces at most one assignment and final counts match open rows. The row check limits the counter. Cross-table consistency also depends on the shared transaction and these audits.

## 3. Lifecycle and transaction boundaries

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED : restaurant and paid
    ACCEPTED --> READY : restaurant and enqueue
    READY --> READY : rider claims offer
    READY --> PICKED_UP : assigned rider
    PICKED_UP --> DELIVERED : assigned rider and release
    PLACED --> CANCELLED : customer, restaurant or admin
    ACCEPTED --> CANCELLED : restaurant or admin
    READY --> CANCELLED : restaurant or admin
    DELIVERED --> [*]
    CANCELLED --> [*]
```

An assignment leaves the order READY. Record an assignment event, with no fabricated order transition. Payment state, offer state and order state have independent meanings. Each order change increments the version under lock, writes the corresponding event and queues an opaque notification in the same transaction. A rollback discards all those effects.

**Global lock rule.** Use [READ COMMITTED](https://www.postgresql.org/docs/current/transaction-iso.html) and [row locks](https://www.postgresql.org/docs/current/explicit-locking.html). Discover identifiers without locking, then take the applicable subsequence below. Re-read mutable facts after waiting. Keep one order per transaction in the mandatory design.

1. Order, then its payment and dispatch state when needed.
2. Rider, then the latest position when eligibility depends on it.
3. Offer, then assignment. Append events and enqueue successors before committing.

Lock rows for update when changing them. A shared position lock suffices for reading eligibility. A ping captures database receipt time at statement entry, updates the location only if newer and signals a rider ID. It never acquires an order lock. An expiry scan finds IDs without pre-locking offers. Process each in a new transaction starting at the order. No flow holding a rider lock reaches for another order. A future batch must lock all order IDs in sorted order first. Limit lock waits and retry the complete operation on transient database conflicts with bounded jitter, always repeating authorization and deadline checks.

### Create and retry

1. Authenticate the customer. Validate, normalize item order and coordinates, reject duplicate SKUs and fingerprint the canonical request. Exclude live menu prices and generated values.
2. Insert the scoped key using the unique primary key and conflict handling. If another transaction owns the key, wait for its outcome. On conflict, read the committed record in a fresh statement. Replay the original HTTP status and body on equal digest. Return 409 on mismatch.
3. The winner reads the active restaurant menu in one consistent query, checks the full cart, calculates the total and writes the order, lines, PENDING payment, initial event and saved response before committing. No incomplete key is committed. A rollback lets a retry win. A later menu or status change cannot change the replay.

### Signed payment and cancellation

```mermaid
sequenceDiagram
    participant P as Mock provider
    participant A as API
    participant D as PostgreSQL
    P->>A: X-Signature and raw bytes
    A->>A: Verify header, HMAC, freshness and payload
    A->>D: Begin and lock order then payment
    A->>D: Validate amount and insert unique event ID
    alt Replayed ID
        A->>D: Roll back and report conflict
    else First success
        A->>D: Apply success once and append event
        opt Already cancelled
            A->>D: Record one mock refund action
        end
        A->>D: Commit
    else Later distinct event
        A->>D: Apply allowed change or record ignored outcome and commit
    end
    A-->>P: Send recorded outcome
```

The verifier uses the exact ASCII timestamp field, a literal dot and original request bytes as HMAC-SHA256 input. Compare decoded signatures with [constant-time comparison](https://docs.python.org/3/library/hmac.html#hmac.compare_digest). Only parse JSON after verification. No external calls inside the transaction.

A failure can move PENDING to FAILED. A subsequent valid success can settle either. SUCCEEDED never regresses. A unique event ID establishes replay protection, while the payment row and conditional unique index restrict successful effects across distinct IDs. Validate the amount against the immutable order total before posting. If a duplicate ID loses the unique insert, do not apply any effects.

Cancellation locks the same order. If success won first, cancellation records the refund. If cancellation won first, a later valid success records the refund without reopening the order. In either order of arrival, a paid cancellation has one mock refund record. No funds move. Restaurant acceptance checks the payment under the same lock. An unpaid attempt can retry once success commits.

**End of assignment.** Cancellation invalidates pending offers and scheduled work. Cancellation and delivery close only an open assignment. Decrement the locked rider's count and increment its occupancy version only if the close succeeded. Persist the release event and terminal state together. A failed guard aborts the transaction. When pickup wins a race with cancellation, the cancellation is refused. When cancellation wins, pickup cannot proceed.

## 4. Matching and capacity

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> ACCEPTED : claim before deadline
    PENDING --> EXPIRED : deadline reached
    PENDING --> REJECTED : rider declines
    PENDING --> INVALIDATED : cancelled or ineligible
    ACCEPTED --> [*]
    EXPIRED --> [*]
    REJECTED --> [*]
    INVALIDATED --> [*]
```

An accepted offer stays accepted when a delivery ends. The assignment carries the release reason. A replacement offer has a new ID.

```mermaid
sequenceDiagram
    participant A as API
    participant D as PostgreSQL including pgmq
    participant W as Worker
    participant R as Rider
    A->>D: Commit READY, events and dispatch job together
    W->>D: Read leased job and commit read
    W->>D: Lock order, check generation, select and lock rider
    W->>D: Commit PENDING offer or delayed retry and evidence
    W->>D: Acknowledge original message
    R->>A: List offers and accept one
    A->>D: Lock order, rider, position and offer
    A->>D: Recheck time and capacity, commit claim and assignment
    A-->>R: Assignment ID and order still READY
```

**Nearest eligible rider.** Upsert one [PostGIS](https://supabase.com/docs/guides/database/extensions/postgis) position per rider using longitude first. Apply the conditional stale check in the upsert. A client timestamp never extends online status. Use [ST_DWithin](https://postgis.net/docs/ST_DWithin.html) with geography in metres around the restaurant, filter availability, remaining capacity, freshness, pending limit and failed candidates in this round. Rank by exact distance then rider ID. Revalidate the selected candidate under locks, including pending count in a fresh statement. If eligibility changed, retry selection without accumulating rider locks. Record lock contention separately so it cannot be mistaken for a shortage.

**Pending limit.** All paths adding pending offers lock the rider before counting them. Stop at two, including unresolved overdue rows until cleanup. This is a conservative bound. Offers occupy no active slots. On filling the last slot, other offers immediately disappear from actionable reads. The worker rechecks those offers individually and redispatches still-blocked orders. It never cancels an active assignment because of a stale location.

### The acceptance decision

1. Check the rider principal and resolve the offer's immutable order ID. Lock in global order. Recheck the offer belongs to that rider and order. A retry of an already successful claim by the same rider returns its existing assignment, even if it has since closed. It makes no change.
2. Require READY, no open assignment and the same PENDING offer. Check rider availability, radius and remaining capacity. Sample database [wall time](https://www.postgresql.org/docs/current/functions-datetime.html) at the guarded write after all waits. Require `now < deadline` and `received_at > now - 60 seconds`. Equality fails both tests. Derive the deadline once from the database creation time plus 30 seconds.
3. Increment the rider count only where it is below capacity, increment occupancy version and require one affected row. Resolve the offer, insert the unique assignment and append history in the same commit. Abort on any failed condition. A denied claim leaves cleanup to the worker. No partial increment survives.

| Race | Why it is safe |
|---|---|
| Two accepts for one order | The second waits for the order. An identical retry finds the saved assignment. An obsolete offer fails. A [partial unique index](https://www.postgresql.org/docs/current/indexes-partial.html) also forbids two open assignments. |
| Two orders, one rider, one free slot | Both may lock different orders. Only one locks the rider first. It changes 1 of 2 occupied to 2 of 2. The second sees 2 of 2 and returns 409. No competing order lock is needed. |
| Request starts at 29.9 seconds, locks acquired at 30.1 | The post-wait check fails even if the expiry worker has stopped. A transaction-start timestamp would have allowed a late claim. |
| Old expiry scan runs after acceptance or replacement | Check the exact offer ID, PENDING state and current deadline under lock. A resolved or different offer is untouched. |
| Accept and cancel overlap | Cancellation first blocks acceptance. Acceptance first permits authorized cancellation while READY, closing the new assignment and returning exactly one slot. |

### Queue protocol and failures

Use a durable [pgmq queue](https://supabase.com/docs/guides/queues/pgmq). Treat consumption as at least once across visibility windows. A job carries order ID and generation. The generation is a durable work identifier independent of message delivery count.

- **READY** creates dispatch state and sends its first job on the same connection and transaction as the transition. Rollback removes everything. A job may act only on the matching generation in a queued phase for a READY, unassigned order with no pending offer.
- **Lease and acknowledge.** Start with a 15-second visibility window and short bounded transactions. Read a small batch within worker concurrency, commit the lease, then process each job. Commit the offer or successor and phase change before deleting the original message. Stale jobs are safe to acknowledge after checking their committed outcome.
- **Timeout or rejection.** Scan indexed due offers about once per second while active and check invalid candidates in bounded batches. Run recovery on startup. Resolve only the matching still-pending offer. Enqueue the next generation in that transaction. Skip previously tried riders in this round. A rejected rider never triggers inline matching.
- **No candidate.** Persist why the search failed. Start a fresh round after a delayed send with jittered exponential backoff from 2 to 60 seconds. Distinguish exhaustion of a round from an empty eligible pool. Back off idle reads up to 5 seconds. Check polling cost and latency before tuning.
- **Exhaustion.** Proposed limits are 10 consecutive empty rounds or 5 technical failures. Reset empty-round counts on a new offer and technical failure counts on successful processing. On recoverable technical failure, roll back, then conditionally schedule a delayed successor against the same generation. On database outage leave the lease to expire. Check repeated crash counts on redelivery. Park exhausted work durably with reason, attempts and timestamps. Alert on parked orders. A restricted operator command revalidates state and enqueues a fresh generation. Never silently drop an unassigned order. Quarantine malformed jobs with minimal diagnostic data.
- **Crash proof.** A crash before commit leaves the leased job to reappear. A crash after commit but before deletion finds a changed phase or generation. It cannot repeat the business effect. Test both by stopping a worker at those boundaries and starting another. Also test duplicate readers after a visibility timeout.


## 5. Tracking, location cost and ETA

**Streaming protocol.** An authenticated customer can track their own order. Status and assignment changes have durable per-order versions. Locations have a separate freshness cursor. A ping sends an opaque rider ID and changes no order rows.

1. Establish and commit [LISTEN](https://www.postgresql.org/docs/current/sql-listen.html) on a dedicated session before relying on notifications. Validate JWT and ownership before sending HTTP 200. Register a bounded local subscriber before reading its initial snapshot. Read order, assignment, current rider position and version together in one consistent query and check ownership again.
2. Send the snapshot first. Drain signals accumulated during the read and compare versions. When the assigned rider changes, register its ID before a second catch-up read to cover the mapping race. Each process maps opaque order and rider signals to its own subscribers. No coordinates, addresses or bearer credentials in the channel.
3. On wake-up, re-read authorized state in short transactions. Fetch missing durable changes in version order. Coalesce location updates to the latest sample. Recompute ETA on assignment, meaningful movement, pickup and loss of freshness. Use one bounded dirty flag per subscribed order plus a bounded output buffer per client. Share reads for clients of the same order.
4. On overflow, reconnect or a sequence gap, resnapshot. A proposed 15-second heartbeat also triggers a batched consistency and offline check, covering silent notification loss. Reconnect the listener with backoff, re-LISTEN and refresh live orders. Slow writes have a timeout. Disconnect on persistent backpressure and release subscriptions on disconnect or JWT expiry.
5. On a terminal state send the final order and close, including when the initial snapshot is terminal. A reconnect always starts from a fresh snapshot. This contract guarantees recoverable current state, with no promise to replay every GPS sample. Test buffering and disconnects through the real proxy.

**Estimated write demand.** At one ping every five seconds, 100 riders generate 20 updates/s, 1,000 generate 200/s and 10,000 generate 2,000/s. These are input estimates. A single latest row per rider bounds live row count. Updating an indexed point still creates write and vacuum work. Measure actual ingestion, latency, WAL, dead tuples, GiST size and `EXPLAIN (ANALYZE, BUFFERS)` on representative disposable data. Avoid a history row per GPS sample. Compare plans at multiple scales before changing indexes.

**ETA proposal.** Use Haversine great-circle distances in km. For one known route, round the remaining minutes up. Before pickup, take rider-to-restaurant plus restaurant-to-drop-off, multiply by 60/20, and add 2 minutes for pickup. After pickup, use only rider-to-drop-off. For example, 1 km to pickup plus 3 km to delivery gives 14 minutes before pickup and 9 minutes for the 3 km leg after pickup. This is a straight-line estimate without traffic. Return null for no assignment, stale location, missing points, terminal delivery or an unknown stop sequence. In the future batching feature include only remaining legs through this customer's stop. Never expose another delivery's details.

## 6. Grounded support

Bind the order and customer server-side before inference. Send only a minimal redacted intent to the official async Groq SDK using the configurable [openai/gpt-oss-20b model](https://console.groq.com/docs/model/openai/gpt-oss-20b). If safe redaction is uncertain, route locally. Request at most one inference, accept a single allow-listed name with an empty argument object, and reject arbitrary IDs, SQL, extra fields or mutations. No built-in browsing or code execution.

Proposed Python tools are `get_order_status`, `get_delivery_eta`, `get_dispatch_history` and combined `get_order_summary`. Each independently checks the authorized customer and order. Use the summary for a question needing multiple facts. Tools use read-only database access. Render a deterministic answer from current facts. Record a separate, minimal assessment for authorized operations review outside the tool. Omit raw questions, free-form model output, coordinates and tokens.

On missing key, quota, timeout or invalid selection, route supported intents through the same authorized tools and report fallback. Never retry on a paid tier. Unsupported questions receive a limited-scope response. A CI stub must demonstrate both valid calls and adversarial output. Verify an actual tool call separately only with a confirmed free key.

### Proposed evidence rules

Only describe an order as late when a benchmark applies. The following configurable thresholds require owner approval. Bound evidence to the current order phase and assignment. Record the observation time, relevant event IDs, benchmark and actual elapsed time. Prefer current evidence over historical reasons.

| Reason | Required evidence |
|---|---|
| PAYMENT_PENDING | Still PLACED and unpaid with PENDING payment for at least 2 minutes. State failed payment explicitly if FAILED. |
| RESTAURANT_DELAY | Paid for at least 5 minutes while PLACED, or ACCEPTED and still preparing after 20 minutes. |
| NO_AVAILABLE_RIDER | Unassigned READY for at least 60 seconds, with the latest completed search within 60 seconds showing zero eligible riders before excluding previous candidates. A failed query, contention or READY alone is insufficient. |
| RIDER_ACCEPTANCE_DELAY | Unassigned READY for at least 60 seconds with expired or rejected offers in this round and continuing attempts. An active offer alone is insufficient. |
| RIDER_OFFLINE | The active rider's last verified ping is at least 60 seconds old. Report signal loss without asserting the rider caused a missed delivery. |
| PICKUP_DELAY | Active, fresh assignment still READY at least 10 minutes after claim. |
| DELIVERY_DELAY | PICKED_UP beyond the ETA recorded at pickup plus 5 minutes. Never move this benchmark forward on each ping. |
| UNKNOWN | Missing benchmark, ambiguous cause, stale dispatch evidence or no proven delay. State known status and ETA if available. |

When multiple rules match, terminal status wins, then current offline evidence, then the phase-specific rule. Prefer a fresh zero-supply search over older offer failures. Store the pickup benchmark in the pickup event where evidence exists. Without it, avoid a delivery delay claim.

## 7. Operational checks

- `/health` confirms the API process is alive. `/ready` checks database access, schema, required extensions and queue reachability. Surface worker heartbeat age, listener state, queue depth, oldest due work, offer timeouts, parked work and support fallback rates to authorized operators. Keep public diagnostics minimal. A Groq outage leaves the fallback usable.
- Validate extension grants and listener behavior with deployed roles. Migrate once, then start compatible services. For rollback, pause consumption, inspect in-flight jobs, restore compatible services and apply only a tested schema rollback. Preserve order history and queued jobs. Prefer a forward repair if data would be lost.
- The first scaling limits to measure are connection headroom, rider lock waits, polling cost, spatial writes and stream fan-out. Multiple workers rely on the same database invariants. Each additional API process needs a listener and additional query budget. Check the [release gates](docs/IMPLEMENTATION_PLAN.md) before scaling.
