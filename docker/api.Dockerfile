# One image runs the API, the worker, the scheduler and the migrations.
# docker-compose.yml chooses which command each container runs.
FROM python:3.13-slim

# uv installs the exact library versions written in uv.lock.
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/srv/.venv/bin:$PATH"

WORKDIR /srv

# Copy only the dependency files first. Docker then reuses this slow layer
# when the application code changes but the libraries do not.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY alembic.ini ./
COPY migrations ./migrations
COPY scripts ./scripts
COPY app ./app

# Run as an ordinary user, so a bug in the app does not have root access.
RUN useradd --create-home seatlock
USER seatlock

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
