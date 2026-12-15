#!/usr/bin/env bash
set -euo pipefail
exec python3 /workspace/scripts/container_eval.py "$@"
