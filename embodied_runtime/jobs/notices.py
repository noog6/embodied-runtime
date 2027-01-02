"""Operator-authorized, finite SMS notices owned by existing Jobs."""

import asyncio
import contextvars
from datetime import UTC, datetime
import json
import logging
import re
import sqlite3

from embodied_runtime.interaction import InteractionChannel, OperatorMessage, resolve_notification_route
from embodied_runtime.state import LifecycleState, PowerCondition
from .model import JobTriggerType

LOG = logging.getLogger(__name__)
LOW = "power_attention_required"
RECOVERED = "power_recovered"
DONE = "completed"
WATCH = "rocker_watch"
USAGE = ("job notify JOB<n> completed|power_attention_required|power_recovered|rocker_watch sms once|each "
         "<hours 1-168> | job notices JOB<n> | job unnotify N<n>")


class NoticeBook:
    """Use the Job connection and its autocommit boundaries. Never hold it across I/O."""

    def __init__(self, db):
        self.db = db
        db.execute("""CREATE TABLE IF NOT EXISTS job_notices (
            id INTEGER PRIMARY KEY AUTOINCREMENT, agent TEXT NOT NULL,
            job_id INTEGER NOT NULL REFERENCES jobs(id), kind TEXT NOT NULL,
            source TEXT NOT NULL, cadence TEXT NOT NULL, created REAL NOT NULL,
            hours INTEGER NOT NULL, expires REAL NOT NULL, status TEXT NOT NULL DEFAULT 'active',
            low INTEGER NOT NULL, edge INTEGER NOT NULL DEFAULT 0)""")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS notice_active ON job_notices
            (agent,job_id,kind) WHERE status='active'""")
        db.execute("""CREATE TABLE IF NOT EXISTS job_notice_receipts (
            notice INTEGER NOT NULL REFERENCES job_notices(id), occurrence TEXT NOT NULL,
            at REAL NOT NULL, result TEXT NOT NULL, PRIMARY KEY(notice,occurrence))""")
        # Revocation must survive even a disable/re-enable between asynchronous decisions.
        db.execute("""CREATE TRIGGER IF NOT EXISTS notice_job_change AFTER UPDATE ON jobs
            WHEN NEW.enabled=0 OR NEW.name!=OLD.name OR NEW.description!=OLD.description
                OR NEW.target_kind IS NOT OLD.target_kind OR NEW.target_identifier IS NOT OLD.target_identifier
            BEGIN UPDATE job_notices SET status='revoked' WHERE job_id=NEW.id AND status='active'; END""")
        # Upgrade the original broad non-completion trigger atomically.
        # Existing subscriptions and their receipts must survive migration.
        db.execute("SAVEPOINT migrate_notice_triggers")
        try:
            for op, guard in (("DELETE", ""), ("UPDATE", " AND NEW.enabled=0")):
                name = f"notice_trigger_{op}"
                old = db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?",
                                 (name,)).fetchone()
                if old and "kind!='completed'" in old[0]:
                    db.execute(f"DROP TRIGGER IF EXISTS {name}")
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS {name} AFTER {op} ON job_triggers
                    WHEN OLD.event_type='power_attention_required'{guard}
                    BEGIN UPDATE job_notices SET status='revoked'
                    WHERE job_id=OLD.job_id AND kind IN ('power_attention_required','power_recovered')
                    AND status='active'; END""")

        except BaseException:
            db.execute("ROLLBACK TO migrate_notice_triggers")
            raise
        finally:
            db.execute("RELEASE migrate_notice_triggers")

    def expire(self, agent, now):
        self.db.execute("UPDATE job_notices SET status='expired' WHERE agent=? AND status='active' "
                        "AND expires<=?", (agent, now))

    def active(self, agent, now):
        rows = self.db.execute("SELECT * FROM job_notices WHERE agent=? AND status='active'",
                               (agent,)).fetchall()
        if any(row["expires"] <= now for row in rows):
            self.expire(agent, now)
            return [row for row in rows if row["expires"] > now]
        return rows

    def record(self, key, result, now):
        self.db.execute("UPDATE job_notice_receipts SET result=?,at=? WHERE notice=? AND occurrence=?",
                        (result, now, *key))

    def claim(self, key, now):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            claimed = self.db.execute("""UPDATE job_notice_receipts
                SET result='submission_unconfirmed',at=?
                WHERE notice=? AND occurrence=? AND result='pending'
                AND EXISTS (SELECT 1 FROM job_notices WHERE id=notice
                            AND status='active' AND expires>?)""", (now, *key, now)).rowcount
            if claimed:
                self.db.execute("""UPDATE job_notices SET status='consumed'
                    WHERE id=? AND cadence='once'""", (key[0],))
            self.db.commit()
            return bool(claimed)
        except BaseException:
            self.db.rollback()
            raise

    def describe(self, row):
        def stamp(value):
            return datetime.fromtimestamp(value, UTC).isoformat()
        recent = self.db.execute("SELECT * FROM job_notice_receipts WHERE notice=? "
                                 "ORDER BY rowid DESC LIMIT 3", (row["id"],))
        return dict(id=f"N{row['id']}", job=f"JOB{row['job_id']}", condition=row["kind"],
                    destination="sms", cadence=row["cadence"], source=row["source"],
                    created=stamp(row["created"]), expires=stamp(row["expires"]), status=row["status"],
                    receipts=[dict(occurrence=r["occurrence"], result=r["result"], at=stamp(r["at"]))
                              for r in recent])


class JobNotices:
    def __init__(self, app):
        self.app = app
        self.agent = app.profile.identifier
        self.book = getattr(app.jobs, "notice_book", None)
        self.tasks = set()

    def start(self):
        if self.book:
            # An interrupted process may have queued a send but never claimed it.
            # A claimed send already has submission_unconfirmed and cannot be retried.
            self.book.db.execute("""UPDATE job_notice_receipts SET result='interrupted'
                WHERE result='pending' AND notice IN (SELECT id FROM job_notices WHERE agent=?)""",
                (self.agent,))

    def now(self):
        return self.app._aware_wall_clock().timestamp()

    def sink(self):
        route = self.app._operator_delivery_routes.resolve("sms")
        if (self.app.state == LifecycleState.RUNNING and self.app.options.initiative_messages_enabled
                and route and route.sink is self.app._operator_message_sink
                and route.sink.channel == InteractionChannel.REMOTE_TEXT):
            return route.sink
        return None

    def power_enabled(self, job_id):
        trigger = self.app.jobs.get_trigger(job_id, JobTriggerType.POWER_ATTENTION_REQUIRED)
        return bool(trigger and trigger.enabled and self.app._power_monitor.available)

    def command(self, words, source):
        if self.book is None:
            return "Job notices unavailable."
        try:
            result = self._command([word.lower() for word in words], source)
            return json.dumps(result, indent=2)
        except ValueError as error:
            return f"Notice: {error}"
        except sqlite3.Error:
            return "Notice storage unavailable. Check job notices before retrying."

    def _command(self, words, source):
        db = self.book.db
        now = self.now()
        active = self.book.active(self.agent, now)
        if len(words) == 3 and words[1] == "unnotify" and re.fullmatch(r"n[1-9][0-9]{0,17}", words[2]):
            notice = int(words[2][1:])
            if not db.execute("UPDATE job_notices SET status='cancelled' WHERE agent=? AND id=? "
                              "AND status='active'", (self.agent, notice)).rowcount:
                raise ValueError("No active notice with that ID.")
            return {"cancelled": f"N{notice}", "in_flight": "already submitted messages cannot be recalled"}
        if len(words) < 3 or not re.fullmatch(r"job[1-9][0-9]{0,17}", words[2]):
            raise ValueError(USAGE)
        job_id = int(words[2][3:])
        if words[1] == "notices" and len(words) == 3:
            return [self.book.describe(row) for row in db.execute(
                "SELECT * FROM job_notices WHERE agent=? AND job_id=? "
                "ORDER BY status='active' DESC,id DESC LIMIT 10", (self.agent, job_id))]
        if (words[1] != "notify" or len(words) != 7 or words[3] not in (LOW, RECOVERED, DONE, WATCH)
                or words[4] != "sms" or words[5] not in ("once", "each")
                or not re.fullmatch(r"[1-9][0-9]{0,2}", words[6]) or int(words[6]) > 168):
            raise ValueError(USAGE)
        kind, cadence, hours = words[3], words[5], int(words[6])
        job = self.app.jobs.get_job(job_id)
        if not job or not job.enabled or job.procedure_experiment:
            raise ValueError("An enabled ordinary Job is required.")
        if self.sink() is None:
            raise ValueError("Authorized SMS notification route unavailable.")
        if kind == WATCH and not self.can_watch(job):
            raise ValueError("Requires Cog's Rocker Job.")
        if kind in (LOW, RECOVERED) and not self.power_enabled(job_id):
            raise ValueError("Requires battery monitoring and an enabled power attention trigger.")
        for row in active:
            if row["kind"] == kind and (kind in (LOW, RECOVERED) or row["job_id"] == job_id):
                if (row["job_id"], row["cadence"], row["hours"]) == (job_id, cadence, hours):
                    return self.book.describe(row)
                raise ValueError(f"Conflicting notice N{row['id']}. Cancel it before replacing.")
        if len(active) >= 16:
            raise ValueError("Active notice limit reached.")
        low = self.app.runtime_state.power.condition == PowerCondition.ATTENTION
        notice = db.execute("""INSERT INTO job_notices
            (agent,job_id,kind,source,cadence,created,hours,expires,low) VALUES(?,?,?,?,?,?,?,?,?)""",
            (self.agent, job_id, kind, source, cadence, now, hours, now + hours * 3600, low)).lastrowid
        return self.book.describe(db.execute("SELECT * FROM job_notices WHERE id=?", (notice,)).fetchone())

    def current(self, job_id, *, include_consumed=False):
        if not self.book:
            return []
        try:
            now = self.now()
            rows = [r for r in self.book.active(self.agent, now) if r["job_id"] == job_id]
            if include_consumed:
                rows.extend(self.book.db.execute("""SELECT * FROM job_notices
                    WHERE agent=? AND job_id=? AND status='consumed' AND expires>?
                    ORDER BY id DESC LIMIT 2""", (self.agent, job_id, now)))
            notices = [self.book.describe(r) for r in rows]
            for notice in notices:
                notice.pop("source")
            return notices
        except sqlite3.Error:
            LOG.warning("[NOTICE] inspection unavailable")
            return None

    def observe(self, *, power=None, completed=None):
        """Called only for monitor samples or persistently completed occurrences."""
        if not self.book or self.app.state != LifecycleState.RUNNING:
            return
        try:
            for row in self.book.active(self.agent, self.now()):
                kind = row["kind"]
                if completed is not None:
                    if kind == DONE and row["job_id"] == completed.job_id:
                        self.queue(row, f"RUN{completed.id}")
                elif kind in (LOW, RECOVERED) and power.condition is not None:
                    low = power.condition == PowerCondition.ATTENTION
                    if low == row["low"]:
                        continue
                    # A restart in the hysteresis band is not a verified recovery.
                    if not low and power.battery_voltage_v < self.app._power_monitor.policy.recovery_voltage_v:
                        continue
                    self.book.db.execute("UPDATE job_notices SET low=?,edge=edge+1 WHERE id=?",
                                         (low, row["id"]))
                    if low == (kind == LOW):
                        self.queue(row, f"power-{row['edge'] + 1}")
        except sqlite3.Error:
            LOG.warning("[NOTICE] observation unavailable")

    def can_watch(self, job):
        from . import motor_rocker
        return self.agent == "cog" and job.name == motor_rocker.NAME

    def rocker_event(self, ctx, event):
        if not self.book or self.app.state != LifecycleState.RUNNING:
            return
        for row in self.book.active(self.agent, self.now()):
            if row["kind"] == WATCH and row["job_id"] == ctx.job_id:
                self.queue(row, f"RUN{ctx.run_id}-{ctx.task_id}-{event}")

    def queue(self, row, occurrence):
        key = (row["id"], occurrence)
        if not self.book.db.execute("INSERT OR IGNORE INTO job_notice_receipts VALUES(?,?,?,?)",
                                    (*key, self.now(), "pending")).rowcount:
            return
        if len(self.tasks) >= 16:
            self.book.record(key, "busy", self.now())
            return
        task = asyncio.create_task(self.dispatch(key), context=contextvars.Context())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def dispatch(self, key):
        try:
            row = next((r for r in self.book.active(self.agent, self.now()) if r["id"] == key[0]), None)
            if row is None:
                self.book.record(key, "suppressed", self.now())
                return
            sink = self.sink()
            job_id, kind = row["job_id"], row["kind"]
            job = self.app.jobs.get_job(job_id)
            if sink is None or not job or not job.enabled:
                self.book.record(key, "unavailable", self.now())
                return
            if kind == WATCH:
                from . import supervision
                text = supervision.message(self.app, job_id, key[1])
                if not text or not self.can_watch(job) or job.procedure_experiment:
                    self.book.record(key, "superseded", self.now())
                    return
            elif kind == DONE:
                text = f"JOB{job_id} {key[1]} completed."
            else:
                if not self.power_enabled(job_id) or key[1] != f"power-{row['edge']}":
                    self.book.record(key, "superseded", self.now())
                    return
                try:
                    power = self.app.refresh_power_state()
                except Exception:
                    self.book.record(key, "unverified", self.now())
                    return
                voltage = power.battery_voltage_v
                recovered = voltage is not None and voltage >= self.app._power_monitor.policy.recovery_voltage_v
                if voltage is None or recovered != (kind == RECOVERED):
                    self.book.record(key, "superseded", self.now())
                    return
                reason = "power requires attention" if kind == LOW else "power recovered"
                text = f"JOB{job_id} {reason}. Battery reading {voltage:.3f} V."
            # Claim before crossing the irreversible sink boundary. Never replay an ambiguous send.
            now = self.now()
            if not self.book.claim(key, now):
                self.book.record(key, "suppressed", now)
                return
            try:
                await sink.deliver(OperatorMessage(text, "job_notice", resolve_notification_route(sink.channel)))
            except Exception:
                LOG.warning("[NOTICE] id=N%s submission unconfirmed", key[0])
            else:
                self.book.record(key, "accepted", self.now())
        except sqlite3.Error:
            LOG.warning("[NOTICE] id=N%s storage unavailable", key[0])

    async def stop(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def enrich(self, entry):
        """Operator discovery only. A console command supplies authority, never model prose."""
        if not self.book:
            return
        job_id = int(entry["job"][3:])
        entry["active_sms_notices"] = self.current(job_id)
        if not self.sink() or not entry["enabled"] or self.app.jobs.get_job(job_id).procedure_experiment:
            return
        conditions = [DONE]
        if self.can_watch(self.app.jobs.get_job(job_id)):
            conditions.append(WATCH)
        if self.power_enabled(job_id):
            conditions.extend((LOW, RECOVERED))
            policy = self.app._power_monitor.policy
            entry["power_policy"] = dict(attention_voltage_v=policy.attention_voltage_v,
                                         recovery_voltage_v=policy.recovery_voltage_v)
        entry["sms_notice_options"] = {
            "conditions": conditions,
            "operator_console_only": f"job notify JOB{job_id} <condition> sms once|each <hours 1-168>",
            "scope": "Future occurrences only. completed means JobRun success, never a domain "
                     "result or specific metric. No new monitoring. A Goal cannot enable delivery.",
        }
