# syntax=docker/dockerfile:1
# One image for the api, worker and migrate containers (system design §6, §12).
# Built for arm64 (EC2 t4g) in CI: docker buildx build --platform linux/arm64 .

FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
# WeasyPrint needs Pango; Noto Sans prints the ₹ sign.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b fonts-noto-core \
 && rm -rf /var/lib/apt/lists/*

FROM base AS build
# The same uv that wrote uv.lock.
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

FROM base AS runtime
RUN useradd --system --uid 10001 --home-dir /app rollsync
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY migrations ./migrations
COPY app ./app
# Fontconfig (WeasyPrint) needs a writable cache as the non-root user.
ENV PATH=/opt/venv/bin:$PATH \
    XDG_CACHE_HOME=/tmp/.cache
USER rollsync
EXPOSE 8000
# Caddy is the only proxy in front of the API, on the same Docker network.
CMD ["uvicorn", "app.main:createApp", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
