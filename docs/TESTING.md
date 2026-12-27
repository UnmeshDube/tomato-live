# Verification workflow

The quality job uses locked Python packages, a fresh local Compose cluster and random disposable credentials. It runs Ruff formatting and lint, strict mypy and real PostgreSQL tests on every push and pull request. Run the same commands locally from the project root after the README setup. CI uses no provider accounts or live deployment.

Keep integration tests on the local database named tomato_test. Use independent database sessions for races. Run benchmarks separately with explicit permission for the target. A workflow file is not evidence of a successful hosted run.
