# Solaris Net data-ingestor (specs/003-data-management-service, research R1/R13).
# Build context is project/ so the image contains the shared contract validator:
#   docker compose -f docker/docker-compose.yml build data-ingestor
FROM python:3.12.16-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY ingestor/requirements.txt ingestor/requirements.txt
RUN pip install -r ingestor/requirements.txt

COPY contracts/ contracts/
COPY ingestor/ ingestor/

RUN chmod 0755 ingestor/entrypoint.sh \
 && useradd --system --uid 10001 --no-create-home ingestor
USER ingestor

ENTRYPOINT ["ingestor/entrypoint.sh"]
