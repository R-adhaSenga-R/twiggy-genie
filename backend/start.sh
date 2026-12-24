#!/bin/sh
# Load the dataset (safe to repeat), then start one server process.
set -e
python -m app.seed
# The host's proxy sets the client address, which the rate limits use.
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" \
  --proxy-headers --forwarded-allow-ips='*'
