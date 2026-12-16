"""Reconcile trusted package seeds against a private, offline deployment candidate."""

from dataclasses import asdict
from pathlib import Path
import re
import tomllib

from .jobs import JobTriggerType, SQLiteJobStore
from .jobs.procedure import ProcedureProposal
from .memory import NewMemoryLink, NewMemoryPayload, SQLiteMemoryStore


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected nonempty bootstrap text")
    return value.strip()


def _strings(items):
    if not isinstance(items, list):
        raise ValueError("expected a list of strings")
    return [_text(item) for item in items]


def _read(directory: Path, category: str, required: set, optional: set):
    records = {}
    for path in sorted((directory / category).glob("*.toml")):
        row = tomllib.loads(path.read_text(encoding="utf-8"))
        if required - row.keys() or row.keys() - required - optional:
            raise ValueError(f"invalid fields in {path.name} ({category})")
        key = row["job" if category == "schedules" else "id"]
        if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", key):
            raise ValueError(f"invalid {category} key")
        if key in records:
            raise ValueError(f"duplicate {category} key: {key}")
        if type(row.get("enabled", False)) is not bool:
            raise ValueError(f"invalid enabled flag: {key}")
        records[key] = row
    return records


def _merge(label, base, live, desired):
    if live == desired or live == base:
        return desired
    if desired == base:
        return live
    raise ValueError(f"conflict: local and package edits to {label}")


def _job(store, key, spec, previous, changes):
    desired = dict(name=_text(spec.get("name", key)), description=_text(spec["purpose"]),
                   enabled=spec.get("enabled", False))
    if previous is None:
        if any(job.name == desired["name"] for job in store.list_jobs()):
            raise ValueError(f"unmanaged Job name already exists: {key}")
        job = store.create_job(**desired)
        changes.append(f"create Job {key}")
    else:
        job = store.get_job(previous["id"])
        if not job or job.created_at.isoformat() != previous["created"]:
            raise ValueError(f"missing or replaced Job: {key}")
        for field, value in desired.items():
            current = getattr(job, field)
            merged = _merge(f"{key}.{field}", previous["fields"][field], current, value)
            if merged != current:
                changes.append(f"update Job {key}.{field}")
                if field == "enabled":
                    store.set_job_enabled(job.id, merged)
                else:
                    store.update_job_definition(job.id, **{field: merged})
    return dict(id=job.id, created=job.created_at.isoformat(), fields=desired)


def _schedule(store, job_id, key, spec, previous, changes):
    if previous == spec:
        return  # An operator can also disable or remove a local trigger.
    enabled = spec.get("enabled", False)
    event = spec.get("trigger")
    if previous and previous.get("trigger") != event:
        raise ValueError(f"changing trigger kind requires manual migration: {key}")
    if "trigger" in spec:
        if spec.keys() - {"job", "trigger", "enabled"}:
            raise ValueError("event and wall-clock schedules are mutually exclusive")
        kind = JobTriggerType(_text(event))
        current = store.get_trigger(job_id, kind)
        if current and previous is None:
            raise ValueError(f"existing unmanaged trigger: {key}")
        if previous and not current:
            raise ValueError(f"locally removed trigger: {key}")
        store.set_trigger(job_id, kind, enabled=enabled)
    else:
        current = store.get_schedule(job_id)
        if current and previous is None:
            raise ValueError(f"existing unmanaged schedule: {key}")
        if previous and not current:
            raise ValueError(f"locally removed schedule: {key}")
        if "minute" in spec and "local_time" in spec:
            raise ValueError("choose minute or local_time")
        fields = dict(local_time=spec.get("local_time"), minute=spec.get("minute"),
                      timezone=spec.get("timezone", "UTC"), enabled=enabled)
        if previous:
            for field, value in fields.items():
                default = {"timezone": "UTC", "enabled": False}.get(field)
                fields[field] = _merge(f"{key}.{field}", previous.get(field, default),
                                       getattr(current, field), value)
        cadence = "hourly" if fields["minute"] is not None else "daily"
        store.set_schedule(job_id, cadence=cadence, **fields)
    changes.append(f"configure schedule {key}")


def reconcile(directory, state, profile, args, records, changes):
    """Mutate only the staged copy. Removed seeds never delete runtime records."""
    jobs = _read(directory, "jobs", {"id", "purpose"}, {"name", "enabled", "procedure", "requires"})
    memories = _read(directory, "memories", {"id", "summary"}, {"source"})
    procedures = _read(directory, "procedures", {"id", "steps"}, set())
    schedules = _read(directory, "schedules", {"job"}, {
        "enabled", "trigger", "local_time", "minute", "timezone",
    })
    if schedules.keys() - jobs.keys():
        raise ValueError("schedule references unknown Job")
    for item in procedures.values():
        if not _strings(item["steps"]):
            raise ValueError("empty procedure")
    if jobs and not args.jobs_enabled or memories and not args.memory_enabled:
        raise ValueError("enable stores required by bootstrap records")
    if memories:
        with SQLiteMemoryStore(state / "memory.sqlite3") as store:
            for key, spec in memories.items():
                summary = _text(spec["summary"])
                source = _text(spec.get("source", key))
                old = records["memories"].get(key)
                if old:
                    memory = store.get_memory(old)
                    if not memory or memory.record.summary != records["summaries"][key]:
                        raise ValueError(f"missing or replaced memory: {key}")
                    if summary != memory.record.summary:
                        changes.append(f"keep original seed memory {key}")
                    continue
                matches = store.find_entities_exact(profile.name)
                if len(matches) > 1:
                    raise ValueError("ambiguous profile entity")
                entity = matches[0] if matches else store.create_entity("agent", profile.name)
                memory = store.create_memory(
                    "fact", summary, source_kind="bootstrap", source_label=source,
                    links=[NewMemoryLink(entity.id, "subject")],
                    payloads=[NewMemoryPayload("text", "text/plain", summary)],
                )
                records["memories"][key] = memory.record.id
                records["summaries"][key] = summary
                changes.append(f"seed memory {key}")
    if jobs:
        with SQLiteJobStore(state / "jobs.sqlite3") as store:
            for key, spec in jobs.items():
                previous = records["jobs"].get(key)
                record = _job(store, key, spec, previous, changes)
                records["jobs"][key] = record
                job_id = record["id"]
                # Procedure identity includes trigger and wall-clock settings.
                before = store.focus_definition_identity(job_id)
                if key in schedules:
                    schedule = schedules[key]
                    _schedule(store, job_id, key, schedule, records["schedules"].get(key), changes)
                    records["schedules"][key] = schedule
                definition_changed = before != store.focus_definition_identity(job_id)
                if previous:
                    definition_changed |= any(
                        previous["fields"][field] != record["fields"][field]
                        for field in ("name", "description")
                    )
                requirements = _strings(spec.get("requires", []))
                if "procedure" in spec:
                    name = _text(spec["procedure"])
                    if name not in procedures:
                        raise ValueError(f"missing procedure: {name}")
                    proposal = ProcedureProposal(
                        name, record["fields"]["description"], f"While performing {key}",
                        ", ".join(requirements) or "Only currently permitted tools",
                        " ".join(_strings(procedures[name]["steps"])),
                        "Check results against the Job purpose.",
                        "Stop when complete or a required capability is unavailable.",
                    )
                    if definition_changed or records["procedures"].get(key) != asdict(proposal):
                        if key not in records["procedures"]:
                            store.set_procedure_enabled(job_id, True)
                        if store.seed_procedure(job_id, proposal) != "proposed":
                            raise ValueError(f"review existing pending procedure for {key} first")
                        records["procedures"][key] = asdict(proposal)
                        changes.append(f"propose procedure {name} for {key}")
