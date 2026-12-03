"""Durable offline GTM jobs and approval policy. SQLite is the source of workflow state."""

import json
import re
import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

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
from scenarios import CASES, DEST, KINDS, REQUESTS, heading, writer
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


class Desk:
    def __init__(self, directory, writer_mode="recorded"):
        self.writer_mode = writer_mode
        self.vault = Vault(Path(directory) / "vault")
        self.path = Path(directory) / "desk.sqlite3"
        self.lock = threading.RLock()
        with self.tx() as db:
            db.executescript(SCHEMA)
            if get(db, "online") is None:
                put(db, "online", False)
                put(db, "remote", dict.fromkeys(CASES, 0))
                self.vault.sync(db, get(db, "remote"))
                event(
                    db,
                    "Vault synced",
                    "Loaded fictional Gmail, HubSpot, and meeting records.",
                )
            self.project_work(db)

    @contextmanager
    def tx(self):
        with self.lock, closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def project_work(self, db):
        for session in db.execute("select * from sessions"):
            rows = db.execute(
                "select * from messages where session=? order by id", (session["id"],)
            )
            body = "\n\n".join(
                f"**{r['stamp']} · {CASES[r['account']]['org']}**\n\n{r['body']}"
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
            )
        for job in db.execute("select * from jobs"):
            d = json.loads(job["data"])
            if d.get("body"):
                self.write_note(
                    db,
                    "outputs",
                    job["id"],
                    heading(job["account"], job["kind"]),
                    d["body"],
                    job["created"],
                    [r["id"] for r in d.get("pack", [])],
                )

    def write_note(self, db, folder, identity, title, body, stamp, links):
        meta = frontmatter(
            source="Fieldwork",
            source_id=identity,
            url=f"local://{folder}/{identity}",
            last_synced=stamp,
            links=[f"[[{s}]]" for s in links],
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
                "before": "Saved queue version",
                "after": "The Markdown output was edited outside the queue. Import the edit before approving.",
            }
        ]

    def changed(self, db, data):
        current = {r["id"]: r for r in self.vault.records(db)}
        return [
            {
                "id": r["id"],
                "before": r["body"],
                "after": current.get(r["id"], {}).get("body", "Deleted"),
            }
            for r in data.get("pack", [])
            if r != current.get(r["id"])
        ]

    def state(self):
        with self.tx() as db:
            jobs = []
            for row in db.execute(
                "select * from jobs order by created desc,rowid desc"
            ):
                job = dict(row)
                job["revision"] = digest(job["data"])
                job.update(json.loads(job.pop("data")))
                job["title"] = heading(job["account"], job["kind"])
                job["destination"] = DEST[job["kind"]]
                job["changes"] = (
                    self.changed(db, job) + self.output_change(db, job["id"])
                    if job["stage"] not in ("approved", "rejected")
                    else []
                )
                jobs.append(job)
            return {
                "online": get(db, "online"),
                "accounts": {
                    name: {k: c[k] for k in ("person", "org", "deal", "email")}
                    for name, c in CASES.items()
                },
                "requests": list(REQUESTS),
                "jobs": jobs,
                "session": get(db, "session"),
                "writer": self.writer_mode,
                "records": self.vault.records(db),
                "remote": get(db, "remote"),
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
            }

    def action(self, action, args):
        with self.tx() as db:
            if action == "session":
                active = get(db, "session")
                if active:
                    db.execute(
                        "update sessions set ended=? where id=?", (now(), active)
                    )
                    put(db, "session", None)
                else:
                    identity = uuid4().hex
                    db.execute(
                        "insert into sessions values (?,?,null)", (identity, now())
                    )
                    put(db, "session", identity)
            elif action == "request":
                self.submit(db, args)
            elif action == "connection":
                online = not get(db, "online")
                if online:
                    count = self.vault.sync(db, get(db, "remote"))
                    event(
                        db,
                        "Reconnected",
                        f"Synced {count} changed records from simulated sources.",
                    )
                put(db, "online", online)
            elif action == "simulate":
                account = args["account"]
                if account not in CASES:
                    raise ValueError("Choose an account.")
                remote = get(db, "remote")
                if remote[account]:
                    raise ValueError("This example update is already staged.")
                remote[account] = 1
                put(db, "remote", remote)
                event(db, "Simulated customer reply", CASES[account]["update"])
                if get(db, "online"):
                    self.vault.sync(db, remote)
            elif action == "bulk":
                ids = args["ids"]
                if not isinstance(ids, list) or not ids or len(ids) != len(set(ids)):
                    raise ValueError("Select drafts for one destination.")
                rows = [self.job(db, i) for i in ids]
                if len({r["kind"] for r in rows}) != 1:
                    raise ValueError("Bulk approval is limited to one destination.")
                for row in rows:
                    self.review(
                        db,
                        row,
                        "approve",
                        {"revision": args["revisions"].get(row["id"])},
                    )
            elif action in (
                "edit",
                "reject",
                "snooze",
                "wake",
                "regenerate",
                "approve",
            ):
                self.review(db, self.job(db, args["id"]), action, args)
            else:
                raise ValueError("Unknown action.")
            self.project_work(db)
        return self.state()

    def submit(self, db, args):
        session = get(db, "session")
        if not session:
            raise ValueError("Start a session first.")
        account, prompt = args["account"], args["prompt"].strip()
        if account not in CASES or not 0 < len(prompt) <= 8000:
            raise ValueError("Choose an account and enter up to 8,000 characters.")

        # Explicit note capture is a user action. The text stays in the local transcript.
        def tokens(text):
            return re.findall(r"\w+", text.casefold())

        plan = (
            "Keep this as a session note."
            if args.get("note")
            else next(
                (known for known in REQUESTS if tokens(known) == tokens(prompt)), prompt
            )
        )
        db.execute(
            "insert into messages(session,stamp,account,body) values (?,?,?,?)",
            (session, now(), account, prompt),
        )
        try:
            scores = replay()(plan_request(plan))
        except NeedsJudgment:
            event(
                db,
                "Request saved for review",
                "Unrecorded request. Use a prepared request to start an offline job.",
            )
            return
        selected = [k for k in KINDS if scores[k] >= YES]
        if any(NO < scores[k] < YES for k in KINDS):
            event(
                db,
                "Request needs review",
                "Jev marked the requested output type as uncertain.",
            )
            return
        for kind in selected:
            data = {
                "prompt": prompt,
                "concise": False,
                "trace": [
                    {
                        "stage": "planner",
                        "scores": scores,
                        "request": key(plan_request(plan)),
                    }
                ],
            }
            db.execute(
                "insert into jobs values (?,?,?,?,?,?,?)",
                (
                    uuid4().hex,
                    session,
                    account,
                    kind,
                    "queued",
                    now(),
                    json.dumps(data),
                ),
            )
        if selected:
            event(db, "Request queued", ", ".join(KINDS[k] for k in selected))
        else:
            if scores["queue"] >= YES:
                count = db.execute(
                    "select count(*) from jobs where stage in ('ready','blocked','snoozed')"
                ).fetchone()[0]
                event(db, "Queue status", f"{count} items in review.")
            elif scores["note"] >= YES:
                event(db, "Session note saved", CASES[account]["org"])
            else:
                event(db, "Request needs review", "Jev could not resolve this request.")

    def job(self, db, identity):
        row = db.execute("select * from jobs where id=?", (identity,)).fetchone()
        if row is None:
            raise ValueError("Draft not found.")
        return row

    def tick(self):
        placeholders = ",".join("?" for _ in ACTIVE)
        with self.tx() as db:
            row = db.execute(
                f"select * from jobs where stage in ({placeholders}) order by rowid limit 1",
                ACTIVE,
            ).fetchone()
            if not row:
                return False
        d = json.loads(row["data"])
        # Inference may take seconds. Keep the UI and session writes available throughout.
        if row["stage"] == "drafting" and self.writer_mode == "local":
            try:
                d["body"] = generate(
                    writer_payload(row["account"], row["kind"], d["pack"])
                )
            except (OSError, ValueError):
                d["issue"] = (
                    "Local Ollama writer unavailable or incomplete. Check the model and retry."
                )
        with self.tx() as db:
            if self.job(db, row["id"])["stage"] != row["stage"]:
                return True
            try:
                stage = self.advance(db, row, d)
            except NeedsJudgment as exc:
                d["issue"] = str(exc)
                stage = "blocked"
            d["trace"].append({"stage": stage, "time": now()})
            db.execute(
                "update jobs set stage=?,data=? where id=?",
                (stage, json.dumps(d), row["id"]),
            )
            if stage in ("ready", "blocked"):
                event(db, "Draft " + stage, heading(row["account"], row["kind"]))
                self.project_work(db)
            return True

    def advance(self, db, row, d):
        stage, account, kind = row["stage"], row["account"], row["kind"]
        if stage == "queued":
            return "planning"
        if stage == "planning":
            return "retrieving"
        if stage == "retrieving":
            d["pack"] = context_pack(account, self.vault.records(db), replay())
            versions = [r["version"] for r in d["pack"] if r["id"] == account + "-call"]
            if not versions:
                raise NeedsJudgment("The meeting evidence is missing.")
            d["rev"] = versions[0] - 1
            return "drafting"
        if stage == "drafting":
            if d.get("issue"):
                raise NeedsJudgment(d["issue"])
            if self.writer_mode == "recorded":
                d["body"] = fixture_draft(account, kind, d["pack"])
            d["trace"].append(
                {"stage": "writer", "model": "qwen3:0.6b", "mode": self.writer_mode}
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
        d = json.loads(row["data"])
        stage, identity, account, kind = (
            row["stage"],
            row["id"],
            row["account"],
            row["kind"],
        )
        if action == "approve" and stage == "approved":
            return
        if stage not in ("ready", "blocked", "snoozed"):
            raise ValueError("This draft is not available for review.")
        if args.get("revision") != digest(row["data"]):
            raise ValueError(
                "This draft changed. Reopen the latest version before acting."
            )
        if action == "approve":
            if d.get("warnings") and args.get("acknowledged") is not True:
                raise ValueError(
                    "Review and acknowledge the unresolved critic findings first."
                )
            if (
                not get(db, "online")
                or stage != "ready"
                or self.changed(db, d)
                or self.output_change(db, identity)
            ):
                raise ValueError(
                    "Reconnect, refresh changed sources, and clear verification before approval."
                )
            self.verify(account, kind, d)
            payload = {
                "title": heading(account, kind),
                "to": CASES[account]["email"] if kind == "email" else "",
                "body": d["body"],
                "source_ids": [r["id"] for r in d["pack"]],
            }
            for target in (DEST[kind], "Taming the Dragon"):
                db.execute(
                    "insert into outbox values (?,?,?,?)",
                    (identity, target, now(), json.dumps(payload)),
                )
            event(
                db,
                "Approved to mock outbox",
                heading(account, kind) + " → " + DEST[kind],
            )
            stage = "approved"
        elif action == "reject":
            stage = "rejected"
        elif action == "snooze":
            if stage == "snoozed":
                raise ValueError("Already snoozed.")
            d["previous_stage"], stage = stage, "snoozed"
        elif action == "wake":
            if stage != "snoozed":
                raise ValueError("This draft is awake.")
            stage = d.pop("previous_stage", "blocked")
        elif action == "edit":
            if args.get("from_file"):
                path = f"outputs/{identity}.md"
                target = self.vault.root / path
                if not target.is_file():
                    raise ValueError("The Markdown output is missing.")
                original = target.read_text()
                prefix = f"\n# {heading(account, kind)}\n\n"
                if prefix not in original:
                    raise ValueError("Restore the output heading before importing.")
                body = original.split(prefix, 1)[1].strip()
                # Preserve the original including local frontmatter for the edit history.
                db.execute(
                    "insert into edits(job,stamp,before,after) values (?,?,?,?)",
                    (identity, now(), original, body),
                )
                db.execute(
                    "update projection set hash=? where path=?",
                    (digest(original), path),
                )
            else:
                body = args["body"].strip()
            if not 0 < len(body) <= 16000:
                raise ValueError("Enter a draft of 1 to 16,000 characters.")
            db.execute(
                "insert into edits(job,stamp,before,after) values (?,?,?,?)",
                (identity, now(), d.get("body", ""), body),
            )
            d["body"] = body
            try:
                req = critique_request(account, kind, d.get("pack", []), body)
                scores = replay()(req)
                d["warnings"] = [
                    f"{name} ({value:.2f})"
                    for name, value in scores.items()
                    if value < YES
                ]
                d["trace"].append(
                    {"stage": "edit critics", "scores": scores, "request": key(req)}
                )
                self.verify(account, kind, d)
                d.pop("issue", None)
                stage = "ready"
            except NeedsJudgment as exc:
                stage, d["issue"] = "blocked", str(exc)
        elif action == "regenerate":
            previous = d["trace"]
            instructions = args.get("instruction", "standard")
            if instructions not in ("standard", "concise"):
                raise ValueError("Choose a prepared revision instruction.")
            d = {
                "prompt": d["prompt"],
                "concise": instructions == "concise",
                "trace": previous,
            }
            stage = "queued"
        d["trace"].append({"stage": action, "time": now()})
        db.execute(
            "update jobs set stage=?,data=? where id=?",
            (stage, json.dumps(d), identity),
        )
