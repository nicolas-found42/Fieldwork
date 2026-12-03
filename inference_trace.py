"""Local per-job inference receipts. Request bodies are stored once by content hash."""

import json
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from harness_checkpoint import fingerprint

SCHEMA = """
create table if not exists requests(id text primary key, body text not null);
create table if not exists calls(
    job text not null, id text not null, request text not null references requests(id),
    phase text not null, role text not null, model text not null, revision text,
    revision_observed integer not null, seconds real not null, outcome text not null,
    stamp text not null, response text, detail text, redacted integer not null,
    primary key(job,id)
);
create index if not exists calls_by_job on calls(job,stamp);
"""
PEM = re.compile(
    r"-----BEGIN [^-\r\n]*PRIVATE KEY-----[\s\S]*?-----END [^-\r\n]*PRIVATE KEY-----",
    re.IGNORECASE,
)
BEARER = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+\-/=]{12,}", re.IGNORECASE)
COOKIE_HEADER = re.compile(r"(?im)^(\s*(?:set-)?cookie\s*:)[^\r\n]+")
SECRET_TERM = r"(?:(?:access|refresh|provider|oauth|api|auth|session|bot)[ _-]*token|token|api[ _-]*key|private[ _-]*key|client[ _-]*secret|secret|authorization|password|passwd|cookie)"
SECRET_VALUE = re.compile(
    rf"(\b{SECRET_TERM}\b[\"']?\s*[:=]\s*)(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|[^\s,;<>]+)",
    re.IGNORECASE,
)
SECRET_KEY = re.compile(rf"^(?:{SECRET_TERM})$", re.IGNORECASE)
TOKEN_PREFIX = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{14,}|sk-[A-Za-z0-9_-]{20,}|ya29\.[A-Za-z0-9_-]{20,})\b"
)
SENSITIVE_FIELD = "[credential omitted]"


def redact(text):
    text = PEM.sub(SENSITIVE_FIELD, text)
    text = COOKIE_HEADER.sub(lambda match: f"{match[1]} {SENSITIVE_FIELD}", text)
    text = BEARER.sub(lambda match: f"{match[1]} {SENSITIVE_FIELD}", text)
    text = TOKEN_PREFIX.sub(SENSITIVE_FIELD, text)
    return SECRET_VALUE.sub(lambda match: f"{match[1]}{SENSITIVE_FIELD}", text)


def sanitized_json(value):
    if isinstance(value, dict):
        return {
            key: SENSITIVE_FIELD if SECRET_KEY.fullmatch(key) else sanitized_json(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitized_json(item) for item in value]
    return redact(value) if isinstance(value, str) else value


def prompt_text(text):
    """Keep original whitespace when safe. Only reconstruct when a nested credential was removed."""
    try:
        structured = json.loads(text)
    except (ValueError, TypeError):
        return redact(text)
    cleaned = sanitized_json(structured)
    return text if structured == cleaned else json.dumps(cleaned, ensure_ascii=False)


def request_copy(payload):
    safe = dict(payload)
    for name in ("prompt", "system"):
        if isinstance(safe.get(name), str):
            safe[name] = prompt_text(safe[name])
    return safe


class InferenceArchive:
    def __init__(self, directory):
        self.directory = directory
        self.path = directory / "inference.sqlite3"

    def embedded(self):
        return not self.directory.is_symlink() and not self.path.is_symlink()

    def record(
        self,
        *,
        job,
        phase,
        stage_key,
        role,
        payload,
        revision,
        revision_observed,
        seconds,
        outcome,
        response=None,
        detail=None,
    ):
        if not self.embedded():
            raise OSError("The local trace archive must stay inside the workspace.")
        request = request_copy(payload)
        display_response = prompt_text(response) if response else None
        display_detail = redact(detail) if detail else None
        redacted = (
            request != payload
            or response != display_response
            or detail != display_detail
        )
        request_id = fingerprint(request)
        call_id = fingerprint([stage_key, role, request_id])
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.executescript(SCHEMA)
            db.execute(
                "insert or ignore into requests values (?,?)",
                (request_id, json.dumps(request, ensure_ascii=False)),
            )
            db.execute(
                """
                insert into calls values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                on conflict(job,id) do update set
                    outcome=excluded.outcome, seconds=excluded.seconds,
                    revision=excluded.revision, revision_observed=excluded.revision_observed,
                    response=excluded.response, detail=excluded.detail, redacted=excluded.redacted
                """,
                (
                    job,
                    call_id,
                    request_id,
                    phase,
                    role,
                    request["model"],
                    revision,
                    revision_observed,
                    seconds,
                    outcome,
                    datetime.now(UTC).isoformat(),
                    display_response,
                    display_detail,
                    redacted,
                ),
            )

    def summary(self, job):
        if not self.embedded() or not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    """
                select id,phase,role,model,revision,revision_observed,seconds,outcome,stamp,detail,redacted
                from calls where job=? order by stamp,id
                """,
                    (job,),
                )
            ]

    def inspect(self, job, call):
        if not self.embedded() or not self.path.is_file():
            raise ValueError("This local model call is unavailable.")
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                """
                select requests.body,calls.response from calls join requests on requests.id=calls.request
                where calls.job=? and calls.id=?
                """,
                (job, call),
            ).fetchone()
        if row is None:
            raise ValueError("This local model call is unavailable.")
        return {"request": json.loads(row[0]), "response": row[1]}
