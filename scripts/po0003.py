"""Two operator commands for cog-serve. Use the existing local console over pipes."""
import argparse
import fcntl
from hashlib import sha256
import importlib.util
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

ROOT = Path("/srv/cog/repos/embodied-runtime")
FACTORY = ROOT.parent / "ReFactory"
CONTROL = Path("/run/refactory-envelope")
UNIT = "motor-envelope.service"
DEST = Path("/opt/refactory-envelope")
ENGINE = Path("/opt/refactory-motor/.venv/bin/python")
SCRIPT = "scripts/po0003.py"
NAME = "Mira Gen 2 mechanical envelope PO-0003"
PINS = {
    "refine.json": "249ab93747d55c95174722b857ecf29a4b60e2f28253e9cf4e39f898dd215d6b",
    "sweep.py": "3131025e605e100851b611fc38e8826a3c6c200bca99d8c349dd06d1fda6c9c4",
    "order.json": "c732a7e32af88409f40cb7ac69659d5b7feb31ab4fd4bf24176b56837e093ddb",
    UNIT: "24304894dd458054f3e78e4cfa9b78674d0a394f50081a58b9b5f31ca948d703",
    "test_sweep.py": "c64b6d5d8e773a0bcb0c562bc602f69a35ffa9f1e9df30acb0e6ee764d861bb1",
}


def require(condition, reason):
    if not condition:
        raise SystemExit(reason)


def console(command, timeout=45):
    print("cog>", command, flush=True)
    result = subprocess.run(["sudo", "-u", "cog", "-H", str(host.PY), "-B", "./console.py",
                             "--agent", "cog", "--no-color"], input=command+"\nquit\n", cwd=ROOT,
                            text=True, stdout=subprocess.PIPE, timeout=timeout)
    text = result.stdout
    print(text, flush=True)
    require(result.returncode == 0 and re.search(r"(?m)^Response [0-9a-f]+ \(completed\)", text),
            "No confirmed console reply. Inspect jobs before retrying.")
    return text


def idle():
    jobs = console("jobs")
    require("LAST RUN" in jobs and not re.search(r"RUN\d+ \((running|pending)\)", jobs)
            and re.search(r"Current Job\s+none\b", console("job current")), "Cog is busy")
    return jobs


def preflight():
    state = subprocess.run(["systemctl", "show", "-p", "ActiveState", "--value", UNIT],
                           capture_output=True, text=True)
    require(state.stdout.strip() in ("inactive", "failed") or
            (state.returncode == 4 and not Path("/etc/systemd/system", UNIT).exists()),
            "Unexpected worker state")
    require(not os.path.lexists(CONTROL / "grant.json"), "Reconcile existing grant before retry")
    host.run("sudo", "install", "-d", "-o", "root", "-g", "root", "-m", "0755", CONTROL)
    host.run("sudo", "install", "-d", "-o", "refactory-worker", "-g", "cog",
             "-m", "2750", CONTROL / "ipc")
    # The operator intentionally has no access to the worker socket directory.
    require(not host.output("sudo", "-u", "cog", "ls", "-A", CONTROL / "ipc"),
            "Stale socket. Inspect the worker before proceeding.")


def stage_worker(folder):
    folder.mkdir()
    host.run("git", "-C", FACTORY, "fetch", "origin")
    commit = host.output("git", "-C", FACTORY, "rev-parse", "origin/main")
    for name, digest in PINS.items():
        blob = host.run("git", "-C", FACTORY, "show",
                        f"{commit}:factories/motor_skill/orders/PO-0003/{name}", capture=True)
        require(sha256(blob).hexdigest() == digest, f"Wrong worker release: {name}")
        (folder / name).write_bytes(blob)
    host.run(host.PY, "-B", "-m", "unittest", "test_sweep", cwd=folder)
    host.run("sudo", "install", "-d", "-o", "root", "-g", "refactory-worker", "-m", "0750", DEST)
    host.run("sudo", "install", "-o", "root", "-g", "refactory-worker", "-m", "0640",
             folder / "sweep.py", folder / "order.json", folder / "refine.json", DEST)
    host.run("sudo", "-u", "refactory-worker", ENGINE, "-I", "-B", DEST / "sweep.py", "--check", cwd="/tmp")
    host.run("sudo", "systemd-analyze", "verify", folder / UNIT)
    host.run("sudo", "install", "-o", "root", "-g", "root", "-m", "0644",
             folder / UNIT, Path("/etc/systemd/system") / UNIT)
    host.run("sudo", "systemctl", "daemon-reload")


def imports():
    for cwd in [ROOT, Path("/tmp")]:
        host.run("sudo", "-u", "cog", host.PY, "-B", "-E", "-s", "-c",
                 "from embodied_runtime.app import RobotApplication; "
                 "from embodied_runtime.jobs.motor_order import motor_envelope as m; "
                 "import sys; print(m.__file__); sys.exit(m.WORKER!=sys.argv[1])",
                 PINS["sweep.py"], cwd=cwd)


def deploy(rev):
    git = host.git
    before = git("rev-parse", "ca52939^{commit}")
    require(re.fullmatch("[a-f0-9]{40}", rev) and git("branch", "--show-current") == "main"
            and git("rev-parse", "HEAD") == before, "Expected main at #311")
    git("merge-base", "--is-ancestor", before, rev)
    git("merge-base", "--is-ancestor", rev, "origin/main")
    allowed = {SCRIPT, "docs/motor-order.md", "docs/responsibility-continuity.md",
               "embodied_runtime/jobs/motor_order.py", "embodied_runtime/jobs/motor_envelope.py",
               "embodied_runtime/app.py", "tests/test_motor_envelope.py", "tests/test_po0003.py"}
    require(set(git("diff", "--name-only", before, rev).splitlines()) == allowed
            and not git("status", "--porcelain", "--untracked-files=no"), "Unexpected runtime changes")
    require(Path(__file__).read_bytes() == host.run("git", "show", rev+":"+SCRIPT, capture=True),
            "Script differs from release")
    folder = Path(tempfile.mkdtemp(prefix="po0003-", dir=Path.home() / "refactory-commissioning"))
    print("Rollback and staging:", folder, flush=True)
    old = host.wheel(folder / "old", before, False)
    new = host.wheel(folder / "new", rev, False)
    host.run(host.PY, "-E", "-s", "-B", "-m", "unittest", "-b",
             "tests.test_motor_order", "tests.test_motor_job", "tests.test_software_replay",
             "tests.test_commission_run62", "tests.test_motor_envelope",
             "tests.test_po0003", cwd=folder / "new/src")
    host.inactive()
    preflight()
    stage_worker(folder / "factory")
    idle()
    require(input("Type DEPLOY to restart idle Cog: ") == "DEPLOY", "No restart")
    host.run("sudo", "-v")
    idle()
    require(git("rev-parse", "HEAD") == before and not git("status", "--porcelain", "--untracked-files=no"),
            "Changed checkout")
    host.run("sudo", "systemctl", "stop", "cog.service")
    try:
        host.run("git", "merge", "--ff-only", rev)
        host.install(new)
        imports()
        host.run("sudo", "systemctl", "start", "cog.service")
        time.sleep(5)
        host.run("systemctl", "is-active", "cog.service")
        require(host.output("systemctl", "show", "-p", "NRestarts", "--value", "cog.service") == "0",
                "Unexpected restart")
    except BaseException:
        print("Restoring previous runtime", folder, flush=True)
        host.run("sudo", "systemctl", "stop", "cog.service")
        require(git("branch", "--show-current") == "main" and git("rev-parse", "HEAD") in (rev, before)
                and not git("status", "--porcelain", "--untracked-files=no"), "Reconcile checkout manually")
        if git("rev-parse", "HEAD") == rev:
            host.run("git", "reset", "--keep", before)
        host.install(old)
        host.run("sudo", "systemctl", "start", "cog.service")
        raise
    print("PO-0003 deployed. Ready for run.")


def start(jobs):
    ids = re.findall(r"(?m)^\s*JOB(\d+)\s+enabled\s+.*?" + re.escape(NAME) + r"\s*$", jobs)
    if not ids:
        require(NAME not in jobs, "Check disabled or ambiguous envelope Job")
        reply = console(f'job add "{NAME}" --target agent:cog --description "Simulation only. '
                        'Assess bilateral load margin and engineering priorities."')
        ids = re.findall(r"Added JOB(\d+): " + re.escape(NAME) + r"\.", reply)
    require(len(ids) == 1, "Expected one envelope Job")
    job = int(ids[0])
    info = console(f"job show JOB{job}")
    require(re.search(r"(?m)^\s*name:\s+" + re.escape(NAME) + r"\s*$", info)
            and re.search(r"(?m)^\s*target:\s+agent:cog\s*$", info), "Wrong Job")
    line = console(f"job start JOB{job}")
    match = re.search(rf"Started JOB{job} as RUN(\d+) with Task ([a-f0-9-]+)\.", line)
    require(match, "No confirmed start")
    return job, int(match[1]), str(UUID(match[2]))


def arm(raw):
    host.run("sudo", "/usr/bin/python3", "-I", "-c",
             "import os,sys; f=open('/run/refactory-envelope/grant.json','xb'); "
             "f.write(sys.stdin.buffer.read()); f.flush(); os.fchmod(f.fileno(),0o644); f.close()",
             data=raw)
    host.run("sudo", "systemctl", "start", UNIT)
    sock = CONTROL / "ipc/order.sock"
    for _ in range(60):
        if subprocess.run(["sudo", "-u", "cog", "test", "-S", str(sock)]).returncode == 0:
            if host.output("sudo", "-u", "cog", "stat", "-c", "%U:%G:%a", sock) == "refactory-worker:cog:660":
                host.run("sudo", "-u", "cog", "test", "-w", sock)
                host.run("systemctl", "is-active", UNIT)
                return
        time.sleep(.2)
    raise SystemExit("Socket unavailable. Check motor-envelope.service. No work issued.")


def submit(plan_path, source):
    imports()
    preflight()
    host.inactive()
    # Validate using the deployed runtime, loaded by its own interpreter.
    if source is not None:
        require(source > 0 and not plan_path, "Inspect uses the original plan")
        claim = json.loads(host.run("sudo", "-u", "refactory-worker", "cat",
                           f"/var/lib/refactory-envelope/RUN{source}/claim.json", capture=True))
        plan = claim["plan"]
    elif plan_path == "refine":
        plan = json.loads(host.run("sudo", "-u", "refactory-worker", "cat", DEST/"refine.json", capture=True))
    elif plan_path:
        require(Path(plan_path).stat().st_size <= 4096, "Oversize plan")
        plan = json.loads(Path(plan_path).read_bytes())
    else:
        plan = json.loads(host.run("sudo", "-u", "refactory-worker", "cat", DEST/"order.json", capture=True))
    raw = json.dumps(plan, allow_nan=False).encode()
    host.run(host.PY, "-B", "-E", "-s", "-c",
             "import sys,json; from embodied_runtime.jobs.motor_envelope import count; "
             "print('Validated cases:',count(json.load(sys.stdin)))", data=raw)
    require(len(json.dumps(plan).encode()) <= 3500, "Oversize plan")
    require(host.output("sudo", "sha256sum", DEST / "sweep.py").split()[0] == PINS["sweep.py"],
            "Changed worker")
    job, run, task = start(idle())
    grant = dict(job=job, run=run, task=task, action="inspect" if source else "submit",
                 source=source or run, order="PO-0003", revision=host.REV,
                 worker=PINS["sweep.py"], expires=int(time.time())+2400, plan=plan)
    raw = json.dumps(grant, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    require(len(raw) <= 4096, "Oversize grant")
    arm(raw)
    print(f"Waiting for Cog. Evidence belongs to RUN{source or run}. Do not resubmit.", flush=True)
    console(f"job work RUN{run}", timeout=2250)
    reply = console(f"job result RUN{run}")
    status = re.search(r"(?m)^\s*status:\s+(completed|failed|stopped|interrupted)\s*$", reply)
    require(status and f"RUN{run}" in reply, "Unknown outcome. Reconcile before any further action.")
    path = CONTROL/"grant.json"
    require(path.read_bytes() == raw, "Grant changed")
    host.run("sudo", "systemctl", "stop", UNIT)
    host.run("sudo", "unlink", path)
    require(status[1] == "completed", "Review above result. Never blindly repeat a submission.")
    print("Grant retired. Report retained in RUN" + str(run))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["deploy", "run", "inspect"])
    parser.add_argument("value", nargs="?")
    args = parser.parse_args()
    require(os.geteuid() and socket.gethostname() == "cog-serve", "Run as checkout owner on cog-serve")
    os.umask(0o027)
    lock = (Path.home() / "refactory-commissioning/po0003.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    helper = ROOT / "scripts/commission_run62.py"
    require(sha256(helper.read_bytes()).hexdigest() ==
            "4ecfdd36e537bbcfcb5fb27378e31910a74488c78c1cc0a94d773811be5f9399", "Expected #311 helper")
    spec = importlib.util.spec_from_file_location("host", helper)
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    started = time.monotonic()
    host.run("sudo", "-v")
    if args.action == "deploy":
        deploy(args.value or host.git("rev-parse", "origin/main"))
    elif args.action == "inspect":
        submit(None, int(args.value))
    else:
        submit(args.value, None)
    print(f"{args.action} elapsed including machine wait: {time.monotonic()-started:.1f}s")
