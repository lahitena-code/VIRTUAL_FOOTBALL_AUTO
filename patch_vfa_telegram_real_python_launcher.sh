#!/usr/bin/env bash
set -euo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
CTL="$ROOT/vfa_telegram_watch"
TS="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP="$ROOT/intelligence/backups/vfa_telegram_watch_before_real_python_$TS"

cd "$ROOT"

echo "===== VFA TELEGRAM REAL-PYTHON LAUNCHER PATCH ====="

[[ -f "$CTL" ]] || { echo "ERROR: missing $CTL"; exit 1; }
cp -a "$CTL" "$BACKUP"
echo "BACKUP: $BACKUP"

python - <<'PY'
from pathlib import Path

p = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO/vfa_telegram_watch")
s = p.read_text(encoding="utf-8")

anchor = 'cd "$ROOT"\nmkdir -p "$ROOT/logs" "$ROOT/intelligence/notifications"\n'
replacement = 'cd "$ROOT"\nmkdir -p "$ROOT/logs" "$ROOT/intelligence/notifications"\n\nPYTHON_BIN="$(python -c \'import sys; print(sys.executable)\')"\n[[ -x "$PYTHON_BIN" ]] || { echo "ERROR: real Python executable not found"; exit 1; }\n'

if 'PYTHON_BIN="$(python -c' not in s:
    if anchor not in s:
        raise SystemExit("PATCH REFUSED: wrapper anchor not found")
    s = s.replace(anchor, replacement, 1)

pairs = [
    ('nohup python -u "$PY"', 'nohup "$PYTHON_BIN" -u "$PY"'),
    ('foreground) exec python -u "$PY" ;;', 'foreground) exec "$PYTHON_BIN" -u "$PY" ;;'),
    ('test) exec python "$PY" --test ;;', 'test) exec "$PYTHON_BIN" "$PY" --test ;;'),
    ('preview-latest) exec python "$PY" --send-latest-preview ;;',
     'preview-latest) exec "$PYTHON_BIN" "$PY" --send-latest-preview ;;'),
]

for old, new in pairs:
    if new in s:
        continue
    if old not in s:
        raise SystemExit(f"PATCH REFUSED: expected launcher line not found: {old}")
    s = s.replace(old, new, 1)

p.write_text(s, encoding="utf-8")
PY

chmod 700 "$CTL"

echo
echo "===== PATCH AUDIT ====="
grep -nE 'PYTHON_BIN|nohup .*PY|foreground\)|test\)|preview-latest\)' "$CTL"

echo
echo "PATCH STATUS: PASS"
echo "SUPERVISOR STATUS: intentionally still stopped"
echo "NEXT COMMAND: ./vfa_telegram_watch start"
