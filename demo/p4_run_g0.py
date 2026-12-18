"""Run only the three existing non-privileged G0 verification targets."""
import argparse
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess as sp
import tempfile
import time

ROOT = Path(__file__).resolve().parent
REPO = Path.home() / "CNMKLT-project"
OUT = ROOT / "static" / "p4-g0-progress.json"
TARGETS = ("validate-config", "static-contract", "controller-dry-run")
ENV = "/opt/p4-lab/toolchains/p4-2025-jun-01/env.sh"

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=("all", *TARGETS), default="all")
    parser.add_argument("--run-id")
    args = parser.parse_args()
    if args.run_id and not re.fullmatch(r"[0-9a-f]{32}", args.run_id):
        parser.error("invalid run ID")
    targets = TARGETS if args.target == "all" else (args.target,)
    with (ROOT / ".p4-g0.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("G0 is already running")
            return 2
        data = dict(run_id=args.run_id or now(), status="running", steps=[
            dict(id=t, command="make "+t, status="pending", output="") for t in targets])
        def publish():
            data["updated_at"] = now()
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=ROOT, delete=False) as f:
                json.dump(data, f, ensure_ascii=False)
            os.chmod(f.name, 0o644)
            os.replace(f.name, OUT)
        def redact(raw):
            raw = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw)
            raw = re.sub(r"(?i)\b(token|api[_-]?key|password|secret)\s*[:=]\s*\S+", r"\1=[redacted]", raw)
            return raw.replace(str(Path.home()), "~")
        publish()
        for step,t in zip(data["steps"],targets):
            step.update(status="running", started_at=now());publish()
            try:
                with tempfile.TemporaryFile() as log:
                    cmd=["bash","-c",'if [ -r "$1" ]; then source "$1"; fi; exec make "$2"', "p4-g0", ENV,t]
                    with sp.Popen(cmd,cwd=REPO,stdout=log,stderr=sp.STDOUT,start_new_session=True) as proc:
                        limit=time.monotonic()+30
                        def sample():
                            end=os.fstat(log.fileno()).st_size
                            raw=os.pread(log.fileno(),min(10000,end),max(0,end-10000))
                            step["output"]=redact(raw.decode("utf-8",errors="replace"))
                        while proc.poll() is None and time.monotonic()<limit:
                            sample();publish();time.sleep(0.25)
                        if proc.poll() is None:
                            os.killpg(proc.pid,signal.SIGKILL);proc.wait();step["code"]=124
                        else:
                            step["code"]=proc.returncode
                        sample()
            except OSError as exc:
                step.update(code=1,output=redact(str(exc)))
            step.update(status="pass" if step["code"]==0 else "fail",finished_at=now());publish()
            if step["code"]!=0:
                for entry in data["steps"]:
                    if entry["status"]=="pending":entry["status"]="skipped"
                break
        data["status"]="pass" if all(s["status"]=="pass" for s in data["steps"]) else "fail"
        publish()
        for s in data["steps"]:
            print(s["status"], s["command"], s.get("code","-"))
        return 0 if data["status"]=="pass" else 1

if __name__=="__main__":
    raise SystemExit(main())