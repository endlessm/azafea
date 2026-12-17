# Common base for all stages: runtime libraries, CA certificates, the
# azafea user, the virtual environment location and the configuration.
FROM registry.hub.docker.com/library/python:3.13-alpine AS base

RUN apk add --update --no-cache \
        ca-certificates \
        cairo \
        glib \
        gobject-introspection \
        libffi \
        libpq && \
    wget https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -O /usr/local/share/ca-certificates/rds.crt && \
    update-ca-certificates

RUN adduser --system --shell /sbin/nologin --home /opt/azafea azafea && \
    install -d -m 755 -o azafea /opt/azafea/src
WORKDIR /opt/azafea/src

ENV VIRTUAL_ENV=/opt/azafea/venv \
    PATH=/opt/azafea/venv/bin:$PATH \
    PIPENV_VERBOSITY=-1 \
    VERBOSE=false \
    NUM_OF_WORKERS=1 \
    REDIS_HOST=localhost \
    REDIS_PORT=6379 \
    REDIS_PASSWORD="CHANGE ME!!" \
    REDIS_SSL=false \
    POSTGRES_HOST=localhost \
    POSTGRES_PORT=5432 \
    POSTGRES_USER=azafea \
    POSTGRES_PASSWORD="CHANGE ME!!" \
    POSTGRES_DATABASE=azafea \
    POSTGRES_SSL_MODE=allow

ENTRYPOINT ["./entrypoint", "python", "-m", "azafea", "-c", "/tmp/config.toml"]
CMD ["run"]
HEALTHCHECK CMD pgrep python || exit 1

# Build stage: compilers and development headers, used to build the
# Python dependencies into the virtual environment.
FROM base AS builder

RUN apk add --update --no-cache \
        build-base \
        cairo-dev \
        git \
        glib-dev \
        gobject-introspection-dev \
        libffi-dev \
        postgresql-dev && \
    pip install --no-cache-dir pipenv && \
    install -d -m 755 -o azafea "$VIRTUAL_ENV"

USER azafea
COPY Pipfile Pipfile.lock ./
RUN python -m venv "$VIRTUAL_ENV" && \
    pipenv requirements --hash > /tmp/requirements.txt && \
    pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt && \
    pip install --no-cache-dir template && \
    rm /tmp/requirements.txt

# Test stage, used by CI: adds the development dependencies needed to
# run the tests, linters and documentation build.
FROM builder AS test

RUN pipenv requirements --dev-only --hash > /tmp/requirements-dev.txt && \
    pip install --no-cache-dir --require-hashes -r /tmp/requirements-dev.txt && \
    rm /tmp/requirements-dev.txt

COPY --chown=azafea:root . .

# Runtime stage (default): only the runtime libraries and the virtual
# environment built above.
FROM base AS runtime

COPY --from=builder /opt/azafea/venv /opt/azafea/venv

USER azafea
COPY --chown=azafea:root . .
