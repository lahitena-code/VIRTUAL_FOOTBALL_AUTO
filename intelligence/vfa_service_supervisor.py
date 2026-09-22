#!/usr/bin/env python3
from __future__ import annotations

import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
BRIDGE = ROOT / "vfa_bridge"
WATCH = ROOT / "vfa_watch"
VALUE_WATCH = ROOT / "vfa_value_watch"
TELEGRAM_WATCH = ROOT / "vfa_telegram_watch"

CHECK_SECONDS = 10
COMMAND_TIMEOUT = 8
running = True


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def log(message: str) -> None:
    print(f"[{utc_now()}] {message}", flush=True)


def stop_handler(signum, frame) -> None:
    global running
    running = False
    log(f"SUPERVISOR STOP SIGNAL: {signum}")


def run_cmd(*args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(
            list(args),
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=COMMAND_TIMEOUT,
            check=False,
        )
        return int(p.returncode), (p.stdout or "").strip()
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"
    except Exception as exc:
        return 125, f"{type(exc).__name__}: {exc}"


def bridge_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(BRIDGE), "health")
    compact = " ".join(out.split())
    ok = (
        rc == 0
        and '"ok":true' in compact.replace(" ", "").lower()
        and "VFA_BRIDGE_RECEIVER_V1" in out
    )
    return ok, out


def watcher_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(WATCH), "status")
    return rc == 0 and "VFA WATCHER: RUNNING" in out, out


def value_watcher_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(VALUE_WATCH), "status")
    return rc == 0 and "VFA VALUE WATCHER: RUNNING" in out, out


def telegram_watcher_healthy() -> tuple[bool, str]:
    rc, out = run_cmd(str(TELEGRAM_WATCH), "status")
    return rc == 0 and "VFA TELEGRAM WATCHER: RUNNING" in out, out


def recover(label: str, ctl: Path, health_fn) -> bool:
    log(f"{label} UNHEALTHY — attempting safe start")
    rc, out = run_cmd(str(ctl), "start")
    if out:
        log(f"{label} START OUTPUT: {' | '.join(out.splitlines())}")
    time.sleep(1)
    ok, detail = health_fn()
    if ok:
        log(f"{label} RECOVERY: PASS")
        return True
    log(f"{label} RECOVERY: FAIL rc={rc} detail={' | '.join(detail.splitlines())}")
    return False


def main() -> int:
    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)

    log("=" * 92)
    log("VFA SERVICE SUPERVISOR V3 STARTED")
    log(f"ROOT: {ROOT}")
    log(f"CHECK INTERVAL: {CHECK_SECONDS}s")
    log("GUARDS: bridge + prematch watcher + value-freeze watcher + telegram round notifier")
    log("MAIN DB WRITES: 0")
    log("PREDICTION/MODEL/POLICY WRITES BY SUPERVISOR: 0")
    log("=" * 92)

    last = {"BRIDGE": None, "WATCHER": None, "VALUE WATCHER": None, "TELEGRAM WATCHER": None}

    while running:
        checks = [
            ("BRIDGE", BRIDGE, bridge_healthy),
            ("WATCHER", WATCH, watcher_healthy),
            ("VALUE WATCHER", VALUE_WATCH, value_watcher_healthy),
            ("TELEGRAM WATCHER", TELEGRAM_WATCH, telegram_watcher_healthy),
        ]

        states = []
        for label, ctl, fn in checks:
            ok, detail = fn()
            states.append((label, ctl, fn, ok, detail))
            if last[label] is None or ok != last[label]:
                log(f"{label} STATE: {'HEALTHY' if ok else 'UNHEALTHY'}")
                if not ok and detail:
                    log(f"{label} DETAIL: {' | '.join(detail.splitlines())}")
            last[label] = ok

        for label, ctl, fn, ok, detail in states:
            if not ok:
                last[label] = recover(label, ctl, fn)

        slept = 0
        while running and slept < CHECK_SECONDS:
            time.sleep(1)
            slept += 1

    log("VFA SERVICE SUPERVISOR EXITING")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
