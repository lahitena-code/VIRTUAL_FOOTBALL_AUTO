#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
CONSENSUS_DIR = ROOT / "reports" / "consensus_live" / "history"
VALUE_CTL = ROOT / "vfa_value"
FREEZE_DIR = ROOT / "intelligence" / "value_shadow" / "freezes"
STATE_FILE = ROOT / "intelligence" / "value_shadow" / "vfa_value_watch_state.json"

POLL_SECONDS = 0.10
RETRY_SECONDS = 5.0
COMMAND_TIMEOUT = 15

running = True
stable = {}
last_attempt = {}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def log(msg: str) -> None:
    print(f"[{utc_now()}] {msg}", flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_state() -> dict:
    if not STATE_FILE.exists():
        return {"processed": {}}
    try:
        d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return {"processed": {}}
        if not isinstance(d.get("processed"), dict):
            d["processed"] = {}
        return d
    except Exception:
        return {"processed": {}}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def stop_handler(signum, frame) -> None:
    global running
    running = False
    log(f"VALUE WATCHER STOP SIGNAL: {signum}")


def parse_identity(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    sm = re.search(r"^Source file\s*:\s*(\S+)\s*$", text, flags=re.MULTILINE)
    hm = re.search(r"^Source SHA256\s*:\s*([0-9a-fA-F]{64})\s*$", text, flags=re.MULTILINE)
    if not sm or not hm:
        raise RuntimeError("consensus report identity not complete yet")
    return sm.group(1), hm.group(1).lower()


def run_freeze(source_file: str) -> tuple[int, str]:
    try:
        p = subprocess.run(
            [str(VALUE_CTL), "freeze", source_file],
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=COMMAND_TIMEOUT,
            check=False,
        )
        return int(p.returncode), p.stdout or ""
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
        return 124, out + "\nTIMEOUT"
    except Exception as exc:
        return 125, f"{type(exc).__name__}: {exc}"


def freeze_path_for_source(source_file: str) -> Path:
    return FREEZE_DIR / (Path(source_file).stem + ".json")


def main() -> int:
    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)

    state = load_state()
    processed = state["processed"]

    log("=" * 92)
    log("VFA VALUE FREEZE WATCHER STARTED")
    log(f"CONSENSUS DIR: {CONSENSUS_DIR}")
    log(f"POLL INTERVAL: {POLL_SECONDS:.2f}s")
    log("ACTION: exact-source ./vfa_value freeze <source>")
    log("MAIN DB WRITES BY VALUE WATCHER: 0")
    log("AUTOMATIC STAKING: DISABLED")
    log("LATE/RETRO FREEZE: REFUSED BY VALUE ENGINE")
    log("=" * 92)

    while running:
        reports = sorted(
            CONSENSUS_DIR.glob("VFA_prematch_api_*.txt"),
            key=lambda p: (p.stat().st_mtime_ns, p.name),
        )
        now_mono = time.monotonic()

        for path in reports:
            try:
                stat = path.stat()
                sig = (stat.st_size, stat.st_mtime_ns)
            except FileNotFoundError:
                continue

            prior_sig = stable.get(path.name)
            stable[path.name] = sig
            if prior_sig != sig:
                continue

            try:
                report_sha = sha256_file(path)
                source_file, source_sha = parse_identity(path)
            except Exception:
                continue

            done = processed.get(path.name)
            if isinstance(done, dict) and done.get("reportSha256") == report_sha:
                continue

            fp = freeze_path_for_source(source_file)
            if fp.exists():
                try:
                    frozen = json.loads(fp.read_text(encoding="utf-8"))
                except Exception:
                    frozen = {}
                if (
                    frozen.get("sourceFile") == source_file
                    and frozen.get("sourceSha256") == source_sha
                ):
                    processed[path.name] = {
                        "reportSha256": report_sha,
                        "sourceFile": source_file,
                        "sourceSha256": source_sha,
                        "outcome": "EXISTING_FREEZE",
                        "processedAtUTC": utc_now(),
                    }
                    save_state(state)
                    log(f"ALREADY FROZEN: {source_file}")
                    continue

            last = last_attempt.get(path.name, 0.0)
            if now_mono - last < RETRY_SECONDS:
                continue
            last_attempt[path.name] = now_mono

            log("-" * 92)
            log(f"NEW CONSENSUS REPORT: {path.name}")
            log(f"SOURCE FILE         : {source_file}")
            log(f"SOURCE SHA256       : {source_sha}")
            log("ACTION              : launching exact-source value freeze")

            rc, out = run_freeze(source_file)
            compact = " | ".join(line.strip() for line in out.splitlines() if line.strip())
            if compact:
                log(f"VALUE FREEZE OUTPUT : {compact}")
            log(f"VALUE FREEZE EXIT   : {rc}")

            written = rc == 0 and (
                "FREEZE STATUS     : WRITTEN" in out
                or "STATUS: IMMUTABLE_EXISTING_FREEZE" in out
            )
            late = (
                "REFUSED — FIRST KICKOFF ALREADY PASSED" in out
                or "REFUSED - FIRST KICKOFF ALREADY PASSED" in out
            )

            if written:
                outcome = "WRITTEN" if "FREEZE STATUS     : WRITTEN" in out else "EXISTING_FREEZE"
                processed[path.name] = {
                    "reportSha256": report_sha,
                    "sourceFile": source_file,
                    "sourceSha256": source_sha,
                    "outcome": outcome,
                    "processedAtUTC": utc_now(),
                }
                save_state(state)
                log(f"VALUE WATCH RESULT  : {outcome}")
            elif late:
                processed[path.name] = {
                    "reportSha256": report_sha,
                    "sourceFile": source_file,
                    "sourceSha256": source_sha,
                    "outcome": "LATE_REFUSED",
                    "processedAtUTC": utc_now(),
                }
                save_state(state)
                log("VALUE WATCH RESULT  : LATE_REFUSED — no retro-freeze")
            else:
                log("VALUE WATCH RESULT  : RETRY LATER — no state marked complete")

        slept = 0.0
        while running and slept < POLL_SECONDS:
            step = min(0.05, POLL_SECONDS - slept)
            time.sleep(step)
            slept += step

    log("VFA VALUE FREEZE WATCHER EXITING")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
