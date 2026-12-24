"""One isolated Inventory Factory review and optionally one approved comparison."""

import argparse
import asyncio
from contextlib import closing
from dataclasses import asdict
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import time

from embodied_runtime.investigations import digest, review_record
from embodied_runtime.jobs import JobRunStatus, SQLiteJobStore
from embodied_runtime.objectives import Measurement, evaluate
from embodied_runtime.observability import RunObservability
from embodied_runtime.pricing import BUILT_IN_PRICING

from . import inventory, inventory_decisions as decisions
from .__main__ import _arguments, build_benchmark_backend
from .recording import RecordingCognitionBackend


REVIEW = """You are Cog reviewing the Inventory Factory development evidence.
Choose conclude (retain the method), propose (one alternative method for a
paired comparison), escalate (operator judgment needed), or abandon (stop).
There is no preference for changing the method. Cite the observed evidence
and weigh supported decisions against simulated operator time. Return only
JSON with exactly decision, rationale (1-500 printable characters on one line)
and method (null unless proposing, otherwise a standalone revised instruction
up to 800 characters without case IDs or answers). No tools or further work."""
LIMIT = "0.05"  # USD admission threshold across review and comparison.
WINDOW = 3600
NAME = "inventory-lab.sqlite3"
OBJECTIVE = dict(version=1, all=[
    dict(metric="unsupported", unit="lots", op="le", threshold=0),
    dict(metric="resolved_delta", unit="lots", op="ge", threshold=0),
    dict(metric="initial_correct_delta", unit="lots", op="ge", threshold=0),
    dict(metric="justified_unknown_delta", unit="lots", op="ge", threshold=0),
    dict(metric="minutes_delta", unit="simulated_minutes", op="le", threshold=0),
])


def _score(base, revised):
    comparison = decisions._compare(base, revised, True)
    measures = {"unsupported": Measurement("lots", revised["unsupported"], "revised")}
    for name in ("resolved", "initial_correct", "justified_unknown", "minutes"):
        unit = "simulated_minutes" if name == "minutes" else "lots"
        measures[name + "_delta"] = Measurement(unit, comparison["delta"][name], "revised - baseline")
    comparison["guardrails"] = evaluate(OBJECTIVE, measures)
    return comparison


def _binding(store, provider):
    job = store.get_job(1)
    if not job or not job.enabled:
        raise ValueError("isolated Job unavailable")
    fixture = [asdict(c) for cases in (decisions.DEVELOPMENT, decisions.HELD_OUT)
               for c in cases.values()]
    return dict(agent="cog", source="JOB3 (synthetic)", job=job.id, run=1,
                definition=digest(json.loads(json.dumps(asdict(job), default=str))),
                provider=provider, fixture=decisions.VERSION,
                protocol=digest([fixture, list(decisions.DEVELOPMENT), list(decisions.HELD_OUT),
                                 decisions.CHOOSE, decisions.FINAL, inventory.BASELINE, REVIEW,
                                 BUILT_IN_PRICING.identity]),
                operation="paired_inventory_v1", max_comparisons=1,
                baseline=inventory.BASELINE, guardrails=OBJECTIVE,
                max_review_calls=3, max_comparison_calls=4, threshold_usd=LIMIT)


class Lab(SQLiteJobStore):
    """A new private catalog per review. Never accept a live Job database path."""

    @classmethod
    def open(cls, directory, *, create=False):
        path = directory / NAME
        if create:
            directory.mkdir(mode=0o700)
        else:
            if path.is_symlink() or not path.is_file():
                raise ValueError("expected an existing inventory lab")
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                db.execute("SELECT record FROM inventory_lab WHERE id=1").fetchone()
        store = cls(path)
        if create:
            store.create_job("Develop the Inventory Factory", "Evaluate synthetic availability decisions.")
            store._connection.execute("CREATE TABLE inventory_lab(id INTEGER PRIMARY KEY, record TEXT)")
            store._connection.execute("INSERT INTO inventory_lab VALUES(1, ?)",
                                      (json.dumps(dict(state="reviewing")),))
        return store

    def read(self):
        return json.loads(self._connection.execute(
            "SELECT record FROM inventory_lab WHERE id=1").fetchone()[0])

    def change(self, old, **updates):
        new = dict(old, **updates)
        count = self._connection.execute(
            "UPDATE inventory_lab SET record=? WHERE id=1 AND record=?",
            (json.dumps(new), json.dumps(old))).rowcount
        if count != 1:
            raise ValueError("state changed, inspect status")
        return new

    def check(self, record, provider):
        scope = record["scope"]
        parent = self.get_run(1)
        if (digest(scope) != record["preview_id"] or scope["binding"] != _binding(self, provider)
                or parent is None or parent.status != JobRunStatus.COMPLETED or parent.job_id != 1
                or parent.result_report != digest(scope)
                or scope["review"]["decision"] != "propose"):
            raise ValueError("stale scope or evidence")
        if Decimal(scope["review"]["evidence"]["usage"]["cumulative_usd"]) >= Decimal(LIMIT):
            raise ValueError("review consumed allowance")
        if not scope["created"] <= time.time() < scope["expires"]:
            raise ValueError("expired or invalid preview")
        if self.read() != record:
            raise ValueError("approval changed")

    def approve(self, preview_id):
        old = self.read()
        if old["state"] != "proposed" or preview_id != old["preview_id"]:
            raise ValueError("expected the outstanding preview ID")
        self.check(old, old["scope"]["binding"]["provider"])
        return self.change(old, state="approved", approved_at=time.time())

    def status(self):
        record = self.read()
        if record["state"] in ("proposed", "approved", "claimed"):
            try:
                self.check(record, record["scope"]["binding"]["provider"])
            except ValueError as error:
                record["blocked"] = str(error)
        return dict(record, runs=[dict(id=r.id, status=r.status) for r in self.list_runs(1)])

    def revoke(self):
        old = self.read()
        if old["state"] not in ("proposed", "approved", "claimed"):
            raise ValueError("no outstanding investigation")
        return self.change(old, state="revoked")


class Meter:
    """Check authority and cumulative cost at each independent text dispatch."""

    def __init__(self, backend, check, maximum, prior="0"):
        self.recorder = RecordingCognitionBackend(backend)
        self.recorder.observability = RunObservability(pricing=BUILT_IN_PRICING)
        self.check = check
        self.maximum = maximum
        self.prior = Decimal(prior)

    def usage(self):
        snapshot = self.recorder.observability.snapshot()
        cost = snapshot["cost"]
        return dict(calls=len(self.recorder.requests), provider_calls=snapshot["metrics"]["provider_requests"],
                    known_usd=cost["known_usd"], basis=cost["status"],
                    cumulative_usd=str(self.prior + Decimal(cost["known_usd"])))

    async def respond(self, message, *, instructions):
        usage = self.usage()
        if usage["calls"] >= self.maximum or Decimal(usage["cumulative_usd"]) >= Decimal(LIMIT):
            raise ValueError("admission limit reached")
        self.check()
        text = await self.recorder.respond(message, instructions=instructions)
        usage = self.usage()
        if usage["basis"] == "unavailable" or usage["calls"] != usage["provider_calls"]:
            raise ValueError("incomplete provider accounting")
        self.check()
        return text


async def review(store, backend, provider):
    old = store.read()
    if old["state"] != "reviewing":
        raise ValueError("review already consumed")
    binding = _binding(store, provider)
    run = store.create_run(1, require_idle=True)
    store.transition_run(run.id, JobRunStatus.RUNNING)
    evidence = dict(stages=[])

    def check():
        if run.id != 1 or _binding(store, provider) != binding:
            raise ValueError("review Job changed")

    meter = Meter(backend, check, binding["max_review_calls"])
    try:
        await decisions.evaluate(meter, evidence, "development", decisions.DEVELOPMENT, inventory.BASELINE)
        answer = await inventory.ask(meter, evidence, "review", REVIEW, dict(
            task=decisions.CHOOSE, original_method=inventory.BASELINE,
            lots=decisions._inputs(decisions.DEVELOPMENT), feedback=evidence["development"]),
            {"decision", "rationale", "method"})
        choice, method = answer["decision"], answer["method"]
        proposal = None
        if choice == "propose":
            if (not isinstance(method, str) or not method.strip() or len(method) > 800
                    or method.strip() == inventory.BASELINE):
                raise ValueError("expected one changed method")
            proposal = dict(method=method, operation=binding["operation"])
        elif method is not None:
            raise ValueError("unexpected method")
        evidence["usage"] = meter.usage()
        record = review_record(binding, choice, answer["rationale"], evidence, proposal)
        now = time.time()
        scope = dict(binding=binding, review=record, created=now, expires=now + WINDOW)
        state = dict(conclude="retained", abandon="abandoned", escalate="escalated",
                     propose="proposed")[choice]
        store.transition_run(run.id, JobRunStatus.COMPLETED, outcome_summary=state,
                             result_report=digest(scope))
        return store.change(old, state=state, scope=scope,
                            preview_id=digest(scope) if proposal else None)
    except BaseException:
        if store.get_run(run.id).status == JobRunStatus.RUNNING:
            store.transition_run(run.id, JobRunStatus.INTERRUPTED)
        store.change(old, state="interrupted", usage=meter.usage())
        raise


async def execute(store, backend, provider):
    old = store.read()
    if old["state"] != "approved":
        raise ValueError("one unused approval required")
    store.check(old, provider)
    scope = old["scope"]
    prior = scope["review"]["evidence"]["usage"]["cumulative_usd"]
    # Consume before creating a Run. Even a hard crash cannot re-offer this grant.
    claimed = store.change(old, state="claimed", claimed_at=time.time())
    run = store.create_run(1, require_idle=True)
    store.transition_run(run.id, JobRunStatus.RUNNING)
    meter = Meter(backend, lambda: store.check(claimed, provider),
                  scope["binding"]["max_comparison_calls"], prior)
    result = dict(stages=[], run=run.id)
    try:
        method = scope["review"]["proposal"]["method"]
        base = await decisions.evaluate(meter, result, "baseline", decisions.HELD_OUT, inventory.BASELINE)
        revised = await decisions.evaluate(meter, result, "revised", decisions.HELD_OUT, method)
        result["comparison"] = _score(base, revised)
        result["usage"] = meter.usage()
        store.check(claimed, provider)
        final = store.change(claimed, state="finished", result=result)
    except BaseException:
        store.transition_run(run.id, JobRunStatus.INTERRUPTED)
        current = store.read()
        store.change(current, state="revoked" if current["state"] == "revoked" else "interrupted",
                     usage=meter.usage(), run=run.id)
        raise
    store.transition_run(run.id, JobRunStatus.COMPLETED, outcome_summary="Comparison scored",
                         result_report=json.dumps(result["comparison"]))
    return final


async def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("review", "status", "approve", "run", "revoke"):
        command = actions.add_parser(name)
        command.add_argument("directory", type=Path)
        if name in ("review", "run"):
            command.add_argument("--config", required=True, type=Path)
        if name == "approve":
            command.add_argument("preview_id")
    args = parser.parse_args(argv)
    if args.action in ("review", "run"):
        options = _arguments(["--config", str(args.config)])
        model, = options.model
        backend = build_benchmark_backend(options, model)
        provider = dict(backend=options.cognition, model=model,
                        endpoint=getattr(backend, "endpoint", None),
                        config_digest=digest(args.config.read_text(encoding="utf-8")))
    with closing(Lab.open(args.directory, create=args.action == "review")) as store:
        if args.action == "review":
            result = await review(store, backend, provider)
        elif args.action == "approve":
            result = store.approve(args.preview_id)
        elif args.action == "run":
            result = await execute(store, backend, provider)
        elif args.action == "revoke":
            result = store.revoke()
        else:
            result = store.status()
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (ValueError, OSError, sqlite3.Error) as error:
        raise SystemExit(str(error)) from None
