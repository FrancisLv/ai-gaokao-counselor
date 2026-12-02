#!/bin/zsh
set -euo pipefail

script_dir=$(cd "$(dirname "$0")" && pwd)

if [[ -z "${ADMIN_TOTP_ENCRYPTION_KEY:-}" ]]; then
  ADMIN_TOTP_ENCRYPTION_KEY="$(
    security find-generic-password \
      -a francis \
      -s ai-gaokao-counselor-admin-totp \
      -w
  )"
  export ADMIN_TOTP_ENCRYPTION_KEY
fi

exec "$script_dir/../bin/gateway"
