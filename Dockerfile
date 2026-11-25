FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    ANONYMIZED_TELEMETRY=False \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src/ src/
COPY sample_data/ sample_data/
COPY README.md LICENSE ./
RUN uv sync --frozen --no-dev

RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/data /app/exports \
    && chown -R app:app /app/data /app/exports
USER app

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["pipeline", "serve", "--host", "0.0.0.0", "--port", "8000"]
