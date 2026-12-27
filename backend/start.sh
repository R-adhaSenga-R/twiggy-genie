#!/bin/sh
# Load the dataset (safe to repeat), then start one server process.
set -e
python -m app.seed
# Trust the host's proxy for https and, unless CLIENT_IP_HEADER is set, for the caller's address.
# Some hosts let a caller add false entries to X-Forwarded-For. There, set CLIENT_IP_HEADER.
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" \
  --proxy-headers --forwarded-allow-ips='*' --timeout-graceful-shutdown 20
