"""Durable offline GTM jobs and approval policy. SQLite is the source of workflow state."""

import json
import re
import sqlite3
import threading
from contextlib import closing, contextmanager, nullcontext
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from textwrap import shorten
from time import monotonic
from uuid import NAMESPACE_URL, uuid4, uuid5

import chat
import collaborators
import data_lab
import decisions
import experiments
import followup_edit
import ideas
import journal
import knowledge
import meetings
import paperwork
import practice
import projects
import studio
import travel
import workflow_entries
import workflow_files
from attention import SOURCES as ATTENTION_SOURCES
from attention import build as attention_items
from context_excerpt import block_fingerprints, changed_passage, excerpt
from evaluation import approved_edit_pairs, readout
from followup_writer import verified_sources
from harness import Harness
from judgments import (
    NO,
    YES,
    NeedsJudgment,
    context_pack,
    critique_request,
    key,
    plan_request,
    replay,
    verify_request,
)
from local_writer import WRITER_DIGEST, WRITER_MODEL, fixture_draft, generate
from local_writer import payload as writer_payload
from outputs import (
    OUTPUTS,
    approval_payloads,
    destination,
    export_artifact,
    normalize_email_headers,
    output_metadata,
)
from scenarios import CASES, KINDS, REQUESTS, heading, writer
from vault import Vault, digest, frontmatter, now
from vault_index import apply_dense_updates, prepare_search, rank_search
from vault_index import search as vault_search
from vault_sources import SHARING_FIELDS
from workflow_evidence import source_records as workflow_sources

SCHEMA = """
create table if not exists settings(key text primary key,value text not null);
create table if not exists records(id text primary key,version integer,path text,data text);
create table if not exists projection(path text primary key,hash text);
create table if not exists sessions(id text primary key,started text,ended text);
create table if not exists messages(id integer primary key,session text,stamp text,account text,body text);
create table if not exists jobs(id text primary key,session text,account text,kind text,stage text,created text,data text);
create table if not exists events(id integer primary key,stamp text,kind text,detail text);
create table if not exists outbox(job text,destination text,stamp text,payload text,primary key(job,destination));
create table if not exists edits(id integer primary key,job text,stamp text,before text,after text);
"""
ACTIVE = (
    "queued",
    "planning",
    "retrieving",
    "drafting",
    "critiquing",
    "revising",
    "verifying",
)
REVIEWABLE = ("ready", "blocked", "snoozed")
PRIORITIES = ("high", "normal", "low")
SYNC_INTERVAL = 15
SOURCE_METADATA = (
    "title",
    "source",
    "version",
    "links",
    "note_path",
    "source_id",
    "url",
    "org",
    "person",
    "email",
    "deal",
    *SHARING_FIELDS,
)
RETRIEVAL_FALLBACK = {
    "crm_note": "opportunity deal pipeline context",
    "task": "meeting action next steps commitment follow-up",
}


class RetrievalChanged(Exception):
    """The captured vault evidence changed while a job was retrieving it."""


def get(db, key):
    row = db.execute("select value from settings where key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def put(db, name, value):
    db.execute(
        "insert or replace into settings values (?,?)", (name, json.dumps(value))
    )


def session_account(db, session):
    if not session:
        return None
    saved = get(db, "session_account")
    if saved is not None:
        return saved
    # Older sessions have account context on their requests and notes.
    row = db.execute(
        "select account from messages where session=? order by id desc limit 1",
        (session,),
    ).fetchone()
    return row["account"] if row else None


def event(db, kind, detail):
    db.execute(
        "insert into events(stamp,kind,detail) values (?,?,?)", (now(), kind, detail)
    )


def contact_targets(prompt, profiles):
    text = " " + " ".join(re.findall(r"\w+", prompt.casefold())) + " "

    def mentioned(alias):
        if not alias:
            return False
        words = " ".join(re.findall(r"\w+", alias.casefold()))
        return bool(words) and f" {words} " in text

    strong, weak = {}, {}
    for identity, profile in profiles.items():
        aliases = {identity, profile.get("org", ""), profile.get("deal", "")}
        if any(mentioned(alias) for alias in aliases):
            strong.setdefault(identity, {})
        contacts = profile.get("contacts") or [profile]
        for contact in contacts:
            person, email = contact.get("person", ""), contact.get("email", "")
            if mentioned(person) or mentioned(email):
                strong.setdefault(identity, {})[email or person] = contact
            elif person and mentioned(person.split()[0]):
                weak.setdefault(identity, {})[email or person] = contact
    # An explicitly named organization can disambiguate a common first name.
    for identity, matches in strong.items():
        if not matches and identity in weak:
            matches.update(weak[identity])
    return strong or weak


def resolve_profile(prompt, default, profiles):
    targets = contact_targets(prompt, profiles)
    if len(targets) > 1 or any(len(contacts) > 1 for contacts in targets.values()):
        return None
    identity = next(iter(targets), default)
    if identity not in profiles:
        return None
    profile = dict(profiles[identity])
    explicit = next(iter(targets.get(identity, {}).values()), None)
    if explicit:
        profile.update(explicit)
    return identity, {
        key: profile.get(key, "") for key in ("org", "person", "email", "deal", "topic")
    }


class Desk:
    def __init__(
        self, directory, writer_mode="recorded", *, mode=None, managed_policy=None
    ):
        self.writer_mode = writer_mode
        self.path = Path(directory) / "desk.sqlite3"
        self.lock = threading.RLock()
        self.worker_lock = threading.Lock()
        self.managed_policy = managed_policy
        self.sync_requested = threading.Event()
        self.syncing = False
        self.sync_progress = {}
        self.network_available = False
        self.sync_generation = 0
        self.connections = None
        self.deliveries = None
        self.last_sync = monotonic()
        self.sync_interval = SYNC_INTERVAL
        with self.tx() as db:
            db.executescript(
                SCHEMA + workflow_entries.SCHEMA + meetings.SCHEMA + projects.SCHEMA
                + practice.SCHEMA + chat.SCHEMA
            )
            workflow_files.prepare(db)
            stored_mode = get(db, "workspace_mode")
            if stored_mode is None and get(db, "online") is not None:
                # All workspaces predating live accounts used simulated providers.
                stored_mode = "demo"
            if mode == "demo" and stored_mode == "workspace":
                raise ValueError("Choose a separate directory for the test fixtures.")
            if mode == "workspace" and stored_mode == "demo":
                raise ValueError(
                    "This folder contains a retired demo workspace. Choose a new workspace location."
                )
            self.mode = stored_mode or mode or "demo"
            if self.mode not in ("demo", "workspace"):
                raise ValueError("Unknown workspace mode.")
            self.harness = Harness(
                directory, writer_mode=writer_mode, workspace=self.mode == "workspace"
            )
            put(db, "workspace_mode", self.mode)
            if self.mode == "workspace":
                from cloud_sources import CloudConnections
                from outbound import Outbox

                self.connections = CloudConnections(directory)
                self.vault = Vault(
                    Path(directory) / "vault",
                    adapters=self.connections.adapters(),
                    include_fixtures=False,
                )
                self.deliveries = Outbox(self.path, self.connections)
                self.deliveries.prepare(db)
                if stored_mode is None:
                    put(db, "sync_enabled", True)
                put(db, "online", False)
                self.sync_requested.set()
                self.harness.config.setdefault("voice", {}).setdefault("signature", "")
                if saved_voice := get(db, "voice_profile"):
                    self.harness.config["voice"].update(saved_voice)
            else:
                self.vault = Vault(Path(directory) / "vault")
            columns = {r["name"] for r in db.execute("pragma table_info(messages)")}
            if "input" not in columns:
                db.execute(
                    "alter table messages add column input text not null default 'typed'"
                )
            if "note_kind" not in columns:
                db.execute(
                    "alter table messages add column note_kind text not null default 'transcript'"
                )
            self.vault.prepare(db)
            if get(db, "online") is None:
                put(db, "online", False)
                put(db, "remote", dict.fromkeys(CASES, 0))
            if get(db, "remote") is None:
                put(db, "remote", {})
            self.apply_managed_policy(db)
            count = (
                self.vault.seed(db, get(db, "remote"), get(db, "online"))
                if self.mode == "demo"
                else 0
            )
            if count:
                event(
                    db,
                    "Vault synced",
                    f"Loaded {count} records from simulated sources.",
                )
        with self.tx(write=True) as db:
            self.project_work(db)

    def apply_managed_policy(self, db):
        if self.managed_policy is not None:
            policy = self.managed_policy()
            available = {adapter.name for adapter in self.vault.adapters}
            enabled = [name for name in policy["enabled_sources"] if name in available]
            if self.vault.policy(db) != {
                "enabled_sources": enabled,
                "retention_days": policy["retention_days"],
            }:
                previous = self.vault.policy(db)
                self.vault.configure_policy(db, enabled, policy["retention_days"])
                if self.vault.policy(db) != previous:
                    self.request_sync()

    def request_sync(self):
        self.sync_generation += 1
        self.sync_progress = {}
        self.sync_requested.set()

    def sync_workspace(self, network_available):
        """Fetch outside the workflow lock, then publish only a current sync plan."""
        with self.tx(write=True) as db:
            self.apply_managed_policy(db)
            self.network_available = network_available
            online = network_available and bool(get(db, "sync_enabled"))
            if online != get(db, "online"):
                put(db, "online", online)
                self.request_sync()
                if online:
                    self.mark_reconnected(db)
                event(
                    db,
                    "Reconnected" if online else "Working offline",
                    "Checking connected sources."
                    if online
                    else "Local work remains available.",
                )
            due = (
                self.sync_requested.is_set()
                or monotonic() - self.last_sync >= self.sync_interval
            )
            if due:
                self.sync_requested.clear()
                generation = self.sync_generation
                self.syncing = True
                plan = self.vault.plan_sync(db, online=online)
        if due:

            def report_progress(source, **values):
                with self.lock:
                    if generation == self.sync_generation:
                        prior = self.sync_progress.get(source, {})
                        if not prior:
                            prior = {"started_at": now()}
                        self.sync_progress = {
                            **self.sync_progress,
                            source: {**prior, **values},
                        }

            try:
                results = self.vault.fetch_sync(plan, {}, on_progress=report_progress)
                with self.tx(write=True) as db:
                    self.apply_managed_policy(db)
                    if generation != self.sync_generation:
                        return
                    count = self.vault.apply_sync(db, plan, results)
                    self.sync_interval = (
                        2 if online and self.vault.has_backlog(db) else SYNC_INTERVAL
                    )
                    put(db, "last_synced", now())
                    put(db, "sync_error", None)
                    if count:
                        event(db, "Vault synced", f"Updated {count} local records.")
            finally:
                with self.lock:
                    self.last_sync = monotonic()
                    self.sync_progress = {}
                    self.syncing = False
        with self.tx() as db:
            deliver = get(db, "online") and not self.sync_requested.is_set()
        if deliver:
            self.deliveries.drain(online=self.can_deliver)

    def can_deliver(self):
        with self.tx() as db:
            return bool(get(db, "online")) and not self.sync_requested.is_set()

    @contextmanager
    def tx(self, *, write=False):
        with self.lock, closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            if write:
                db.execute("begin immediate")
            yield db

    def project_work(self, db, *, session_id=None, job_ids=()):
        """Project changed notes, or repair projections at startup when IDs are omitted."""
        if not job_ids:
            sessions = (
                db.execute("select * from sessions where id=?", (session_id,))
                if session_id
                else db.execute("select * from sessions")
            )
            for session in sessions:
                self.project_session(db, session)
        if not session_id:
            jobs = (
                (self.job(db, identity) for identity in job_ids)
                if job_ids
                else db.execute("select * from jobs")
            )
            for job in jobs:
                self.project_output(db, job)

    def project_session(self, db, session):
        rows = list(
            db.execute(
                "select * from messages where session=? order by id", (session["id"],)
            )
        )
        accounts = {r["account"] for r in rows}
        profiles = self.vault.accounts(db)
        body = "\n\n".join(
            f"**{r['stamp']} · {profiles.get(r['account'], {}).get('org') or r['account'] or 'Workspace'} · {r['input'].capitalize()}**\n\n{r['body']}"
            for r in rows
        )
        self.write_note(
            db,
            "sessions",
            session["id"],
            "Work session",
            body,
            session["started"],
            [],
            accounts.pop() if len(accounts) == 1 else None,
        )
        for row in rows:
            if row["note_kind"] == "decision":
                self.project_decision(db, row)

    def project_decision(self, db, row):
        identity = f"{row['session']}-{row['id']}"
        path = f"sessions/{identity}.md"
        if (self.vault.root / path).is_file() and db.execute(
            "select 1 from projection where path=?",
            (path,),
        ).fetchone():
            return
        self.write_note(
            db,
            "sessions",
            identity,
            "Session decision",
            row["body"],
            row["stamp"],
            [f"sessions/{row['session']}"],
            row["account"],
            note_kind="decision",
        )

    def project_output(self, db, job):
        data = json.loads(job["data"])
        if not data.get("body") or job["stage"] in ACTIVE:
            return
        self.write_note(
            db,
            "outputs",
            job["id"],
            self.title(job, data),
            data["body"],
            job["created"],
            [r["id"] for r in data.get("pack", [])],
            job["account"],
            approval=job["stage"],
        )

    def write_note(
        self, db, folder, identity, title, body, stamp, links, account, **fields
    ):
        meta = frontmatter(
            source="Fieldwork",
            source_id=identity,
            url=f"local://{folder}/{identity}",
            last_synced=stamp,
            links=[f"[[{s}]]" for s in links],
            account=account,
            **fields,
        )
        self.vault.project(
            db, f"{folder}/{identity}.md", meta + f"# {title}\n\n{body}\n"
        )

    def output_change(self, db, job_id):
        path = f"outputs/{job_id}.md"
        prior = db.execute(
            "select hash from projection where path=?", (path,)
        ).fetchone()
        if not prior:
            return []
        target = self.vault.root / path
        content = target.read_text() if target.exists() else ""
        if digest(content) == prior[0]:
            return []
        return [
            {
                "id": path,
                "reason": "local_edit",
                "before": "Saved queue version",
                "after": "The Markdown output was edited outside the queue. Import the edit before approving.",
            }
        ]

    def source_snapshot(self, records):
        snapshots = {}
        for record in records:
            if (
                record.get("folder") == "outputs"
                or record.get("folder") == "sessions"
                and record.get("note_kind") != "decision"
                or record.get("authority") not in ("provider", "human", None)
            ):
                continue
            snapshot = {key: record[key] for key in SOURCE_METADATA if key in record}
            if self.mode == "workspace":
                snapshot.update(
                    source_digest=digest(record["body"]), body=record["body"][:600]
                )
                if len(record["body"]) > 600:
                    snapshot["body_blocks"] = block_fingerprints(record["body"])
            else:
                snapshot["body"] = record["body"]
            snapshots[record["id"]] = snapshot
        return snapshots

    def bounded_pack(self, kind, data, query):
        originals = {source["id"]: source["body"] for source in data["pack"]}
        external = self.harness.audience(kind, data) != "internal"
        sources = (
            self.harness.customer_evidence(kind, data) if external else data["pack"]
        )
        selected = []
        for source in sources[:8]:
            if external and source.get("authority") == "generated":
                continue
            text, offset = excerpt(
                source["body"], query, meeting=source.get("folder") == "meetings"
            )
            if not text.strip():
                continue
            original = originals[source["id"]]
            if original != source["body"]:
                offset = original.find(text)
                if offset < 0:
                    # Removing private paragraphs can join non-contiguous passages.
                    offset = None
            selected.append(
                {
                    **source,
                    "body": text,
                    "source_digest": digest(original),
                    "excerpt_start": offset,
                    "excerpt_length": len(text),
                }
            )
        return selected

    def review_sources(self, records):
        current = {record["id"]: record for record in records}
        grouped = {}
        position = {}
        for offset, record in enumerate(records):
            if (
                record.get("folder") == "outputs"
                or (
                    record.get("folder") == "sessions"
                    and record.get("note_kind") != "decision"
                )
                or record.get("authority") not in ("provider", "human", None)
            ):
                continue
            identity = record["id"]
            position[identity] = offset
            for account in {record.get("account"), *record.get("accounts", ())} - {
                None
            }:
                grouped.setdefault(account, set()).add(identity)
        return current, grouped, position, {}, {}

    def changed(
        self, db, row, data, *, records=None, fixtures=None, review_sources=None
    ):
        if data.get("legacy", True):
            current = (
                fixtures if fixtures is not None else self.vault.fixture_records(db)
            )
            current = {r["id"]: r for r in current}
            previous = {r["id"]: r for r in data.get("pack", [])}
            ids = list(previous)
            digests = {}
            inactive = {}
        else:
            if review_sources is None:
                records = self.vault.evidence(db) if records is None else records
                review_sources = self.review_sources(records)
            current, grouped, position, digests, inactive = review_sources
            relevant = (
                set()
                if data.get("workflow_entry")
                else grouped.get(row["account"], set()) | grouped.get("all", set())
            )
            snapshot = data.get("source_snapshot", {})
            previous = {r["id"]: r for r in data.get("pack", [])}
            if not previous and not snapshot:
                return []
            # Compare captured evidence exactly. Compare the rest of the account to
            # reveal newly added or changed sources even if the old pack missed them.
            for identity, old in snapshot.items():
                previous.setdefault(identity, old)
            ids = [
                *previous,
                *sorted(relevant.difference(previous), key=position.__getitem__),
            ]
        changes = []
        for identity in ids:
            old, new = previous.get(identity), current.get(identity)
            metadata = []
            same_body = False
            before = old["body"][:4000] if old else ""
            after = new["body"][:4000] if new else "Deleted"
            reason = "added" if old is None else "changed"
            if new is None:
                reason = "deleted"
                if old and old.get("authority") == "derived":
                    reason = "unavailable"
                    after = "This local summary is no longer in the current vault."
                elif not data.get("legacy", True):
                    # A disabled source or a changed account hides its cached records.
                    # Only check existence; the current account cannot read that copy.
                    if identity not in inactive:
                        inactive[identity] = (
                            db.execute(
                                "select 1 from records where id=?", (identity,)
                            ).fetchone()
                            is not None
                        )
                    if inactive[identity]:
                        reason = "unavailable"
                        after = "Unavailable with the current source connections and sync settings."
            if old is not None and new is not None:
                # Older snapshots contain only fields known during drafting.
                metadata = [
                    {"field": key, "before": old.get(key), "after": new.get(key)}
                    for key in SOURCE_METADATA
                    if (key in old or key in SHARING_FIELDS)
                    and old.get(key) != new.get(key)
                ]
                if expected := old.get("source_digest"):
                    if identity not in digests:
                        digests[identity] = digest(new["body"])
                    same_body = expected == digests[identity]
                    if not same_body:
                        before, after = changed_passage(
                            old, new["body"], snapshot.get(identity, {})
                        )
                    else:
                        after = before
                else:
                    same_body = old["body"] == new["body"]
                if same_body and not metadata:
                    continue
            changes.append(
                {
                    "id": identity,
                    "title": (new or old)["title"],
                    "source": (new or old)["source"],
                    "reason": reason,
                    "before": before,
                    "after": after,
                    "body_changed": not same_body,
                    "metadata": metadata,
                }
            )
        return changes

    def title(self, row, data):
        if data.get("workflow_entry"):
            return data["workflow_title"]
        account, kind = row["account"], row["kind"]
        if data.get("title"):
            return data["title"]
        if self.mode == "demo" and account in CASES and kind in KINDS:
            return heading(account, kind)
        if self.mode == "workspace" and kind == "email":
            profile = self.profile(row, data)
            subject = profile.get("deal") or profile.get("topic") or profile["org"]
            subject = " ".join(subject.split())[:170]
            return f"{subject} follow-up"
        label = OUTPUTS[kind].label
        if kind != "crm_note":
            label = label[:1].lower() + label[1:]
        return f"{self.profile(row, data)['org']} {label}"

    def profile(self, row, data):
        return data.get("profile") or CASES[row["account"]]

    def revision(self, db, row):
        preference = get(db, "send_on_approve") if row["kind"] == "email" else False
        return digest(json.dumps([row["stage"], row["data"], bool(preference)]))

    def delivery_profile(self, db, row, data, profiles=None):
        profile = self.profile(row, data)
        if row["kind"] != "email":
            return profile
        profiles = self.vault.accounts(db) if profiles is None else profiles
        contacts = profiles.get(row["account"], {}).get("contacts", [])
        return {**profile, "contacts": contacts}

    def followup_sources(self, row, data):
        if row["kind"] != "email" or not data.get("followup_review"):
            return None
        return verified_sources(
            data, self.profile(row, data)["person"], data.get("body", "")
        )

    def delivery_metadata(self, db, row, data, profiles=None):
        output = output_metadata(
            row["kind"],
            self.delivery_profile(db, row, data, profiles),
            self.title(row, data),
            data.get("body", ""),
            data.get("pack", []),
            send_email=bool(get(db, "send_on_approve")) and not data.get("gmail_draft_only"),
            headers=data.get("email_headers"),
            delivery_provider=data.get("delivery_provider"),
            verified_source_ids=self.followup_sources(row, data),
        )
        if data.get("workflow_type") == "meeting" and row["kind"] == "task":
            output["delivery_options"] = [
                option for option in output["delivery_options"] if option["provider"] != "hubspot"
            ]
        return output

    def visible_job(
        self,
        db,
        row,
        *,
        records=None,
        fixtures=None,
        profiles=None,
        review_sources=None,
        compact=False,
    ):
        data = json.loads(row["data"])
        job = dict(row)
        del job["data"]
        internal = {
            "source_snapshot",
            "voice_examples",
            "approved_output",
            "profile",
            "followup_review",
            "narrative_review",
            "narrative_edit_before",
            "reviewer_verification",
        }
        job.update({key: value for key, value in data.items() if key not in internal})
        job["revision"] = self.revision(db, row)
        job["title"] = self.title(row, data)
        job["external_audience"] = (
            self.harness.audience(row["kind"], data) != "internal"
        )
        job["priority"] = data.get("priority", "normal")
        if compact and row["kind"] != "email":
            job["output"] = data.get("approved_output") or {
                "destination": destination(
                    row["kind"], delivery_provider=data.get("delivery_provider")
                )
            }
        else:
            job["output"] = data.get("approved_output") or self.delivery_metadata(
                db, row, data, profiles
            )
        if (
            row["stage"] == "approved"
            and row["kind"] == "email"
            and "approved_output" not in data
        ):
            # Older workspaces stored the route only in the audit outbox.
            delivery = db.execute(
                "select destination from outbox where job=? and destination in ('Gmail drafts','Gmail sent')",
                (row["id"],),
            ).fetchone()
            if delivery:
                job["output"]["destination"] = delivery["destination"]
        job["destination"] = data.get(
            "approved_destination", job["output"]["destination"]
        )
        job["changes"] = (
            self.changed(
                db,
                row,
                data,
                records=records,
                fixtures=fixtures,
                review_sources=review_sources,
            )
            + self.output_change(db, row["id"])
            if row["stage"] in REVIEWABLE
            else []
        )
        if compact:
            from desk_views import job_preview

            return job_preview(job)
        return job

    def state(self, *, compact=False):
        compact = compact and self.mode == "workspace"
        with self.tx() as db:
            records, fixtures = self.vault.evidence(db), self.vault.fixture_records(db)
            profiles = self.vault.accounts(db)
            review_sources = self.review_sources(records)
            jobs = [
                self.visible_job(
                    db,
                    row,
                    records=records,
                    fixtures=fixtures,
                    profiles=profiles,
                    review_sources=review_sources,
                    compact=compact,
                )
                for row in db.execute(
                    "select * from jobs order by created desc,rowid desc"
                )
            ]
            session = get(db, "session")
            state = {
                "mode": self.mode,
                "online": get(db, "online"),
                "connections": self.connections.list() if self.connections else [],
                "sync_enabled": bool(get(db, "sync_enabled")),
                "network_available": self.network_available,
                "syncing": self.syncing
                or (self.mode == "workspace" and self.sync_requested.is_set()),
                "last_synced": get(db, "last_synced"),
                "sync_progress": self.sync_progress,
                "sync_error": get(db, "sync_error"),
                "managed_policy": self.managed_policy()
                if self.managed_policy
                else None,
                "voice_profile": {
                    "greeting": "Hi",
                    "closing": "Thanks,",
                    "signature": "",
                    "max_sentence_words": 30,
                    **self.harness.config.get("voice", {}),
                },
                "accounts": {
                    identity: {
                        key: profile.get(key)
                        for key in ("org", "person", "email", "deal", "contacts")
                    }
                    for identity, profile in profiles.items()
                },
                "requests": list(REQUESTS),
                "jobs": jobs,
                "session": session,
                "session_account": session_account(db, session),
                "writer": self.writer_mode,
                "records": records,
                "entities": self.vault.entities(db),
                "sources": self.vault.sources(db),
                "sync_policy": self.vault.policy(db),
                "remote": {
                    k: v
                    for k, v in get(db, "remote").items()
                    if k not in ("_records", "_modified_at")
                },
                "settings": {"send_on_approve": bool(get(db, "send_on_approve"))},
                "metrics": readout(db),
                "response": get(db, "response"),
                "events": [
                    dict(r)
                    for r in db.execute(
                        "select * from events order by id desc limit 100"
                    )
                ],
                "notes": [
                    dict(r)
                    for r in db.execute(
                        "select * from messages order by id desc limit 30"
                    )
                ],
                "outbox": self.deliveries.rows(db)
                if self.deliveries
                else [
                    dict(r)
                    for r in db.execute("select * from outbox order by stamp desc")
                ],
                "edits": [
                    dict(r)
                    for r in db.execute(
                        "select * from edits order by id desc limit 100"
                    )
                ],
            }
            if compact:
                from desk_views import (
                    delivery_preview,
                    fields,
                    note_card,
                    search_preview,
                    source_status,
                )

                state.update(
                    compact=True,
                    records=[note_card(note) for note in records],
                    entities=[note_card(note) for note in state["entities"]],
                    sources=[source_status(source) for source in state["sources"]],
                    outbox=[delivery_preview(row) for row in state["outbox"]],
                    edits=[
                        fields(edit, ("id", "job", "stamp")) for edit in state["edits"]
                    ],
                    response=search_preview(state["response"]),
                )
            return state

    def inspect_job(self, job_id, *, trace=False):
        with self.tx() as db:
            row = self.job(db, job_id)
            if trace:
                result = {
                    "trace": json.loads(row["data"]).get("trace", []),
                    "revision": self.revision(db, row),
                }
            else:
                job = self.visible_job(db, row)
                job.pop("trace", None)
                return job
        if archive := self.harness.inference_archive:
            result["inferences"] = archive.summary(job_id)
        return result

    def inspect_inference(self, job_id, call_id):
        with self.tx() as db:
            self.job(db, job_id)
        if not self.harness.inference_archive or not re.fullmatch(
            r"[a-f0-9]{64}", call_id
        ):
            raise ValueError("This local model call is unavailable.")
        return self.harness.inference_archive.inspect(job_id, call_id)

    def inspect_note(self, identity):
        with self.tx() as db:
            for record in self.vault.evidence(db):
                if record["id"] == identity:
                    return record
        raise ValueError("This source is no longer in the vault.")

    def inspect_delivery(self, job_id, destination):
        with self.tx() as db:
            row = db.execute(
                "select payload from outbox where job=? and destination=?",
                (job_id, destination),
            ).fetchone()
            if row:
                payload = json.loads(row["payload"])
                return {
                    "payload": {
                        key: value
                        for key, value in payload.items()
                        if not key.startswith("_")
                    }
                }
        raise ValueError("This delivery record is unavailable.")

    def inspect_edit(self, identity):
        with self.tx() as db:
            row = db.execute("select * from edits where id=?", (identity,)).fetchone()
            if row:
                return dict(row)
        raise ValueError("This draft edit is unavailable.")

    def export(self, job_id, format):
        with self.tx() as db:
            row = self.job(db, job_id)
            if row["stage"] in ACTIVE:
                raise ValueError("Wait for the draft before exporting.")
            job = self.visible_job(db, row)
            if not job.get("body"):
                raise ValueError("This job has no draft to export.")
            return export_artifact(job, format)

    def decision_records(self, identity="", query=""):
        with self.tx() as db:
            if not identity:
                rows = workflow_entries.summaries(db, "decision", query)
                return {"records": rows[:100], "more": len(rows) > 100}
            versions = workflow_entries.versions(db, "decision", identity)
            if not versions:
                raise ValueError("This decision could not be found.")
            sources = workflow_sources(self.vault, db)
            return {
                "id": identity,
                "versions": [
                    decisions.available_version(version, sources) for version in versions
                ],
            }

    def attention(self, timezone):
        with self.tx() as db:
            records = self.vault.evidence(db)
            coverage = [
                {key: row[key] for key in ("name", "count", "status", "last_sync", "catching_up")}
                for row in self.vault.sources(db)
                if row["name"] in ATTENTION_SOURCES
            ]
            online = bool(get(db, "online"))
        moment = datetime.now(timezone)
        items = attention_items(records, moment)
        return {
            "day": moment.date().isoformat(),
            "online": online,
            "coverage": coverage,
            "items": items[:100],
            "total": len(items),
        }

    def analysis_records(self, identity="", query="", *, revision=None):
        with self.tx() as db:
            if not identity:
                rows = workflow_entries.summaries(db, "analysis", query)
                return {"records": rows[:100], "more": len(rows) > 100}
            saved = workflow_entries.version(db, "analysis", identity, revision)
        return {
            "id": identity,
            "revision": saved["revision"],
            "saved": saved["saved"],
            **data_lab.analyze(saved),
        }

    def analysis_action(self, args):
        action = args["action"]
        analysis = data_lab.analyze(args["data"], preview=action == "preview")
        if action in ("preview", "run"):
            return analysis
        if action != "save":
            raise ValueError("Choose an analysis action.")
        identity, revision = args.get("id", ""), args.get("revision")
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest saved analysis before continuing.")
        with self.tx(write=True) as db:
            identity = workflow_entries.save(db, "analysis", identity, revision, analysis["entry"])
            saved = workflow_entries.version(db, "analysis", identity)
        return {
            "id": identity, "revision": saved["revision"], "saved": saved["saved"], **analysis,
        }

    def experiment_records(self, identity="", query="", *, revision=None):
        with self.tx() as db:
            if not identity:
                rows = workflow_entries.summaries(db, "experiment", query)
                return {"records": rows[:100], "more": len(rows) > 100}
            saved = workflow_entries.version(db, "experiment", identity, revision)
            versions = workflow_entries.revision_index(db, "experiment", identity)
            sources = workflow_sources(self.vault, db)
            return {"id": identity, "versions": versions, **experiments.display(saved, sources)}

    def experiment_action(self, args):
        identity, revision = args.get("id", ""), args.get("revision")
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest experiment version before continuing.")
        with self.tx(write=True) as db:
            previous = workflow_entries.version(db, "experiment", identity) if identity else None
            if previous and previous["revision"] != revision:
                raise ValueError("This experiment changed. Open the latest version.")
            sources = workflow_sources(self.vault, db)
            data = experiments.apply(args["action"], args.get("data", {}), previous, sources)
            return {"id": workflow_entries.save(db, "experiment", identity, revision, data)}

    def project_records(self, identity="", query=""):
        with self.tx() as db:
            records = workflow_sources(self.vault, db)
            sources = self.vault.sources(db)
            catalog = projects.read_catalog(records, sources, self.vault.adapters)
            coverage = [
                {key: source[key] for key in ("name", "status", "last_sync", "catching_up")}
                for source in sources
                if source["name"] in projects.SUPPORT | {projects.ASANA, projects.DRAGON}
            ]
            online = bool(get(db, "online"))
            if not identity:
                saved = {
                    row["project"]: row["title"]
                    for row in db.execute(
                        """select p.project,e.title from project_workspaces p
                           join workflow_entries e on e.id=p.entry"""
                    )
                }
                rows = [
                    {**project, "available": True, "saved": key in saved}
                    for key, project in catalog.items()
                ]
                rows.extend(
                    {"id": key, "title": title, "available": False, "saved": True}
                    for key, title in saved.items()
                    if key not in catalog
                )
                rows = sorted(
                    (row for row in rows if query.casefold() in row["title"].casefold()),
                    key=lambda row: (not row["saved"], row["title"].casefold(), row["id"]),
                )
                return {"records": rows[:100], "more": len(rows) > 100, "coverage": coverage, "online": online}
            entry = projects.saved_identity(db, identity)
            saved = workflow_entries.version(db, "project", entry) if entry else None
            project = catalog.get(identity)
            if not project and not saved:
                raise ValueError("This project is unavailable in the local cache.")
            if project:
                result = projects.summarize(project, saved, records, catalog)
                result.pop("state")
            else:
                result = {
                    "project": saved["project"], "tasks": [], "milestones": [],
                    "related": projects.related_sources(saved, records),
                    "changes": [], "issue": "The project is unavailable in the current cache.",
                    "baseline_at": saved["update_baseline"]["at"] if saved["update_baseline"] else None,
                }
            drafts = [
                dict(row)
                for row in db.execute(
                    """select id,stage,created from jobs
                       where json_extract(data,'$.workflow_entry')=?
                       order by rowid desc limit 50""",
                    (entry,),
                )
            ] if entry else []
            return {
                **result, "available": bool(project), "online": online, "coverage": coverage,
                "revision": saved["revision"] if saved else None,
                "notes": saved["notes"] if saved else "",
                "last_draft": saved["last_draft"] if saved else None,
                "drafts": drafts,
                "choices": [
                    {"id": key, "title": row["title"], "source": row["source"]}
                    for key, row in records.items() if row["source"] in projects.SUPPORT
                ],
            }

    def project_action(self, args):
        identity, revision = args.get("id"), args.get("revision")
        if not isinstance(identity, str) or (revision is not None and type(revision) is not int):
            raise ValueError("Open a project before continuing.")
        with self.lock, self.tx(write=True) as db:
            records = workflow_sources(self.vault, db)
            catalog = projects.read_catalog(records, self.vault.sources(db), self.vault.adapters)
            project = catalog.get(identity)
            if not project:
                raise ValueError("This project is unavailable in the local cache.")
            entry = projects.saved_identity(db, identity)
            previous = workflow_entries.version(db, "project", entry) if entry else None
            if revision != (previous["revision"] if previous else None):
                raise ValueError("The project record changed. Open it again before continuing.")
            action = args["action"]
            if action == "save_project":
                data = projects.normalize(project, args.get("data"), records, previous)
                saved = workflow_entries.save(db, "project", entry or "", revision, data)
                if not entry:
                    db.execute("insert into project_workspaces values (?,?)", (identity, saved))
                return {"id": identity}
            if action != "draft_project_update":
                raise ValueError("Choose a project action.")
            if not previous:
                raise ValueError("Save the project evidence before preparing an update.")
            review = projects.summarize(project, previous, records, catalog)
            body, pack = projects.weekly_draft(review, records, self.harness.budget("brief").tokens)
            identity_hash = digest(json.dumps({
                "project": project,
                "state": review["state"],
                "related": [source["digest"] for source in previous["related"]],
                "week": list(datetime.now(UTC).isocalendar()[:2]),
            }, sort_keys=True))
            last = previous["last_draft"]
            if last and last["digest"] == identity_hash:
                return {"id": identity, "job": last["job"]}
            job = self.queue_workflow_output(
                db, entry, revision, f"Weekly project update · {project['title']}", pack,
                label="project-update", workflow_type="project", body=body,
            )
            previous.pop("revision")
            previous.pop("saved")
            previous.update(
                update_baseline={"at": now(), "tasks": review["state"]},
                last_draft={"job": job, "digest": identity_hash, "changes": review["changes"]},
            )
            workflow_entries.save(db, "project", entry, revision, previous)
            return {"id": identity, "job": job}

    def practice_records(self, identity="", query=""):
        with self.tx() as db:
            records = workflow_sources(self.vault, db)
            choices = [
                {"id": key, "title": row["title"], "source": row["source"]}
                for key, row in records.items() if row["source"] in practice.SOURCES
            ]
            if not identity:
                entries = workflow_entries.summaries(db, "practice", query)
                return {"records": entries[:100], "more": len(entries) > 100, "choices": choices}
            versions = workflow_entries.versions(db, "practice", identity)
            if not versions:
                raise ValueError("This exercise could not be found.")
            return {
                "id": identity, "choices": choices,
                "versions": practice.display(db, identity, versions, records),
            }

    def practice_action(self, args):
        identity = args.get("id", "")
        revision = args.get("revision")
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open a saved exercise version before continuing.")
        action = args["action"]
        fields = args.get("data")
        with self.tx(write=action != "preview_practice") as db:
            records = workflow_sources(self.vault, db)
            if action == "preview_practice":
                return practice.propose(fields, records)
            if action == "save_practice":
                saved = practice.save_rubric(fields, records)
                return {"id": workflow_entries.save(db, "practice", identity, revision, saved)}
            if action != "assess_practice" or not identity:
                raise ValueError("Save the reviewed rubric before evaluating an answer.")
            exercise = workflow_entries.version(db, "practice", identity, revision)
            position = practice.assess_attempt(db, identity, exercise, fields, records)
            return {"id": identity, "attempt": position}

    def practice_transcription(self, identity, revision):
        with self.tx() as db:
            exercise = workflow_entries.version(db, "practice", identity, revision)
            practice.require_available(exercise, workflow_sources(self.vault, db))

    def paperwork_records(self, identity="", query="", *, revision=None):
        with self.tx() as db:
            if not identity:
                rows = workflow_entries.summaries(db, "paperwork", query)
                return {"records": rows[:100], "more": len(rows) > 100, "template": paperwork.TEMPLATE}
            packet = workflow_entries.version(db, "paperwork", identity, revision)
            versions = workflow_entries.revision_index(db, "paperwork", identity)
            return {
                **packet, "id": identity, "versions": versions, "checks": paperwork.summary(packet),
                "template_metadata": paperwork.TEMPLATE,
            }

    def paperwork_action(self, args):
        identity, revision = args.get("id", ""), args.get("revision")
        action = args["action"]
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest packet revision before continuing.")
        with self.tx(write=True) as db:
            previous = workflow_entries.version(db, "paperwork", identity) if identity else None
            if previous and previous["revision"] != revision:
                raise ValueError("The packet changed. Open the latest revision before continuing.")
            if action == "remove_paperwork_attachment":
                if not previous:
                    raise ValueError("Open a packet before removing an attachment.")
                lines = [row for row in previous["lines"] if row["id"] != args.get("attachment")]
                if len(lines) == len(previous["lines"]):
                    raise ValueError("This attachment is unavailable in the current packet.")
                data = {
                    key: value for key, value in previous.items() if key not in {"revision", "saved"}
                }
                data.update(lines=lines, reviewed="", mixed_reviewed=False)
            else:
                data = paperwork.normalize(args.get("data"), previous)
                if action == "review_paperwork":
                    data = paperwork.review(data)
                elif action != "save_paperwork":
                    raise ValueError("Choose a reimbursement action.")
            saved = workflow_entries.save(db, "paperwork", identity, revision, data)
            return {"id": saved}

    def attach_paperwork(self, identity, revision, filename, content):
        with self.tx() as db:
            packet = workflow_entries.version(db, "paperwork", identity)
            if packet["revision"] != revision:
                raise ValueError("The packet changed. Open the latest revision before attaching receipts.")
        item = paperwork.capture(filename, content)
        data = paperwork.add_attachment(
            {key: value for key, value in packet.items() if key not in {"revision", "saved"}},
            item,
        )
        with self.tx(write=True) as db:
            workflow_files.store(db, item["digest"], content)
            workflow_entries.save(db, "paperwork", identity, revision, data)
            saved = workflow_entries.version(db, "paperwork", identity)
            return {"id": identity, "revision": saved["revision"]}

    def paperwork_export(self, identity, revision, attachment=""):
        with self.tx() as db:
            packet = workflow_entries.version(db, "paperwork", identity, revision)

            if attachment:
                receipt = next((row for row in packet["lines"] if row["id"] == attachment), None)
                if receipt is None:
                    raise ValueError("This receipt is unavailable in the selected packet revision.")
                return workflow_files.read(db, receipt["digest"]), workflow_files.safe_filename(receipt["name"]), "application/octet-stream"
            return paperwork.bundle(packet, lambda key: workflow_files.read(db, key)), "reimbursement.zip", "application/zip"

    def travel_records(self, identity="", query="", *, revision=None):
        with self.tx() as db:
            if not identity:
                rows = workflow_entries.summaries(db, "travel", query)
                return {"records": rows[:100], "more": len(rows) > 100}
            packet = workflow_entries.version(db, "travel", identity, revision)
            records = workflow_sources(self.vault, db)
            view = travel.display(packet, records, lambda key: workflow_files.available(db, key))
            return {
                **view, "id": identity, "field_labels": travel.FIELDS,
                "arrival": travel.arrival_lines(view),
                "versions": workflow_entries.revision_index(db, "travel", identity),
                "choices": [
                    {"id": key, "title": row["title"], "source": row["source"]}
                    for key, row in records.items() if row["source"] in travel.SOURCES
                ],
            }

    def travel_action(self, args):
        identity, revision = args.get("id", ""), args.get("revision")
        action = args["action"]
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest trip revision before continuing.")
        with self.tx(write=True) as db:
            raw = workflow_entries.version(db, "travel", identity) if identity else None
            if raw and raw["revision"] != revision:
                raise ValueError("The trip changed. Open its latest revision.")
            records = workflow_sources(self.vault, db)
            if raw:
                view = travel.display(raw, records, lambda key: workflow_files.available(db, key))
                packet = {key: value for key, value in raw.items() if key not in {"revision", "saved"}}
            elif action != "save_trip":
                raise ValueError("Save the trip before continuing.")
            else:
                view, packet = {"sources": []}, None
            if action == "save_trip":
                unavailable = {row["id"] for row in view["sources"] if row["availability"] == "unavailable"}
                data = travel.normalize(args.get("data"), packet, unavailable)
            elif action == "attach_trip_source":
                key = args.get("source")
                note = records.get(key) if isinstance(key, str) else None
                if not note or note["source"] not in travel.SOURCES:
                    raise ValueError("Choose a cached confirmation from the Vault.")
                if any(source["id"] == key for source in packet["sources"]):
                    raise ValueError("Remove the existing confirmation before capturing another copy.")
                data = travel.attach(packet, travel.note_capture(note))
            elif action == "add_trip_entry":
                data = travel.manual(packet, args.get("kind"))
            elif action == "remove_trip_source":
                key = args.get("source")
                if not any(row["id"] == key for row in packet["sources"]):
                    raise ValueError("Choose an attached trip confirmation.")
                data = {
                    **packet, "sources": [row for row in packet["sources"] if row["id"] != key],
                    "entries": [row for row in packet["entries"] if row["source"] != key],
                    "prepared": "", "checked": "",
                }
            elif action == "check_trip":
                data = {**packet, "checked": now()}
            elif action == "prepare_trip":
                if view["issues"] or not packet["entries"]:
                    raise ValueError("Check the unavailable confirmations and add an itinerary entry before preparing the offline pack.")
                for row in view["sources"]:
                    if row["kind"] == "file":
                        workflow_files.read(db, row["digest"])
                data = {**packet, "checked": now(), "prepared": now()}
            else:
                raise ValueError("Choose a trip action.")
            return {"id": workflow_entries.save(db, "travel", identity, revision, data)}

    def attach_travel(self, identity, revision, filename, content):
        with self.tx() as db:
            packet = workflow_entries.version(db, "travel", identity)
            if packet["revision"] != revision:
                raise ValueError("The trip changed. Open its latest revision before attaching documents.")
        item = travel.file_capture(filename, content)
        data = travel.attach(
            {key: value for key, value in packet.items() if key not in {"revision", "saved"}}, item
        )
        with self.tx(write=True) as db:
            workflow_files.store(db, item["digest"], content)
            workflow_entries.save(db, "travel", identity, revision, data)
            return {"id": identity, "revision": workflow_entries.version(db, "travel", identity)["revision"]}

    def travel_export(self, identity, revision, attachment=""):
        with self.tx() as db:
            packet = workflow_entries.version(db, "travel", identity, revision)
            records = workflow_sources(self.vault, db)
            view = travel.display(packet, records, lambda key: workflow_files.available(db, key))
            if attachment:
                source = next((
                    row for row in view["sources"] if row["id"] == attachment and row["availability"] != "unavailable"
                ), None)
                if source is None:
                    raise ValueError("This confirmation is unavailable in the selected trip revision.")
                if source["kind"] == "file":
                    return workflow_files.read(db, source["digest"]), workflow_files.safe_filename(source["title"]), "application/octet-stream"
                title = workflow_files.safe_filename(source["title"]) + ".txt"
                return source["body"].encode(), title, "text/plain"
            return travel.archive(view, lambda key: workflow_files.read(db, key)), "travel-pack.zip", "application/zip"

    def studio_records(self, identity="", query=""):
        with self.tx() as db:
            if not identity:
                rows = workflow_entries.summaries(db, "studio", query)
                return {"records": rows[:100], "more": len(rows) > 100}
            story = workflow_entries.version(db, "studio", identity)
            return {
                **studio.annotated(story), "id": identity,
                "formats": studio.FORMATS, "reference_kinds": studio.KINDS,
            }

    def studio_action(self, args):
        identity, revision = args.get("id", ""), args.get("revision")
        action, fields = args["action"], args.get("data", {})
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest story revision before continuing.")
        if action in {"generate_scene", "review_scene_model"}:
            return self.studio_local_action(identity, revision, action, fields)
        with self.tx(write=True) as db:
            raw = workflow_entries.version(db, "studio", identity) if identity else None
            if raw and raw["revision"] != revision:
                raise ValueError("The story changed. Open its latest revision before continuing.")
            story = {key: value for key, value in raw.items() if key not in {"revision", "saved"}} if raw else None
            result = studio.apply(story, action, fields)
            saved = workflow_entries.save(db, "studio", identity, revision, result)
            if action == "add_scene":
                scene = result["scenes"][-1]
                return {"id": saved, "scene": scene["id"], "branch": scene["chosen"]}
            if action == "fork_scene":
                scene, _ = studio.scene_and_branch(result, fields.get("scene"), fields.get("branch"))
                return {"id": saved, "scene": scene["id"], "branch": scene["branches"][-1]["id"]}
            return {"id": saved}

    def studio_local_action(self, identity, revision, action, fields):
        if not isinstance(fields, dict) or not identity:
            raise ValueError("Open a saved scene branch before using the local writer.")
        with self.tx() as db:
            raw = workflow_entries.version(db, "studio", identity)
            if raw["revision"] != revision:
                raise ValueError("The story changed. Open its latest revision.")
            story = {key: value for key, value in raw.items() if key not in {"revision", "saved"}}
        model, pin = self.workspace_writer()
        if action == "generate_scene":
            request, branch_fields = studio.generation(story, fields, model)
        else:
            request = studio.review_request(story, fields, model)
        try:
            output = generate(request, timeout=45, expected_digest=pin)
        except (OSError, ValueError) as error:
            raise ValueError(f"Local writer unavailable. {error}") from error
        if action == "generate_scene":
            studio.apply(story, "generated_scene", {**branch_fields, "body": output})
            scene, _ = studio.scene_and_branch(story, fields.get("scene"), fields.get("branch"))
            response = {"scene": scene["id"], "branch": scene["branches"][-1]["id"]}
        else:
            _, branch = studio.scene_and_branch(story, fields.get("scene"), fields.get("branch"))
            studio.save_review(story, branch, output)
            response = {}
        with self.tx(write=True) as db:
            saved = workflow_entries.save(db, "studio", identity, revision, story)
            return {"id": saved, **response}

    def studio_transcription(self, identity, revision):
        with self.tx() as db:
            workflow_entries.version(db, "studio", identity, revision)

    def workspace_writer(self):
        configured = self.harness.roles.get("writer", "")
        model = configured.removeprefix("ollama:") if configured.startswith("ollama:") else WRITER_MODEL
        pin = self.harness.config.get("model_digests", {}).get(model, WRITER_DIGEST if model == WRITER_MODEL else None)
        return model, pin

    def studio_export(self, identity, revision):
        with self.tx() as db:
            story = workflow_entries.version(db, "studio", identity, revision)
        return studio.export(story).encode()

    def journal_records(self, identity="", query=""):
        with self.tx() as db:
            if not identity:
                rows = workflow_entries.summaries(db, "journal", query)
                return {"records": rows[:100], "more": len(rows) > 100, "sources": list(journal.SOURCES)}
            entry = workflow_entries.version(db, "journal", identity)
            records = workflow_sources(self.vault, db)
            grants = journal.sharing_grants(entry)
            entry.pop("sharing")
            entry.pop("secondary_sharing", None)
            entry["shared"] = "chat" in grants
            entry["additional_access"] = sorted(grants - {"chat"})
            return {
                **entry, "id": identity, "included": journal.using(entry, records),
                "candidate_evidence": journal.timeline(entry, records),
                "sources": list(journal.SOURCES), "coverage": self.workflow_coverage(db, entry["providers"]),
            }

    def workflow_coverage(self, db, providers):
        return [
            {key: row[key] for key in ("name", "status", "count", "last_sync", "catching_up")}
            for row in self.vault.sources(db) if row["name"] in providers
        ]

    def journal_action(self, args):
        identity, revision = args.get("id", ""), args.get("revision")
        action = args["action"]
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest journal revision before continuing.")
        with self.tx(write=action not in {"preview_journal", "suggest_journal_themes"}) as db:
            records = workflow_sources(self.vault, db)
            if action == "preview_journal":
                filters = journal.scope(args.get("data"))
                return {
                    **journal.timeline(filters, records),
                    "coverage": self.workflow_coverage(db, filters["providers"]),
                }
            previous = workflow_entries.version(db, "journal", identity) if identity else None
            if previous and previous["revision"] != revision:
                raise ValueError("The journal entry changed. Open its latest revision.")
            entry = {key: value for key, value in previous.items() if key not in {"revision", "saved"}} if previous else None
            if action == "save_journal":
                result = journal.normalize(args.get("data"), entry, records)
            elif not entry:
                raise ValueError("Save the journal entry before continuing.")
            elif action == "refresh_journal":
                result = journal.refresh(entry, records)
            elif action == "suggest_journal_themes":
                return {"proposals": journal.suggestions(entry, records)}
            elif action == "approve_journal_theme":
                result = journal.approve_theme(entry, args.get("label"), records)
            elif action == "share_journal":
                result = journal.share(entry, args.get("allowed"), args.get("scope", "chat"))
            elif action == "review_journal":
                result = journal.review(entry, args.get("include_evidence"))
            else:
                raise ValueError("Choose a journal action.")
            saved = workflow_entries.save(db, "journal", identity, revision, result)
            revoked = sorted(journal.sharing_grants(entry) - journal.sharing_grants(result))
            return {"id": saved, **({"revoked": revoked} if revoked else {})}

    def journal_export(self, identity, revision):
        with self.tx() as db:
            entry = workflow_entries.version(db, "journal", identity, revision)
            return journal.export(entry, workflow_sources(self.vault, db)).encode()

    def chat_sources(self, db):
        return {
            **{key: row for key, row in workflow_sources(self.vault, db).items() if row["source"] in chat.SOURCES},
            **journal.shared_records(db),
        }

    def chat_records(self, identity="", query=""):
        with self.tx() as db:
            records = self.chat_sources(db)
            available = {
                "choices": [
                    {"id": key, "title": row["title"], "source": row["source"]}
                    for key, row in records.items()
                ],
            }
            if not identity:
                rows = workflow_entries.summaries(db, "chat", query)
                return {**available, "records": rows[:100], "more": len(rows) > 100}
            thread = workflow_entries.version(db, "chat", identity)
            return {
                **chat.display(db, identity, thread, records), **available, "id": identity,
                "coverage": self.workflow_coverage(db, {row["source"] for row in thread["packet"]}),
            }

    def chat_action(self, args):
        action = args["action"]
        identity, revision = args.get("id", ""), args.get("revision")
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest conversation revision before continuing.")
        if action == "send_topic_chat":
            return self.chat_send(identity, revision, args)
        with self.tx(write=True) as db:
            previous = workflow_entries.version(db, "chat", identity) if identity else None
            if previous and previous["revision"] != revision:
                raise ValueError("The conversation changed. Open its latest revision.")
            thread = {key: value for key, value in previous.items() if key not in {"revision", "saved"}} if previous else None
            if action == "save_topic_chat":
                updated = chat.save_thread(args.get("data"), thread, self.chat_sources(db))
            elif not thread:
                raise ValueError("Save the conversation before continuing.")
            elif action == "refresh_topic_chat":
                updated = chat.refresh(thread, self.chat_sources(db))
            elif action in {"pin_topic_chat", "remove_topic_chat_pin"}:
                updated = chat.pin(thread, args.get("data"), remove=action == "remove_topic_chat_pin")
            elif action == "review_topic_chat":
                updated = chat.review(thread)
            else:
                raise ValueError("Choose a conversation action.")
            return {"id": workflow_entries.save(db, "chat", identity, revision, updated)}

    def chat_send(self, identity, revision, args):
        with self.tx() as db:
            saved = workflow_entries.version(db, "chat", identity)
            if saved["revision"] != revision:
                raise ValueError("The conversation changed. Open its latest revision.")
            thread = {key: value for key, value in saved.items() if key not in {"revision", "saved"}}
            coverage = self.workflow_coverage(db, {row["source"] for row in thread["packet"]})
            turn = chat.prepare_turn(thread, self.chat_sources(db), args.get("message"), coverage)
        if args.get("local_suggestions") is True:
            model, pin = self.workspace_writer()
            try:
                turn["suggestion"] = generate(chat.model_request(turn, model), timeout=30, expected_digest=pin)[:3000]
            except (OSError, ValueError):
                turn["suggestion_issue"] = "The configured local model is unavailable. The evidence passages are available below."
        used = {item["source"] for item in turn["observations"]}
        with self.tx(write=True) as db:
            current = self.chat_sources(db)
            if any(
                row["id"] in used and chat.availability(row, current) == "unavailable"
                for row in turn["packet"]
            ):
                raise ValueError("Evidence access changed while answering. Check the packet and try again.")
            thread["turn_count"] += 1
            thread["review"] = None
            workflow_entries.save(db, "chat", identity, revision, thread)
            chat.append(db, identity, turn, thread["turn_count"])
        return {"id": identity, "turn": thread["turn_count"]}

    def chat_export(self, identity, revision):
        with self.tx() as db:
            saved = workflow_entries.version(db, "chat", identity)
            if saved["revision"] != revision or not saved["review"]:
                raise ValueError("Review the current conversation before exporting its transcript.")
            view = chat.display(db, identity, saved, self.chat_sources(db))
            return chat.transcript(view).encode()

    def idea_sources(self, db):
        return {
            **{key: row for key, row in workflow_sources(self.vault, db).items() if row["source"] in ideas.SOURCES},
            **journal.shared_records(db, "ideas"),
        }

    def idea_records(self, identity="", query="", *, revision=None):
        with self.tx() as db:
            records = self.idea_sources(db)
            choices = [
                {"id": key, "title": row["title"], "source": row["source"]}
                for key, row in records.items()
            ]
            if not identity:
                rows = workflow_entries.summaries(db, "idea", query)
                return {"records": rows[:100], "more": len(rows) > 100, "choices": choices}
            entry = workflow_entries.version(db, "idea", identity, revision)
            return {
                **entry, "id": identity, "choices": choices, "roles": ideas.ROLES, "fields": ideas.CONCEPT,
                "evidence": [ideas.source_view(row, records) for row in entry["evidence"]],
                "concepts": [ideas.concept_view(row, records) for row in entry["concepts"]],
                "link_candidates": ideas.candidate_links(entry, records),
                "versions": workflow_entries.revision_index(db, "idea", identity),
                "coverage": self.workflow_coverage(db, {row["source"] for row in entry["evidence"]}),
            }

    def idea_action(self, args):
        action = args["action"]
        identity, revision = args.get("id", ""), args.get("revision")
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest idea revision before continuing.")
        if action == "generate_idea_options":
            return self.idea_local_action(identity, revision)
        with self.tx(write=True) as db:
            prior = workflow_entries.version(db, "idea", identity) if identity else None
            if prior and prior["revision"] != revision:
                raise ValueError("The idea changed. Open its latest revision.")
            entry = {key: value for key, value in prior.items() if key not in {"revision", "saved"}} if prior else None
            records = self.idea_sources(db)
            fields = args.get("data")
            if action == "save_idea":
                result = ideas.save(fields, entry, records)
            elif not entry:
                raise ValueError("Save the idea topic before continuing.")
            elif action == "confirm_idea_link":
                result = ideas.confirm_link(entry, fields)
            elif action == "propose_idea_options":
                result = ideas.add_proposals(entry, ideas.proposals(entry, records))
            elif action == "save_idea_concept":
                result = ideas.save_concept(entry, fields, records)
            elif action == "choose_idea_concept":
                result = ideas.choose(entry, args.get("concept"))
            elif action == "review_idea":
                result = ideas.review(entry)
            elif action == "recapture_idea_sources":
                result = ideas.recapture(entry, records)
            elif action == "queue_idea_brief":
                title, body, pack, proposal_lines = ideas.shared_brief(
                    entry, records, self.harness.budget("brief").tokens
                )
                job = self.queue_workflow_output(
                    db, identity, revision, f"Idea brief · {title}", pack,
                    label="idea-brief", workflow_type="idea", body=body, proposal_lines=proposal_lines,
                )
                return {"id": identity, "job": job}
            else:
                raise ValueError("Choose an idea action.")
            return {"id": workflow_entries.save(db, "idea", identity, revision, result)}

    def idea_local_action(self, identity, revision):
        with self.tx() as db:
            prior = workflow_entries.version(db, "idea", identity)
            if prior["revision"] != revision:
                raise ValueError("The idea changed. Open its latest revision.")
            entry = {key: value for key, value in prior.items() if key not in {"revision", "saved"}}
            records = self.idea_sources(db)
        model, pin = self.workspace_writer()
        request = ideas.model_request(entry, records, model)
        try:
            output = generate(request, timeout=40, expected_digest=pin)
        except (OSError, ValueError) as error:
            raise ValueError(f"Local writer unavailable. {error}") from error
        proposals = ideas.model_proposals(output, entry, records)
        if not proposals:
            raise ValueError("The local model did not return a usable concept. Try the starter proposals or revise the topic.")
        with self.tx(write=True) as db:
            current = self.idea_sources(db)
            if any(
                row["confirmed"] and ideas.available(row, records) != "unavailable"
                and ideas.available(row, current) == "unavailable"
                for row in entry["evidence"]
            ):
                raise ValueError("Source access changed while drafting. Review the evidence and try again.")
            result = ideas.add_proposals(entry, proposals)
            return {"id": workflow_entries.save(db, "idea", identity, revision, result)}

    def idea_export(self, identity, revision):
        with self.tx() as db:
            entry = workflow_entries.version(db, "idea", identity, revision)
            return ideas.export(entry, self.idea_sources(db)).encode()

    def collaborator_sources(self, db):
        return {
            **{key: row for key, row in workflow_sources(self.vault, db).items() if collaborators.eligible(row)},
            **journal.shared_records(db, "collaborators"),
        }

    def collaborator_index(self, db, query=""):
        return [
            dict(row) for row in db.execute(
                """select e.id,e.title,e.revision,e.updated,json_extract(v.data,'$.merged_into') as merged_into
                   from workflow_entries e join workflow_versions v on v.entry=e.id and v.revision=e.revision
                   where e.kind='collaborator' and instr(lower(e.title),lower(?))>0
                   order by e.title collate nocase,e.id limit 101""", (query,),
            )
        ]

    def collaborator_records(self, identity="", query="", *, revision=None):
        with self.tx() as db:
            records = self.collaborator_sources(db)
            shared = [{"id": key, "title": row["title"]} for key, row in records.items() if row["source"] == "Shared journal"]
            available = {"sources": sorted(collaborators.SOURCES - {"Shared journal"}), "shared": shared}
            if not identity:
                rows = self.collaborator_index(db, query)
                return {**available, "records": rows[:100], "more": len(rows) > 100}
            profile = workflow_entries.version(db, "collaborator", identity, revision)
            return {
                **profile, **available, "id": identity,
                "contributions": [collaborators.visible(row, records) for row in profile["contributions"]],
                "versions": workflow_entries.revision_index(db, "collaborator", identity),
                "coverage": self.workflow_coverage(db, {row["source"] for row in profile["contributions"]}),
                "profiles": self.collaborator_index(db)[:100],
            }

    def collaborator_action(self, args):
        action, fields = args["action"], args.get("data", {})
        identity, revision = args.get("id", ""), args.get("revision")
        if not isinstance(fields, dict) or not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest collaborator revision before continuing.")
        with self.tx(write=action != "find_collaborators") as db:
            if action == "find_collaborators":
                providers, query, shared = collaborators.filters(fields)
                profiles = self.collaborator_sources(db)
                return {
                    **collaborators.candidates(profiles, providers, query, shared),
                    "coverage": self.workflow_coverage(db, providers),
                }
            previous = workflow_entries.version(db, "collaborator", identity) if identity else None
            if previous and previous["revision"] != revision:
                raise ValueError("The profile changed. Open its latest revision.")
            profile = {key: value for key, value in previous.items() if key not in {"revision", "saved"}} if previous else None
            if profile and profile["merged_into"]:
                raise ValueError("Open the active profile before making changes.")
            if action == "save_collaborator":
                providers, _, shared = collaborators.filters(fields.get("scope", {}))
                wanted = fields.get("contributions", [])
                if not isinstance(wanted, list) or any(not isinstance(key, str) for key in wanted):
                    raise ValueError("Choose saved contribution identifiers.")
                new_ids = set(wanted) - {row["id"] for row in (profile or {}).get("contributions", [])}
                sources = self.collaborator_sources(db) if new_ids else {}
                results = collaborators.candidates(sources, providers, "", shared, wanted=new_ids)
                contexts = fields.get("contexts", {})
                if not isinstance(contexts, dict):
                    raise TypeError("Supply exact supporting passages for the chosen contributions.")
                allowed = {}
                for row in results["contributions"]:
                    context = contexts.get(row["id"], "")
                    record = sources[row["source_id"]]
                    if context and (
                        not isinstance(context, str) or len(context) > 450 or row["metadata_only"]
                        or row["source"] == "HubSpot" or context not in record["body"]
                    ):
                        raise ValueError("A supporting passage changed. Search the source again before saving.")
                    allowed[row["id"]] = {**row, "context": context}
                result = collaborators.save(fields, profile, allowed)
                return {"id": workflow_entries.save(db, "collaborator", identity, revision, result)}
            if not profile:
                raise ValueError("Save a collaborator profile before continuing.")
            if action == "merge_collaborators":
                source_id, source_revision = fields.get("source"), fields.get("revision")
                if (
                    not isinstance(source_id, str) or source_id == identity or type(source_revision) is not int
                    or fields.get("confirmed") is not True
                ):
                    raise ValueError("Confirm the two active profiles identify the same person before merging.")
                old = workflow_entries.version(db, "collaborator", source_id)
                if source_revision != old["revision"]:
                    raise ValueError("The other profile changed. Review the latest revision before merging.")
                source = {key: value for key, value in old.items() if key not in {"revision", "saved"}}
                target, alias = collaborators.merge(profile, source, source_id, identity)
                workflow_entries.save(db, "collaborator", source_id, source_revision, alias)
                workflow_entries.save(db, "collaborator", identity, revision, target)
                return {"id": identity}
            if action == "split_collaborator":
                remaining, moved = collaborators.split(profile, fields.get("contributions"), fields.get("title"))
                child = workflow_entries.save(db, "collaborator", "", None, {**moved, "related": [identity]})
                workflow_entries.save(
                    db, "collaborator", identity, revision, {**remaining, "related": [*remaining["related"], child]}
                )
                return {"id": identity, "split": child}
            raise ValueError("Choose a collaborator action.")

    def knowledge_records(self, identity="", query=""):
        with self.tx() as db:
            coverage = [
                {key: row[key] for key in ("name", "status", "count", "last_sync")}
                for row in self.vault.sources(db)
                if row["name"] in knowledge.SOURCES
            ]
            if not identity:
                rows = workflow_entries.summaries(db, "knowledge", query)
                return {"records": rows[:100], "more": len(rows) > 100, "coverage": coverage}
            entry = workflow_entries.version(db, "knowledge", identity)
            sources = knowledge.eligible(workflow_sources(self.vault, db))
            return {"id": identity, "coverage": coverage, **knowledge.display(entry, sources)}

    def knowledge_action(self, args):
        identity = args.get("id", "")
        revision = args.get("revision")
        action = args["action"]
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest saved answer before continuing.")
        with self.tx(write=True) as db:
            previous = workflow_entries.version(db, "knowledge", identity) if identity else None
            if previous and previous["revision"] != revision:
                raise ValueError("This answer changed. Reopen the current version.")
            sources = knowledge.eligible(workflow_sources(self.vault, db))
            if action == "ask_knowledge":
                question = args.get("question", "")
                providers = args.get("providers", sorted(knowledge.SOURCES))
                if not isinstance(question, str) or not 0 < len(question.strip()) <= 400:
                    raise ValueError("Enter a question of up to 400 characters.")
                if (
                    not isinstance(providers, list) or not providers or len(providers) > len(knowledge.SOURCES)
                    or any(not isinstance(provider, str) or provider not in knowledge.SOURCES for provider in providers)
                ):
                    raise ValueError("Choose at least one available source type.")
                question = question.strip()
                filtered = [row for row in sources.values() if row["source"] in providers]
                candidates = vault_search(db, filtered, question, 8, self.vault.embeddings)
                data = knowledge.build(question, candidates)
                data["providers"] = list(dict.fromkeys(providers))
                if previous and previous["question"] == question:
                    updated = {source["id"]: source["digest"] for source in data["sources"] if source["content_available"]}
                    data["governing"] = [
                        source["id"] for source in previous["sources"]
                        if source["id"] in previous["governing"] and updated.get(source["id"]) == source["digest"]
                    ]
                elif previous:
                    identity, revision = "", None
                return {"id": workflow_entries.save(db, "knowledge", identity, revision, data)}
            if previous is None:
                raise ValueError("Ask a question before continuing.")
            if action == "designate_knowledge_policy":
                data = knowledge.designate(previous, args.get("governing"))
                # A designation applies to the reviewed source version.
                for source in data["sources"]:
                    if source["id"] not in data["governing"]:
                        continue
                    current = sources.get(source["id"])
                    if not current or digest(current["body"]) != source["digest"]:
                        raise ValueError("Refresh the answer before designating changed or unavailable policy.")
                data["providers"] = previous["providers"]
                return {"id": workflow_entries.save(db, "knowledge", identity, revision, data)}
            if action != "draft_handbook":
                raise ValueError("Choose a Knowledge action.")
            pack = knowledge.handbook_pack(previous, sources)
            job = self.queue_workflow_output(
                db, identity, revision, f"Handbook draft · {previous['title']}", pack,
                label="handbook", workflow_type="knowledge",
            )
            return {"id": identity, "job": job}

    def meeting_records(self, identity="", query=""):
        with self.tx() as db:
            evidence = workflow_sources(self.vault, db)
            calendars = {
                key: note for key, note in evidence.items() if note["source"] == meetings.CALENDAR
            }
            coverage = [
                {key: row[key] for key in ("name", "status", "count", "last_sync")}
                for row in self.vault.sources(db)
                if row["name"] in {meetings.CALENDAR, meetings.TRANSCRIPTS}
            ]
            if not identity:
                saved = {
                    row["event"]: json.loads(row["data"])["event"]
                    for row in db.execute(
                        """select m.event,v.data from meeting_workspaces m
                           join workflow_entries e on e.id=m.entry
                           join workflow_versions v on v.entry=e.id and v.revision=e.revision"""
                    )
                }
                profiles = {
                    **saved,
                    **{key: meetings.calendar_event(note) for key, note in calendars.items()},
                }
                ordered = sorted(
                    (
                        {**profile, "availability": "cached" if key in calendars else "unavailable"}
                        for key, profile in profiles.items()
                        if query.casefold() in profile["title"].casefold()
                    ),
                    key=lambda row: (row["starts"], row["id"]),
                    reverse=True,
                )
                return {"meetings": ordered[:100], "more": len(ordered) > 100, "coverage": coverage}
            saved_id = meetings.saved_identity(db, identity)
            saved = workflow_entries.version(db, "meeting", saved_id) if saved_id else None
            calendar = calendars.get(identity)
            if not calendar and not saved:
                raise ValueError("This calendar event is no longer available.")
            return meetings.detail(calendar, saved, evidence, coverage)

    def meeting_action(self, args):
        identity = args.get("id", "")
        revision = args.get("revision")
        if not isinstance(identity, str) or not identity or len(identity) > 128:
            raise ValueError("Open a calendar event before continuing.")
        with self.tx(write=True) as db:
            saved_id = meetings.saved_identity(db, identity)
            saved = workflow_entries.version(db, "meeting", saved_id) if saved_id else None
            if saved and (type(revision) is not int or revision != saved["revision"]):
                raise ValueError("This meeting workspace changed. Reopen the current version.")
            evidence = workflow_sources(self.vault, db)
            calendar = evidence.get(identity)
            if calendar and calendar["source"] != meetings.CALENDAR:
                raise ValueError("Open a Google Calendar event.")
            if args["action"] == "save_meeting":
                if not calendar:
                    raise ValueError("The calendar event is unavailable. Inspect the saved meeting instead.")
                data = meetings.normalize(calendar, args["data"], evidence, saved)
                entry = workflow_entries.save(db, "meeting", saved_id, revision, data)
                if not saved_id:
                    db.execute("insert into meeting_workspaces values (?,?)", (identity, entry))
                return {"id": identity}
            if not saved:
                raise ValueError("Save the meeting workspace before preparing drafts.")
            proposal = meetings.prepare(saved, calendar, evidence, args)
            job = self.queue_workflow_output(
                db, saved_id, revision, proposal["title"], proposal["pack"],
                kind=proposal["kind"], label=proposal["label"], profile=proposal.get("profile"),
                workflow_type="meeting",
            )
            return {"id": identity, "job": job}

    def decision_action(self, args):
        identity, revision = args.get("id", ""), args.get("revision")
        if not isinstance(identity, str) or (identity and type(revision) is not int):
            raise ValueError("Open the latest saved decision before continuing.")
        with self.lock, self.tx(write=True) as db:
            history = workflow_entries.versions(db, "decision", identity) if identity else []
            previous = history[0] if history else None
            if identity and (not previous or previous["revision"] != revision):
                raise ValueError("This record changed. Open the latest version before saving.")
            sources = workflow_sources(self.vault, db)
            if args["action"] == "save_decision":
                data = decisions.normalize(args["data"], sources, previous)
                return {"id": workflow_entries.save(db, "decision", identity, revision, data)}
            if args["action"] != "draft_decision" or not previous:
                raise ValueError("Save the decision before preparing a brief.")
            pack = []
            for role in ("approval", "condition", "discussion", "support", "task"):
                evidence = previous["evidence"].get(role)
                if not evidence:
                    continue
                note = sources.get(evidence["id"])
                if not note or digest(note["body"]) != evidence["digest"]:
                    raise ValueError("Review updated or unavailable sources before preparing a brief.")
                if evidence["content_available"] and note not in pack:
                    pack.append(note)
            if not pack:
                raise ValueError("Cite at least one source before preparing a brief.")
            status = decisions.STATUS[previous["status"]].lower()
            job = self.queue_workflow_output(
                db,
                identity,
                revision,
                f"Decision brief · {previous['title']} ({status}, revision {revision})",
                pack,
            )
            return {"id": identity, "job": job}

    def queue_workflow_output(
        self, db, identity, revision, title, pack, *, kind="brief", label="brief",
        profile=None, workflow_type="decision", body=None, proposal_lines=(),
    ):
        reference = f"fieldwork:{label}:{identity}:{revision}"
        if profile and profile.get("email"):
            reference += ":" + profile["email"]
        job = uuid5(NAMESPACE_URL, reference).hex
        if db.execute("select 1 from jobs where id=?", (job,)).fetchone():
            return job
        data = {
            "workflow_entry": identity,
            "workflow_title": title,
            "workflow_type": workflow_type,
            "gmail_draft_only": workflow_type == "meeting" and kind == "email",
            "prompt": title,
            "task_prompt": title,
            "profile": profile or {"org": "Local workspace", "person": "", "email": "", "deal": "", "topic": ""},
            "priority": "normal",
            "legacy": False,
            "pack": pack,
            "trace": [{"stage": "Workflow draft requested", "time": now()}],
            **self.offline_flags(db),
        }
        if proposal_lines:
            data["proposal_lines"] = proposal_lines
        stage = "drafting"
        if kind == "brief":
            data["body"] = body if body is not None else self.harness.extractive(
                None, kind, data, self.harness.budget(kind, data)
            )
            data["reviewer_verification"] = True
            stage = "verifying"
        db.execute(
            "insert into jobs values (?,?,?,?,?,?,?)",
            (job, None, None, kind, stage, now(), json.dumps(data)),
        )
        return job

    def action(self, action, args, *, compact=False):
        with self.lock:
            session_id, output_ids = self.apply_action(action, args)
            if session_id or output_ids:
                with self.tx(write=True) as db:
                    self.project_work(db, session_id=session_id, job_ids=output_ids)
            return self.state(compact=compact)

    def apply_action(self, action, args):
        session_id, output_ids = None, ()
        with self.tx(write=True) as db:
            if self.mode == "workspace" and action in ("simulate", "add_source"):
                raise ValueError("Use Connections to add workspace sources.")
            if self.managed_policy is not None and action == "sync_policy":
                raise ValueError(
                    "Your administrator manages the source and retention policy."
                )
            if action == "configure_connection" and self.connections:
                source, settings = args["source"], args["options"]
                if (
                    isinstance(settings, dict)
                    and settings.get("export_confirmation") is True
                    and isinstance(settings.get("export_path"), str)
                    and settings["export_path"].strip()
                    and self.connections.options(source)["key"] == "dragon"
                ):
                    self.apply_managed_policy(db)
                    if (
                        "Taming the Dragon"
                        not in self.vault.policy(db)["enabled_sources"]
                    ):
                        raise ValueError(
                            "Enable Taming the Dragon before attaching its export."
                        )
                self.connections.configure(source, settings)
                self.request_sync()
                event(db, "Connection updated", args["source"])
            elif action == "disconnect_source" and self.connections:
                self.connections.disconnect(args["source"])
                self.request_sync()
                event(db, "Connection removed", args["source"])
            elif action == "clear_drive_records" and self.connections:
                if (
                    get(db, "sync_enabled")
                    or self.syncing
                    or args.get("confirm") is not True
                ):
                    raise ValueError(
                        "Pause sync and confirm before clearing the local Google Drive records."
                    )
                count = self.vault.clear_source_cache(db, "Google Drive")
                self.request_sync()
                event(
                    db,
                    "Google Drive cache cleared",
                    f"Removed {count} local Drive records.",
                )
            elif action == "sync_now" and self.connections:
                self.request_sync()
            elif action == "save_evaluation" and self.mode == "workspace":
                from golden_eval import save_workspace_cohort

                saved = save_workspace_cohort(db, self.vault.root)
                count = saved["captured"]
                detail = f"Saved {count} approved {'draft' if count == 1 else 'drafts'} to {saved['note_path']}."
                if saved["skipped"]:
                    detail += (
                        f" Skipped {saved['skipped']} without replayable evidence."
                    )
                event(db, "Private review set saved", detail)
            elif action == "retry_delivery" and self.deliveries:
                self.deliveries.retry(db, args["id"], args["destination"])
            elif action == "resolve_delivery" and self.deliveries:
                self.deliveries.resolve(
                    db, args["id"], args["destination"], args["remote_id"]
                )
            elif action == "add_account" and self.connections:
                account = self.vault.ensure_account(db, args["label"])
                if get(db, "session"):
                    put(db, "session_account", account)
                put(
                    db,
                    "response",
                    {"kind": "notice", "account": account, "text": "Account saved."},
                )
            elif action == "save_voice_profile" and self.connections:
                profile = args["profile"]
                if not isinstance(profile, dict):
                    raise ValueError("Enter a voice profile.")
                style = {}
                for field in ("greeting", "closing", "signature"):
                    value = profile.get(field, "")
                    if (
                        not isinstance(value, str)
                        or len(value) > 80
                        or len(value.splitlines()) > 1
                    ):
                        raise ValueError("Use a short, single-line voice preference.")
                    style[field] = value.strip()
                words = profile.get("max_sentence_words")
                if style["greeting"] not in ("Hi", "Hello", "Dear"):
                    raise ValueError("Choose Hi, Hello, or Dear.")
                if style["closing"] not in (
                    "Thanks,",
                    "Thank you,",
                    "Best,",
                    "Regards,",
                    "Best regards,",
                    "All the best,",
                    "",
                ):
                    raise ValueError("Choose a closing from the writing profile.")
                if any(not (c.isalpha() or c in " .’'-") for c in style["signature"]):
                    raise ValueError("Use a name for the signature, or leave it empty.")
                if type(words) is not int or not 5 <= words <= 55:
                    raise ValueError("Choose a sentence limit between 5 and 55 words.")
                style["max_sentence_words"] = words
                put(db, "voice_profile", style)
                self.harness.config.setdefault("voice", {}).update(style)
                event(
                    db,
                    "Voice profile saved",
                    "Future drafts use the updated preferences.",
                )
            elif action == "session":
                active = get(db, "session")
                requested = args.get("active", not bool(active))
                if not isinstance(requested, bool):
                    raise ValueError("Choose whether to start or end the session.")
                if active and not requested:
                    db.execute(
                        "update sessions set ended=? where id=?", (now(), active)
                    )
                    put(db, "session", None)
                    put(db, "session_account", None)
                    session_id = active
                elif requested and not active:
                    session_id = uuid4().hex
                    db.execute(
                        "insert into sessions values (?,?,null)", (session_id, now())
                    )
                    put(db, "session", session_id)
                    self.save_session_account(db, args.get("account"))
            elif action == "select_session_account":
                active = get(db, "session")
                if not active or args.get("session") != active:
                    raise ValueError("The work session has changed.")
                self.save_session_account(db, args["account"])
            elif action == "request":
                session_id = self.submit(db, args)
            elif action == "connection":
                previous = get(db, "online")
                online = args.get("online", not previous)
                if not isinstance(online, bool):
                    raise ValueError("Choose whether to connect or disconnect.")
                if self.mode == "workspace":
                    put(db, "sync_enabled", online)
                    if not online:
                        put(db, "online", False)
                    self.request_sync()
                    return session_id, output_ids
                if online and not previous:
                    count = self.sync(db)
                    event(
                        db,
                        "Reconnected",
                        f"Synced {count} changed records from simulated sources.",
                    )
                    self.mark_reconnected(db)
                put(db, "online", online)
            elif action == "simulate":
                self.stage_update(db, args)
            elif action == "add_source":
                self.add_source(db, args)
            elif action == "settings":
                send = args.get("send_on_approve")
                if not isinstance(send, bool):
                    raise ValueError(
                        "Choose whether approval creates a draft or simulates sending."
                    )
                if send != bool(get(db, "send_on_approve")):
                    put(db, "send_on_approve", send)
                    event(
                        db,
                        "Email approval setting",
                        (
                            "Send email on approval."
                            if self.connections
                            else "Simulated sending on approval."
                        )
                        if send
                        else "Create a Gmail draft on approval.",
                    )
            elif action == "sync_policy":
                self.vault.configure_policy(
                    db, args["enabled_sources"], args.get("retention_days")
                )
                if self.connections:
                    self.request_sync()
                elif get(db, "online"):
                    self.sync(db)
                event(
                    db,
                    "Sync policy updated",
                    "Updated source availability and local retention.",
                )
            elif action == "merge":
                self.vault.merge(db, args["kind"], args["primary"], args["duplicate"])
                event(
                    db,
                    "Vault entities merged",
                    f"{args['duplicate']} → {args['primary']}",
                )
            elif action == "search":
                account = args.get("account")
                if account is not None and account not in self.vault.accounts(db):
                    raise ValueError("Choose an account.")
                query = args["query"].strip()
                if not query or len(query) > 8000:
                    raise ValueError("Enter a search query of up to 8,000 characters.")
                put(db, "response", self.research(db, query, account))
            elif action == "bulk":
                output_ids = self.bulk(db, args)
            elif action in (
                "edit",
                "edit_email_headers",
                "reject",
                "snooze",
                "wake",
                "regenerate",
                "approve",
                "prioritize",
            ):
                self.review(db, self.job(db, args["id"]), action, args)
                if action in ("approve", "reject") or (
                    action == "edit" and not args.get("from_file")
                ):
                    output_ids = (args["id"],)
            else:
                raise ValueError("Unknown action.")
        return session_id, output_ids

    def sync(self, db):
        count = self.vault.sync(db, get(db, "remote"))
        self.last_sync = monotonic()
        return count

    def mark_reconnected(self, db):
        placeholders = ",".join("?" for _ in ACTIVE)
        rows = db.execute(
            f"select id,data from jobs where stage in ({placeholders})", ACTIVE
        ).fetchall()
        for row in rows:
            data = json.loads(row["data"])
            if data.get("offline_uninterrupted"):
                data["offline_uninterrupted"] = False
                db.execute(
                    "update jobs set data=? where id=?", (json.dumps(data), row["id"])
                )

    def offline_flags(self, db):
        offline = not get(db, "online")
        return {"offline_requested": offline, "offline_uninterrupted": offline}

    def stage_update(self, db, args):
        account, source = args["account"], args.get("source")
        if account not in CASES:
            raise ValueError("Choose an account.")
        remote = get(db, "remote")
        if source:
            if source not in {item["name"] for item in self.vault.sources(db)}:
                raise ValueError("Choose a simulated source.")
            provider = remote.setdefault("_providers", {}).setdefault(source, {})
            provider[account] = provider.get(account, 0) + 1
            event(db, "Simulated source update", f"{source} · {CASES[account]['org']}")
        else:
            if remote[account]:
                raise ValueError("This example update is already staged.")
            remote[account] = 1
            event(db, "Simulated customer reply", CASES[account]["update"])
        modified = remote.setdefault("_modified_at", {})
        stamp = now()
        for name in (source,) if source else ("Gmail", "Meeting transcripts"):
            modified.setdefault(name, {})[account] = stamp
        put(db, "remote", remote)
        if get(db, "online"):
            self.sync(db)

    def add_source(self, db, args):
        remote = get(db, "remote")
        record = self.vault.stage_record(db, remote, args)
        put(db, "remote", remote)
        online = get(db, "online")
        count = self.sync(db) if online else 0
        detail = f"{record['source']} · {record['title']}"
        event(
            db,
            "Simulated record synced" if count else "Simulated record staged",
            detail,
        )
        put(
            db,
            "response",
            {
                "kind": "notice",
                "text": f"{detail} synced to the vault."
                if count
                else f"{detail} staged.",
                "account": record["account"],
            },
        )

    def bulk(self, db, args):
        ids, revisions = args.get("ids"), args.get("revisions")
        acknowledged = args.get("acknowledged", [])
        if (
            not isinstance(ids, list)
            or not ids
            or len(ids) > 100
            or any(not isinstance(i, str) for i in ids)
            or len(set(ids)) != len(ids)
            or not isinstance(revisions, dict)
            or not isinstance(acknowledged, list)
        ):
            raise ValueError("Select up to 100 drafts for one destination.")
        rows = [self.job(db, i) for i in ids]
        send = bool(get(db, "send_on_approve"))
        destinations = {
            destination(row["kind"], send_email=send and not json.loads(row["data"]).get("gmail_draft_only"))
            for row in rows
        }
        if len(destinations) != 1:
            raise ValueError("Bulk approval is limited to one destination.")
        for row in rows:
            self.review(
                db,
                row,
                "approve",
                {
                    "revision": revisions.get(row["id"]),
                    "acknowledged": row["id"] in acknowledged,
                },
            )
        return ids

    def save_session_account(self, db, account):
        if account is not None and (
            not isinstance(account, str)
            or (account and account not in self.vault.accounts(db))
        ):
            raise ValueError("Choose an account from this workspace.")
        put(db, "session_account", account)

    def save_message(
        self, db, session, account, body, input_kind, note_kind="transcript"
    ):
        db.execute(
            "insert into messages(session,stamp,account,body,input,note_kind) values (?,?,?,?,?,?)",
            (session, now(), account, body, input_kind, note_kind),
        )

    def submit(self, db, args):
        session = get(db, "session")
        if "session" in args and args["session"] != session:
            raise ValueError(
                "The work session changed before your request was saved. "
                "Dictate again or type your request in the current session."
            )
        if not session:
            raise ValueError("Start a session first.")
        default_account, prompt = args.get("account"), args["prompt"].strip()
        profiles = self.vault.accounts(db)
        if self.connections and default_account and default_account not in profiles:
            default_account = self.vault.ensure_account(db, default_account)
            profiles = self.vault.accounts(db)
        if (not self.connections and default_account not in profiles) or not 0 < len(
            prompt
        ) <= 8000:
            raise ValueError("Choose an account and enter up to 8,000 characters.")
        input_kind = args.get("input", "typed")
        if input_kind not in ("typed", "voice"):
            raise ValueError("Choose typed or voice input.")
        result = self.plan(prompt, note=args.get("note") is True)
        overall = resolve_profile(prompt, default_account, profiles)
        account = overall[0] if overall else default_account
        unscoped = account is None or account == ""
        self.save_message(
            db,
            session,
            account,
            prompt,
            input_kind,
            "decision"
            if (overall or unscoped) and result.get("command") == "note"
            else "transcript",
        )
        tasks = result.get("tasks") or [
            {"kind": kind, "prompt": prompt} for kind in result.get("kinds", [])
        ]
        priority = args.get("priority") or (
            "high"
            if re.search(r"\b(urgent|high priority|asap)\b", prompt, re.IGNORECASE)
            else "normal"
        )
        if priority not in PRIORITIES:
            raise ValueError("Choose a valid priority.")
        queued, ambiguous = [], []
        for task in tasks:
            kind = task["kind"]
            if kind not in OUTPUTS:
                raise ValueError("Unsupported output type.")
            target = resolve_profile(task["prompt"], account, profiles)
            if target is None or (
                overall is None and not contact_targets(task["prompt"], profiles)
            ):
                ambiguous.append(OUTPUTS[kind].label)
                continue
            job_account, profile = target
            if kind == "email":
                addresses = re.findall(
                    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", task["prompt"]
                )
                email = profile.get("email", "")
                if not email or any(
                    address.casefold() != email.casefold() for address in addresses
                ):
                    ambiguous.append(OUTPUTS[kind].label)
                    continue
            is_replay = (
                result.get("legacy", False)
                and job_account in CASES
                and profile.get("email") == CASES[job_account]["email"]
            )
            data = {
                "prompt": prompt,
                "task_prompt": task["prompt"],
                "concise": False,
                "priority": priority,
                "legacy": is_replay,
                "profile": profile,
                "trace": [result["trace"]],
                **self.offline_flags(db),
            }
            if not data["legacy"]:
                data["budget"] = asdict(self.harness.budget(kind))
            db.execute(
                "insert into jobs values (?,?,?,?,?,?,?)",
                (
                    uuid4().hex,
                    session,
                    job_account,
                    kind,
                    "queued",
                    now(),
                    json.dumps(data),
                ),
            )
            queued.append(OUTPUTS[kind].label)
        if queued:
            detail = ", ".join(queued)
            event(db, "Request queued", detail)
            if result.get("command") is None:
                put(db, "response", {"kind": "notice", "text": f"Queued {detail}."})
        command = result.get("command")
        if ambiguous or (command and overall is None and not unscoped):
            needed = ", ".join(ambiguous) or "this request"
            text = f"Name one account or recipient for {needed}."
            if queued:
                text = f"Queued {', '.join(queued)}. {text}"
            put(db, "response", {"kind": "notice", "text": text})
            event(db, "Request needs clarification", text)
            return session
        if command == "note":
            put(
                db,
                "response",
                {"kind": "notice", "text": "Saved to the session notebook."},
            )
            event(
                db,
                "Session note saved",
                profiles[account]["org"] if account in profiles else "Workspace",
            )
        elif command:
            response = self.respond(db, command, prompt, account, result.get("target"))
            put(db, "response", response)
            self.save_message(
                db, session, account, self.transcript_reply(response), "agent"
            )
            event(
                db,
                {
                    "research": "Vault answer",
                    "show": "Show draft",
                    "queue": "Queue status",
                }[command],
                response["text"][:300],
            )
        elif not queued:
            response = (
                "Unrecorded request saved. Ask for a supported draft or a vault lookup."
            )
            put(db, "response", {"kind": "notice", "text": response})
            event(db, "Request saved for review", response)
        return session

    def plan(self, prompt, *, note):
        words = re.findall(r"\w+", prompt.casefold())
        prepared = next(
            (
                known
                for known in REQUESTS
                if re.findall(r"\w+", known.casefold()) == words
            ),
            None,
        )
        if self.mode == "demo" and prepared and not note:
            req = plan_request(prepared)
            scores = replay()(req)
            kinds = [kind for kind in KINDS if scores[kind] >= YES]
            command = next(
                (name for name in ("queue", "note") if scores[name] >= YES), None
            )
            return {
                "legacy": True,
                "kinds": kinds,
                "command": command,
                "trace": {
                    "stage": "planner",
                    "prompt": prompt,
                    "scores": scores,
                    "request": key(req),
                },
            }
        return self.harness.plan(prompt, note=note)

    def transcript_reply(self, response):
        links = [f"[[{source['id']}]]" for source in response.get("sources", [])]
        if response.get("job_id"):
            links.append(f"[[{response['job_id']}]]")
        return "\n\n".join([response["text"], ", ".join(links)]).strip()

    def respond(self, db, command, prompt, account, target=None):
        if command == "research":
            return self.research(db, prompt, account, purpose="prep")
        if command == "queue":
            counts = dict(db.execute("select stage, count(*) from jobs group by stage"))
            reviewing = sum(counts.get(stage, 0) for stage in REVIEWABLE)
            working = sum(counts.get(stage, 0) for stage in ACTIVE)
            items = "item" if reviewing == 1 else "items"
            jobs = "job" if working == 1 else "jobs"
            return {
                "kind": "queue",
                "text": f"{reviewing} {items} in review. {working} {jobs} in progress.",
            }
        rows = list(
            db.execute(
                "select * from jobs where account=? or ? is null order by rowid desc",
                (account, account),
            )
        )
        words = set(re.findall(r"\w+", str(target or prompt).casefold())) - {
            "show",
            "me",
            "my",
            "the",
            "a",
            "open",
            "latest",
            "please",
            "draft",
        }
        if words:
            rows = [
                row
                for row in rows
                if words.intersection(
                    re.findall(
                        r"\w+",
                        (
                            self.title(row, json.loads(row["data"]))
                            + " "
                            + OUTPUTS[row["kind"]].label
                        ).casefold(),
                    )
                )
            ]
        if not rows:
            return {
                "kind": "show",
                "text": "No matching draft in this account’s queue.",
            }
        row = rows[0]
        title = self.title(row, json.loads(row["data"]))
        return {
            "kind": "show",
            "text": f"{title} is {row['stage']}.",
            "job_id": row["id"],
        }

    def research(self, db, query, account, *, purpose=None):
        decision_query = purpose == "prep" and re.search(
            r"\b(?:what did (?:i|we) decide|(?:my|our|previous|prior) decisions?)\b",
            query,
            re.IGNORECASE,
        )
        sources = self.vault.search(
            db,
            query,
            account=account,
            limit=30 if decision_query else 5,
            purpose=purpose,
        )
        if decision_query:
            sources = [
                source for source in sources if source.get("note_kind") == "decision"
            ][:5]
            if not sources:
                return {
                    "kind": "research",
                    "text": "No matching decisions in past sessions.",
                    "sources": [],
                }
        if not sources:
            return {
                "kind": "research",
                "text": "No matching notes in the local vault.",
                "sources": [],
            }
        digest_lines, seen = [], set()
        for source in sources:
            lines = [
                re.sub(r"\s*\[\[[^]]+\]\]", "", line).strip(" -\t")
                for line in source["body"].splitlines()
                if line.strip() and not line.startswith("#")
            ]
            if source.get("note_kind") == "decision":
                lines = [
                    re.sub(r"^(?:decision|note)\s*:\s*", "", line, flags=re.IGNORECASE)
                    for line in lines
                ]
            new = [line for line in lines if line.casefold() not in seen][:2]
            if new:
                seen.update(line.casefold() for line in new)
                digest_lines.append(
                    f"{source['title']}: {shorten(' '.join(new), width=220, placeholder='…')}"
                )
        return {
            "kind": "research",
            "text": "\n".join(digest_lines[:4])
            or "Found matching notes in the local vault.",
            "sources": sources,
        }

    def job(self, db, identity):
        row = db.execute("select * from jobs where id=?", (identity,)).fetchone()
        if row is None:
            raise ValueError("Draft not found.")
        return row

    def tick(self):
        with self.worker_lock:
            return self.work_one()

    def work_one(self):
        placeholders = ",".join("?" for _ in ACTIVE)
        with self.tx(write=True) as db:
            activity = self.wake_due(db)
            if (
                self.mode == "demo"
                and monotonic() - self.last_sync >= SYNC_INTERVAL
                and get(db, "online")
            ):
                count = self.sync(db)
                if count:
                    event(
                        db,
                        "Vault synced",
                        f"Synced {count} changed records from simulated sources.",
                    )
                    activity = True
            row = db.execute(
                f"select * from jobs where stage in ({placeholders}) order by rowid limit 1",
                ACTIVE,
            ).fetchone()
            if not row:
                return activity
        data = json.loads(row["data"])
        stage = row["stage"]
        legacy = data.get("legacy", True)
        manual_verification = (
            not legacy
            and stage == "verifying"
            and data.pop("reviewer_verification", False)
        )
        began = monotonic()
        # Model inference and criticism do not hold the workflow database write lock.
        checkpoint = None
        captured = None
        dense_updates = []
        pending_inference = (
            [] if self.mode == "workspace" and stage == "retrieving" else None
        )
        inference_scope = self.harness.start_inference_trace(
            row["id"], stage, row["data"], pending=pending_inference
        )
        try:
            if manual_verification:
                if row["kind"] == "email" and data.get("workflow_type") != "meeting":
                    self.verify_followup_edit(row, data)
                else:
                    self.harness.verify_narrative_edit(
                        row["account"], row["kind"], data
                    )
                    data.pop("issue", None)
                stage = "ready"
            elif legacy and stage == "drafting" and self.writer_mode == "local":
                data["body"] = generate(
                    writer_payload(row["account"], row["kind"], data["pack"])
                )
            elif not legacy and self.mode == "workspace" and stage == "retrieving":
                account = row["account"]
                with self.tx(write=True) as db:
                    self.apply_managed_policy(db)
                    captured = self.vault.search_evidence(db, account, "draft")

                def searcher(query):
                    with self.tx(write=True) as db:
                        self.apply_managed_policy(db)
                        current = self.vault.search_evidence(db, account, "draft")
                        if current != captured:
                            raise RetrievalChanged
                        prepared = prepare_search(
                            db, captured, query, 8, self.vault.embeddings
                        )
                    matches, updates = rank_search(prepared, self.vault.embeddings)
                    dense_updates.append(updates)
                    return matches

                stage = self.prepare_job(None, row, data, searcher=searcher)
            elif not legacy and stage in (
                "drafting",
                "critiquing",
                "revising",
                "verifying",
            ):
                remaining = self.harness.budget(row["kind"], data).seconds - data.get(
                    "elapsed", 0
                )
                journal = (
                    self.harness.stage_checkpoint(row["id"], row["data"], remaining)
                    if self.mode == "workspace"
                    else nullcontext()
                )
                with journal as checkpoint:
                    stage = self.harness_step(row, data)
        except RetrievalChanged:
            return True
        except NeedsJudgment as exc:
            data["issue"], stage = str(exc), "blocked"
        except (OSError, ValueError):
            data["issue"], stage = (
                "Local writer unavailable or incomplete. Check the model and regenerate.",
                "blocked",
            )
        finally:
            self.harness.inference_context.reset(inference_scope)
        with self.lock:
            with self.tx(write=True) as db:
                persisted = self.job(db, row["id"])
                if (persisted["stage"], persisted["data"]) != (
                    row["stage"],
                    row["data"],
                ):
                    return True
                if captured is not None:
                    self.apply_managed_policy(db)
                    current = self.vault.search_evidence(db, row["account"], "draft")
                    if current != captured:
                        return True
                    for updates in dense_updates:
                        apply_dense_updates(db, updates)
                    self.harness.archive_inference(pending_inference)
                    if stage == "drafting":
                        self.record_retrieval(db, row, data, current)
                try:
                    if legacy and stage != "blocked":
                        stage = self.advance(db, row, data)
                    elif stage in ("queued", "planning", "retrieving"):
                        stage = self.prepare_job(db, row, data)
                except NeedsJudgment as exc:
                    data["issue"], stage = str(exc), "blocked"
                if not legacy and not manual_verification:
                    data["elapsed"] = (
                        data.get("elapsed", 0)
                        + (monotonic() - began)
                        + getattr(checkpoint, "reused_seconds", 0)
                    )
                if stage == "ready":
                    data.setdefault(
                        "offline_completed", bool(data.get("offline_uninterrupted"))
                    )
                if stage in ("ready", "blocked") and data.get("body"):
                    data.setdefault("first_review_body", data["body"])
                data["trace"].append({"stage": stage, "time": now()})
                db.execute(
                    "update jobs set stage=?,data=? where id=?",
                    (
                        stage,
                        json.dumps(data),
                        row["id"],
                    ),
                )
                finished = stage in ("ready", "blocked")
                if finished:
                    event(db, "Draft " + stage, self.title(row, data))
            if checkpoint is not None:
                checkpoint.clear()
            if finished:
                with self.tx(write=True) as db:
                    self.project_work(db, job_ids=(row["id"],))
        return True

    def wake_due(self, db):
        woke = False
        for row in db.execute("select * from jobs where stage='snoozed'").fetchall():
            data = json.loads(row["data"])
            deadline = data.get("snoozed_until")
            if deadline and datetime.fromisoformat(deadline) <= datetime.now(UTC):
                self.restore_snooze(data, row, db)
                event(db, "Draft awake", self.title(row, data))
                woke = True
        return woke

    def restore_snooze(self, data, row, db):
        stage = data.pop("previous_stage", "blocked")
        data.pop("snoozed_until", None)
        self.save_review(db, row, data, stage, "wake")
        return stage

    def prepare_job(self, db, row, data, *, searcher=None):
        stage, account = row["stage"], row["account"]
        if stage == "queued":
            return "planning"
        if stage == "planning":
            return "retrieving"
        query = data.get("task_prompt") or data["prompt"]
        if data.get("instruction"):
            query = f"{query[:4000]} {data['instruction'][:3999]}"
        rerank = {}
        pack = self.harness.retrieve(
            self.vault, db, query, account, trace=rerank, searcher=searcher
        )
        fallback = RETRIEVAL_FALLBACK.get(row["kind"])
        if fallback:
            profile = self.profile(row, data)
            enriched = self.harness.retrieve(
                self.vault,
                db,
                f"{profile['org']} {fallback}",
                account,
                searcher=searcher,
            )
            if row["kind"] == "task":
                pack = list(
                    {source["id"]: source for source in [*enriched, *pack]}.values()
                )[:8]
            elif not pack:
                pack = enriched
        data["pack"] = [
            source
            for source in pack
            if (
                source.get("folder") != "sessions"
                or source.get("note_kind") == "decision"
            )
            and (
                source.get("folder") != "outputs"
                or source.get("approval") == "approved"
            )
        ]
        if self.mode == "workspace":
            data["pack"] = self.bounded_pack(row["kind"], data, query)
        if not data["pack"]:
            raise NeedsJudgment(
                "No local evidence matched this request. Add a session note or choose another account."
            )
        if db is not None:
            self.record_retrieval(db, row, data, self.vault.evidence(db, account))
        data["trace"].append(
            {
                "stage": "retriever",
                "query": query,
                "chunks": data["pack"],
                "rerank": rerank,
            }
        )
        return "drafting"

    def record_retrieval(self, db, row, data, evidence):
        data["source_snapshot"] = self.source_snapshot(evidence)
        pairs = approved_edit_pairs(db, row["account"], row["kind"])
        data["voice_examples"] = self.harness.voice_examples(pairs)
        if self.mode == "workspace":
            data["voice_profile"] = dict(self.harness.config.get("voice", {}))

    def critique_draft(self, row, data):
        if row["kind"] != "email":
            return self.harness.critique(row["account"], row["kind"], data)
        subject = data.get("email_headers", {}).get("subject") or self.title(row, data)
        return self.harness.critique(
            row["account"], row["kind"], data, email_subject=subject
        )

    def harness_step(self, row, data):
        stage, account, kind = row["stage"], row["account"], row["kind"]
        budget = self.harness.budget(kind, data)
        expired = data.get("elapsed", 0) >= budget.seconds
        if expired and stage != "verifying":
            if stage == "drafting" and self.harness.sectioned(kind):
                self.harness.finish_sections(account, kind, data)
            if not data.get("body"):
                raise NeedsJudgment(
                    "Drafting exceeded this output’s time budget. Regenerate to try again."
                )
            data.setdefault("warnings", []).append(
                "Time budget reached. Review the outstanding findings."
            )
            return "verifying"
        if stage == "drafting":
            if self.harness.sectioned(kind):
                return (
                    "critiquing"
                    if self.harness.step_section(account, kind, data)
                    else "drafting"
                )
            data["body"] = self.harness.draft(account, kind, data)
            return "critiquing"
        if stage == "critiquing":
            data["critics"] = self.critique_draft(row, data)
            # Review findings survive the round budget and must be acknowledged.
            failed = [result for result in data["critics"] if not result["passed"]]
            data["warnings"] = self.critic_warnings(failed)
            rounds = data.get("round", 0)
            if self.harness.sectioned(kind) and data.get("section_work"):
                # Sections already received their own critique and revisions.
                # Only a defect in the assembled document warrants rewriting it.
                failed = [
                    result
                    for result in failed
                    if result["criterion"] == "Whole-document coherence"
                ]
                return (
                    "revising" if failed and rounds + 1 < budget.rounds else "verifying"
                )
            if rounds + 1 < budget.rounds and (
                failed
                or (not rounds and (data.get("instruction") or data.get("concise")))
            ):
                return "revising"
            return "verifying"
        if stage == "revising":
            data["body"] = self.harness.revise(account, kind, data)
            data["round"] = data.get("round", 0) + 1
            return "critiquing"
        self.harness.verify(account, kind, data)
        return "ready"

    def advance(self, db, row, d):
        stage, account, kind = row["stage"], row["account"], row["kind"]
        if stage == "queued":
            return "planning"
        if stage == "planning":
            return "retrieving"
        if stage == "retrieving":
            d["pack"] = context_pack(account, self.vault.fixture_records(db), replay())
            versions = [r["version"] for r in d["pack"] if r["id"] == account + "-call"]
            if not versions:
                raise NeedsJudgment("The meeting evidence is missing.")
            d["rev"] = versions[0] - 1
            return "drafting"
        if stage == "drafting":
            if d.get("issue"):
                raise NeedsJudgment(d["issue"])
            if self.writer_mode in ("recorded", "auto"):
                d["body"] = fixture_draft(account, kind, d["pack"])
            d["trace"].append(
                {
                    "stage": "writer",
                    "model": "qwen3:0.6b",
                    "mode": "local" if self.writer_mode == "local" else "recorded",
                }
            )
            return "critiquing"
        if stage == "critiquing":
            req = critique_request(account, kind, d["pack"], d["body"])
            scores = replay()(req)
            d["trace"].append(
                {
                    "stage": "critics",
                    "request": key(req),
                    "scores": scores,
                    "draft": d["body"],
                }
            )
            if min(scores.values()) >= YES and (not d["concise"] or d.get("revised")):
                return "verifying"
            if d.get("revised"):
                d["warnings"] = [
                    f"{name} ({score:.2f})"
                    for name, score in scores.items()
                    if score < YES
                ]
                return "verifying"
            return "revising"
        if stage == "revising":
            d["body"] = writer(account, kind, d["rev"], d["concise"])
            d["revised"] = True
            return "critiquing"
        try:
            self.verify(account, kind, d)
        except NeedsJudgment:
            if not d.get("revised"):
                return "revising"
            raise
        return "ready"

    def verify(self, account, kind, d):
        if "—" in d["body"]:
            raise NeedsJudgment("Style check flagged an em dash.")
        req = verify_request(account, kind, d["pack"], d["body"])
        scores = replay()(req)
        d["trace"].append({"stage": "verifier", "request": key(req), "scores": scores})
        unresolved = [
            name
            for name, score in scores.items()
            if (
                score > NO
                if name in ("invented_owner", "invented_terms")
                else score < YES
            )
        ]
        if unresolved:
            raise NeedsJudgment("Verifier needs review: " + ", ".join(unresolved) + ".")

    def review(self, db, row, action, args):
        data = json.loads(row["data"])
        stage = row["stage"]
        if action == "approve" and stage == "approved":
            return
        if stage not in REVIEWABLE:
            raise ValueError("This draft is not available for review.")
        if args.get("revision") != self.revision(db, row):
            raise ValueError(
                "This draft changed. Reopen the latest version before acting."
            )
        if action in ("approve", "reject"):
            if "context_complete" in args:
                if type(args["context_complete"]) is not bool:
                    raise TypeError(
                        "Choose whether the draft needed additional context."
                    )
                data["context_complete"] = args["context_complete"]
            if "unsupported_claims" in args:
                count = args["unsupported_claims"]
                if type(count) is not int or not 0 <= count <= 10000:
                    raise ValueError("Enter a whole number of unsupported claims.")
                if self.harness.audience(row["kind"], data) == "internal":
                    raise ValueError("Claim audits measure customer-facing drafts.")
                data["unsupported_claims"] = count
        if action == "approve":
            self.approve(db, row, data, args)
            stage = "approved"
        elif action == "reject":
            stage = "rejected"
            data.pop("snoozed_until", None)
            event(db, "Draft rejected", self.title(row, data))
        elif action == "snooze":
            if stage == "snoozed":
                raise ValueError("Already snoozed.")
            data["snoozed_until"] = self.snooze_until(args.get("until"))
            data["previous_stage"], stage = stage, "snoozed"
        elif action == "wake":
            if stage != "snoozed":
                raise ValueError("This draft is awake.")
            self.restore_snooze(data, row, db)
            return
        elif action == "prioritize":
            priority = args.get("priority")
            if priority not in PRIORITIES:
                raise ValueError("Choose a valid priority.")
            data["priority"] = priority
        elif action == "edit":
            stage = self.edit(db, row, data, args)
            if stage is None:
                return
        elif action == "edit_email_headers":
            if row["kind"] != "email":
                raise ValueError("This output has no email headers.")
            stage, data = self.edit_email_headers(db, row, data, args)
        elif action == "regenerate":
            data = self.regenerate(db, row["kind"], data, args)
            stage = "drafting" if data.get("workflow_entry") else "queued"
        self.save_review(db, row, data, stage, action)

    def save_review(self, db, row, data, stage, action):
        data["trace"].append({"stage": action, "time": now()})
        db.execute(
            "update jobs set stage=?,data=? where id=?",
            (
                stage,
                json.dumps(data),
                row["id"],
            ),
        )

    def edit_email_headers(self, db, row, data, args):
        profile = self.delivery_profile(db, row, data)
        headers = normalize_email_headers(profile, self.title(row, data), args)
        data["email_headers"] = headers
        if headers["to"].casefold() == profile["email"].casefold():
            return row["stage"], data
        contact = next(
            contact
            for contact in profile["contacts"]
            if contact["email"].casefold() == headers["to"].casefold()
        )
        data["profile"] = {**self.profile(row, data), **contact}
        data["legacy"] = False
        fresh = self.regenerate(
            db, row["kind"], data, {"instruction": data.get("instruction", "")}
        )
        return "queued", fresh

    def verify_followup_edit(self, row, data):
        account, kind = row["account"], row["kind"]
        model = self.harness.followup_model("verifier") or self.harness.followup_model(
            "writer"
        )
        if not model:
            raise NeedsJudgment(
                "Edit saved. Open the local model to verify the revised email."
            )

        def local_call(instruction, content, timeout, tokens, schema):
            return self.harness.local_call(
                "verifier",
                instruction,
                content,
                timeout,
                tokens,
                schema,
                name=model,
                num_ctx=12288,
            )

        budget = self.harness.budget(kind, data)
        data["trace"].append(
            {"stage": "edited follow-up verification", "model": f"ollama:{model}"}
        )
        profile = self.profile(row, data)
        try:
            followup_edit.verify(
                local_call,
                profile["person"],
                data,
                self.harness.prompt(data),
                min(budget.seconds, 60),
                budget.tokens,
                self.harness.voice(data)["max_sentence_words"],
                organization=profile["org"],
                sender=self.harness.voice(data).get("signature", "Alex"),
            )
        except (OSError, ValueError, TypeError) as exc:
            raise NeedsJudgment(
                f"Edit saved. Verification requires review. {exc}"
            ) from exc
        data["critics"] = self.harness.rubrics(account, kind, data)
        data["warnings"] = self.critic_warnings(data["critics"])
        self.harness.verify(account, kind, data)
        data.pop("issue", None)

    def approve(self, db, row, data, args):
        name = self.title(row, data)
        if self.connections:
            if self.syncing or self.sync_requested.is_set() or get(db, "sync_error"):
                raise ValueError("Wait for source sync to finish before approving.")
            cited = {record.get("source") for record in data.get("pack", [])}
            for source in self.vault.sources(db):
                if source.get("catching_up"):
                    # A newly imported reply can affect a draft even if its
                    # provider supplied none of the previous context.
                    raise ValueError(
                        f"{source['name']} is still importing changes. Wait for sync before approval."
                    )
                if source["name"] not in cited:
                    continue
                if source["status"] == "error":
                    raise ValueError(
                        "A source for this draft could not sync. Retry it before approval."
                    )
                if source["name"] == "Local folders":
                    files = source["cursor"].get("files", {})
                    if any(
                        files.get(record.get("source_id"), {}).get("issue")
                        for record in data["pack"]
                        if record.get("source") == source["name"]
                    ):
                        raise ValueError(
                            "A cited file has changed and could not be read. Refresh it before approval."
                        )
            selected_provider = args.get("delivery_provider")
            if data.get("workflow_type") == "meeting" and row["kind"] == "task":
                if selected_provider not in (None, "", "asana"):
                    raise ValueError("Choose Asana or Taming the Dragon for meeting tasks.")
                data.pop("delivery_provider", None)
            if selected_provider:
                data["delivery_provider"] = selected_provider
        if data.get("warnings") and args.get("acknowledged") is not True:
            raise ValueError(
                "Review and acknowledge the unresolved critic findings first."
            )
        if (
            not get(db, "online")
            or row["stage"] != "ready"
            or self.changed(db, row, data)
            or self.output_change(db, row["id"])
        ):
            raise ValueError(
                "Reconnect, refresh changed sources, and clear verification before approval."
            )
        account, kind = row["account"], row["kind"]
        if kind == "email" and not self.profile(row, data).get("email"):
            raise ValueError("Choose a known recipient before approval.")
        if data.get("legacy", True):
            self.verify(account, kind, data)
        else:
            self.harness.verify(account, kind, data, trace=False)
        send = bool(get(db, "send_on_approve")) and not data.get("gmail_draft_only")
        output = self.delivery_metadata(db, row, data)
        job = {**data, "id": row["id"], "kind": kind, "title": name, "output": output}
        stamp = now()
        for target, payload in approval_payloads(
            job,
            self.delivery_profile(db, row, data),
            send_email=send,
            verified_source_ids=self.followup_sources(row, data),
        ).items():
            if data.get("workflow_type") in {"meeting", "knowledge", "project", "idea"} and target != output["destination"]:
                continue
            if self.deliveries:
                payload.update(
                    mode="live",
                    org=self.profile(row, data)["org"],
                    priority=data.get("priority", "normal"),
                )
                deals = {
                    str(record.get("deal_id") or "")
                    for record in data.get("pack", [])
                    if record.get("source") == "HubSpot"
                    and record.get("deal") == self.profile(row, data).get("deal")
                }
                deals.discard("")
                if len(deals) == 1 and next(iter(deals)).isdigit():
                    payload["hubspot_deal_id"] = deals.pop()
                payload = self.deliveries.bind(target, payload)
            db.execute(
                "insert into outbox(job,destination,stamp,payload) values (?,?,?,?)",
                (
                    row["id"],
                    target,
                    stamp,
                    json.dumps(payload),
                ),
            )
        data["approved_destination"] = output["destination"]
        data["approved_output"] = output
        event(
            db,
            "Delivery approved" if self.deliveries else "Approved to mock outbox",
            f"{name} → {output['destination']}",
        )

    def snooze_until(self, value):
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise TypeError("Choose a future snooze time.")
        try:
            deadline = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("Choose a future snooze time.") from exc
        if deadline.tzinfo is None or deadline <= datetime.now(UTC):
            raise ValueError("Choose a future snooze time.")
        return deadline.astimezone(UTC).isoformat()

    def edit(self, db, row, data, args):
        identity, account, kind = row["id"], row["account"], row["kind"]
        if args.get("from_file"):
            path = f"outputs/{identity}.md"
            target = self.vault.root / path
            if not target.is_file():
                raise ValueError("The Markdown output is missing.")
            original = target.read_text(encoding="utf-8")
            prefix = f"\n# {self.title(row, data)}\n\n"
            if prefix not in original:
                raise ValueError("Restore the output heading before importing.")
            body = original.split(prefix, 1)[1].strip()
            db.execute(
                "update projection set hash=? where path=?", (digest(original), path)
            )
        else:
            body = args["body"].strip()
        if not 0 < len(body) <= 16000:
            raise ValueError("Enter a draft of 1 to 16,000 characters.")
        before = data.get("body", "")
        if before == body and row["stage"] in {"ready", "snoozed"}:
            return None
        if before != body:
            db.execute(
                "insert into edits(job,stamp,before,after) values (?,?,?,?)",
                (
                    identity,
                    now(),
                    before,
                    body,
                ),
            )
        data["body"] = body
        data.pop("previous_stage", None)
        data.pop("snoozed_until", None)
        if (
            self.mode == "workspace"
            and kind != "email"
            and not data.get("legacy", True)
        ):
            if before != body:
                data.setdefault("narrative_edit_before", before)
            data.pop("issue", None)
            data["reviewer_verification"] = True
            data["critics"] = []
            data["warnings"] = []
            return "verifying"
        if (
            kind == "email"
            and not data.get("legacy", True)
            and data.get("followup_review")
        ):
            data.pop("issue", None)
            if not self.followup_sources(row, data):
                data["reviewer_verification"] = True
                data["critics"] = []
                data["warnings"] = []
                return "verifying"
            self.harness.verify(account, kind, data, trace=False)
            data["critics"] = self.harness.rubrics(account, kind, data)
            data["warnings"] = self.critic_warnings(data["critics"])
            return "ready"
        try:
            if data.get("legacy", True):
                req = critique_request(account, kind, data.get("pack", []), body)
                scores = replay()(req)
                data["warnings"] = [
                    f"{name} ({score:.2f})"
                    for name, score in scores.items()
                    if score < YES
                ]
                data["trace"].append(
                    {"stage": "edit critics", "scores": scores, "request": key(req)}
                )
                self.verify(account, kind, data)
            else:
                data["critics"] = self.critique_draft(row, data)
                data["warnings"] = self.critic_warnings(data["critics"])
                self.harness.verify(account, kind, data)
            data.pop("issue", None)
            return "ready"
        except NeedsJudgment as exc:
            data["issue"] = str(exc)
            return "blocked"

    def critic_warnings(self, results):
        return [
            f"{result['criterion']} ({result['score']:.2f}) · {'; '.join(result['issues'])}"
            for result in results
            if not result["passed"]
        ]

    def regenerate(self, db, kind, data, args):
        instruction = args.get("instruction", "").strip()
        mode = args.get("revision_mode")
        if mode is None and instruction in ("", "standard", "concise"):
            mode, instruction = instruction or "standard", ""
        mode = mode or "standard"
        if mode not in ("standard", "concise") or len(instruction) > 8000:
            raise ValueError(
                "Choose a revision mode and enter up to 8,000 characters of guidance."
            )
        legacy = data.get("legacy", True) and not instruction
        fresh = {
            "prompt": data["prompt"],
            "task_prompt": data.get("task_prompt", data["prompt"]),
            "concise": mode == "concise",
            "instruction": instruction,
            "legacy": legacy,
            "priority": data.get("priority", "normal"),
            "trace": data["trace"],
            **self.offline_flags(db),
        }
        for name in (
            "profile",
            "email_headers",
            "offline_requested",
            "offline_uninterrupted",
            "offline_completed",
            "first_review_body",
            "proposal_lines",
        ):
            if name in data:
                fresh[name] = data[name]
        if data.get("workflow_entry"):
            fresh.update(
                workflow_entry=data["workflow_entry"],
                workflow_title=data["workflow_title"],
                pack=data["pack"],
                workflow_type=data.get("workflow_type", "decision"),
                gmail_draft_only=data.get("gmail_draft_only", False),
            )
        if not legacy:
            fresh["budget"] = asdict(self.harness.budget(kind))
        fresh["trace"].append(
            {"stage": "revision request", "instructions": instruction, "mode": mode}
        )
        return fresh
