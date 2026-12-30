"""Optional local synthetic stock observation for console dialogue."""
import asyncio
import json
import logging
import os
from pathlib import Path
import re
import socket
import stat
import struct
import sys
import time
from uuid import UUID, uuid4

from .cognition import CognitionToolDefinition
from .interaction import CONSOLE_DIALOGUE

ROOT = Path("/run/refactory-availability")
SOURCE = "8ae66455de904bc95df1d48fa5d0536a023a264906bb7f767201f908adfd0db4"
ADAPTER = "5dcb030e59ad4a7483986dadcd8bae10bdb9d89fa8977b5aaaf3ec5df79eec2d"
CONTRACT = "inventory.available.v1"
ERRORS = {"missing", "denied", "stale", "partial", "invalid_store", "unavailable",
          "timeout", "version_mismatch"}
TOOL = CognitionToolDefinition(
    name="inventory_available",
    description="Read all eligible spare units and distinct IDs in the synthetic lab inventory. "
                "No filters or physical stock verification. This ends tool use for the turn.",
    parameters={"type": "object", "properties": {}, "required": [], "additionalProperties": False},
)
GUIDANCE = ("Always label these totals synthetic. Separate units from distinct IDs. "
            "Physical availability is unknown. For incomplete or failed queries give no count. "
            "Never substitute history or infer a narrower scope.")


def check(ok):
    if not ok:
        raise ValueError("invalid stock observation")


def decode(raw):
    def unique(pairs):
        obj = dict(pairs)
        check(len(obj) == len(pairs))
        return obj
    result = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    check(type(result) is dict)
    return result


def identities():
    import pwd
    cog, ops = (pwd.getpwnam(name).pw_uid for name in ("cog", "refactory-ops"))
    check(os.geteuid() == cog != 0 and ops not in (0, cog))
    return ops


WINDOW = "inventory.window.v1"
PROJECTED = "inventory.projection.v1"
INTAKE = Path("/run/refactory-intake")


def check_generation(generation):
    import pwd
    parent = INTAKE / "projection"
    owner = pwd.getpwnam("refactory-intake").pw_uid
    check(owner not in (0, os.geteuid(), identities()))
    for path, uid in ((INTAKE, 0), (parent, owner)):
        info = path.lstat()
        check(stat.S_ISDIR(info.st_mode) and info.st_uid == uid and not info.st_mode & 0o022)
    check(os.readlink(parent / "current") == generation)


def headers(p):
    keys = ("version", "grant", "generation")
    return keys + ("store", "revision") if p["version"] == PROJECTED else keys


def descriptor(name):
    path = ROOT / name
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    check(0 < info.st_size <= 1024)
    return decode(path.read_bytes())


def window():
    g = descriptor("standing.json")
    s = descriptor("snapshot.json")
    issued, end, at = g["issued"], g["expires"], s["snapshot_at"]
    now = time.time()
    check(type(issued) is type(end) is type(at) is int)
    check(0 < issued <= at <= now < min(end, at + 300) and end <= issued + 3600)
    check(type(g["limit"]) is int)
    version = g["version"]
    check(version in (WINDOW, PROJECTED))
    fields = {"grant", "generation", "snapshot_at", "snapshot_sha256"}
    extra = {}
    if version == PROJECTED:
        fields.update(("store", "revision"))
        store = UUID(g["store"])
        check(store.version == 4 and str(store) == g["store"] == s["store"])
        check(type(s["revision"]) is int and 0 <= s["revision"] < 2**53)
        check_generation(s["generation"])
        extra["store"] = g["store"]
    check(g == dict(**extra, version=version, grant=g["grant"], issued=issued, expires=end,
                    host=socket.gethostname(), boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                    caller="cog", channel="console", dataset="lab-synthetic", contract=CONTRACT,
                    source=SOURCE, adapter=ADAPTER, limit=10))
    check(set(s) == fields)
    check(s["grant"] == g["grant"] and re.fullmatch("[a-f0-9]{64}", s["snapshot_sha256"]))
    for value in (g["grant"], s["generation"]):
        uid = UUID(value)
        check(uid.version == 4 and str(uid) == value)
    return dict(**s, version=version, issued=issued, expires=end)


def address(p):
    return ROOT / "peer" / ("window.sock" if "grant" in p else "query.sock")


def permit():
    root = ROOT.lstat()
    check(stat.S_ISDIR(root.st_mode) and root.st_uid == 0 and not root.st_mode & 0o022)
    try:
        (ROOT / "standing.json").lstat()
    except FileNotFoundError:
        pass
    else:
        check(not os.path.lexists(ROOT / "permit.json"))
        return window()

    path = ROOT / "permit.json"
    for item, kind in ((ROOT, stat.S_ISDIR), (path, stat.S_ISREG)):
        info = item.lstat()
        check(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    check(0 < info.st_size <= 512)
    p = decode(path.read_bytes())
    check(set(p) == {"request_id", "snapshot_sha256", "snapshot_at", "expires"})
    uid = UUID(p["request_id"])
    check(uid.version == 4 and str(uid) == p["request_id"])
    check(re.fullmatch("[a-f0-9]{64}", p["snapshot_sha256"]))
    at, end = p["snapshot_at"], p["expires"]
    check(type(at) is type(end) is int and 0 < at <= time.time() < end <= at + 300)
    return p


def current(expected):
    try:
        return permit() == expected
    except (OSError, ValueError, AttributeError, TypeError, KeyError, RecursionError):
        return False


def offer(profile, interaction):
    if profile != "cog" or interaction != CONSOLE_DIALOGUE or sys.platform != "linux":
        return None
    try:
        p = permit()
        peer = ROOT / "peer"
        info = peer.lstat()
        uid = identities()
        check(stat.S_ISDIR(info.st_mode) and info.st_uid == uid and not info.st_mode & 0o022)
        sock = address(p).lstat()
        check(stat.S_ISSOCK(sock.st_mode) and sock.st_uid == uid)
        return p
    except (OSError, ValueError, AttributeError, TypeError, KeyError, RecursionError):
        return None


def review(raw, p, started, now):
    check(0 < len(raw) <= 1024)
    obj = decode(raw)
    if "grant" in p:
        for key in headers(p):
            check(type(obj[key]) is type(p[key]) and obj.pop(key) == p[key])
    fixed = dict(contract=CONTRACT, scope="all", dataset="lab-synthetic",
                 request_id=p["request_id"], physical_verification="unknown",
                 source_sha256=SOURCE, adapter_sha256=ADAPTER,
                 snapshot_at=p["snapshot_at"], snapshot_sha256=p["snapshot_sha256"])
    check(all(obj.get(k) == v for k, v in fixed.items()))
    at, seen = obj["snapshot_at"], obj["observed_at"]
    check(type(at) is type(seen) is int and at <= started <= seen <= now < p["expires"]
          and now - started < 5 and now - at <= 300)
    keys = set(fixed) | {"status", "coverage", "observed_at"}
    if obj["status"] == "ok":
        check(set(obj) == keys | {"units", "distinct_ids"} and obj["coverage"] == "complete")
        units, ids = obj["units"], obj["distinct_ids"]
        check(type(units) is type(ids) is int and 0 <= ids <= units < 2**53
              and bool(ids) == bool(units))
    else:
        check(set(obj) == keys and obj["status"] in ERRORS and obj["coverage"] == "unknown")
    return {k: v for k, v in obj.items() if k not in
            ("source_sha256", "adapter_sha256", "snapshot_sha256", "request_id")}


async def query(profile, interaction, expected, arguments):
    try:
        check(expected is not None and len(arguments) <= 64 and json.loads(arguments) == {})
        check(offer(profile, interaction) == expected)
        started = int(time.time())
        bound = expected
        if "grant" in expected:
            bound = dict(expected, request_id=str(uuid4()))
        request = dict(contract=CONTRACT, scope="all", request_id=bound["request_id"])
        if "grant" in expected:
            request.update({k: expected[k] for k in headers(expected)})
        async with asyncio.timeout(5):
            loop = asyncio.get_running_loop()
            with socket.socket(socket.AF_UNIX) as conn:
                conn.setblocking(False)
                await loop.sock_connect(conn, str(address(expected)))
                creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                check(struct.unpack("3i", creds)[1] == identities() and current(expected))
                await loop.sock_sendall(conn, json.dumps(request).encode())
                conn.shutdown(socket.SHUT_WR)
                data = bytearray()
                while chunk := await loop.sock_recv(conn, 1025 - len(data)):
                    data.extend(chunk)
                    check(len(data) <= 1024)
            result = review(bytes(data), bound, started, int(time.time()))
            check(current(expected))
            logging.getLogger(__name__).info("Inventory request=%s status=%s",
                                             bound["request_id"], result["status"])
            return result
    except TimeoutError:
        return {"status": "timeout", "coverage": "unknown"}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return {"status": "unavailable", "coverage": "unknown"}


FRESHNESS = (
    "Current spare totals require a successful complete inventory_available observation "
    "in this turn. An offer is not a result. Without one, say current synthetic availability "
    "is unknown and give no counts. Physical uncertainty alone does not qualify stale records."
)
UNKNOWN = "I can’t verify current synthetic inventory availability. Physical availability is unknown."

# A narrow backstop for the supported all-stock question and recognizable
# count claims. Never route actions, expand a query's scope or parse numbers
# from assistant text. Preserve unrelated dialogue and explicit recall.
_AGGREGATE = re.compile(
    r"(?:please )?(?:how many (?:confirmed )?spare(?:s| (?:robotics )?(?:components|parts|units))"
    r"(?: (?:do we|do i|are there|are|have we))?(?: currently)?(?: have)?"
    r"(?: available| in stock| in inventory| on hand)?(?: now| right now| today| currently)?"
    r"|(?:what is |what's )?(?:the |our )?(?:current )?(?:confirmed )?spare (?:count|total|availability))"
)
_FOLLOW_UP = re.compile(r"(?:check again|and now|what about now|how many now|now)")
_STOCK_CLAIM = re.compile(
    r"\b(?:synthetic (?:lab )?inventory (?:reports|shows|lists|has)|"
    r"(?:current|latest) (?:synthetic )?(?:inventory|stock)|"
    r"distinct component ids?|(?:confirmed )?spare (?:units?|components?|parts?))\b"
)
_RECALL = re.compile(
    r"^(?:what (?:did|was|were)|how many .{0,60} (?:were|did)|repeat|rephrase|summarize|quote)\b"
)


def ground(message, response, observation):
    """Render supported totals from the reviewed exchange before recording a turn."""
    question = " ".join(message.casefold().split()).strip(" .?!")
    if not _AGGREGATE.fullmatch(question):
        # Avoid replacing unrelated answers (including design discussions)
        # with a stock report. A narrower query cannot use all-stock totals.
        answer = " ".join(response.casefold().replace("*", "").split())
        follow_up = _FOLLOW_UP.fullmatch(question)
        recall = _RECALL.search(question) and not re.search(
            r"\b(?:now|current|currently|today)\b", question)
        if recall or not (_STOCK_CLAIM.search(answer) and
                          (follow_up or re.search(r"\b(?:spares?|inventory|stock)\b", question))):
            return response
        if not follow_up:
            if not re.search(r"\b(?:how many|count|total|available|availability|currently|now)\b", question):
                return response
            return UNKNOWN
    if not observation or observation.get("status") != "ok" or observation.get("coverage") != "complete":
        return UNKNOWN
    units, ids = observation.get("units"), observation.get("distinct_ids")
    if not (type(units) is type(ids) is int and 0 <= ids <= units < 2**53
            and bool(ids) == bool(units)):
        return UNKNOWN
    return (f"The synthetic inventory reports {units} spare unit{'s' if units != 1 else ''} "
            f"across {ids} distinct component ID{'s' if ids != 1 else ''}. "
            "Physical availability is unknown.")
