# Solaris Net data-ingestor (specs/003-data-management-service, research R1/R13).
# Build context is project/ so the image contains the shared contract validator:
#   docker compose -f docker/docker-compose.yml build data-ingestor
FROM python:3.12.16-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Debian security updates the pinned base image does not contain yet (2026-11-23: glibc,
# OpenSSL 3.5.7 -> 3.5.9, zlib). Drop this layer once the python:3.12 image is rebuilt with them.
# apt uses Debian's signed http mirrors, so HTTPS-scanning antivirus does not affect it.
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*

COPY ingestor/requirements.txt ingestor/requirements.txt
# Optional extra root certificate (EXTRA_CA_CERT in docker/.env) for networks where antivirus or
# a proxy re-signs HTTPS, e.g. Avast. It is only mounted for this step, never stored in the image.
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then \
      cat "$(python -c 'import pip._vendor.certifi as c; print(c.where())')" /run/secrets/extra_ca > /tmp/ca.pem; \
      export PIP_CERT=/tmp/ca.pem; \
    fi; \
    pip install pip==26.3 \
 && pip install -r ingestor/requirements.txt \
 && rm -f /tmp/ca.pem

COPY contracts/ contracts/
COPY ingestor/ ingestor/

RUN chmod 0755 ingestor/entrypoint.sh \
 && useradd --system --uid 10001 --no-create-home ingestor
USER ingestor

ENTRYPOINT ["ingestor/entrypoint.sh"]
