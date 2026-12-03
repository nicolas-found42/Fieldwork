"""Durable delivery of approved rows, with per-operation provider receipts."""

import fcntl
import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from outbound_adapters import ROUTES, Delivery, DeliveryError, object_id, public_url

DELIVERY_SCHEMA = """
create table if not exists deliveries (
    job text not null,
    destination text not null,
    status text not null,
    detail text not null default '',
    updated text not null,
    retry_after text,
    primary key(job, destination)
);
create table if not exists delivery_steps (
    job text not null,
    destination text not null,
    step text not null,
    status text not null,
    receipt text not null default '{}',
    updated text not null,
    primary key(job, destination, step)
);
create table if not exists delivery_metadata (
    job text not null,
    destination text not null,
    name text not null,
    value text not null,
    primary key(job, destination, name)
);
"""


def stamp():
    return datetime.now(UTC).isoformat(timespec="seconds")


def immutable_fields_match(approved, current):
    if not approved:
        return True
    # A missing target can be set when the first account is connected. Once a
    # provider operation starts, the entire binding is frozen by the journal.
    return all(
        not value or current.get(key) == value for key, value in approved.items()
    )


class Checkpoint:
    def __init__(self, outbox, job, destination):
        self.outbox = outbox
        self.identity = (job, destination)

    def bind(self, options, approved):
        if not immutable_fields_match(approved, options):
            raise DeliveryError(
                "The approved account or destination changed. Restore it before trying again."
            )
        self.binding = options
        with self.outbox.tx() as db:
            previous = self._read_metadata(db, "binding")
        if previous is not None and previous != options:
            raise DeliveryError(
                "The account or destination changed after delivery began. Restore it before trying again."
            )

    def _read_metadata(self, db, name):
        row = db.execute(
            "select value from delivery_metadata where job=? and destination=? and name=?",
            (*self.identity, name),
        ).fetchone()
        return json.loads(row["value"]) if row else None

    def metadata(self, name, read):
        with self.outbox.tx() as db:
            previous = self._read_metadata(db, name)
        if previous is not None:
            return previous
        value = read()
        with self.outbox.tx() as db:
            db.execute(
                "insert into delivery_metadata values(?,?,?,?)",
                (*self.identity, name, json.dumps(value)),
            )
        return value

    def _step(self, db, name):
        return db.execute(
            "select * from delivery_steps where job=? and destination=? and step=?",
            (*self.identity, name),
        ).fetchone()

    def _save_step(self, db, name, status, receipt=None):
        db.execute(
            "insert into delivery_steps values(?,?,?,?,?,?) "
            "on conflict(job,destination,step) do update set status=excluded.status, receipt=excluded.receipt, updated=excluded.updated",
            (*self.identity, name, status, json.dumps(receipt or {}), stamp()),
        )

    def push(self, name, push, recover=None):
        with self.outbox.tx() as db:
            prior = self._step(db, name)
        if prior and prior["status"] == "delivered":
            return json.loads(prior["receipt"])
        if prior and prior["status"] in {"sending", "uncertain"}:
            if recover and (result := recover()):
                with self.outbox.tx() as db:
                    self._save_step(db, name, "delivered", result)
                return result
            raise DeliveryError(
                "A write may have reached the provider. Check the destination and record its result in the outbox.",
                "uncertain",
            )
        with self.outbox.tx() as db:
            db.execute(
                "insert or ignore into delivery_metadata values(?,?,'binding',?)",
                (*self.identity, json.dumps(self.binding)),
            )
            self._save_step(db, name, "sending")
        try:
            result = push()
        except DeliveryError as exc:
            # Provider validation/account/rate-limit failures are known refusals.
            # An uncertain operation retains a durable write marker permanently.
            with self.outbox.tx() as db:
                self._save_step(
                    db, name, "uncertain" if exc.status == "uncertain" else "failed"
                )
            raise
        with self.outbox.tx() as db:
            self._save_step(db, name, "delivered", result)
        return result


class Outbox:
    def __init__(self, path, connections, transport=None):
        self.path = Path(path)
        self.delivery = (
            Delivery(connections, transport) if transport else Delivery(connections)
        )

    @contextmanager
    def tx(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("begin immediate")
            yield db

    @staticmethod
    def prepare(db):
        for statement in DELIVERY_SCHEMA.strip().rstrip(";").split(";"):
            db.execute(statement)

    def bind(self, destination, payload):
        if payload.get("mode") != "live" or destination not in ROUTES:
            return payload
        return {**payload, "_delivery_binding": self.delivery.binding(destination)}

    @staticmethod
    def rows(db):
        receipts = {}
        for row in db.execute(
            "select * from delivery_steps where status='delivered' order by rowid"
        ):
            receipts.setdefault((row["job"], row["destination"]), []).append(
                {
                    "step": row["step"],
                    "stamp": row["updated"],
                    **json.loads(row["receipt"]),
                }
            )
        result = []
        for row in db.execute(
            "select o.*, d.status, d.detail, d.updated from outbox o "
            "left join deliveries d using(job,destination) order by o.stamp desc, o.rowid desc"
        ):
            entry = dict(row)
            payload = json.loads(entry["payload"])
            entry["payload"] = {
                key: value for key, value in payload.items() if not key.startswith("_")
            }
            entry["status"] = entry["status"] or (
                "pending" if payload.get("mode") == "live" else "simulated"
            )
            entry["detail"] = entry["detail"] or ""
            entry["receipts"] = receipts.get((row["job"], row["destination"]), [])
            result.append(entry)
        return result

    @staticmethod
    def _live(db, job, destination):
        row = db.execute(
            "select payload from outbox where job=? and destination=?",
            (job, destination),
        ).fetchone()
        if not row or json.loads(row["payload"]).get("mode") != "live":
            raise ValueError("Choose an approved live delivery.")
        return json.loads(row["payload"])

    def retry(self, db, job, destination):
        payload = self._live(db, job, destination)
        row = db.execute(
            "select status from deliveries where job=? and destination=?",
            (job, destination),
        ).fetchone()
        allowed = {"failed", "awaiting_connection", "pending"}
        # Only Drive has a provider-side unique delivery marker recoverable by
        # read. Retrying an uncertain Drive item queries that marker only.
        if destination in {"Drive documents", "Drive presentations", "Google Slides"}:
            allowed.add("uncertain")
        if not row or row["status"] not in allowed:
            raise ValueError(
                "This delivery is not eligible for retry. Check the destination for uncertain writes."
            )
        original = payload.get("_delivery_binding", {})
        if not original.get("connection_id"):
            current = self.delivery.binding(destination)
            if not current.get("connection_id"):
                raise ValueError(
                    "Connect the destination before continuing this delivery."
                )
            if not immutable_fields_match(original, current):
                raise ValueError("Restore the approved destination before continuing.")
            payload["_delivery_binding"] = current
            db.execute(
                "update outbox set payload=? where job=? and destination=?",
                (json.dumps(payload), job, destination),
            )
        self._status(db, job, destination, "pending")

    def resolve(self, db, job, destination, remote_id):
        """Record a remote receipt after the user has checked the destination."""
        self._live(db, job, destination)
        if not object_id(remote_id):
            raise ValueError(
                "Enter the existing provider item ID after verifying it in the destination."
            )
        record = db.execute(
            "select status from deliveries where job=? and destination=?",
            (job, destination),
        ).fetchone()
        if not record or record["status"] != "uncertain":
            raise ValueError("Choose a delivery that needs remote confirmation.")
        steps = list(
            db.execute(
                "select step from delivery_steps where job=? and destination=? and status in ('sending','uncertain')",
                (job, destination),
            )
        )
        if len(steps) != 1:
            raise ValueError(
                "The delivery has no single uncertain provider operation to reconcile."
            )
        Checkpoint(self, job, destination)._save_step(
            db,
            steps[0]["step"],
            "delivered",
            {
                "id": remote_id,
                "url": "",
                "confirmed_by": "reviewer",
            },
        )
        self._status(db, job, destination, "pending")

    @staticmethod
    def _status(db, job, destination, status, detail="", retry_after=None):
        db.execute(
            "insert into deliveries values(?,?,?,?,?,?) on conflict(job,destination) do update set "
            "status=excluded.status, detail=excluded.detail, updated=excluded.updated, retry_after=excluded.retry_after",
            (job, destination, status, detail, stamp(), retry_after),
        )

    def _items(self):
        with self.tx() as db:
            return list(
                db.execute(
                    "select o.*, d.status, d.detail from outbox o left join deliveries d using(job,destination) "
                    "where json_valid(o.payload) and json_extract(o.payload,'$.mode')='live' and "
                    "(d.status is null or d.status in ('pending','delivering') or "
                    "(d.status='awaiting_connection' and d.retry_after <= ?)) "
                    "order by o.stamp, o.destination='Taming the Dragon', o.rowid limit 25",
                    (stamp(),),
                )
            )

    def _artifact_url(self, db, job):
        rows = db.execute(
            "select step.receipt from delivery_steps step join deliveries d using(job,destination) "
            "where step.job=? and step.destination!='Taming the Dragon' and step.status='delivered' "
            "and d.status='delivered' order by step.rowid limit 1",
            (job,),
        )
        row = rows.fetchone()
        return public_url(json.loads(row[0]).get("url")) if row else ""

    def _has_uncertain_step(self, db, job, destination):
        return (
            db.execute(
                "select 1 from delivery_steps where job=? and destination=? and status in ('sending','uncertain')",
                (job, destination),
            ).fetchone()
            is not None
        )

    def _drain_item(self, row):
        job, destination, approved_at = (
            row[key] for key in ("job", "destination", "stamp")
        )
        payload = json.loads(row["payload"])
        with self.tx() as db:
            if destination == "Taming the Dragon":
                payload["_artifact_url"] = self._artifact_url(db, job)
            self._status(db, job, destination, "delivering")
        fingerprint = hashlib.sha256(
            json.dumps([job, destination]).encode()
        ).hexdigest()[:40]
        try:
            self.delivery.deliver(
                destination,
                payload,
                key=fingerprint,
                approved_at=approved_at,
                checkpoint=Checkpoint(self, job, destination),
            )
        except (
            DeliveryError,
            KeyError,
            TypeError,
            ValueError,
            OSError,
            RuntimeError,
        ) as exc:
            with self.tx() as db:
                uncertain = self._has_uncertain_step(db, job, destination)
                status = (
                    "uncertain"
                    if uncertain
                    else exc.status
                    if isinstance(exc, DeliveryError)
                    else "failed"
                )
                detail = (
                    str(exc)
                    if isinstance(exc, DeliveryError)
                    else "The approved payload or provider result was invalid."
                )
                next_try = (
                    (datetime.now(UTC) + timedelta(seconds=45)).isoformat(
                        timespec="seconds"
                    )
                    if status == "awaiting_connection"
                    else None
                )
                self._status(db, job, destination, status, detail, next_try)
        else:
            with self.tx() as db:
                self._status(db, job, destination, "delivered")

    def drain(self, *, online=lambda: True):
        """Run the approved queue with no UI lock or long-running SQLite transaction."""
        lock = self.path.with_suffix(".deliveries.lock")
        with lock.open("a") as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            processed = 0
            for row in self._items():
                if not online():
                    break
                self._drain_item(row)
                processed += 1
            return processed
