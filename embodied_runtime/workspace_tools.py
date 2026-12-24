"""Small text operations on an already resolved Job workspace."""
from fnmatch import fnmatchcase
import json

from .cognition import CognitionToolDefinition
from .operator_limits import OperatorLimits
from .jobs.workspace import (
    MAX_ARTIFACT_BYTES, WorkspaceConflictError, WorkspaceDurabilityError, WorkspaceError, WorkspaceQuotaError,
)

_PATH = dict(type="string", minLength=1, maxLength=240)
_CHANGE = dict(path=_PATH, expected_version=dict(type="string", minLength=64, maxLength=64),
               old_text=dict(type="string", minLength=1, maxLength=32000),
               new_text=dict(type="string", maxLength=32000))
_SPECS = {
    "workspace_search": ("Find literal case-sensitive text in matching files recursively. "
                         "Use * for all paths. Returns bounded excerpts and character offsets.",
                         dict(pattern=_PATH, query=dict(type="string", minLength=1, maxLength=512))),
    "workspace_glob": ("List matching files recursively. Shell wildcards match across /.",
                       dict(pattern=_PATH)),
    "workspace_range": ("Read a Unicode slice. For a full next page use workspace_read at next_offset_chars.",
                        dict(path=_PATH, offset_chars=dict(type="integer", minimum=0),
                             max_chars=dict(type="integer", minimum=1))),
    "workspace_diff": ("Preview one unique exact substitution against content_version. No write.",
                       _CHANGE),
    "workspace_edit": ("Only with write authority. Replace one unique exact old_text in the "
                       "version read. Empty new_text deletes the match. One atomic publication.",
                       _CHANGE),
}
READS = tuple(k for k in _SPECS if k != "workspace_edit")


EDIT_MANY = CognitionToolDefinition(
    name="workspace_edit_many",
    description="Operator only. Edit 2–4 explicitly authorized distinct files of one Job. "
                "One unique replacement per version. 32,000 total replacement characters. "
                "Preflight all, then publish and read back in order. Partial completion possible. "
                "Check each receipt before resuming. Never replay a successful edit.",
    parameters=dict(type="object", additionalProperties=False, required=["job", "edits"],
                    properties=dict(job=dict(type="string", minLength=1, maxLength=200),
                                    edits=dict(type="array", minItems=2, maxItems=4,
                                               items=dict(type="object", properties=_CHANGE,
                                                          required=list(_CHANGE),
                                                          additionalProperties=False)))))


def quota(store, owner):
    try:
        return dict(status="ok", **store.quota(owner))
    except (AttributeError, WorkspaceError, OSError, TypeError):
        # Listing remains useful even when a subtree cannot be accounted for.
        return dict(status="unavailable")


def edit_many(store, owner, args, limit):
    edits = args.get("edits")
    if (args.keys() != {"edits"} or type(edits) is not list or not 2 <= len(edits) <= 4
            or any(type(e) is not dict or e.keys() != _CHANGE.keys()
                   or any(type(value) is not str for value in e.values())
                   or not 1 <= len(e["path"]) <= 240 for e in edits)
            or len({e["path"] for e in edits}) != len(edits)
            or sum(len(e["new_text"]) for e in edits) > min(32000, limit)):
        raise ValueError("invalid edit set")
    items = [dict(path=e["path"], status="untouched") for e in edits]
    for preview in (True, False):
        for item, edit in zip(items, edits, strict=True):
            try:
                receipt = execute(store, owner, "workspace_diff" if preview else "workspace_edit", edit)
                if preview:
                    continue
                item.update(receipt)
                if not (receipt["published"] and receipt["durability_confirmed"]
                        and receipt["readback"] == "content_match"):
                    return dict(status="verification_incomplete", items=items)
                continue
            except WorkspaceDurabilityError:
                item.update(status="indeterminate", published=True, durability_confirmed=False)
                return dict(status="indeterminate", items=items)
            except WorkspaceConflictError:
                item.update(status="rejected", reason="version_changed_or_target_not_unique")
            except WorkspaceQuotaError:
                item.update(status="rejected", reason="workspace_quota_exceeded")
            except (WorkspaceError, ValueError, OSError, TypeError):
                item.update(status="rejected", reason="invalid_or_unavailable")
            return dict(status="partial" if items[0]["status"] == "applied" else "rejected",
                        stage="preview" if preview else "publication", items=items)
    return dict(status="applied", published=True, durability_confirmed=True, items=items)


def definition(name, *, bound, page_chars=OperatorLimits().workspace_read_chars):
    description, fields = _SPECS[name]
    if name == "workspace_range":
        fields = dict(fields, max_chars=dict(fields["max_chars"], maximum=page_chars))
    if not bound:
        fields = dict(job=dict(type="string", minLength=1, maxLength=200), **fields)
    return CognitionToolDefinition(name=name, description=description, parameters=dict(
        type="object", properties=fields, required=list(fields), additionalProperties=False))


def check_page(result, previous):
    """Do not join a later page to a different version in this episode."""
    page = result["artifact"]
    if page["offset_chars"]:
        for item in reversed(previous):
            if item.capability not in ("workspace_read", "workspace_range") or item.status != "ok":
                continue
            prior = json.loads(item.runtime_result)
            old = prior["artifact"]
            if prior["job"]["id"] != result["job"]["id"] or old["path"] != page["path"]:
                continue
            if old["content_version"] != page["content_version"]:
                return dict(status="rejected", reason="workspace_version_changed",
                            recovery="Discard the earlier pages and reread from offset zero in a fresh episode.")
            break
    if page["truncated"]:
        result["paging"] = ("For the next page use workspace_read at next_offset_chars. "
                            "Combine only matching content_version values. If blocked, report "
                            "the missing range without appending another progress note.")
    return result


def execute(store, owner, name, args, *, page_chars=OperatorLimits().workspace_read_chars):
    fields = _SPECS[name][1]
    if args.keys() != fields.keys():
        raise ValueError("unexpected arguments")
    for key, spec in fields.items():
        value = args[key]
        if spec["type"] == "string":
            if (type(value) is not str or not spec.get("minLength", 0) <= len(value) <= spec["maxLength"]
                    or "\0" in value):
                raise ValueError("invalid text")
            value.encode("utf-8")
        elif key == "max_chars":
            if type(value) is not int or not 1 <= value <= page_chars:
                return dict(status="rejected", reason="invalid_max_chars",
                            configured_page_chars=page_chars,
                            recovery=f"Use 1..{page_chars} or workspace_read at the same offset.")
        elif type(value) is not int or not 0 <= value <= MAX_ARTIFACT_BYTES:
            return dict(status="rejected", reason="invalid_read_offset")
    if name in ("workspace_diff", "workspace_edit"):
        return store.revise(owner, **args, preview=name == "workspace_diff")
    if name == "workspace_range":
        page = store.read(owner, **args)
        return dict(status="ok", offset_chars=page.offset_chars, content=page.content,
                    content_version=page.content_version,
                    next_offset_chars=page.next_offset_chars, truncated=page.truncated,
                    total_chars=page.total_chars)
    return _find(store, owner, **args)


def _find(store, owner, pattern, query=None):
    # Traverse only validated entries. Bound both output and directories visited,
    # including externally populated trees with no matches.
    dirs = [""]
    hits = []
    pages = files = 0
    while dirs:
        directory = dirs.pop()
        cursor = None
        while True:
            if pages >= 64 or files >= 128:
                return dict(status="ok", matches=hits, truncated=True)
            listing = store.list_entries(owner, directory, cursor)
            pages += 1
            for entry in listing.entries:
                if entry.kind == "directory":
                    dirs.append(entry.path)
                    continue
                files += 1
                if files > 128:
                    return dict(status="ok", matches=hits, truncated=True)
                if not fnmatchcase(entry.path, pattern):
                    continue
                meta = dict(path=entry.path, content_version=entry.content_version)
                if query is None:
                    hits.append(meta)
                elif entry.kind == "file":
                    offset = 0
                    while True:
                        page = store.read(owner, entry.path, offset)
                        if page.content_version != entry.content_version:
                            raise WorkspaceConflictError("file changed while searching")
                        start = 0
                        while (at := page.content.find(query, start)) >= 0:
                            hits.append(dict(meta, offset_chars=offset + at,
                                             excerpt=page.content[max(0, at-80):at+160]))
                            if len(hits) >= 24:
                                return dict(status="ok", matches=hits, truncated=True)
                            start = at + len(query)
                        if not page.truncated:
                            break
                        offset = page.next_offset_chars - len(query) + 1
                if len(hits) >= 24:
                    return dict(status="ok", matches=hits, truncated=True)
            cursor = listing.next_cursor
            if cursor is None:
                break
    return dict(status="ok", matches=hits, truncated=False)
