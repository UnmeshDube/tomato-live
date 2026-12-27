# Verification workflow

The quality job uses locked Python packages, a fresh local Compose cluster and random disposable credentials. It runs Ruff formatting and lint, strict mypy and real PostgreSQL tests on every push and pull request. Run the same commands locally from the project root after the README setup. CI uses no provider accounts or live deployment.

Keep integration tests on the local database named tomato_test. Use independent database sessions for races. Run benchmarks separately with explicit permission for the target. A workflow file is not evidence of a successful hosted run.

## Crash and contention

The crash tests dispose an independent consumer connection before commit and after commit without acknowledgment. A second consumer reclaims the lease. The duplicate-job test starts two independent one-connection pools at a barrier, then reuses one slot for two completed orders. Run `uv run python -m scripts.audit` on an authorized controlled database. It reconstructs every rider's counter by occupancy version, compares open rows with current counters and flags overlapping assignment intervals. The HTTP simulator remains independent of database credentials.

## Seeded simulator

Use only the isolated evaluation API. Set PAYMENT_WEBHOOK_SECRET privately to match the target. The default URL is loopback. Separate test areas using --latitude when a previous run's riders may still be online.

```sh
uv run python -m scripts.simulator --riders 100 --orders 200 --duration 120 --capacity 2
uv run python -m scripts.simulator --riders 100 --orders 300 --duration 120 --capacity 2 --latitude 17.0524
uv run python -m scripts.audit
```

The generator uses seed 42, submits one order every 80 ms at this scale, pings riders every five seconds and polls offers roughly every two. It deliberately ignores about 4% of offers. Pickups and deliveries occur after synthetic two- and six-second waits. Three customer streams sample live events. Assignment latency is measured from the READY response to the accept response. Percentiles use nearest rank. Throughput and location rate use the submission window. A separate drain defaults to 30 seconds. Exact geometry and scheduling vary even with the same seed. An approved remote test additionally requires --approved-remote and HTTPS. Never benchmark an unapproved deployment.
