#!/bin/bash
# Pack the project for Kaggle: code + config + the 25 clients. NEVER the .env key or old outputs.
set -euo pipefail
cd "$(dirname "$0")/.."
out=kaggle/onboarding_agent_bundle.zip
rm -f "$out"
zip -qr "$out" pyproject.toml uv.lock .python-version config.yaml config src tests data/clients \
    -x '*/__pycache__/*' '*.pyc' '.env' '*/.env'
# outputs from a previous Kaggle run, so --resume can skip finished clients (optional)
if [ -d outputs ]; then zip -qr "$out" outputs -x 'outputs/.ai_cache/*' 'outputs/archive/*' 'outputs/onboard/*' '*.db' '*/__pycache__/*'; fi
if unzip -l "$out" | grep -q '\.env$'; then echo "ERROR: .env got into the bundle"; rm "$out"; exit 1; fi
echo "Created $out ($(du -h "$out" | cut -f1)) - no .env inside"
