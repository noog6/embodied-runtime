"""Small text operations on an already resolved Job workspace."""
from fnmatch import fnmatchcase

from .cognition import CognitionToolDefinition
from .jobs.workspace import WorkspaceConflictError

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
    "workspace_range": ("Read a smaller text page at a Unicode character offset.",
                        dict(path=_PATH, offset_chars=dict(type="integer", minimum=0),
                             max_chars=dict(type="integer", minimum=1, maximum=32000))),
    "workspace_diff": ("Preview one unique exact substitution against content_version. No write.",
                       _CHANGE),
    "workspace_edit": ("Only with write authority. Replace one unique exact old_text in the "
                       "version read. Empty new_text deletes the match. One atomic publication.",
                       _CHANGE),
}
READS = tuple(k for k in _SPECS if k != "workspace_edit")


def definition(name, *, bound):
    description, fields = _SPECS[name]
    if not bound:
        fields = dict(job=dict(type="string", minLength=1, maxLength=200), **fields)
    return CognitionToolDefinition(name=name, description=description, parameters=dict(
        type="object", properties=fields, required=list(fields), additionalProperties=False))


def execute(store, owner, name, args):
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
        elif type(value) is not int or not 0 <= value <= spec.get("maximum", 262144):
            raise ValueError("invalid integer")
    if name in ("workspace_diff", "workspace_edit"):
        return store.revise(owner, **args, preview=name == "workspace_diff")
    if name == "workspace_range":
        page = store.read(owner, **args)
        return dict(status="ok", content=page.content, content_version=page.content_version,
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
