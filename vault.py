"""Local Markdown projection and simulated, cursor-based source adapters."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from scenarios import ADAPTERS, CASES, source_records


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def write_file(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(path)


def frontmatter(**fields):
    return (
        "---\n"
        + "".join(
            f"{key}: {json.dumps(value, ensure_ascii=False)}\n"
            for key, value in fields.items()
        )
        + "---\n\n"
    )


class FakeConnector:
    def __init__(self, name):
        self.name = name

    def pull(self, remote, cursor):
        return [
            r
            for r in source_records(remote)
            if r["source"] == self.name and r["version"] > cursor.get(r["id"], 0)
        ]


class Vault:
    def __init__(self, root):
        self.root = Path(root)
        for folder in (
            "people",
            "orgs",
            "deals",
            "meetings",
            "docs",
            "email",
            "plans",
            "sessions",
            "outputs",
            "_system",
        ):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        self.adapters = [FakeConnector(name) for name in ADAPTERS]

    def project(self, db, path, content):
        target = self.root / path
        prior = db.execute(
            "select hash from projection where path=?", (path,)
        ).fetchone()
        new_hash = digest(content)
        if target.exists():
            actual = digest(target.read_text())
            if actual == new_hash:
                pass
            elif prior and actual == prior[0]:
                write_file(target, content)
            else:
                # Preserve the local edit and keep the latest source version beside system state.
                write_file(self.root / "_system" / "source-copies" / path, content)
                return
        else:
            write_file(target, content)
        db.execute("insert or replace into projection values (?,?)", (path, new_hash))

    def sync(self, db, remote):
        cursor = {r[0]: r[1] for r in db.execute("select id,version from records")}
        stamp = now()
        count = 0
        for adapter in self.adapters:
            for r in adapter.pull(remote, cursor):
                path = f"{r['folder']}/{r['id']}.md"
                links = [f"[[{r['org']}]]", f"[[{r['person']}]]"] if r["org"] else []
                meta = frontmatter(
                    source=r["source"],
                    source_id=r["id"],
                    url="mock://record/" + r["id"],
                    last_synced=stamp,
                    links=links,
                    version=r["version"],
                )
                self.project(db, path, meta + f"# {r['title']}\n\n{r['body']}\n")
                db.execute(
                    "insert or replace into records values (?,?,?,?)",
                    (r["id"], r["version"], path, json.dumps(r)),
                )
                cursor[r["id"]] = r["version"]
                count += 1
        if count:
            for account, case in CASES.items():
                records = [r for r in self.records(db) if r["org"] == case["org"]]
                links = [f"[[{r['id']}]]" for r in records]
                for folder, title in (
                    ("orgs", case["org"]),
                    ("people", case["person"]),
                ):
                    meta = frontmatter(
                        source="Local entity index",
                        source_id=account + "-" + folder,
                        url="mock://entity/" + account,
                        last_synced=stamp,
                        links=links,
                    )
                    summary = "\n\n".join(
                        f"{link} · {r['body']}" for link, r in zip(links, records)
                    )
                    self.project(
                        db,
                        f"{folder}/{title}.md",
                        meta + f"# {title}\n\n" + summary + "\n",
                    )
            write_file(self.root / "_system/cursors.json", json.dumps(cursor, indent=2))
        return count

    def records(self, db):
        result = []
        for raw, path, last_hash in db.execute(
            "select data,records.path,projection.hash from records left join projection on records.path=projection.path order by id"
        ):
            r = json.loads(raw)
            file = self.root / path
            text = file.read_text() if file.exists() else ""
            if digest(text) != last_hash:
                # A new evidence state must acquire its own judgments.
                r["body"] = text if text else "[Vault note is missing]"
            result.append(r)
        return result
