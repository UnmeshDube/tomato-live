# Tomato Live | Engineering review

**27 December 2026 · Approved for implementation**

The goal is a public food-delivery API that can explain and demonstrate correct behavior under retries, contention and worker failure. The owner decides the architecture. The owner authorized implementation and publication of verified commits to the supplied GitHub repository. No deployment or submission has been verified.

## Start the review here

1. Review the decisions below. The [architecture](../ARCHITECTURE.md) explains the schema, lock order, queue recovery and tracking, with worked race examples.
2. Check the [API contract](API.md) for the exact evaluator paths, suggested request fields, permissions, responses and errors.
3. Follow the approved decisions below. Record the reason, impact and owner decision for any material change before building on it. Keep routine implementation inside the approved design.

### What is fixed

One Python image runs an independent FastAPI process and asyncio worker on Railway. Supabase PostgreSQL owns business data, PostGIS lookup, durable pgmq dispatch and live notification signals. Groq is limited to free tool selection. The ten evaluator routes, required wire shapes, payment gate, lifecycle, 30-second offers, 60-second offline boundary and 5-second location cadence are fixed. Target spend is ₹0. No paid upgrades, direct cloud infrastructure, real payments or paid maps.

### Decisions for the owner

These are proposals. An official evaluator contract takes precedence over inferred fields and policies.

| ID | Recommendation | Benefit and cost |
|---|---|---|
| D1 | Use a modular monolith, PostgreSQL READ COMMITTED and short row locks. Start with four API query connections, two worker connections and one listener. | One database commit covers each business change. A busy rider can serialize many requests. Measure lock waits before adding replicas. |
| D2 | Use integer INR paise throughout. Price a cart of restaurant SKUs on the server and store immutable lines. Seed a discoverable test item priced at 499 paise. | The sample webhook works unchanged for one test item. A client sending rupees would be rejected for an amount mismatch. |
| D3 | Allow customers to cancel PLACED. Allow the owning restaurant and admin to cancel through READY, including after assignment. A paid cancellation records one mock refund action, even if payment arrives second. | The race has a single financial outcome. There is no ordinary cancellation after pickup. |
| D4 | Cap a rider at two pending offers independently of active capacity. Only acceptance occupies a slot. Start with a 3 km search radius. | Ignored offers cannot reserve delivery slots. A rider may lose a competing offer when the last slot fills. Return a conflict and promptly requeue the affected order. |
| D5 | Keep one logged queue for dispatch. Use the same worker to scan for overdue or invalid offers and enqueue replacements. Park exhausted work for explicit recovery. | Survives restarts without another scheduler. Scans cost queries. Deadlines are enforced even during downtime. |
| D6 | Stream current state with durable order changes, latest location and bounded resynchronization. Use approximate ETA at 20 km/h plus a 2-minute pickup allowance. | Intermediate GPS points may be coalesced. Missing route evidence or an ambiguous multi-order route gives an unknown ETA. |
| D7 | Authorize locally, ask Groq to select one read-only tool, then render verified fields locally. Use explicit time thresholds and UNKNOWN for unsupported delay claims. | Predictable privacy and fallback behavior. Answers cover the two specified intents, without open-ended chat. |

## Baseline and feasibility

Checked at about 14:32 IST on 27 December 2026. The selected folder was empty, including hidden entries. Git reported no repository. No local instructions, code, schema, evaluator fixtures, test suite or migration history were available. Git 2.52 and Python 3.14 were visible. Docker and psql were unavailable on PATH. No database, provider account, secret value or hosted URL was tested.

| Issue | Consequence and next action |
|---|---|
| Submission history | The brief requires a public repository created after the 21 December 2026 00:00 unlock, genuine commits on five days, and submission by **27 December 2026, 23:59 IST**. Starting today cannot meet five days. Check for an existing eligible repository before initializing a new one. Never fabricate history. |
| Test environment | Recheck local Docker access after approval. Use a reproducible, pinned Compose database with both extensions and the same integration checks in CI. If unavailable, report the exact verification gap. SQLite cannot establish these guarantees. |
| Hosting | [Railway Free](https://docs.railway.com/pricing/free-plan) describes a monthly usage allowance, sleep and service stoppage on exhaustion. Worker polls and listener traffic can keep services awake and consume credits. [Supabase Free](https://supabase.com/pricing) lists 500 MB per database and 5 GB egress. [Low activity can pause projects](https://supabase.com/docs/guides/platform/free-project-pausing). Continuous availability through **31 January 2027** is unproven. |
| Access and spend | Before rollout check the actual plan, remaining credits, outbound connectivity, DB limits, extension grants, free model availability and [Groq limits](https://console.groq.com/docs/rate-limits). Keep payment secrets in private settings. Use synthetic data only. Keep deployment, third-party load tests, spending and submission separate from Git publication. |

## Delivery sequence and evidence

Each row describes one independently reviewable increment. Check a box only with a real commit hash and evidence. Keep incomplete paths disabled, especially READY before queuing works and rider acceptance before release works. The two dispatch race suites start with their features and are repeated together under contention.

| Done | Increment in dependency order | Evidence required |
|---|---|---|
| [x] | 01 · Record approved design and contract | Inspect target Git history and fixtures again. Reconcile this draft with the owner's decisions. Validate links, examples and route inventory. |
| [x] | 02 · Provision the local database and lock dependencies | Pin Python 3.12+ and matching PostgreSQL/extension builds. Prove PostGIS distance, pgmq rollback, durable send/read/delete, and session notifications across independent connections. |
| [x] | 03 · Establish CI and boot checks | Run Ruff, mypy, Pytest, migrations and real database integration checks in GitHub Actions. Add separate API and worker startup probes as their entry points arrive. |
| [x] | 04 · M1 API entry point, authentication and errors | Test valid and expired JWTs, wrong claims, roles, cross-owner access, validation and log redaction. |
| [x] | 05 · M1 evaluation and restaurant menu | Default route disabled, exact counts, usable tokens, nearby fresh riders, no admin, discoverable first SKU. |
| [x] | 06 · M2 idempotent creation and reads | Race identical and conflicting requests. Verify one order, trusted price, rollback, original response after status change and isolation across customers. |
| [x] | 07 · M6 signed mock events and local signer | Cover exact bytes, malformed headers, both clock bounds, incorrect amount, concurrent same/different event IDs and late failure. |
| [x] | 08 · M2 paid transitions and cancellation | Exercise every role/state pair, illegal skips, terminal states, append-only history and both payment/cancellation interleavings. |
| [x] | 09 · M3 rider positions | Check stale samples, 60-second boundary, nearest-first ties, radius and real query plans with representative data. |
| [x] | 10 · M4 READY and transactional dispatch | Force rollback after sending. Show no job or transition, then prove committed delivery and safe duplicate work. |
| [x] | 11 · M4 offers and worker entry point | Verify deadline creation, per-rider limit, nearest eligible rider, one pending offer, no-candidate evidence and worker heartbeat. |
| [x] | 12 · M4 atomic acceptance | Two clients accept one offer, two orders compete for one slot, and a lock wait crosses expiry. Check assignment history and counters after every run. |
| [x] | 13 · M4 rejection, expiry and recovery | Restart with overdue work. Race accept with expiry. Deliver stale work after a new offer. Verify bounded retries, parking and redrive. |
| [x] | 14 · M2/M4 release and delivery | Cancel pending and assigned orders, race pickup with cancellation and duplicate delivery. Verify exactly one release and refund when applicable. Enable the complete lifecycle. |
| [x] | 15 · M5 authorized event stream | Snapshot race, missed notification, listener restart, bounded slow consumer, token expiry, terminal closure and disconnect cleanup. |
| [x] | 16 · M5 ETA | Verify leg arithmetic, fresh/offline cutoff, pickup change, missing evidence and multi-customer isolation. |
| [x] | 17 · M7 evidence and delay rules | Test every reason against positive, negative and insufficient evidence. Verify operational access controls. |
| [x] | 18 · M7 Groq and fallback | Mock invalid calls, injection, wrong owner, timeout, absent key and quota. Inspect redaction. Separately demonstrate one real free tool call if configured. |
| [x] | 19 · M4 cross-worker fault suite | Fail before commit and after commit before acknowledgment. Synchronize independent PostgreSQL clients. Reconstruct peak occupancy from history. |
| [x] | 20 · Engineering simulator | Run both workloads below on approved targets. Compare API observations with database audits on the controlled test environment. |
| [ ] | 21 · Railway packaging and release checks | Verify one migration run, health, readiness, restart, proxy SSE, TLS, docs and a fresh-session journey. Publish only with authorization. |
| [x] | 22 · Optional delivery batches | Two same-restaurant orders with at most 20% detour, authorized on 27 December. |
| [x] | 23 · Optional surge ranking | Demonstrate a changed ranking from measured demand and supply with nearest-first as default. |
| [x] | 24 · Optional shared limits | PostgreSQL per-user counts across API instances, 429 and Retry-After. |

### First executable proof after approval

In a disposable database, enable both extensions with the intended migration role. As the runtime roles, measure a known distance, then change a test row and send a queue message in one transaction. Roll back and verify from a second connection that neither changed. Repeat with commit and verify the row, a visible job and a post-commit wake-up. Read without acknowledging, observe redelivery after visibility expiry, then acknowledge. This tests the most consequential deployment assumption before building business logic.

### Simulator and operational checks

Use a seeded HTTP client with configurable base URL, duration, capacity, rider and order counts. In a synthetic assessment environment, generate actors, ping every five seconds, order, sign events, advance restaurants, accept or ignore offers, pick up, deliver and sample SSE.

~~~bash
python -m scripts.simulator --riders 100 --orders 200 --duration 120 --capacity 2
python -m scripts.simulator --riders 100 --orders 300 --duration 120 --capacity 2
~~~

The second workload has 200 concurrent slots for 300 submissions. Measure slot reuse. Separate submissions and completions at 120 seconds from results after a bounded drain. Report seed, environment, timeouts, errors, throughput, backlog, READY-to-assignment p50/p95/p99, location write rate and observed violations. Fail on any duplicate active assignment or capacity breach. Report incomplete audits and unobserved outcomes explicitly. These runs cannot establish daily volume or uptime.

### Definition of done for each increment

- Explain the invariant, mechanism, failure path, trade-off and proof to the owner. Use typed interfaces, docstrings and focused comments. Update the feature guide, examples, status, decision record and AI contribution log in the same commit.
- Inspect status and diffs, format, lint, type-check and run the relevant unit, HTTPX contract and PostgreSQL integration/race tests. For migrations check clean upgrade, prior-version upgrade, safe downgrade and re-upgrade on disposable data. Document dependencies, rollback order and data loss. A code revert leaves applied migrations in place.
- Stage intended paths or hunks explicitly. Review the staged diff, run `git diff --cached --check` and check for secrets. Keep private instructions, credentials, tokens, dumps and local environment files out of Git. Fix failures. Use one buildable imperative Conventional Commit per increment, with trade-offs and test evidence in the body. Report actual hashes or the precise blocker. Preserve unrelated edits and honest timestamps.
- Build out README, environment placeholders, migration/rollback, dispatch, testing, deployment, security and interview guides alongside implementation. Keep the diagrams, API contract and checklist current. Verify a clean clone and scan Git history before release.
- Finish with evidence for each requirement, actual commit log, reproducible commands, measured results, live URLs if verified, outstanding risks and exactly three submission-summary lines within 600 characters. The owner submits and controls locked links.

**AI and review record.** Codex read the private specification, inspected the baseline, checked public provider documentation and drafted these design choices. The owner directed implementation on 27 December. The supplied repository had no refs or evaluator fixtures. Runtime evidence follows in the feature commits.

**02 · Local verification.** Codex set up the database and wrote the two-session test. Static checks and the transaction proof passed on native PostgreSQL. The Windows PostGIS archive needed its bundled Brotli libraries and nghttp2 from Git for Windows. Compose and hosted grants await separate verification.

**03 · CI setup.** Codex added the GitHub Actions workflow. The equivalent local Python checks passed. The Docker job and GitHub result require separate verification.

**04 · Codex.** Added identity, error handling and migration round trips on disposable sibling databases. Tested expired and altered claims, disabled login and validation redaction. Resource checks arrive with each resource. The first hosted CI run for 03 passed, including Compose.

**05 · Codex.** Generated 100 riders, 10 restaurants and 200 customers on the real database. Verified disabled route, all three token types and customer-only menu access.

**06 · Codex.** Verified eight simultaneous identical requests returned the same order, conflicting carts returned 201 and 409, failed carts released their keys and ownership checks blocked unauthorized reads.

**07 · Codex.** Verified exact signature bytes, timestamps on both sides, one effect across concurrent event IDs and no regression on a late failure. Added a local signer.

**08 · Codex.** Serialized settlement, acceptance and cancellation. Verified both completion orders, a concurrent race, immutable events, replay after acceptance and cross-restaurant denial. READY remains gated until dispatch.

**09 · Codex.** Verified ownership, sequence rejection, geography axes, radius filtering, 60-second silence and stable distance ties. Executed EXPLAIN ANALYZE with buffers on the test query.

**10 · Codex.** Verified READY rollback and one committed pgmq job from a separate connection. The dispatch feature remains disabled by default pending full capacity release.

**11 · Codex.** Verified two concurrent worker operations, exact offer lifetimes, the outstanding limit, ownership and delayed recovery when no rider qualified.

**12 · Codex.** Verified concurrent duplicate accepts, contention for one slot, offline denial and an observed PostgreSQL lock wait across expiry.

**13 · Codex.** Verified overdue and rejected offers rotate to a different rider. Checked parked generation recovery and repeated redrive.

**14 · Codex.** Enabled dispatch after verifying pending cancellation, assigned cancellation, pickup racing cancellation and duplicate delivery. Confirmed one historical release per closed assignment.

**15 · Codex.** Verified ownership before streaming, heartbeat, forced LISTEN disconnection, resynchronization and terminal cleanup. The implementation coalesces signals per subscriber. Shared snapshot caching is deferred pending demand.

**16 · Codex.** Verified Haversine calculation, pre-pickup allowance, post-pickup destination leg and unknown ETA after signal loss.

**17 · Codex.** Tested every delay classification and unsupported claims. Separate owner-bound read and assessment storage.

**18 · Codex.** Verified pre-inference isolation, argument rejection, input redaction, a mocked successful selection and timeout fallback. No real free Groq key was supplied.

**19 · Codex.** Simulated crashes by disposing unacknowledged consumers before and after commit. Verified two independent consumers, duplicate jobs and peak occupancy during slot reuse.

**20 · Codex.** Implemented seeded API traffic and SSE sampling. The first 200-order run exposed redundant acceptance attempts from a stale list. After checking local rider capacity the five-order smoke passed. Full workload evidence is recorded separately.

**21 · Codex.** Added API and worker Railway configs and a single image. Verified all ten OpenAPI methods and paths on the native API and parsed both service configs. Added a container journey to CI. Public release requires separate authorization and hosted credentials.

**22 · Codex.** Implemented opt-in two-order routes and tested compatible versus opposite-direction stops, ownership boundaries, route order and release.

**23 · Codex.** Compared nearest-first with measured supply and demand at equal load and excess demand. Verified the less busy candidate outranks a closer rider only during enabled surge.

**24 · Codex.** Verified shared limits using two independent FastAPI instances. Confirmed 429 response headers, user isolation and separate location and offer budgets.
