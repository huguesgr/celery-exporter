# Stage 1: Build
FROM python:3.14-alpine AS builder

ENV PYTHONUNBUFFERED=1 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=1 \
    POETRY_VIRTUALENVS_CREATE=1 \
    POETRY_CACHE_DIR=/tmp/poetry_cache

WORKDIR /app/
COPY pyproject.toml poetry.lock /app/
RUN apk upgrade --no-cache && \
    pip install -U pip poetry && \
    poetry install --without dev --no-root && \
    rm -rf $POETRY_CACHE_DIR

# Stage 2: Runtime environment
FROM python:3.14-alpine

ENV PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/app/.venv \
    PATH="/app/.venv/bin:$PATH"

# Apply Alpine security updates to the runtime image. SECURITY_REFRESH carries a
# value that differs on every build, so the layer cache never serves the package
# set of an earlier build.
ARG SECURITY_REFRESH=0
RUN apk upgrade --no-cache

COPY --from=builder ${VIRTUAL_ENV} ${VIRTUAL_ENV}
COPY . /app/

# Drop pip from the runtime image. The virtualenv is already built, and pip
# bundles vendored copies of other packages that scanners report as findings.
RUN rm -rf /usr/local/lib/python*/site-packages/pip \
           /usr/local/lib/python*/site-packages/pip-*.dist-info \
           ${VIRTUAL_ENV}/lib/python*/site-packages/pip \
           ${VIRTUAL_ENV}/lib/python*/site-packages/pip-*.dist-info

EXPOSE 9808

RUN adduser -D exporter

USER exporter

ENTRYPOINT ["python", "/app/cli.py"]
