"""Operator helper for cog-serve. Run via python3 -I as the checkout owner."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
from uuid import UUID
from zipfile import ZipFile

REPO = Path("/srv/cog/repos/embodied-runtime")
PY = Path("/srv/cog/venvs/cog/bin/python")
STATE = Path("/var/lib/refactory-motor")
CONTROL = Path("/run/refactory-motor")
ADAPTER = "embodied_runtime/jobs/motor_order.py"
SCRIPT = "scripts/commission_run62.py"
BASE = "8610fb3"
TASK = "1dd95682-9e75-4538-954e-65096c6b24c9"
REV = "23322fc995b02030a28b676d54e04658cad87884"
BROKER = "9a3f54e33b26afcc226f6c5d51ec894f2b07ff0623d2efea407fbf9f92383730"
SERVICE = "motor-order.service"


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def run(*args, cwd=REPO, capture=False, data=None):
    return subprocess.run(args, cwd=cwd, check=True, input=data,
                          stdout=subprocess.PIPE if capture else None).stdout


def output(*args):
    return run(*args, capture=True).decode().strip()


def git(*args):
    return output("git", *args)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def inactive():
    require(output("systemctl", "show", "-p", "ActiveState", "--value", SERVICE)
            == "inactive", "Worker must be inactive")


def wheel(root, commit, test):
    src = root / "src"
    src.mkdir(parents=True)
    run("tar", "-x", "-C", src, data=run("git", "archive", commit, capture=True))
    if test:
        run(PY, "-E", "-s", "-B", "-m", "unittest", "tests.test_motor_order",
            "tests.test_motor_job", "tests.test_software_replay", "tests.test_commission_run62", cwd=src)
    run(PY, "-I", "-m", "pip", "wheel", "--no-deps", "-w", root, src, cwd=root)
    package, = root.glob("*.whl")
    with ZipFile(package) as archive:
        require(archive.read(ADAPTER) == (src / ADAPTER).read_bytes(), "Bad wheel")
    return package


def install(package):
    run(PY, "-I", "-m", "pip", "install", "--no-index", "--no-deps",
        "--force-reinstall", package, cwd="/tmp")
    run(PY, "-I", "-m", "pip", "check", cwd="/tmp")


def check_imports():
    expected = digest((REPO / ADAPTER).read_bytes())
    for cwd in (REPO, Path("/tmp")):
        run("sudo", "-u", "cog", PY, "-B", "-E", "-s", "-c",
            "from embodied_runtime.app import RobotApplication; "
            "from embodied_runtime.jobs import motor_order as m; "
            "from pathlib import Path; import hashlib,sys; "
            "p=Path(m.__file__); print(p); "
            "sys.exit(not (hasattr(m,'assess') and m.BROKER==sys.argv[1] and "
            "hashlib.sha256(p.read_bytes()).hexdigest()==sys.argv[2]))",
            BROKER, expected, cwd=cwd)


def deploy(revision):
    require(re.fullmatch("[0-9a-f]{40}", revision), "Specify the full merged commit")
    before = git("rev-parse", BASE + "^{commit}")
    require(git("branch", "--show-current") == "main" and git("rev-parse", "HEAD") == before,
            "Expected main at the pre-upgrade commit")
    require(not git("status", "--porcelain", "--untracked-files=no"), "Tracked edits present")
    git("merge-base", "--is-ancestor", before, revision)
    git("merge-base", "--is-ancestor", revision, "origin/main")
    allowed = {ADAPTER, SCRIPT, "tests/test_motor_order.py", "docs/motor-order.md",
               "tests/test_commission_run62.py"}
    changed = set(git("diff", "--name-only", before, revision).splitlines())
    require({ADAPTER, SCRIPT} <= changed <= allowed, "Unexpected release scope")
    require(Path(__file__).read_bytes() == run("git", "show", revision + ":" + SCRIPT,
                                               capture=True), "Script/release mismatch")
    root = Path(tempfile.mkdtemp(prefix="run62-", dir=Path.home() / "refactory-commissioning"))
    print("Retaining release and rollback in", root, flush=True)
    old = wheel(root / "previous", before, False)
    new = wheel(root / "candidate", revision, True)
    inactive()
    run("systemctl", "is-active", "cog.service")
    require(input("Check jobs in Cog. If idle, type DEPLOY to restart Cog: ") == "DEPLOY",
            "No service change")
    run("sudo", "-v")
    require(git("rev-parse", "HEAD") == before and
            not git("status", "--porcelain", "--untracked-files=no"), "Checkout changed")
    run("sudo", "systemctl", "stop", "cog.service")
    try:
        run("git", "merge", "--ff-only", revision)
        install(new)
        check_imports()
        run("sudo", "systemctl", "start", "cog.service")
        time.sleep(5)
        run("systemctl", "is-active", "cog.service")
        require(output("systemctl", "show", "-p", "NRestarts", "--value", "cog.service") == "0",
                "Unexpected restart")
    except BaseException:
        print("Upgrade failed. Restoring previous runtime from", root, flush=True)
        run("sudo", "systemctl", "stop", "cog.service")
        require(git("rev-parse", "HEAD") in (before, revision) and
                git("branch", "--show-current") == "main" and
                not git("status", "--porcelain", "--untracked-files=no"),
                "Unexpected checkout change. Reconcile manually before restarting.")
        if git("rev-parse", "HEAD") == revision:
            run("git", "reset", "--keep", before)
        install(old)
        run("sudo", "systemctl", "start", "cog.service")
        raise
    print("Reconnect to Cog, issue job start JOB15 once, then use inspect.")


def evidence():
    def read(name):
        return json.loads(run("sudo", "-u", "refactory-worker", "cat", STATE / name, capture=True))
    return verify(read("claim.json"), read("result.json"), read("run/receipt.json"))


def verify(owner, result, receipt):
    require(owner == result["owner"] and owner == dict(
        action="submit", job=15, run=62, task=TASK, revision=REV, order="PO-0002",
        broker=BROKER, expires=owner["expires"]), "Wrong original claim")
    require(result["receipt"] == receipt and result["assessment"] == "rounding_only"
            and receipt["status"] == "review" and receipt["different"] == ["inertias.csv"]
            and receipt["revision"] == REV and receipt["order"] == "PO-0002"
            and result["hashes"]["inertias.csv"] ==
            "75952056a4f38305944a322bff674515c77aa2838111d528229c73f52c6ae375",
            "Unexpected RUN62 evidence")
    return owner


def reader(line):
    match = re.fullmatch(r"Started JOB15 as RUN([1-9][0-9]*) with Task ([a-f0-9-]{36})\.?", line.strip())
    require(match, "Paste the Started JOB15 line from the new manual run")
    number, task = match.groups()
    require(62 < int(number) < 2**63 and str(UUID(task)) == task and task != TASK,
            "Expected a fresh inspection run")
    return int(number), task


def grant_for(line):
    number, task = reader(line)
    return dict(action="inspect", job=15, run=number, task=task, revision=REV,
                order="PO-0002", broker=BROKER, expires=int(time.time()) + 900)


def retire(expected):
    inactive()
    path = CONTROL / "grant.json"
    require(json.loads(path.read_bytes()) == expected, "Grant changed")
    target = CONTROL / f"grant-RUN{expected['run']}.spent.json"
    run("sudo", "ln", "-T", path, target)
    run("sudo", "unlink", path)


def inspect():
    inactive()
    check_imports()
    original = evidence()
    require(output("sudo", "sha256sum", "/opt/refactory-motor/broker.py").split()[0] == BROKER,
            "Broker changed")
    run("systemctl", "is-active", "cog.service")
    run("sudo", "install", "-d", "-m", "0755", "-o", "root", "-g", "root", CONTROL)
    run("sudo", "install", "-d", "-m", "2750", "-o", "refactory-worker", "-g", "cog", CONTROL / "ipc")
    sock = CONTROL / "ipc/order.sock"
    require(not os.path.lexists(sock), "Existing socket. Reconcile manually.")
    path = CONTROL / "grant.json"
    if path.exists():
        retire(original)
    grant = grant_for(input("Paste the whole Started JOB15 as RUN... line: "))
    raw = json.dumps(grant, sort_keys=True, separators=(",", ":")).encode()
    run("sudo", "/usr/bin/python3", "-I", "-c",
        "import os,sys; f=open('/run/refactory-motor/grant.json','xb'); "
        "f.write(sys.stdin.buffer.read()); f.flush(); os.fchmod(f.fileno(),0o644); f.close()",
        data=raw)
    run("sudo", "systemctl", "start", SERVICE)
    for _ in range(100):
        if sock.is_socket() and output("stat", "-c", "%U:%G:%a", sock) == "refactory-worker:cog:660":
            run("sudo", "-u", "cog", "test", "-w", sock)
            run("systemctl", "is-active", SERVICE)
            print(f"In Cog now: job work RUN{grant['run']}\nThen: job result RUN{grant['run']}")
            return
        time.sleep(0.1)
    raise SystemExit("Worker not ready. Check systemctl status motor-order.service before any work.")


def finish():
    inactive()
    evidence()
    grant = json.loads((CONTROL / "grant.json").read_bytes())
    expected = grant_for(f"Started JOB15 as RUN{grant['run']} with Task {grant['task']}.")
    expected["expires"] = grant["expires"]
    require(grant == expected, "Unexpected inspection grant")
    retire(grant)
    print("Inspection grant retired. RUN62 retained.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("deploy", "inspect", "finish"))
    parser.add_argument("revision", nargs="?", default="")
    args = parser.parse_args()
    require(os.geteuid() != 0 and socket.gethostname() == "cog-serve", "Run as operator on cog-serve")
    os.umask(0o027)
    if args.action == "deploy":
        deploy(args.revision)
    elif args.action == "inspect":
        inspect()
    else:
        finish()
