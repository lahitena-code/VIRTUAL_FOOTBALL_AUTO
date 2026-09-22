#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"

PORT="${VFA_BRIDGE_PORT:-8765}"
SERVER="$ROOT/intelligence/vfa_bridge_receiver.py"
CONTROL="$ROOT/vfa_bridge"
TOKEN_FILE="$ROOT/.vfa_bridge_token"

mkdir -p "$ROOT/intelligence" "$ROOT/logs" "$ROOT/raw_data/prematch_har" "$ROOT/raw_data/results"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
for f in "$SERVER" "$CONTROL"; do
  [ ! -e "$f" ] || cp -a "$f" "$f.bak.$stamp"
done

if [ ! -f "$TOKEN_FILE" ]; then
  python - <<'PY' > "$TOKEN_FILE"
import secrets
print(secrets.token_urlsafe(32))
PY
  chmod 600 "$TOKEN_FILE"
fi

cat > "$SERVER" <<'PY'
#!/usr/bin/env python3
from __future__ import annotations
import argparse, hashlib, json, os, tempfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path("/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO")
PREMATCH_DIR = ROOT / "raw_data" / "prematch_har"
RESULTS_DIR = ROOT / "raw_data" / "results"
TOKEN_FILE = ROOT / ".vfa_bridge_token"

PROJECT = "VIRTUAL_FOOTBALL_AUTO"
PREMATCH_COLLECTOR = "SPORTYBET_PREMATCH_BROWSER_V1"
PREMATCH_SOURCE = "SPORTYBET_BROWSER_PCUPCOMINGEVENTS"
RESULT_SOURCE = "SPORTYBET_EVENT_RESULT_LIST_BROWSER"
TOP_LEAGUES = {"England", "Spain", "Italy", "Germany", "France"}
MAX_BODY = 25 * 1024 * 1024

def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00","Z")

def parse_utc(v):
    if not isinstance(v,str) or not v: raise ValueError("missing UTC timestamp")
    s=v[:-1]+"+00:00" if v.endswith("Z") else v
    d=datetime.fromisoformat(s)
    if d.tzinfo is None: raise ValueError("timestamp must be timezone-aware")
    return d.astimezone(timezone.utc)

def safe_ts(v):
    d=parse_utc(v); ms=d.microsecond//1000
    return d.strftime("%Y-%m-%dT%H-%M-%S-")+f"{ms:03d}Z"

def sha(b): return hashlib.sha256(b).hexdigest()

def atomic_write(path, body):
    path.parent.mkdir(parents=True,exist_ok=True)
    digest=sha(body)
    if path.exists():
        old=path.read_bytes()
        if sha(old)==digest: return digest,False
        raise ValueError(f"filename conflict: {path.name}")
    fd,tmp=tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=str(path.parent))
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(body); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):
            try: os.unlink(tmp)
            except OSError: pass
    return digest,True

def validate_prematch(p):
    if p.get("project")!=PROJECT: raise ValueError("project identity mismatch")
    if p.get("collectorVersion")!=PREMATCH_COLLECTOR: raise ValueError("collectorVersion mismatch")
    if p.get("source")!=PREMATCH_SOURCE: raise ValueError("source mismatch")
    captured=parse_utc(p.get("capturedAtUTC"))
    events=p.get("canonicalEvents")
    if not isinstance(events,list): raise ValueError("canonicalEvents missing")
    if int(p.get("canonicalPrematchCount",-1))!=len(events): raise ValueError("canonical count mismatch")
    if len(events)<10: raise ValueError("fewer than 10 canonical events")
    seen=set(); kicks=[]
    for i,item in enumerate(events):
        if not isinstance(item,dict) or not isinstance(item.get("event"),dict):
            raise ValueError(f"bad canonical event {i}")
        e=item["event"]
        eid=str(item.get("eventId") or ""); gid=str(item.get("gameId") or "")
        if not eid or eid!=str(e.get("eventId") or ""): raise ValueError(f"eventId mismatch {i}")
        if not gid or gid!=str(e.get("gameId") or ""): raise ValueError(f"gameId mismatch {i}")
        if eid in seen: raise ValueError(f"duplicate eventId {eid}")
        seen.add(eid)
        sport=e.get("sport") or {}; cat=sport.get("category") or {}
        if sport.get("name")!="vFootball" or cat.get("name") not in TOP_LEAGUES:
            raise ValueError(f"unexpected league/sport {i}")
        k=int(item.get("estimateStartTime",e.get("estimateStartTime")))
        kicks.append(k)
    captured_ms=int(captured.timestamp()*1000)
    if min(kicks)<=captured_ms: raise ValueError("earliest kickoff is not future")
    return {
        "count":len(events),
        "earliestKickoffUTC":datetime.fromtimestamp(min(kicks)/1000,tz=timezone.utc).isoformat().replace("+00:00","Z"),
        "latestKickoffUTC":datetime.fromtimestamp(max(kicks)/1000,tz=timezone.utc).isoformat().replace("+00:00","Z"),
    }

def validate_results(p):
    if p.get("project")!=PROJECT: raise ValueError("project identity mismatch")
    if p.get("source")!=RESULT_SOURCE: raise ValueError("result source mismatch")
    parse_utc(p.get("capturedAtUTC"))
    targets=p.get("targets"); rec=p.get("recovered"); missing=p.get("missing"); errors=p.get("errors")
    if not all(isinstance(x,list) for x in (targets,rec,missing,errors)): raise ValueError("result lists missing")
    if int(p.get("targetCount",-1))!=len(targets): raise ValueError("targetCount mismatch")
    if int(p.get("recoveredCount",-1))!=len(rec): raise ValueError("recoveredCount mismatch")
    if int(p.get("missingCount",-1))!=len(missing): raise ValueError("missingCount mismatch")
    if int(p.get("errorCount",-1))!=len(errors): raise ValueError("errorCount mismatch")
    tids=set()
    for t in targets:
        eid=str(t.get("eventId") or ""); gid=str(t.get("gameId") or "")
        if not eid or not gid: raise ValueError("target identity missing")
        tids.add(eid)
    for row in rec:
        t=row.get("target") or {}; e=row.get("exactEvent") or {}
        eid=str(t.get("eventId") or "")
        if eid not in tids or str(e.get("eventId") or "")!=eid: raise ValueError("recovered identity mismatch")
        if int(e.get("status",-1))!=3: raise ValueError("recovered status is not 3")
        if str(e.get("matchStatus") or "").strip().lower() not in {"end","ended"}:
            raise ValueError("recovered matchStatus is not End/Ended")
    return {"targets":len(targets),"recovered":len(rec),"missing":len(missing),"errors":len(errors)}

class H(BaseHTTPRequestHandler):
    server_version="VFA-Bridge/1.0"
    def log_message(self,fmt,*args):
        print(f"[{now()}] {self.address_string()} {fmt%args}",flush=True)
    def cors(self):
        self.send_header("Access-Control-Allow-Origin","https://www.sportybet.com")
        self.send_header("Access-Control-Allow-Methods","GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers","Content-Type,X-VFA-Token")
        self.send_header("Access-Control-Max-Age","600")
    def out(self,status,obj):
        b=json.dumps(obj,separators=(",",":")).encode()
        self.send_response(status); self.cors()
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_OPTIONS(self):
        self.send_response(204); self.cors(); self.send_header("Content-Length","0"); self.end_headers()
    def do_GET(self):
        if urlparse(self.path).path=="/health":
            self.out(200,{"ok":True,"project":PROJECT,"service":"VFA_BRIDGE_RECEIVER_V1","serverTimeUTC":now()})
        else: self.out(404,{"ok":False,"error":"not found"})
    def auth(self):
        return self.headers.get("X-VFA-Token","")==TOKEN_FILE.read_text().strip()
    def do_POST(self):
        if not self.auth(): return self.out(401,{"ok":False,"error":"unauthorized"})
        try: n=int(self.headers.get("Content-Length","0"))
        except: return self.out(400,{"ok":False,"error":"bad content length"})
        if n<=0 or n>MAX_BODY: return self.out(413,{"ok":False,"error":"invalid body size"})
        try:
            p=json.loads(self.rfile.read(n).decode())
            if not isinstance(p,dict): raise ValueError("JSON root must be object")
            route=urlparse(self.path).path
            if route=="/v1/prematch":
                info=validate_prematch(p)
                name=f"VFA_prematch_api_{safe_ts(p['capturedAtUTC'])}.json"
                body=(json.dumps(p,ensure_ascii=False,indent=2)+"\n").encode()
                digest,created=atomic_write(PREMATCH_DIR/name,body)
                return self.out(200,{"ok":True,"kind":"prematch","created":created,"filename":name,"sha256":digest,**info})
            if route=="/v1/results":
                info=validate_results(p)
                name=f"VFA_results_exact{info['targets']}_{safe_ts(p['capturedAtUTC'])}.json"
                body=(json.dumps(p,ensure_ascii=False,indent=2)+"\n").encode()
                digest,created=atomic_write(RESULTS_DIR/name,body)
                return self.out(200,{"ok":True,"kind":"results","created":created,"filename":name,"sha256":digest,**info})
            return self.out(404,{"ok":False,"error":"not found"})
        except Exception as e:
            return self.out(422,{"ok":False,"error":str(e)})

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--host",default="0.0.0.0"); ap.add_argument("--port",type=int,default=8765)
    a=ap.parse_args()
    print("="*88,flush=True)
    print("VIRTUAL_FOOTBALL_AUTO — SECURE BROWSER BRIDGE RECEIVER",flush=True)
    print(f"LISTENING: http://{a.host}:{a.port}",flush=True)
    print("MAIN DB WRITES: 0",flush=True)
    print("="*88,flush=True)
    ThreadingHTTPServer((a.host,a.port),H).serve_forever()
if __name__=="__main__": main()
PY

cat > "$CONTROL" <<SH
#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$ROOT"
PORT="$PORT"
SERVER="\$ROOT/intelligence/vfa_bridge_receiver.py"
TOKEN_FILE="\$ROOT/.vfa_bridge_token"
PIDFILE="\$ROOT/.vfa_bridge.pid"
LOG="\$ROOT/logs/vfa_bridge.log"

alive(){ [ -f "\$PIDFILE" ] && pid="\$(cat "\$PIDFILE" 2>/dev/null)" && [ -n "\$pid" ] && kill -0 "\$pid" 2>/dev/null; }

case "\${1:-status}" in
start)
  if alive; then echo "VFA BRIDGE ALREADY RUNNING — PID \$(cat "\$PIDFILE")"; exit 0; fi
  rm -f "\$PIDFILE"
  nohup python -u "\$SERVER" --port "\$PORT" >>"\$LOG" 2>&1 </dev/null &
  pid=\$!; echo "\$pid" >"\$PIDFILE"; sleep 0.5
  kill -0 "\$pid" 2>/dev/null || { echo "ERROR: bridge failed"; tail -50 "\$LOG"; exit 1; }
  echo "VFA BRIDGE STARTED — PID \$pid — PORT \$PORT"
  echo "LOCAL HEALTH: http://127.0.0.1:\$PORT/health"
  ;;
stop)
  if ! alive; then echo "VFA BRIDGE IS NOT RUNNING"; rm -f "\$PIDFILE"; exit 0; fi
  pid="\$(cat "\$PIDFILE")"; kill "\$pid" 2>/dev/null || true; sleep 0.4; kill -9 "\$pid" 2>/dev/null || true
  rm -f "\$PIDFILE"; echo "VFA BRIDGE STOPPED"
  ;;
restart) "\$0" stop; "\$0" start ;;
status) if alive; then echo "VFA BRIDGE: RUNNING — PID \$(cat "\$PIDFILE") — PORT \$PORT"; else echo "VFA BRIDGE: STOPPED"; fi ;;
health) python - <<PY
import urllib.request
print(urllib.request.urlopen("http://127.0.0.1:\$PORT/health",timeout=3).read().decode())
PY
;;
token) cat "\$TOKEN_FILE" ;;
log) tail -100 "\$LOG" 2>/dev/null || true ;;
follow) touch "\$LOG"; tail -f "\$LOG" ;;
foreground) exec python -u "\$SERVER" --port "\$PORT" ;;
*) echo "Usage: ./vfa_bridge {start|stop|restart|status|health|token|log|follow|foreground}"; exit 2 ;;
esac
SH

chmod +x "$SERVER" "$CONTROL"
python -m py_compile "$SERVER"

echo "============================================================"
echo "VFA SECURE BROWSER BRIDGE INSTALLED"
echo "============================================================"
"$CONTROL" start
"$CONTROL" health
echo
echo "ONE-TIME PRIVATE TOKEN:"
"$CONTROL" token
echo
echo "Expose Lightning port $PORT as HTTPS, then configure the browser collector."
echo "MAIN DB WRITES BY BRIDGE: 0"
