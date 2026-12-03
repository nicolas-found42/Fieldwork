"""Durable offline GTM jobs and approval policy. SQLite is the source of workflow state."""

import json
import re
import sqlite3
import threading
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from textwrap import shorten
from time import monotonic
from uuid import uuid4

import followup_edit
from evaluation import readout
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
from local_writer import fixture_draft, generate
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
)
RETRIEVAL_FALLBACK = {
    "crm_note": "opportunity deal pipeline context",
    "task": "meeting action next steps commitment follow-up",
}


def get(db, key):
    row = db.execute("select value from settings where key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def put(db, name, value):
    db.execute(
        "insert or replace into settings values (?,?)", (name, json.dumps(value))
    )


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
    profile = dict(profiles[identity])
    explicit = next(iter(targets.get(identity, {}).values()), None)
    if explicit:
        profile.update(explicit)
    return identity, {
        key: profile.get(key, "") for key in ("org", "person", "email", "deal", "topic")
    }


class Desk:
    def __init__(self, directory, writer_mode="recorded"):
        self.writer_mode = writer_mode
        self.vault = Vault(Path(directory) / "vault")
        self.path = Path(directory) / "desk.sqlite3"
        self.lock = threading.RLock()
        self.worker_lock = threading.Lock()
        self.harness = Harness(directory, writer_mode=writer_mode)
        self.last_sync = monotonic()
        with self.tx() as db:
            db.executescript(SCHEMA)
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
            count = self.vault.seed(db, get(db, "remote"), get(db, "online"))
            if count:
                event(
                    db,
                    "Vault synced",
                    f"Loaded {count} records from simulated sources.",
                )
        with self.tx(write=True) as db:
            self.project_work(db)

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
            f"**{r['stamp']} · {profiles.get(r['account'], {}).get('org', r['account'])} · {r['input'].capitalize()}**\n\n{r['body']}"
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
        return {
            r["id"]: {key: r[key] for key in ("body", *SOURCE_METADATA) if key in r}
            for r in records
            if r.get("folder") != "outputs"
            and (r.get("folder") != "sessions" or r.get("note_kind") == "decision")
            and r.get("authority") in ("provider", "human", None)
        }

    def changed(self, db, row, data, *, records=None, fixtures=None):
        if data.get("legacy", True):
            current = (
                fixtures if fixtures is not None else self.vault.fixture_records(db)
            )
            current = {r["id"]: r for r in current}
            previous = {r["id"]: r for r in data.get("pack", [])}
            ids = list(previous)
        else:
            records = self.vault.evidence(db) if records is None else records
            current = {r["id"]: r for r in records}
            account = self.profile(row, data)["org"]
            relevant = self.source_snapshot(
                r
                for r in records
                if r.get("org") == account
                or r.get("account") in (row["account"], "all")
            )
            snapshot = data.get("source_snapshot", {})
            previous = {r["id"]: r for r in data.get("pack", [])}
            if not previous and not snapshot:
                return []
            # Compare captured evidence exactly. Compare the rest of the account to
            # reveal newly added or changed sources even if the old pack missed them.
            for identity, old in snapshot.items():
                previous.setdefault(identity, old)
            ids = list(previous) + [
                identity for identity in relevant if identity not in previous
            ]
        changes = []
        for identity in ids:
            old, new = previous.get(identity), current.get(identity)
            metadata = []
            if old is not None and new is not None:
                # Older snapshots contain only fields known during drafting.
                metadata = [
                    {"field": key, "before": old[key], "after": new.get(key)}
                    for key in SOURCE_METADATA
                    if key in old and old[key] != new.get(key)
                ]
                if old["body"] == new["body"] and not metadata:
                    continue
            changes.append(
                {
                    "id": identity,
                    "title": (new or old)["title"],
                    "source": (new or old)["source"],
                    "reason": "added"
                    if old is None
                    else "deleted"
                    if new is None
                    else "changed",
                    "before": old["body"] if old else "",
                    "after": new["body"] if new else "Deleted",
                    "metadata": metadata,
                }
            )
        return changes

    def title(self, row, data):
        account, kind = row["account"], row["kind"]
        if data.get("title"):
            return data["title"]
        if account in CASES and kind in KINDS:
            return heading(account, kind)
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
        return output_metadata(
            row["kind"],
            self.delivery_profile(db, row, data, profiles),
            self.title(row, data),
            data.get("body", ""),
            data.get("pack", []),
            send_email=bool(get(db, "send_on_approve")),
            headers=data.get("email_headers"),
            verified_source_ids=self.followup_sources(row, data),
        )

    def visible_job(self, db, row, *, records=None, fixtures=None, profiles=None):
        data = json.loads(row["data"])
        job = dict(row)
        del job["data"]
        internal = {
            "source_snapshot",
            "voice_examples",
            "approved_output",
            "profile",
            "followup_review",
            "reviewer_verification",
        }
        job.update({key: value for key, value in data.items() if key not in internal})
        job["revision"] = self.revision(db, row)
        job["title"] = self.title(row, data)
        job["priority"] = data.get("priority", "normal")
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
            self.changed(db, row, data, records=records, fixtures=fixtures)
            + self.output_change(db, row["id"])
            if row["stage"] in REVIEWABLE
            else []
        )
        return job

    def state(self):
        with self.tx() as db:
            records, fixtures = self.vault.evidence(db), self.vault.fixture_records(db)
            profiles = self.vault.accounts(db)
            jobs = [
                self.visible_job(
                    db, row, records=records, fixtures=fixtures, profiles=profiles
                )
                for row in db.execute(
                    "select * from jobs order by created desc,rowid desc"
                )
            ]
            return {
                "online": get(db, "online"),
                "accounts": {
                    identity: {
                        key: profile.get(key)
                        for key in ("org", "person", "email", "deal", "contacts")
                    }
                    for identity, profile in profiles.items()
                },
                "requests": list(REQUESTS),
                "jobs": jobs,
                "session": get(db, "session"),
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
                "outbox": [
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

    def export(self, job_id, format):
        with self.tx() as db:
            row = self.job(db, job_id)
            if row["stage"] in ACTIVE:
                raise ValueError("Wait for the draft before exporting.")
            job = self.visible_job(db, row)
            if not job.get("body"):
                raise ValueError("This job has no draft to export.")
            return export_artifact(job, format)

    def action(self, action, args):
        with self.lock:
            session_id, output_ids = self.apply_action(action, args)
            if session_id or output_ids:
                with self.tx(write=True) as db:
                    self.project_work(db, session_id=session_id, job_ids=output_ids)
            return self.state()

    def apply_action(self, action, args):
        session_id, output_ids = None, ()
        with self.tx(write=True) as db:
            if action == "session":
                active = get(db, "session")
                requested = args.get("active", not bool(active))
                if not isinstance(requested, bool):
                    raise ValueError("Choose whether to start or end the session.")
                if active and not requested:
                    db.execute(
                        "update sessions set ended=? where id=?", (now(), active)
                    )
                    put(db, "session", None)
                    session_id = active
                elif requested and not active:
                    session_id = uuid4().hex
                    db.execute(
                        "insert into sessions values (?,?,null)", (session_id, now())
                    )
                    put(db, "session", session_id)
            elif action == "request":
                session_id = self.submit(db, args)
            elif action == "connection":
                previous = get(db, "online")
                online = args.get("online", not previous)
                if not isinstance(online, bool):
                    raise ValueError("Choose whether to connect or disconnect.")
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
                        "Simulated sending on approval."
                        if send
                        else "Create a Gmail draft on approval.",
                    )
            elif action == "sync_policy":
                self.vault.configure_policy(
                    db, args["enabled_sources"], args.get("retention_days")
                )
                if get(db, "online"):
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
        destinations = {destination(row["kind"], send_email=send) for row in rows}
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

    def save_message(
        self, db, session, account, body, input_kind, note_kind="transcript"
    ):
        db.execute(
            "insert into messages(session,stamp,account,body,input,note_kind) values (?,?,?,?,?,?)",
            (session, now(), account, body, input_kind, note_kind),
        )

    def submit(self, db, args):
        session = get(db, "session")
        if not session:
            raise ValueError("Start a session first.")
        default_account, prompt = args["account"], args["prompt"].strip()
        profiles = self.vault.accounts(db)
        if default_account not in profiles or not 0 < len(prompt) <= 8000:
            raise ValueError("Choose an account and enter up to 8,000 characters.")
        input_kind = args.get("input", "typed")
        if input_kind not in ("typed", "voice"):
            raise ValueError("Choose typed or voice input.")
        result = self.plan(prompt, note=args.get("note") is True)
        overall = resolve_profile(prompt, default_account, profiles)
        account = overall[0] if overall else default_account
        self.save_message(
            db,
            session,
            account,
            prompt,
            input_kind,
            "decision" if overall and result.get("command") == "note" else "transcript",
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
        if ambiguous or (command and overall is None):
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
            event(db, "Session note saved", profiles[account]["org"])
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
        if prepared and not note:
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
                "select * from jobs where account=? order by rowid desc", (account,)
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
            if monotonic() - self.last_sync >= SYNC_INTERVAL and get(db, "online"):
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
        try:
            if manual_verification:
                self.verify_followup_edit(row, data)
                stage = "ready"
            elif legacy and stage == "drafting" and self.writer_mode == "local":
                data["body"] = generate(
                    writer_payload(row["account"], row["kind"], data["pack"])
                )
            elif not legacy and stage in (
                "drafting",
                "critiquing",
                "revising",
                "verifying",
            ):
                stage = self.harness_step(row, data)
        except NeedsJudgment as exc:
            data["issue"], stage = str(exc), "blocked"
        except (OSError, ValueError):
            data["issue"], stage = (
                "Local writer unavailable or incomplete. Check the model and regenerate.",
                "blocked",
            )
        with self.lock:
            with self.tx(write=True) as db:
                persisted = self.job(db, row["id"])
                if (persisted["stage"], persisted["data"]) != (
                    row["stage"],
                    row["data"],
                ):
                    return True
                try:
                    if legacy and stage != "blocked":
                        stage = self.advance(db, row, data)
                    elif stage in ("queued", "planning", "retrieving"):
                        stage = self.prepare_job(db, row, data)
                except NeedsJudgment as exc:
                    data["issue"], stage = str(exc), "blocked"
                if not legacy and not manual_verification:
                    data["elapsed"] = data.get("elapsed", 0) + (monotonic() - began)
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

    def prepare_job(self, db, row, data):
        stage, account = row["stage"], row["account"]
        if stage == "queued":
            return "planning"
        if stage == "planning":
            return "retrieving"
        query = data.get("task_prompt") or data["prompt"]
        if data.get("instruction"):
            query = f"{query[:4000]} {data['instruction'][:3999]}"
        pack = self.harness.retrieve(self.vault, db, query, account)
        fallback = RETRIEVAL_FALLBACK.get(row["kind"])
        if fallback:
            profile = self.profile(row, data)
            enriched = self.harness.retrieve(
                self.vault, db, f"{profile['org']} {fallback}", account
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
        if not data["pack"]:
            raise NeedsJudgment(
                "No local evidence matched this request. Add a session note or choose another account."
            )
        data["source_snapshot"] = self.source_snapshot(self.vault.evidence(db, account))
        pairs = [
            dict(r)
            for r in db.execute(
                """select e.before,e.after,j.kind from edits e join jobs j on j.id=e.job
            where j.stage='approved' and j.account=? and e.before<>e.after and e.after<>''
            order by e.id desc limit 30""",
                (account,),
            )
        ]
        data["voice_examples"] = self.harness.voice_examples(pairs)
        data["trace"].append(
            {"stage": "retriever", "query": query, "chunks": data["pack"]}
        )
        return "drafting"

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
            data["critics"] = self.harness.critique(account, kind, data)
            # Review findings survive the round budget and must be acknowledged.
            failed = [result for result in data["critics"] if not result["passed"]]
            data["warnings"] = self.critic_warnings(failed)
            rounds = data.get("round", 0)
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
        elif action == "edit_email_headers":
            if row["kind"] != "email":
                raise ValueError("This output has no email headers.")
            stage, data = self.edit_email_headers(db, row, data, args)
        elif action == "regenerate":
            data = self.regenerate(db, row["kind"], data, args)
            stage = "queued"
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
        send = bool(get(db, "send_on_approve"))
        output = self.delivery_metadata(db, row, data)
        job = {**data, "id": row["id"], "kind": kind, "title": name, "output": output}
        stamp = now()
        for target, payload in approval_payloads(
            job,
            self.delivery_profile(db, row, data),
            send_email=send,
            verified_source_ids=self.followup_sources(row, data),
        ).items():
            db.execute(
                "insert into outbox values (?,?,?,?)",
                (
                    row["id"],
                    target,
                    stamp,
                    json.dumps(payload),
                ),
            )
        data["approved_destination"] = output["destination"]
        data["approved_output"] = output
        if "context_complete" in args:
            context_complete = args["context_complete"]
            if not isinstance(context_complete, bool):
                raise TypeError("Choose whether the draft needed additional context.")
            data["context_complete"] = context_complete
        event(db, "Approved to mock outbox", f"{name} → {output['destination']}")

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
                data["critics"] = self.harness.critique(account, kind, data)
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
        ):
            if name in data:
                fresh[name] = data[name]
        if not legacy:
            fresh["budget"] = asdict(self.harness.budget(kind))
        fresh["trace"].append(
            {"stage": "revision request", "instructions": instruction, "mode": mode}
        )
        return fresh
