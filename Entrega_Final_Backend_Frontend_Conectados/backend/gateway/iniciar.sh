#!/bin/sh
set -eu
VAULT_TOKEN="$(cat /run/gateway-secret/token)"
export VAULT_TOKEN
exec uvicorn gateway:app --app-dir gateway --host 0.0.0.0
