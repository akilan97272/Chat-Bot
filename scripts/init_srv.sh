#!/usr/bin/env bash
# Fresh install: sudo scripts/init_srv.sh
set -euo pipefail
SRV=${SRV:-/srv}
mkdir -p "$SRV/jarvis/data/backups" "$SRV/jarvis/logs" "$SRV/ollama/models"
chown -R 10001:10001 "$SRV/jarvis/data" "$SRV/jarvis/logs"
echo "Ready under $SRV"
