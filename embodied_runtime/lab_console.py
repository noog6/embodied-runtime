"""Local inventory client shared by authorized operator channels."""
import asyncio
import json
import os
import pwd
import re
import shlex
import socket
import struct

PROTOCOL = "lab.v1"
SOCKET = "/run/refactory-lab/service.sock"
HELP = ('lab available | lab list [offset] | lab find "text or lot ID" | '
        'lab receive N "item" "location" [additional LOT] | '
        'lab update LOT quantity|location|condition|assignment VALUE | '
        'lab receipt REQUEST. Use "" to clear assignment.')


def enabled():
    return os.environ.get("LAB_INVENTORY") == PROTOCOL


def route(command):
    parts = command.split(maxsplit=1)
    if parts[:1] == ["lab"]:
        try:
            tokens = shlex.split(command)
            if len(tokens) > 1 and tokens[1] in {"draft", "finish", "recent", "intake", "facts", "totals"}:
                return "lab help"
        except ValueError:
            return "lab help"
        return command
    if enabled() and len(parts) == 2 and parts[0].lower() == "ask":
        if os.getenv("LAB_TOOLS") == "v3":
            return None
        if os.getenv("LAB_CONVERSATION") in ("console", "both"):
            from .lab_dialogue import parse
            return parse(parts[1])
        from .inventory_query import _AGGREGATE
        question = " ".join(parts[1].casefold().split()).strip(" .?!")
        if _AGGREGATE.fullmatch(question):
            return "lab available"
    return None


def exchange(command, origin):
    uid = pwd.getpwnam("refactory-lab").pw_uid
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(4)
        peer.connect(SOCKET)
        if struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != uid:
            raise ValueError
        wire = json.dumps([PROTOCOL, origin, command]).encode() + b"\n"
        if len(wire) > 8192:
            raise ValueError
        peer.sendall(wire)
        with peer.makefile("rb") as stream:
            raw = stream.readline(65537)
    if not raw.endswith(b"\n") or len(raw) > 65536:
        raise ValueError
    protocol, token, text = json.loads(raw)
    if (protocol != PROTOCOL or token != origin or not isinstance(text, str)
            or not text or not all(line.isprintable() for line in text.split("\n"))):
        raise ValueError
    return "Lab Inventory • production\n" + text


async def execute(profile, command, origin):
    if profile != "cog" or not enabled():
        return "Production inventory disabled."
    if os.getenv("LAB_CONVERSATION") in ("console", "both"):
        from .lab_dialogue import HELP as guidance
        if command == guidance:
            return guidance
    if command.strip() == "lab help":
        return HELP
    if not re.fullmatch("[a-f0-9]{32}", origin) or not command.isprintable() or len(command) > 512:
        return "Invalid request. " + HELP
    try:
        return await asyncio.wait_for(asyncio.to_thread(exchange, command, origin), 6)
    except (OSError, KeyError, ValueError, TypeError, RecursionError, asyncio.TimeoutError):
        if command.split()[1:2] in (["receive"], ["update"], ["amend"], ["classify"], ["finish"], ["recent"], ["intake"]):
            return f"Commit unknown. Check lab receipt {origin} before any retry."
        return "Production inventory unavailable. No current result."
