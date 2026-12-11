FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv

WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml uv.lock README.md LICENSE config.yaml ./
COPY src/ src/
RUN uv sync --locked --no-dev --no-editable --no-cache

RUN groupadd --gid 1000 app \
    && useradd --uid 1000 --gid app --create-home --no-log-init app \
    && install -d -m 1777 /app/data
USER app

ENTRYPOINT ["cvm-funds"]
