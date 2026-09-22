#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"

WATCHER="$ROOT/intelligence/vfa_top10_watcher.py"
CONTROL="$ROOT/vfa_watch"
PRED="$ROOT/vfa_predictions"

test -f "$WATCHER" || {
  echo "ERROR: watcher not found: $WATCHER"
  exit 1
}

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
cp -a "$WATCHER" "$WATCHER.bak.$stamp"
[ ! -e "$PRED" ] || cp -a "$PRED" "$PRED.bak.$stamp"

python - <<'PY'
from pathlib import Path

p = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO/intelligence/vfa_top10_watcher.py")
s = p.read_text(encoding="utf-8")

anchor = """STATE = ROOT / "intelligence" / "v6_1_shadow" / "watch_state.json"
"""

addition = """STATE = ROOT / "intelligence" / "v6_1_shadow" / "watch_state.json"
REPORT_DIR = ROOT / "reports" / "v6_1_live"
LATEST_REPORT = REPORT_DIR / "latest_predictions.txt"
HISTORY_DIR = REPORT_DIR / "history"
"""

if 'LATEST_REPORT = REPORT_DIR / "latest_predictions.txt"' not in s:
    if anchor not in s:
        raise SystemExit("ERROR: watcher constants anchor not found; no patch applied.")
    s = s.replace(anchor, addition, 1)

old = """    completed = subprocess.run(
        [str(RUNNER)],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=sys.stdout,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )

    log(f"./vfa_top10 EXIT CODE: {completed.returncode}")
    log("=" * 88)
    return int(completed.returncode)
"""

new = """    completed = subprocess.run(
        [str(RUNNER)],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )

    output = completed.stdout or ""
    if output:
        print(output, end="" if output.endswith("\\n") else "\\n", flush=True)

    if completed.returncode == 0 and "FREEZE STATUS     : WRITTEN" in output:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)

        header = (
            "VIRTUAL_FOOTBALL_AUTO — LATEST PROSPECTIVE PREDICTIONS\\n"
            f"Watcher processed : {utc_now()}\\n"
            f"Prematch file     : {path.name}\\n"
            f"Prematch SHA256   : {digest}\\n"
            + "=" * 128 + "\\n"
        )

        report = header + output

        tmp = LATEST_REPORT.with_suffix(".tmp")
        tmp.write_text(report, encoding="utf-8")
        os.replace(tmp, LATEST_REPORT)

        history = HISTORY_DIR / f"{path.stem}.txt"
        if not history.exists():
            history.write_text(report, encoding="utf-8")

        log(f"PREDICTION REPORT: {LATEST_REPORT}")
        log(f"PREDICTION HISTORY: {history}")
    else:
        log("PREDICTION REPORT: NOT UPDATED — no new prospective freeze written")

    log(f"./vfa_top10 EXIT CODE: {completed.returncode}")
    log("=" * 88)
    return int(completed.returncode)
"""

if old in s:
    s = s.replace(old, new, 1)
elif "PREDICTION REPORT: NOT UPDATED" not in s:
    raise SystemExit("ERROR: watcher subprocess block not found; no patch applied.")

p.write_text(s, encoding="utf-8")
PY

python -m py_compile "$WATCHER"

cat > "$PRED" <<'SH'
#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
LATEST="$ROOT/reports/v6_1_live/latest_predictions.txt"
HISTORY="$ROOT/reports/v6_1_live/history"

show_latest() {
  if [ ! -f "$LATEST" ]; then
    echo "No prospective prediction report has been written yet."
    echo "Waiting for the next successful automatic freeze."
    return 0
  fi
  cat "$LATEST"
}

case "${1:-show}" in
  show)
    show_latest
    ;;
  follow)
    while true; do
      clear || true
      echo "VFA LIVE PREDICTIONS — auto-refresh every 2 seconds"
      echo "Press Ctrl+C to leave this view."
      echo
      show_latest
      sleep 2
    done
    ;;
  history)
    if [ ! -d "$HISTORY" ]; then
      echo "No prediction history yet."
      exit 0
    fi
    ls -1t "$HISTORY"/*.txt 2>/dev/null || echo "No prediction history yet."
    ;;
  *)
    echo "Usage: ./vfa_predictions {show|follow|history}"
    exit 2
    ;;
esac
SH

chmod +x "$PRED"

echo "============================================================"
echo "VFA LIVE PREDICTION DISPLAY INSTALLED"
echo "============================================================"
echo "Latest report : reports/v6_1_live/latest_predictions.txt"
echo "Command       : ./vfa_predictions"
echo "Live screen   : ./vfa_predictions follow"
echo "History       : ./vfa_predictions history"
echo
echo "Restarting watcher to load the display patch..."
"$CONTROL" restart
echo
"$CONTROL" status
echo
echo "NOTE: latest_predictions.txt updates ONLY after a legitimate"
echo "pre-kickoff FREEZE STATUS: WRITTEN."
