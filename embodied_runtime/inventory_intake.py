"""Explicit local console effects for an independently authorized synthetic writer."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import struct
import sys
import time
from uuid import UUID

from .inventory_query import check, decode

ROOT = Path("/run/refactory-intake")
CONTRACT = "inventory.receive.v1"
DATASET = "lab-intake-synthetic"
USAGE = ('Synthetic intake only. Use inventory receive 4 "ESP32 boards" "Blue drawer" '
         'or inventory receipt <original-request-id>. No request sent.')


def uuid4_text(value):
    check(type(value) is str and str(UUID(value)) == value and UUID(value).version == 4)
    return value


def parse(command, origin):
    check(len(command) <= 512 and command.isprintable())
    lookup = re.fullmatch(r"inventory receipt ([0-9a-f]{32})", command)
    if lookup:
        return lookup[1], None
    match = re.fullmatch(r'inventory receive ([1-9][0-9]{0,3}) "([^"]{1,80})" "([^"]{1,80})"'
                         r'(?: additional ([a-f0-9-]{36}))?', command)
    check(match and re.fullmatch("[0-9a-f]{32}", origin))
    quantity, name, location, extra = match.groups()
    check(int(quantity) <= 1000)
    for field in (name, location):
        check(field == field.strip() and any(c.isalnum() for c in field))
    return origin, dict(name=name, location=location, quantity=int(quantity),
                        additional=uuid4_text(extra) if extra else None)


def authority():
    import pwd
    cog, writer = (pwd.getpwnam(user).pw_uid for user in ("cog", "refactory-intake"))
    check(cog == os.geteuid() and len({0, cog, writer}) == 3)
    path = ROOT / "grant.json"
    for p, uid, kind in ((ROOT, 0, stat.S_ISDIR), (path, 0, stat.S_ISREG),
                         (ROOT/"peer", writer, stat.S_ISDIR),
                         (ROOT/"peer/receive.sock", writer, stat.S_ISSOCK)):
        info = p.lstat()
        check(kind(info.st_mode) and info.st_uid == uid)
        if p == path:
            check(0 < info.st_size <= 1024)
        check(not info.st_mode & (0o007 if kind is stat.S_ISSOCK else 0o022))
    g = decode(path.read_bytes())
    check(set(g) == {"contract", "dataset", "profile", "channel", "store", "grant",
                     "issued", "expires", "release", "limit", "units"})
    check((g["contract"], g["dataset"], g["profile"], g["channel"]) ==
          (CONTRACT, DATASET, "cog", "console"))
    uuid4_text(g["store"])
    uuid4_text(g["grant"])
    check(re.fullmatch("[a-f0-9]{64}", g["release"]))
    check(type(g["issued"]) is type(g["expires"]) is type(g["limit"]) is type(g["units"]) is int)
    check(0 < g["issued"] <= time.time() < g["expires"] <= g["issued"]+3600)
    check(1 <= g["limit"] <= 100 and 1 <= g["units"] <= 10000)
    return g, writer


def review(reply, request):
    fixed = {k: v for k, v in request.items() if k != "payload"}
    check(all(reply[k] == v for k, v in fixed.items()))
    base = set(fixed) | {"status"}
    status = reply["status"]
    p = request["payload"]
    if status == "recorded":
        check(set(reply) == base | {"lot", "revision", "digest", "recorded_release"})
        check(type(reply["revision"]) is int and 0 < reply["revision"] < 2**53)
        for key in ("digest", "recorded_release"):
            check(re.fullmatch("[a-f0-9]{64}", reply[key]))
        if p is not None:
            canonical = json.dumps(p, sort_keys=True, separators=(",", ":")).encode()
            check(hashlib.sha256(canonical).hexdigest() == reply["digest"])
        lot = uuid4_text(reply["lot"])
        detail = f'{p["quantity"]} units, ' if p else ''
        return (f'Synthetic receipt {request["origin"]}. Recorded {detail}lot {lot}, '
                f'revision {reply["revision"]}. Untested and unassigned at intake. '
                'No confirmed spares added.')
    if status == "confirm_additional":
        check(p is not None and set(reply) == base | {"lot"})
        lot = uuid4_text(reply["lot"])
        return (f'Matching synthetic lot {lot}. No change. Only for another shipment, '
                f'repeat the command with additional {lot} after the location.')
    check(set(reply) == base)
    if p is None and status == "not_found":
        return "No receipt found in this store. Reconcile before resubmitting."
    check(p is not None and status in ("conflict", "limit"))
    return f"Synthetic intake {status}. No new lot recorded."


async def execute(profile, command, origin):
    if profile != "cog" or sys.platform != "linux":
        return "Inventory intake unavailable."
    try:
        key, payload = parse(command, origin)
    except (ValueError, TypeError):
        return USAGE
    try:
        g, writer = authority()
        request = dict(contract=CONTRACT, dataset=DATASET, grant=g["grant"], store=g["store"],
                       release=g["release"], origin=key, payload=payload)
        raw = json.dumps(request, ensure_ascii=False).encode()
        check(len(raw) <= 2048)
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(5):
            with socket.socket(socket.AF_UNIX) as conn:
                conn.setblocking(False)
                await loop.sock_connect(conn, str(ROOT/"peer/receive.sock"))
                cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                check(struct.unpack("3i", cred)[1] == writer and authority() == (g, writer))
                await loop.sock_sendall(conn, raw)
                conn.shutdown(socket.SHUT_WR)
                data = bytearray()
                while chunk := await loop.sock_recv(conn, 1025-len(data)):
                    data.extend(chunk)
                    check(len(data) <= 1024)
            message = review(decode(bytes(data)), request)
            check(authority() == (g, writer))
            return message
    except (OSError, TypeError, ValueError, AttributeError, KeyError, RecursionError):
        return f"Intake unverified. Do not resubmit. Check inventory receipt {key}."
