# One image for web, worker and beat, in every environment.
#   docker build -t pap-backend .                      # production (no dev tools)
#   docker build --build-arg INSTALL_DEV=true ...      # dev / CI (pytest, ruff, mypy)

FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /usr/local/bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=config.settings.prod

WORKDIR /app

ARG INSTALL_DEV=false
COPY pyproject.toml uv.lock ./
RUN if [ "$INSTALL_DEV" = "true" ]; then uv sync --frozen; else uv sync --frozen --no-dev; fi

COPY config ./config
COPY pap ./pap
COPY manage.py ./

RUN useradd --system --uid 10001 --home-dir /app pap \
    && install -d -o pap -g pap -m 700 /var/cache/pap
USER pap

EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "90", "--access-logfile", "-"]
