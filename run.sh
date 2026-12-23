#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${MYSQL_BUILD:?Set MYSQL_BUILD to the patched CMake build directory}"
: "${MYSQL_BASELINE:?Set MYSQL_BASELINE to the original mysqld executable}"
for dir in run extra replay independent; do
  if [[ -e "$dir" ]]; then
    echo "Repeat from a fresh copy. Output directory already exists: $dir" >&2
    exit 1
  fi
done
export PYTHONDONTWRITEBYTECODE=1
OUT=run python3 diff.py 96 480
OUT=extra python3 extra.py
OUT=replay python3 replay.py
OUT=independent python3 independent.py
python3 verify.py
