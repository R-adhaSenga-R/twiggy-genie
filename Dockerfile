FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.7 /uv /bin/uv

WORKDIR /srv/backend
ENV UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1 PATH="/srv/backend/.venv/bin:$PATH"

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

COPY backend/app ./app
COPY backend/start.sh ./
COPY twiggy_genie_v1 /srv/twiggy_genie_v1
COPY --from=web /web/dist /srv/web/dist

RUN useradd --system app
USER app
CMD ["sh", "start.sh"]
