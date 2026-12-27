# Packaged CareMigration Validator: production frontend build and the API.
# The image does not contain a database, credentials, or a reset command.

FROM node:24.19.0-bookworm-slim AS frontend

WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12.10-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FRONTEND_DIST=/opt/care-migration/frontend \
    APP_LISTEN_PORT=8080

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin appuser

COPY backend/requirements.lock backend/requirements-build.lock /tmp/
RUN pip install --no-cache-dir --require-hashes \
    -r /tmp/requirements.lock \
    -r /tmp/requirements-build.lock

COPY backend/pyproject.toml /tmp/backend/pyproject.toml
COPY backend/app /tmp/backend/app
WORKDIR /tmp/backend
RUN pip install --no-cache-dir --no-deps --no-build-isolation .

WORKDIR /opt/care-migration
COPY --from=frontend /src/frontend/dist /opt/care-migration/frontend
COPY docker/entrypoint.py /opt/care-migration/entrypoint.py
RUN chown -R appuser:appuser /opt/care-migration

USER appuser
EXPOSE 8080
ENTRYPOINT ["python", "/opt/care-migration/entrypoint.py"]
