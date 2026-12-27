# Database verification

The image pins PostgreSQL 17 with PostGIS 3.7 and adds the two checksum-pinned files for the SQL-only pgmq 1.13.2 extension. For a managed project activate PostGIS and Queues in the dashboard. Check extension versions and schema locations in pg_extension. Include the PostGIS schema in the runtime search path. Restrict private application and queue grants to service roles.

The probe uses a randomly named table and queue in a disposable local tomato_test database. Two independent sessions check distance in metres, isolation before commit, rollback, LISTEN, visibility timeout, redelivery and deletion. It never exercises a hosted database. Run separately with intended runtime roles before release.

Stop local Compose with `docker compose stop db`. Keep the volume to retain data. Dropping a database, extension or volume may erase queues and history. No extension is removed by application downgrades.

On the development Windows machine Docker was unavailable. The same database checks run against an isolated PostgreSQL 17.10 binary distribution with PostGIS 3.7.0 and pgmq 1.13.2 on loopback. Compose image execution still requires CI or a Docker host.

## Order creation

Revision 003 depends on the actor and menu tables. A deferred reference lets the winning customer/key insert point at a future order in the same transaction. A losing insert waits, then reads the committed digest and original 201 response in a new READ COMMITTED statement. The winning request alone reads menu prices. Unavailable items roll the key back. SQL parameters carry private values. Application history rejects updates and deletes at the database boundary.

Downgrading 003 permanently removes orders, saved responses, payment state, lines and events. Do this only on disposable data or after preserving a verified backup.

## Rider position

One guarded upsert accepts increasing supplied markers and uses database receipt time for freshness. The spatial query filters the indexed geography in metres before ranking by distance and rider UUID. A notification carries only the rider ID. The query-plan test runs against generated data. Tiny fixtures can favor sequential scans. Capture plans and write measurements separately at simulator scale.

## Reproducible extension bytes

Two CI builds received different digests when BuildKit fetched the upstream SQL via remote ADD. Both correctly failed closed. The builder now requests the identity encoding and verifies the actual SQL and control bytes in a disposable Python stage. The approved SHA-256 digests are unchanged. No network installer runs in the database container.
