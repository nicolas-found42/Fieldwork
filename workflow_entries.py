"""Versioned local workflow records, separate from CRM sessions."""

import json
from uuid import uuid4

from vault import now

SCHEMA = """
create table if not exists workflow_entries(
    id text primary key, kind text not null, title text not null,
    revision integer not null, updated text not null
);
create index if not exists workflow_entries_by_kind
    on workflow_entries(kind, updated desc, id);
create table if not exists workflow_versions(
    entry text not null, revision integer not null, saved text not null,
    data text not null, primary key(entry, revision)
);
"""


def summaries(db, kind, query):
    return [
        dict(row)
        for row in db.execute(
            """select id,title,revision,updated from workflow_entries
               where kind=? and instr(lower(title),lower(?))>0
               order by updated desc, id limit 101""",
            (kind, query),
        )
    ]


def versions(db, kind, identity):
    rows = db.execute(
        """select v.revision,v.saved,v.data from workflow_versions v
           join workflow_entries e on e.id=v.entry
           where e.kind=? and e.id=? order by v.revision desc""",
        (kind, identity),
    )
    return [
        {"revision": row["revision"], "saved": row["saved"], **json.loads(row["data"])}
        for row in rows
    ]


def version(db, kind, identity, revision=None):
    row = db.execute(
        """select v.revision,v.saved,v.data from workflow_versions v
           join workflow_entries e on e.id=v.entry
           where e.kind=? and e.id=? and v.revision=coalesce(?,e.revision)""",
        (kind, identity, revision),
    ).fetchone()
    if row is None:
        raise ValueError("This saved version could not be found.")
    return {"revision": row["revision"], "saved": row["saved"], **json.loads(row["data"])}


def revision_index(db, kind, identity):
    rows = db.execute(
        """select v.revision,v.saved from workflow_versions v
           join workflow_entries e on e.id=v.entry
           where e.kind=? and e.id=? order by v.revision desc limit 100""",
        (kind, identity),
    )
    return [dict(row) for row in rows]


def save(db, kind, identity, expected_revision, data):
    title = data["title"]
    saved = now()
    if identity:
        current = db.execute(
            """select e.revision,v.data from workflow_entries e
               join workflow_versions v on v.entry=e.id and v.revision=e.revision
               where e.kind=? and e.id=?""",
            (kind, identity),
        ).fetchone()
        if current is None or current["revision"] != expected_revision:
            raise ValueError(
                "This record changed. Open the latest version before saving."
            )
        if json.loads(current["data"]) == data:
            return identity
        revision = expected_revision + 1
        db.execute(
            "update workflow_entries set title=?,revision=?,updated=? where id=?",
            (title, revision, saved, identity),
        )
    else:
        identity, revision = uuid4().hex, 1
        db.execute(
            "insert into workflow_entries values (?,?,?,?,?)",
            (identity, kind, title, revision, saved),
        )
    db.execute(
        "insert into workflow_versions values (?,?,?,?)",
        (identity, revision, saved, json.dumps(data)),
    )
    return identity
