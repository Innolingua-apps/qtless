#!/bin/bash
# Lint (ruff), then the test suite twice: forced CPU, then auto (GPU when CuPy works).
# --quick skips tests marked slow; --slow runs only those (the exactness validation suite).
# Last line is a one-line summary; exit status is non-zero if either pass fails.
set -uo pipefail
PY="${PYTHON:-.venv/bin/python}"
cd "$(dirname "$0")/.."
sel=()
case "${1:-}" in
  --quick) sel=(-m "not slow") ;;
  --slow) sel=(-m slow) ;;
  "") ;;
  *) echo "usage: $0 [--quick|--slow]" >&2; exit 2 ;;
esac
summ=""
rc=0
# lint first, when ruff is installed (pip install -e .[dev]); a lint failure fails the check
if "$PY" -m ruff --version >/dev/null 2>&1; then
  if "$PY" -m ruff check -q .; then summ="lint ok"; else summ="lint FAILED"; rc=1; fi
else
  summ="lint skipped (no ruff)"
fi
for dev in cpu auto; do
  label=$dev; [ "$dev" = auto ] && label=gpu
  used=$(QTLESS_DEVICE=$dev "$PY" -c "from qtless.device import get_device; d=get_device('auto'); print(d.name)")
  echo "== pass $label: QTLESS_DEVICE=$dev, device: $used"
  out=$(QTLESS_DEVICE=$dev "$PY" -m pytest -q -p no:cacheprovider "${sel[@]}" tests 2>&1)
  r=$?
  echo "$out"
  [ $r -ne 0 ] && rc=1
  res=$(echo "$out" | tail -n 1 | sed -E 's/ in [0-9.]+s.*//; s/^=+ *//')
  summ="$summ${summ:+, }$label [$used] $res"
done
echo "check: $summ"
exit $rc
