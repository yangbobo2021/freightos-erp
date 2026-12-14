# SPDX-FileCopyrightText: 2026 yangbobo2021
FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS ui
WORKDIR /site
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS python
WORKDIR /srv/portfold
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

FROM python AS packages
COPY deployment/uv.txt /tmp/uv.txt
RUN python -m pip install --require-hashes --no-cache-dir -r /tmp/uv.txt
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-managed-python --no-cache

FROM python AS service
RUN apt-get update && apt-get install -y --no-install-recommends \
        postgresql-client-17 libgomp1 libstdc++6 ca-certificates tzdata \
        poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-sim \
    && test -x /usr/bin/pdftoppm \
    && tesseract --list-langs | grep -qx 'chi_sim' \
    && test -r /usr/share/tesseract-ocr/5/tessdata/configs/tsv \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 portfold \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /srv/portfold --shell /usr/sbin/nologin portfold \
    && install -d -o 10001 -g 10001 -m 700 .local
ENV PATH="/srv/portfold/.venv/bin:$PATH" PORTFOLD_ENV=production
COPY --from=packages /srv/portfold/.venv ./.venv
COPY --from=ui /site/dist ./web/dist
COPY manage.py ./
COPY portfold ./portfold
COPY ops ./ops
COPY scripts/read_handback.py ./scripts/
COPY deployment/runtime.py ./deployment/
RUN --mount=type=tmpfs,target=/srv/portfold/.local \
    PORTFOLD_ENV=test PORTFOLD_DATABASE_URL=sqlite:///:memory: python manage.py collectstatic --noinput \
    && python -c "from ortools.graph.python import min_cost_flow; import psycopg, PIL, rapidfuzz" \
    && test -f web/dist/index.html && test ! -e ops/tests
ARG REVISION
LABEL org.opencontainers.image.revision=$REVISION \
      org.opencontainers.image.title="Portfold" \
      org.opencontainers.image.source="https://github.com/yangbobo2021/freightos-erp"
USER 10001:10001
EXPOSE 8000
CMD ["python","-m","deployment.runtime","serve"]
