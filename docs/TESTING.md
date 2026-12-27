# Verification workflow

The quality job uses locked Python packages, a fresh local Compose cluster and random disposable credentials. It runs Ruff formatting and lint, strict mypy and real PostgreSQL tests on every push and pull request. Run the same commands locally from the project root after the README setup. CI uses no provider accounts or live deployment.

Keep integration tests on the local database named tomato_test. Use independent database sessions for races. Run benchmarks separately with explicit permission for the target. A workflow file is not evidence of a successful hosted run.

## Crash and contention

The crash tests dispose an independent consumer connection before commit and after commit without acknowledgment. A second consumer reclaims the lease. The duplicate-job test starts two independent one-connection pools at a barrier, then reuses one slot for two completed orders. Run `uv run python -m scripts.audit` on an authorized controlled database. It reconstructs every rider's counter by occupancy version, compares open rows with current counters and flags overlapping assignment intervals. The HTTP simulator remains independent of database credentials.
