# GnuCOBOL sandbox: compiles and runs one COBOL program per container run.
# Based on the GnuCOBOL setup in ~/docker/cobol (Debian bookworm, GnuCOBOL 3.1.2).
FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends gnucobol coreutils \
    && rm -rf /var/lib/apt/lists/*

COPY run-cobol /usr/local/bin/run-cobol
RUN chmod 0755 /usr/local/bin/run-cobol

# Writable scratch space comes from a tmpfs mount (see docker-compose.yml).
ENV TMPDIR=/tmp
WORKDIR /tmp
USER 65534:65534
