FROM python:3.12-slim AS extensions
WORKDIR /build
COPY fetch_pgmq.py .
RUN python fetch_pgmq.py

FROM postgis/postgis:17-3.7@sha256:c4c424f996dad4a871e94ec161c8cebe9721e7654d5cef36a3d2b0b94be5d30a
COPY --from=extensions /build/extensions/ /tmp/
RUN install -m 644 /tmp/pgmq* "$(pg_config --sharedir)/extension/"
COPY 20-databases.sql /docker-entrypoint-initdb.d/20-databases.sql
