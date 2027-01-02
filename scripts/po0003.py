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
FINISH = "17868e112099c2549dff876e1b2a06817d34bbe53233897a570bab5d3ca459e2"
ORDER = "PO-0003"
MODULE = "motor_envelope"
DESCRIPTION = "Assess bilateral load margin and engineering priorities."
NAME = "Mira Gen 2 mechanical envelope PO-0003"
PINS = {
    "refine.json": "249ab93747d55c95174722b857ecf29a4b60e2f28253e9cf4e39f898dd215d6b",
    "sweep.py": "3131025e605e100851b611fc38e8826a3c6c200bca99d8c349dd06d1fda6c9c4",
    "order.json": "c732a7e32af88409f40cb7ac69659d5b7feb31ab4fd4bf24176b56837e093ddb",
    UNIT: "24304894dd458054f3e78e4cfa9b78674d0a394f50081a58b9b5f31ca948d703",
    "test_sweep.py": "c64b6d5d8e773a0bcb0c562bc602f69a35ffa9f1e9df30acb0e6ee764d861bb1",
}



def select_balance():
    """Select a fixed release profile before any service or console interaction."""
    global ORDER, MODULE, DESCRIPTION, NAME, DEST, UNIT, CONTROL, PINS
    ORDER = "PO-0004"
    MODULE = "motor_balance"
    DESCRIPTION = "Assess free-body support, weight transfer, power faults and recovery."
    NAME = "Mira Gen 2 balance PO-0004"
    DEST = Path("/opt/refactory-balance")
    UNIT = "motor-balance.service"
    CONTROL = Path("/run/refactory-balance")
    PINS = {
        "order.json": "12b30e688e191eb9eac9f1a5e99112dd03a2769b54b0781874681239c535b935",
        "refine.json": "e6dc85cb599c1d46aa2a9ecb3078470bb1c219e01f59b78fe9acb5ed39e90135",
        "motor-balance.service": "f71a37ff537b95aefeddc78bcb45732fe4c11f4a1751d95a32b63514759a2454",
        "sweep.py": "6c8dfa720861cccb2e324f7aa0ecc38220ce941bc609ffaef42a462db10bb4db",
        "test_sweep.py": "ca0e786f9765c72299e73f71e3c626bc202cd8941fba1ba167dc41737043e9b6",
    }


def select_dynamics():
    """Select a fixed release profile before any service or console interaction."""
    global ORDER, MODULE, DESCRIPTION, NAME, DEST, UNIT, CONTROL, PINS
    ORDER = "PO-0005"
    MODULE = "motor_dynamics"
    DESCRIPTION = "Compare four dynamic strategies, contact, drift, falls and paired timestep agreement."
    NAME = "Mira Gen 2 dynamic locomotion PO-0005"
    DEST = Path("/opt/refactory-dynamics")
    UNIT = "motor-dynamics.service"
    CONTROL = Path("/run/refactory-dynamics")
    PINS = {
        "order.json": "c857f7de7678e5f86b1f11d4870fe17879c0bc01f0d62669ad3cda7b681b5a44",
        "refine.json": "7873a17c407bbf4d81db7c0d2cc76e4b6d957fb0bb7b84968a766c957ec00d86",
        "motor-dynamics.service": "babf23a872f4d4921b4173fea17cda40258486efa25dbabd6bdb5ff719aeadbe",
        "sweep.py": "fdaedc184392fa792531c5009855553db38c3af1bc049af519b18e4e531ded52",
        "test_sweep.py": "64c6b5f5444336a48657b805e8e6306c01efcddc09d7207645ea671da8a07ddf",
    }


STROKE_FINISH = "9a90f0e0dea4346e493eceffcee633fa02d153f08ced5c7888f7ca2f16b7ed77"


def select_training():
    """Select a fixed release profile before any service or console interaction."""
    global ORDER, MODULE, DESCRIPTION, NAME, DEST, UNIT, CONTROL, PINS
    ORDER = "PO-0006"
    MODULE = "motor_training"
    DESCRIPTION = "Train and compare four gait families in simulation. No hardware or deployment."
    NAME = "Mira Gen 2 gait training PO-0006"
    DEST = Path("/opt/refactory-training")
    UNIT = "motor-training.service"
    CONTROL = Path("/run/refactory-training")
    PINS = {
        "order.json": "1065921b7ab6a50732143b762c1233835483883bd1d43fd0f6807ce339cdaaaf",
        "refine.json": "fe4935c3a075e58e40b60bc42b9472e4d9dfbd38b569e6b058db0fb57539b154",
        "motor-training.service": "0102b262b072be433971b6dc1e4353aaf825bd5fb4090062a9521805c5904f80",
        "sweep.py": "ffdbb5dee02b48c203d87d0432c2a08d4a16678843efc150a9a135114adec013",
        "test_sweep.py": "02e1f67a20e68df57f0755be55b22b9934375f77ea4a4596fcc225217cd30998",
    }


def select_stroke():
    """Select a fixed release profile before any service or console interaction."""
    global ORDER, MODULE, DESCRIPTION, NAME, DEST, UNIT, CONTROL, PINS
    ORDER = "PO-0007"
    MODULE = "motor_stroke"
    DESCRIPTION = "Train Gorilla slide timing and compare frozen controls. No hardware or deployment."
    NAME = "Mira Gen 2 active slides PO-0007"
    DEST = Path("/opt/refactory-stroke")
    UNIT = "motor-stroke.service"
    CONTROL = Path("/run/refactory-stroke")
    PINS = {
        "sweep.py": "8678bf1365ecda1fae38093af4fbb56341ddc281fe5de44dd138d1da769fa81e",
        "motor-stroke.service": "6a7a40d4065988c522c2c41f2b32d27ec99aabd608ed2b83b657500d215a4e23",
        "order.json": "349823c92acb23378fde3c7286524bac3457665505e1c15d86c1ebfeaf6ec4cd",
        "refine.json": "a68516ebbf37c39ee0ababdf00fcfadaf76d93abfb42d7c6196437cbd9a1a965",
        "test_sweep.py": "826c884e89d07800497bc51278d52149a05fb5283e38cf51c2e80a6782e1d781",
    }


ROCKER_FINISH = "fbd890b5da6e17d7a053de9c46e13fedb5d90cc4a79f758dce321ad912ff2fcd"


def select_rocker():
    """Select a fixed release profile before any service or console interaction."""
    global ORDER, MODULE, DESCRIPTION, NAME, DEST, UNIT, CONTROL, PINS
    ORDER = "PO-0008"
    MODULE = "motor_rocker"
    DESCRIPTION = "Train five dynamic Rocker gaits and compare frozen controls. No hardware or deployment."
    NAME = "Mira Gen 2 Rocker speed PO-0008"
    DEST = Path("/opt/refactory-rocker")
    UNIT = "motor-rocker.service"
    CONTROL = Path("/run/refactory-rocker")
    PINS = {
        "sweep.py": "06a3351b58a4fa1f60863bf020b86a05ab9f16b2c69d5c86dbd1cf1e27b300a6",
        "motor-rocker.service": "40c89a52f6ecd290bb92bf934f5abb2e4f8536b92cb31c428993200c46ab8a17",
        "observe.py": "79ec3a480e208926c33cfa7b499ec641151cb551d1ed83c1d7638e6d2a420009",
        "test_observe.py": "41d3864f104cf53f0bed3bb653391f18129957dd43ef0b9ae5859a23b809e356",
        "order.json": "4a35d7ac2a0144f4b77761a1f754e02a78b367b524ea38c2efdd574b076e594b",
        "refine.json": "3d03e288e195584e0abe5028ba640b98849dc3ef2958b31ea4c32ae66604773e",
        "test_sweep.py": "d2e39298591fc9d9188b4b773a532f9bb3b3db7e3f22f9ec9356afb21273ff22",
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
    print("\n".join(line for line in text.splitlines() if not line.startswith("Recent request ")), flush=True)
    require("console already attached" not in text, "Type quit in the attached Cog console before retrying.")
    require(result.returncode == 0 and re.search(r"(?m)^Response [0-9a-f]+ \(completed\)", text),
            "No confirmed console reply. Inspect jobs before retrying.")
    return text


def idle():
    jobs = console("jobs")
    require("LAST RUN" in jobs and not re.search(r"RUN\d+ \((running|pending)\)", jobs)
            and re.search(r"Current Job\s+none\b", console("job current")), "Cog is busy")
    return jobs


def supervisors_idle():
    # A terminal Run and retired grant can still have an export in progress.
    # --collect removes the transient unit after the supervisor exits.
    units = host.output("systemctl", "list-units", "--all", "--no-legend", "--plain",
                        "--no-pager", "po0006-run*.service", "po0007-run*.service",
                        "po0008-run*.service")
    require(not units, f"Wait for campaign supervisors to exit before proceeding: {units}")


def preflight():
    supervisors_idle()
    for sibling in ("envelope", "balance", "dynamics", "training", "stroke", "rocker"):
        service = f"motor-{sibling}.service"
        if service == UNIT:
            continue
        require(not os.path.lexists(f"/run/refactory-{sibling}/grant.json"), f"Check {service}")
        if Path("/etc/systemd/system", service).exists():
            require(host.output("systemctl", "show", "-p", "ActiveState", "--value",
                                service) == "inactive", f"Check {service}")
    state = subprocess.run(["systemctl", "show", "-p", "ActiveState", "--value", UNIT],
                           capture_output=True, text=True)
    require(state.stdout.strip() in ("inactive", "failed") or
            (state.returncode == 4 and not Path("/etc/systemd/system", UNIT).exists()),
            "Unexpected worker state")
    require(not os.path.lexists(CONTROL / "grant.json"), "Reconcile existing grant before retry")
    host.run("sudo", "install", "-d", "-o", "root", "-g", "root", "-m", "0755", CONTROL)
    host.run("sudo", "install", "-d", "-o", "refactory-worker", "-g", "cog",
             "-m", "2750", CONTROL / "ipc")
    if ORDER == "PO-0008":
        host.run("sudo", "install", "-d", "-o", "refactory-worker", "-g", "cog",
                 "-m", "2750", CONTROL / "status")
    # The operator intentionally has no access to the worker socket directory.
    # A decline stops the listener before accept(), leaving its socket behind.
    if ORDER in ("PO-0006","PO-0007","PO-0008") and state.stdout.strip() == "inactive":
        retire_listener()
    require(not host.output("sudo", "-u", "cog", "ls", "-A", CONTROL / "ipc"),
            "Stale socket. Inspect the worker before proceeding.")


def retire_listener():
    if host.output("sudo", "-u", "cog", "ls", "-A", CONTROL / "ipc") != "order.sock":
        return
    sock = CONTROL / "ipc/order.sock"
    require(host.output("sudo", "-u", "cog", "stat", "-c", "%F:%U:%G:%a", sock)
            == "socket:refactory-worker:cog:660", "Unexpected training socket")
    require(host.output("systemctl", "show", "-p", "ActiveState", "--value", UNIT) == "inactive"
            and not os.path.lexists(CONTROL / "grant.json"), "Reconcile live worker")
    host.run("sudo", "-u", "refactory-worker", "unlink", sock)


def confirm_start(run):
    report = Path.home()/f"refactory-commissioning/{ORDER}-RUN{run}/report.txt"
    table = f"/var/lib/{DEST.name}/RUN{run}/trials.csv"
    for _ in range(60):
        if report.is_file():
            raise SystemExit(report.read_text() + "Terminal before startup confirmation. Do not resubmit.")
        if subprocess.run(["sudo","-n","-u","refactory-worker","test","-s",table]).returncode == 0:
            print(f"RUN{run} has written trial data. SSH may disconnect.")
            return
        time.sleep(1)
    print(f"RUN{run} handoff only. Trial data unconfirmed. Check journalctl -u {ORDER.lower().replace('-', '')}-run{run}. Do not resubmit.")


def stage_worker(folder):
    folder.mkdir()
    host.run("git", "-C", FACTORY, "fetch", "origin")
    commit = host.output("git", "-C", FACTORY, "rev-parse", "origin/main")
    for name, digest in PINS.items():
        blob = host.run("git", "-C", FACTORY, "show",
                        f"{commit}:factories/motor_skill/orders/{ORDER}/{name}", capture=True)
        require(sha256(blob).hexdigest() == digest, f"Wrong worker release: {name}")
        (folder / name).write_bytes(blob)
    host.run(host.PY, "-B", "-m", "unittest", "test_sweep", "test_observe", cwd=folder)


def install_worker(folder):
    host.run("sudo", "install", "-d", "-o", "root", "-g", "refactory-worker", "-m", "0750", DEST)
    host.run("sudo", "install", "-o", "root", "-g", "refactory-worker", "-m", "0640",
             folder / "sweep.py", folder / "observe.py", folder / "order.json", folder / "refine.json", DEST)
    host.run("sudo", "-u", "refactory-worker", ENGINE, "-I", "-B", DEST / "sweep.py", "--check", cwd="/tmp")
    host.run("sudo", "systemd-analyze", "verify", folder / UNIT)
    host.run("sudo", "install", "-o", "root", "-g", "root", "-m", "0644",
             folder / UNIT, Path("/etc/systemd/system") / UNIT)
    host.run("sudo", "systemctl", "daemon-reload")


def imports():
    for cwd in [ROOT, Path("/tmp")]:
        host.run("sudo", "-u", "cog", host.PY, "-B", "-E", "-s", "-c",
                 "from embodied_runtime.app import RobotApplication; "
                 f"from embodied_runtime.jobs.motor_order import {MODULE} as m; "
                 "import sys; print(m.__file__); sys.exit(m.WORKER!=sys.argv[1])",
                 PINS["sweep.py"], cwd=cwd)


def deploy(rev):
    git = host.git
    before = git("rev-parse", "HEAD")
    require(re.fullmatch("[a-f0-9]{40}", rev) and git("branch", "--show-current") == "main"
            and before == git("rev-parse", "a56acdf^{commit}"), "Expected main at #318")
    git("merge-base", "--is-ancestor", before, rev)
    git("merge-base", "--is-ancestor", rev, "origin/main")
    allowed = {
        "scripts/po0003.py", "embodied_runtime/jobs/rocker_status.py", "embodied_runtime/app.py",
        "tests/test_rocker_status.py", "tests/test_po0003.py", "docs/motor-order.md",
        "embodied_runtime/jobs/supervision.py", "tests/test_supervision.py", "docs/jobs.md",
        "embodied_runtime/jobs/notices.py", "embodied_runtime/jobs/motor_order.py",
        "embodied_runtime/console.py",
        "docs/responsibility-continuity.md", "docs/runtime-diagnostics.md",
    }
    require(set(git("diff", "--name-only", before, rev).splitlines()) == allowed
            and not git("status", "--porcelain", "--untracked-files=no"), "Unexpected runtime changes")
    require(Path(__file__).read_bytes() == host.run("git", "show", rev+":"+SCRIPT, capture=True),
            "Script differs from release")
    supervisors_idle()
    idle()
    folder = Path(tempfile.mkdtemp(prefix=ORDER.lower()+"-", dir=Path.home() / "refactory-commissioning"))
    print("Rollback and staging:", folder, flush=True)
    old = host.wheel(folder / "old", before, False)
    new = host.wheel(folder / "new", rev, False)
    host.run(host.PY, "-E", "-s", "-B", "-m", "unittest", "-b",
             "tests.test_motor_order", "tests.test_motor_job", "tests.test_software_replay",
             "tests.test_commission_run62", "tests.test_motor_envelope",
             "tests.test_po0003", "tests.test_motor_balance", "tests.test_motor_dynamics", "tests.test_motor_training", "tests.test_motor_stroke", "tests.test_motor_rocker",
             "tests.test_supervision", "tests.test_job_notices", "tests.test_job_scheduling",
             "tests.test_job_triggers", "tests.test_job_continuation", "tests.test_rocker_status", "tests.test_job_concurrent_slots", "tests.test_runtime_diagnostics", cwd=folder / "new/src")
    stage_worker(folder / "factory")
    supervisor = folder/"new/src/scripts/finish_rocker.py"
    require(sha256(supervisor.read_bytes()).hexdigest() == ROCKER_FINISH, "Unexpected supervisor")
    host.run(host.PY,"-I","-c","from PIL import Image,ImageDraw,ImageFont; ImageFont.load_default(size=15)")
    supervisors_idle()
    idle()
    require(input("Type DEPLOY to install the worker and restart idle Cog: ") == "DEPLOY",
            "No installation or restart")
    host.run("sudo", "-v")
    idle()
    require(git("rev-parse", "HEAD") == before and not git("status", "--porcelain", "--untracked-files=no"),
            "Changed checkout")
    host.inactive()
    preflight()
    install_worker(folder / "factory")
    host.run("sudo","install","-o","root","-g","root","-m","0600",supervisor,DEST/"finish.py")
    supervisors_idle()
    idle()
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
    print(f"{ORDER} deployed. Ready for run.")


def start(jobs):
    ids = re.findall(r"(?m)^\s*JOB(\d+)\s+enabled\s+.*?" + re.escape(NAME) + r"\s*$", jobs)
    if not ids:
        require(NAME not in jobs, "Check disabled or ambiguous motor order Job")
        reply = console(f'job add "{NAME}" --target agent:cog --description "Simulation only. '
                        f'{DESCRIPTION}"')
        ids = re.findall(r"Added JOB(\d+): " + re.escape(NAME) + r"\.", reply)
    require(len(ids) == 1, "Expected one motor order Job")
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
             f"import os,sys; f=open('{CONTROL}/grant.json','xb'); "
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
    raise SystemExit(f"Socket unavailable. Check {UNIT}. No work issued.")


def submit(plan_path, source):
    imports()
    preflight()
    host.inactive()
    # Validate using the deployed runtime, loaded by its own interpreter.
    if source is not None:
        require(source > 0 and not plan_path, "Inspect uses the original plan")
        claim = json.loads(host.run("sudo", "-u", "refactory-worker", "cat",
                           f"/var/lib/{DEST.name}/RUN{source}/claim.json", capture=True))
        plan = claim["plan"]
    elif plan_path and plan_path != "refine":
        require(Path(plan_path).stat().st_size <= 4096, "Oversize plan")
        plan = json.loads(Path(plan_path).read_bytes())
    else:
        name = "refine.json" if plan_path else "order.json"
        raw = host.run("sudo", "-u", "refactory-worker", "cat", DEST/name, capture=True)
        require(sha256(raw).hexdigest() == PINS[name], "Installed plan changed")
        plan = json.loads(raw)
    raw = json.dumps(plan, allow_nan=False).encode()
    host.run(host.PY, "-B", "-E", "-s", "-c",
             f"import sys,json; from embodied_runtime.jobs.{MODULE} import count; "
             "print('Validated cases:',count(json.load(sys.stdin)))", data=raw)
    require(len(json.dumps(plan).encode()) <= 3500, "Oversize plan")
    require(host.output("sudo", "sha256sum", DEST / "sweep.py").split()[0] == PINS["sweep.py"],
            "Changed worker")
    if ORDER == "PO-0008":
        for installed in (DEST / "observe.py", Path("/etc/systemd/system") / UNIT):
            require(host.output("sudo", "sha256sum", installed).split()[0] == PINS[installed.name],
                    "Changed progress release")
    if ORDER in ("PO-0006","PO-0007","PO-0008"):
        require(host.output("sudo","sha256sum",DEST/"finish.py").split()[0] == (ROCKER_FINISH if ORDER=="PO-0008" else STROKE_FINISH if ORDER=="PO-0007" else FINISH),
                "Unexpected installed supervisor")
        host.run("systemd-run","--version")
    job, run, task = start(idle())
    grant = dict(job=job, run=run, task=task, action="inspect" if source else "submit",
                 source=source or run, order=ORDER, revision=host.REV,
                 worker=PINS["sweep.py"], expires=int(time.time())+(44100 if ORDER in ("PO-0006","PO-0007","PO-0008") else 2400), plan=plan)
    raw = json.dumps(grant, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    require(len(raw) <= 4096, "Oversize grant")
    arm(raw)
    if ORDER in ("PO-0006","PO-0007","PO-0008"):
        unit = f"{ORDER.lower().replace('-', '')}-run{run}"
        host.run("sudo","systemd-run","--collect","--unit",unit,"--service-type=exec",
                 "--property=RuntimeMaxSec=45000","--property=UMask=0077",
                 "/usr/bin/python3","-I",DEST/"finish.py",sha256(raw).hexdigest(),str(os.getuid()))
        print(f"RUN{run} handed to {unit}. Do not resubmit.", flush=True)
        print("Report and replay destination:",Path.home()/f"refactory-commissioning/{ORDER}-RUN{run}")
        print("After completion check report.txt. If missing, inspect journalctl -u",unit, flush=True)
        if source is None:
            confirm_start(run)
        return
    print(f"Waiting for Cog. Evidence belongs to RUN{source or run}. Do not resubmit.", flush=True)
    console(f"job work RUN{run}", timeout=2250)
    reply = console(f"job result RUN{run}")
    status = re.search(r"(?m)^\s*status:\s+(completed|failed|stopped|interrupted)\s*$", reply)
    require(status and re.search(rf"(?m)^\s*run:\s+RUN{run}\s*$", reply), "Unknown outcome. Reconcile before any further action.")
    path = CONTROL/"grant.json"
    require(path.read_bytes() == raw, "Grant changed")
    host.run("sudo", "systemctl", "stop", UNIT)
    host.run("sudo", "unlink", path)
    require(status[1] == "completed", "Review above result. Never blindly repeat a submission.")
    print("Grant retired. Report retained in RUN" + str(run))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order", choices=["PO-0003", "PO-0004", "PO-0005", "PO-0006", "PO-0007", "PO-0008"], default="PO-0003")
    parser.add_argument("action", choices=["deploy", "run", "inspect"])
    parser.add_argument("value", nargs="?")
    args = parser.parse_args()
    if args.order == "PO-0004":
        select_balance()
    elif args.order == "PO-0005":
        select_dynamics()
    elif args.order == "PO-0006":
        select_training()
    elif args.order == "PO-0007":
        select_stroke()
    elif args.order == "PO-0008":
        select_rocker()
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
        require(ORDER == "PO-0008", "This upgrade requires --order PO-0008")
        deploy(args.value or host.git("rev-parse", "origin/main"))
    elif args.action == "inspect":
        submit(None, int(args.value))
    else:
        submit(args.value, None)
    print(f"{args.action} elapsed including machine wait: {time.monotonic()-started:.1f}s")
