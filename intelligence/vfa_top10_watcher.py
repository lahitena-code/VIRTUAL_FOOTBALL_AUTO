#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
WATCH_DIR = ROOT / "raw_data" / "prematch_har"
RUNNER = ROOT / "vfa_top10"
CONSENSUS_RUNNER = ROOT / "intelligence" / "vfa_consensus_stage.py"
STATE = ROOT / "intelligence" / "v6_1_shadow" / "watch_state.json"
REPORT_DIR = ROOT / "reports" / "v6_1_live"
LATEST_REPORT = REPORT_DIR / "latest_predictions.txt"
HISTORY_DIR = REPORT_DIR / "history"

POLL_SECONDS = 0.10
PARSE_RETRY_SECONDS = 0.05
PARSE_RETRIES = 100

EXPECTED_PROJECT = "VIRTUAL_FOOTBALL_AUTO"
EXPECTED_COLLECTOR = "SPORTYBET_PREMATCH_BROWSER_V1"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def log(msg: str) -> None:
    print(f"[{utc_now()}] {msg}", flush=True)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_state() -> dict:
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as exc:
        log(f"STATE WARNING: could not read {STATE.name}: {exc}")
        return {}


def save_state(data: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, STATE)


def newest_prematch() -> Path | None:
    files = list(WATCH_DIR.glob("VFA_prematch_api_*.json"))
    if not files:
        return None
    return max(files, key=lambda p: (p.stat().st_mtime_ns, p.name))


def load_complete_json(path: Path) -> dict | None:
    last_size = -1
    stable_count = 0

    for _ in range(PARSE_RETRIES):
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            return None

        if size > 0 and size == last_size:
            stable_count += 1
        else:
            stable_count = 0
        last_size = size

        if stable_count >= 1:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (json.JSONDecodeError, OSError, UnicodeDecodeError):
                pass

        time.sleep(PARSE_RETRY_SECONDS)

    return None


def earliest_kickoff(payload: dict) -> str | None:
    events = payload.get("canonicalEvents") or []
    values = []
    for item in events:
        if not isinstance(item, dict):
            continue
        raw = item.get("estimateStartTime")
        if raw is None:
            event = item.get("event")
            if isinstance(event, dict):
                raw = event.get("estimateStartTime")
        try:
            ms = int(raw)
        except (TypeError, ValueError):
            continue
        values.append(ms)

    if not values:
        return None

    return datetime.fromtimestamp(
        min(values) / 1000,
        tz=timezone.utc,
    ).isoformat().replace("+00:00", "Z")


def process(path: Path, payload: dict, digest: str) -> int:
    project = payload.get("project")
    collector = payload.get("collectorVersion")
    captured = payload.get("capturedAtUTC")
    canonical = payload.get("canonicalPrematchCount")
    first = earliest_kickoff(payload)

    log("=" * 88)
    log(f"NEW PREMATCH FILE: {path.name}")
    log(f"SHA256           : {digest}")
    log(f"SOURCE CAPTURE   : {captured}")
    log(f"FIRST KICKOFF    : {first}")
    log(f"CANONICAL EVENTS : {canonical}")

    if project != EXPECTED_PROJECT:
        log(f"REFUSED: project={project!r}")
        return 20

    if collector != EXPECTED_COLLECTOR:
        log(f"REFUSED: collectorVersion={collector!r}")
        return 21

    try:
        count = int(canonical)
    except (TypeError, ValueError):
        count = 0

    if count <= 0:
        log("REFUSED: no canonical prematch events")
        return 22

    log("ACTION: launching ./vfa_top10 immediately")

    completed = subprocess.run(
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
        print(output, end="" if output.endswith("\n") else "\n", flush=True)

    if completed.returncode == 0 and "FREEZE STATUS     : WRITTEN" in output:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)

        header = (
            "VIRTUAL_FOOTBALL_AUTO — LATEST PROSPECTIVE PREDICTIONS\n"
            f"Watcher processed : {utc_now()}\n"
            f"Prematch file     : {path.name}\n"
            f"Prematch SHA256   : {digest}\n"
            + "=" * 128 + "\n"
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

        # Fail-independent consensus challenger stage.
        # The source-first Top10 freeze above remains valid even if this stage fails.
        log("CONSENSUS ACTION: launching safe prematch import + shadow consensus")
        consensus = subprocess.run(
            [
                sys.executable,
                str(CONSENSUS_RUNNER),
                "--source-file",
                path.name,
            ],
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )

        consensus_output = consensus.stdout or ""
        if consensus_output:
            print(
                consensus_output,
                end="" if consensus_output.endswith("\n") else "\n",
                flush=True,
            )

        if consensus.returncode == 0:
            log("CONSENSUS STAGE: PASS")
        else:
            log(
                f"CONSENSUS STAGE: FAILED exit={consensus.returncode}; "
                "existing Top10 freeze/report remains valid"
            )
    else:
        log("PREDICTION REPORT: NOT UPDATED — no new prospective freeze written")

    log(f"./vfa_top10 EXIT CODE: {completed.returncode}")
    log("=" * 88)
    return int(completed.returncode)


def main() -> int:
    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    STATE.parent.mkdir(parents=True, exist_ok=True)

    state = load_state()
    last_name = state.get("filename")
    last_sha = state.get("sha256")

    log("VFA TOP10 WATCHER STARTED")
    log(f"WATCHING: {WATCH_DIR}")
    log(f"POLL INTERVAL: {POLL_SECONDS:.2f}s")
    log("MODE: source-file trigger -> existing ./vfa_top10")
    log("MAIN DB WRITES BY WATCHER: 0")
    log("CTRL-C only stops foreground mode; nohup mode uses ./vfa_watch stop")

    while True:
        try:
            path = newest_prematch()

            if path is None:
                time.sleep(POLL_SECONDS)
                continue

            payload = load_complete_json(path)
            if payload is None:
                log(f"WAITING: file not yet complete/parseable: {path.name}")
                time.sleep(POLL_SECONDS)
                continue

            digest = sha256(path)

            if path.name == last_name and digest == last_sha:
                time.sleep(POLL_SECONDS)
                continue

            rc = process(path, payload, digest)

            state = {
                "filename": path.name,
                "sha256": digest,
                "processedAtUTC": utc_now(),
                "runnerExitCode": rc,
                "sourceCapturedAtUTC": payload.get("capturedAtUTC"),
                "earliestKickoffUTC": earliest_kickoff(payload),
            }
            save_state(state)

            last_name = path.name
            last_sha = digest

            time.sleep(POLL_SECONDS)

        except KeyboardInterrupt:
            log("WATCHER STOPPED")
            return 0
        except Exception as exc:
            log(f"WATCHER ERROR: {type(exc).__name__}: {exc}")
            time.sleep(0.5)


if __name__ == "__main__":
    raise SystemExit(main())
