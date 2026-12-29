"""Mirrored inventory maintenance transport. All authority comes from the operator."""
import json
import re
import stat
import time
from uuid import UUID

from .maintenance import Order, Pins, canonical, digest, require


def pin(value):
    require(type(value) is str and re.fullmatch("[0-9a-f]{64}", value))
    return value


def trusted(path, limit):
    for item, kind in ((path.parent, stat.S_ISDIR), (path, stat.S_ISREG)):
        info = item.lstat()
        require(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    require(0 < info.st_size <= limit)
    return path.read_bytes()


def mandate(order, pins, *, image, bundle, controller, pair, batch, control, retry=None):
    order.validate(int(time.time()))
    pins.validate()
    require(re.fullmatch("[a-z0-9]{1,20}", batch) and pins.source != control)
    m = dict(contract="inventory-maintenance-repair-v1", assignment=order.assignment,
                root=dict(run=order.run, task=order.task), job=order.job, pins=vars(pins),
                expires=order.expires, attempts=order.attempts, micro_usd=order.micro_usd,
                suite="inventory-export-v3", suite_sha256=order.suite_sha256,
                baseline=pins.source, path="inventory.py", image=pin(image), bundle=pin(bundle),
                controller=pin(controller), request=pin(pair), batch=batch, control=pin(control),
                model="gpt-6-luna", max_input=272000, max_output=16384,
                input_nano_usd=125, output_nano_usd=500)

    if retry is not None:
        # A separate one-shot grant, never a continuation of the old task.
        require(set(retry) == {"assignment", "controller", "packet", "source", "request"}
                and str(UUID(retry["assignment"])) == retry["assignment"]
                and retry["assignment"] != order.assignment and order.attempts == 1
                and order.micro_usd <= 42192 and retry["source"] != pins.source)
        for key in ("controller", "packet", "source", "request"):
            pin(retry[key])
        m.update(contract="inventory-maintenance-retest-v1", retry=retry)
    return m


def origin(m):
    if "retry" in m:
        return m["retry"]["source"], m["retry"]["request"]
    return m["baseline"], m["request"]


def check_history(m, record, data):
    """Only an exact, independently pinned, isolated self-test failure qualifies."""
    retry = m["retry"]
    g = record["grant"]
    prior = record["evidence"]["prior"]
    require(type(data) is bytes and 0 < len(data) <= 65536 and b"\0" not in data
            and g["contract"] == "inventory-maintenance-draft-v1"
            and g["path"] == m["path"] and g["suite"] == m["suite"]
            and type(g["owner"]["run"]) is int and g["owner"]["run"] > 48
            and str(UUID(g["owner"]["task"])) == g["owner"]["task"])
    require(digest(canonical(record)) == retry["packet"] and record["request"] == retry["request"]
            and g["assignment"] == retry["assignment"] and g["slot"] == 1
            and g["job"] == m["job"] and g["owner"]["run"] < m["root"]["run"]
            and g["owner"]["task"] != m["root"]["task"] and g["bundle"] == m["bundle"]
            and g["parent"] == m["baseline"] and g["request"] == m["request"]
            and g["source"] == retry["source"] == digest(data) and len(data) == g["size"]
            and digest(canonical(g) + b"\n" + data) == record["submission"]
            and record["verdict"] == "fail" and not record["summary"]["failed"]
            and not record["summary"]["inconclusive"] and prior["lifecycle"] is True
            and not prior["failures"] and prior["self_test"] == 1)


def load(directory, task, image):
    require(str(UUID(task)) == task)
    raw = trusted(directory / ("repair-" + task + ".json"), 4096).removesuffix(b"\n")
    m = json.loads(raw)
    order = Order(m["assignment"], m["job"], m["root"]["run"], task, m["expires"],
                  m["attempts"], m["micro_usd"], m["suite_sha256"])
    from . import availability_contract as available
    if m.get("contract") == available.CONTRACT:
        expected = available.mandate(order, image, m["controller"])
        require(raw == canonical(expected))
        return expected, order
    expected = mandate(order, Pins(**m["pins"]), image=image, bundle=m["bundle"],
                       controller=m["controller"], pair=m["request"], batch=m["batch"],
                       control=m["control"], retry=m.get("retry"))
    require(raw == canonical(expected))
    return expected, order


def edge(m, slot, owner, parent, request):
    require(type(slot) is int and 1 <= slot <= m["attempts"]
            and set(owner) == {"task", "run"} and type(owner["run"]) is int
            and 48 < owner["run"] < 2**63 and str(UUID(owner["task"])) == owner["task"]
            and UUID(owner["task"]).version == 4 and owner["task"] != m["assignment"])
    if slot == 1:
        require(owner == m["root"] and (parent, request) == origin(m))
    return dict(slot=slot, owner=owner, mandate=digest(canonical(m)),
                parent=pin(parent), request=pin(request))


def revision(m, header, data):
    require(type(data) is bytes and 0 < len(data) <= 65536 and b"\0" not in data
            and data.decode("utf-8").strip())
    source = digest(data)
    require(source not in (header["parent"], m["baseline"]))
    from . import availability_contract as available
    kind = available.DRAFT if m["contract"] == available.CONTRACT else "inventory-maintenance-draft-v1"
    grant = dict(contract=kind, assignment=m["assignment"],
                 job=m["job"], source=source, size=len(data), path=m["path"],
                 suite=m["suite"], bundle=m["bundle"], **header)
    return grant, canonical(grant) + b"\n" + data
