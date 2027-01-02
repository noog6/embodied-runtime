"""Root-owned one-shot supervisor for a pre-bound manual PO-0008 grant.

Run only via the installed systemd transient unit with isolated system Python.
Every console, export and render subprocess runs as its own unprivileged user.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import time

ROOT = Path("/srv/cog/repos/embodied-runtime")
PY = "/srv/cog/venvs/cog/bin/python"
GRANT = Path("/run/refactory-rocker/grant.json")
ORDER = "/opt/refactory-rocker/sweep.py"


def child(user, args, data, timeout):
    acct = pwd.getpwnam(user)
    if acct.pw_uid == 0:
        raise ValueError("Unexpected service identity")
    return subprocess.run(args, user=acct.pw_uid, group=acct.pw_gid, extra_groups=[],
                          env=dict(PATH="/usr/bin:/bin", HOME=acct.pw_dir, USER=user, LANG="C.UTF-8"),
                          input=data, stdout=subprocess.PIPE, check=True,
                          cwd=ROOT if user=="cog" else "/tmp", timeout=timeout).stdout


def console(command, timeout):
    raw = child("cog", [PY, "-B", "./console.py", "--agent", "cog", "--no-color"],
                (command+"\nquit\n").encode(), timeout)
    if not re.search(rb"(?m)^Response [0-9a-f]+ \(completed\)",raw):
        raise RuntimeError("Unconfirmed console response. Inspect the existing Run.")
    return raw


def main(digest, uid):
    raw = GRANT.read_bytes()
    g = json.loads(raw)
    run, source = g["run"], g["source"]
    operator = pwd.getpwuid(int(uid)).pw_name
    if (sha256(raw).hexdigest()!=digest or g["order"]!="PO-0008" or g["expires"]<=time.time()
            or type(run) is not int or type(source) is not int or not 0 < source <= run
            or operator in ("root","cog","refactory-worker")):
        raise ValueError("Wrong grant or recipient")
    print(f"Requesting work on RUN{run}",flush=True)
    console(f"job work RUN{run}",43800)
    reply = console(f"job result RUN{run}",60)
    status = re.search(rb"(?m)^\s*status:\s+(completed|failed|stopped|interrupted)\s*$",reply)
    if not status or not re.search(rf"(?m)^\s*run:\s+RUN{run}\s*$",reply.decode()):
        raise RuntimeError("Unknown outcome. Reconcile before cleanup.")
    if raw != GRANT.read_bytes():
        raise RuntimeError("Grant changed")
    subprocess.run(["/usr/bin/systemctl","stop","motor-rocker.service"],check=True)
    if raw != GRANT.read_bytes():
        raise RuntimeError("Grant changed during stop")
    GRANT.unlink()
    render = [PY,"-I","-B",str(ROOT/"scripts/training_reel.py"),str(run),"PO-0008"]
    child(operator, render+["report"], reply, 60)
    print(f"RUN{run} terminal. Grant retired. Operator report saved.",flush=True)
    if status[1] != b"completed":
        raise RuntimeError("Inspect report before further action.")
    bundle = child("refactory-worker", ["/opt/refactory-motor/.venv/bin/python","-I","-B",
                    ORDER,"--export",str(source)], b"",120)
    child(operator, render+["reels"],bundle,600)
    print("Replays saved",flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
