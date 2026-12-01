# Stage 1: build the React frontend into frontend/dist.
FROM node:24.23.0-slim AS frontend

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
RUN npm run build

# Stage 2: the backend, which also serves the built frontend at /.
FROM python:3.12.16-slim

# uv, pinned to the version that wrote uv.lock
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
# Exactly the locked versions, no dev tools, the project installed as a regular package,
# with this image's Python rather than one uv would download.
RUN UV_PYTHON_DOWNLOADS=never uv sync --locked --no-dev --no-editable --no-cache

COPY alembic.ini ./
COPY migrations ./migrations
COPY --from=frontend /app/frontend/dist ./frontend/dist

# The SQLite database lives in a volume owned by the unprivileged user the app runs as.
RUN mkdir /data && chown 10001 /data
VOLUME /data

ENV PATH="/app/.venv/bin:$PATH" \
    DATABASE_URL=sqlite:////data/adrobot.db \
    HOST=0.0.0.0
USER 10001
EXPOSE 8000

# Bring the schema up to date, then replace the shell with the app so it gets the stop signal.
CMD ["sh", "-c", "alembic upgrade head && exec adrobot"]
