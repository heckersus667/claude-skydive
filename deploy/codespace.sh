#!/usr/bin/env bash
# Runs the hub in a GitHub Codespace, to try it out. In the terminal of the codespace:
#   bash deploy/codespace.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -z "${SKYDIVE_PASSWORD:-}" ]; then
  read -rsp "Choose an owner password (at least 12 characters): " SKYDIVE_PASSWORD
  echo
  export SKYDIVE_PASSWORD
fi

python3 -m venv ~/.skydive-venv
~/.skydive-venv/bin/pip install --quiet ".[hub]"
~/.skydive-venv/bin/playwright install --with-deps --only-shell chromium

if [ -n "${CODESPACE_NAME:-}" ]; then
  echo "Your hub: https://$CODESPACE_NAME-7860.$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
  echo "Open the tab Ports, hold the line with 7860, and choose Port Visibility, Public. Claude can not reach it before that."
fi
exec ~/.skydive-venv/bin/python -m skydive.hub --start-browser
