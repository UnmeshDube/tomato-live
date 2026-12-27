FROM postgis/postgis:17-3.7@sha256:c4c424f996dad4a871e94ec161c8cebe9721e7654d5cef36a3d2b0b94be5d30a
ADD --checksum=sha256:1da1dd91302f34c233894ff4325c2e7a50c179ebe5f30221dffef9dfb5d20dfe https://raw.githubusercontent.com/pgmq/pgmq/v1.13.2/pgmq-extension/pgmq.control /tmp/pgmq.control
ADD --checksum=sha256:35917a3c256ff13bbeced16852f92cbbc81531529a7ca611bef4376093d593bf https://raw.githubusercontent.com/pgmq/pgmq/v1.13.2/pgmq-extension/sql/pgmq.sql /tmp/pgmq--1.13.2.sql
RUN install -m 644 /tmp/pgmq* "$(pg_config --sharedir)/extension/"
COPY 20-databases.sql /docker-entrypoint-initdb.d/20-databases.sql
