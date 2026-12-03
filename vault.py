"""Project simulated records, canonical entities, and human work into a Markdown vault."""

import hashlib
import json
import re
from datetime import UTC, datetime
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from uuid import uuid4

from scenarios import CASES
from vault_index import SCHEMA as INDEX_SCHEMA
from vault_index import search
from vault_sources import FIXTURE_IDS, SOURCE_NAMES, SimulatedConnector, is_noise

FOLDERS = (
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
)
ENTITY_FOLDERS = {"person": "people", "org": "orgs", "deal": "deals"}
ROUTABLE_FOLDERS = set(FOLDERS) - {"_system", "sessions", "outputs"}
SCHEMAS = (
    """create table if not exists vault_sync(
        source text primary key, cursor text not null, stamp text not null
    )""",
    """create table if not exists vault_entities(
        identity text primary key, data text not null
    )""",
    """create table if not exists vault_merges(
        duplicate text primary key, survivor text not null
    )""",
    """create table if not exists vault_projection(
        path text primary key, base text not null
    )""",
    """create table if not exists vault_raw_notes(
        identity text primary key, version integer not null, stamp text not null,
        markdown text not null
    )""",
    """create table if not exists vault_policy(
        singleton integer primary key check (singleton = 1), data text not null
    )""",
    "create table if not exists vault_flags(key text primary key)",
    """create table if not exists vault_accounts(
        identity text primary key, data text not null
    )""",
    """create table if not exists vault_freshness(
        source text primary key, modified_at text not null, indexed_at text not null,
        record_id text not null, seconds real not null
    )""",
    INDEX_SCHEMA,
)
WIKILINK = re.compile(r"\[\[([^\]]+)\]\]")
SOURCE_FOLDERS = {
    "Gmail": "email",
    "Google Calendar": "meetings",
    "HubSpot": "deals",
    "Meeting transcripts": "meetings",
    "Notion": "plans",
    "Local folders": "plans",
}
ACCOUNT_ID = re.compile(r"org-[a-z0-9-]+-[a-f0-9]{10}")


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def write_file(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=".fieldwork-",
            delete=False,
        ) as fp:
            temporary = Path(fp.name)
            fp.write(body)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def frontmatter(**fields):
    return (
        "---\n"
        + "".join(
            f"{key}: {json.dumps(value, ensure_ascii=False)}\n"
            for key, value in fields.items()
        )
        + "---\n\n"
    )


def split_note(text):
    """Read generated frontmatter and the simple scalar fields used in authored notes."""
    attrs = {}
    if text.startswith("---\n"):
        split_at = text.find("\n---\n", 4)
        if split_at != -1:
            for line in text[4:split_at].splitlines():
                key, colon, value = line.partition(":")
                if colon and key.strip():
                    value = value.strip()
                    try:
                        attrs[key.strip()] = json.loads(value)
                    except json.JSONDecodeError:
                        attrs[key.strip()] = value.strip("'")
            text = text[split_at + 5 :]
    text = text.strip()
    if text.startswith("# "):
        first, _, body = text.partition("\n")
        return attrs, first[2:], body.strip()
    return attrs, "", text


def normalized(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def organization_id(org):
    name = normalized(org)
    if not name:
        return None
    for account, case in CASES.items():
        if name == normalized(case["org"]):
            return account
    slug = re.sub(r"[^a-z0-9]+", "-", name).strip("-")[:32].rstrip("-") or "account"
    return f"org-{slug}-{digest(name)[:10]}"


def note_name(text):
    clean = re.sub(r'[\x00-\x1f/\\:"<>|?*\[\]#]', "_", text).strip(". ")[:100]
    return clean or "Untitled"


def wiki(path):
    return "[[" + str(path).removesuffix(".md") + "]]"


def note_links(attrs, body):
    configured = attrs.get("links", [])
    if not isinstance(configured, list):
        configured = []
    return sorted(
        set(
            [link for link in configured if isinstance(link, str)]
            + [f"[[{link}]]" for link in WIKILINK.findall(body)]
        )
    )


def note_account(record):
    explicit = record.get("account")
    if isinstance(explicit, str) and (
        explicit in (*CASES, "all") or ACCOUNT_ID.fullmatch(explicit)
    ):
        return explicit
    org = normalized(str(record.get("org", "")))
    if org:
        return organization_id(org)
    person = normalized(str(record.get("person", "")))
    email = str(record.get("email", "")).casefold()
    matches = [
        account
        for account, case in CASES.items()
        if person == normalized(case["person"]) or email == case["email"]
    ]
    if matches:
        return matches[0] if len(matches) == 1 else None
    return None


def in_retention(record, stamp, retention_days, clock):
    if retention_days is None:
        return True
    try:
        modified = datetime.fromisoformat(record.get("modified_at") or stamp)
    except (TypeError, ValueError):
        return False
    if modified.tzinfo is None:
        modified = modified.replace(tzinfo=UTC)
    return (clock - modified).total_seconds() < retention_days * 86400


def distinctions(previous, edited):
    """Keep changed human lines without reintroducing unchanged stale provider text."""
    original = previous.splitlines()
    current = edited.splitlines()
    comparison = SequenceMatcher(a=original, b=current, autojunk=False)
    return "\n".join(
        line
        for tag, _, _, start, end in comparison.get_opcodes()
        if tag in ("replace", "insert")
        for line in current[start:end]
    ).strip()


class Vault:
    def __init__(self, root, adapters=None):
        self.root = Path(root)
        for folder in FOLDERS:
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        self.adapters = (
            list(adapters)
            if adapters is not None
            else [SimulatedConnector(name) for name in SOURCE_NAMES]
        )

    def prepare(self, db):
        for schema in SCHEMAS:
            db.execute(schema)

    def _target(self, path):
        target = self.root / path
        try:
            contained = target.resolve().is_relative_to(self.root.resolve())
        except RuntimeError:
            contained = False
        if not contained:
            raise ValueError("Vault note paths must stay within the vault.")
        return target

    def _read(self, path):
        try:
            return self._target(path).read_text(encoding="utf-8")
        except (OSError, ValueError, UnicodeError, RuntimeError):
            return None

    def project(self, db, path, content):
        target = self._target(path)
        prior = db.execute(
            "select hash from projection where path=?", (path,)
        ).fetchone()
        new_hash = digest(content)
        actual = self._read(path)
        if actual is None and target.exists():
            # Existing nontext content receives the same protection as an edited note.
            write_file(self._target(Path("_system/source-copies") / path), content)
            return
        if actual is not None:
            actual_hash = digest(actual)
            if actual_hash != new_hash and (not prior or actual_hash != prior[0]):
                write_file(self._target(Path("_system/source-copies") / path), content)
                return
        if actual != content:
            write_file(target, content)
        db.execute("insert or replace into projection values (?,?)", (path, new_hash))
        db.execute(
            "insert or replace into vault_projection values (?,?)", (path, content)
        )

    def seed(self, db, remote, online):
        """Populate new local fixtures during migration, preserving staged offline changes."""
        initialized = db.execute(
            "select 1 from vault_flags where key='seeded'"
        ).fetchone()
        if not initialized:
            return self.sync(db, remote if online else dict.fromkeys(CASES, 0))
        return self.sync(db, remote) if online else 0

    def _raw_rows(self, db):
        return [
            (json.loads(data), path)
            for data, path in db.execute("select data,path from records order by id")
        ]

    def accounts(self, db, *, resolved=True):
        accounts = {
            key: {
                **case,
                "contacts": [{"person": case["person"], "email": case["email"]}],
            }
            for key, case in CASES.items()
        }
        accounts.update(
            (key, json.loads(data))
            for key, data in db.execute("select identity,data from vault_accounts")
        )
        merges = dict(
            tuple(row)
            for row in db.execute("select duplicate,survivor from vault_merges")
        )
        if resolved and merges:
            for account, case in accounts.items():
                candidates = {}
                for contact in case["contacts"]:
                    record = dict(contact, account=account, org=case["org"])
                    key = next(
                        identity
                        for kind, identity, *_ in self._identities(record, {}, accounts)
                        if kind == "person"
                    )
                    survivor = key
                    while survivor in merges:
                        survivor = merges[survivor]
                    if survivor not in candidates or survivor == key:
                        candidates[survivor] = contact
                case["contacts"] = list(candidates.values())
                if case["contacts"] and not any(
                    contact["email"] == case["email"]
                    and contact["person"] == case["person"]
                    for contact in case["contacts"]
                ):
                    case.update(case["contacts"][0])
        return accounts

    def _save_account(self, db, record):
        account = note_account(record)
        if not account or account == "all":
            return
        case = CASES.get(account)
        prior = db.execute(
            "select data from vault_accounts where identity=?", (account,)
        ).fetchone()
        case = (
            json.loads(prior[0])
            if prior
            else (
                dict(
                    case, contacts=[{"person": case["person"], "email": case["email"]}]
                )
                if case
                else {}
            )
        )
        person = record.get("person", "")
        email = record.get("email", "")
        contacts = list(case.get("contacts", ()))
        default_person, default_email = case.get("person", ""), case.get("email", "")
        if person:
            matching = next(
                (
                    index
                    for index, existing in enumerate(contacts)
                    if (email and existing["email"] == email)
                    or (
                        (not email or not existing["email"])
                        and normalized(existing["person"]) == normalized(person)
                    )
                ),
                None,
            )
            if matching is None:
                contacts.append({"person": person, "email": email})
            elif email and not contacts[matching]["email"]:
                contacts[matching] = {**contacts[matching], "email": email}
            if not (default_person or default_email):
                default_person, default_email = person, email
            elif not default_email and normalized(default_person) == normalized(person):
                default_email = email
        elif email and not (default_person or default_email):
            default_email = email
        metadata = {
            **case,
            "org": case.get("org") or record.get("org", ""),
            "person": default_person,
            "email": default_email,
            "deal": case.get("deal") or record.get("deal", ""),
            "topic": case.get("topic") or record.get("deal") or record.get("org", ""),
            "contacts": contacts,
        }
        if metadata != case:
            db.execute(
                "insert or replace into vault_accounts values (?,?)",
                (account, json.dumps(metadata)),
            )

    def stage_record(self, db, remote, fields):
        """Stage fictional provider content without adding it to the local index."""
        record = {}
        for key, limit in {
            "source": 60,
            "org": 160,
            "person": 160,
            "email": 254,
            "deal": 160,
            "title": 240,
            "body": 24000,
            "source_id": 200,
        }.items():
            value = fields.get(key, "")
            if not isinstance(value, str) or len(value.strip()) > limit:
                raise ValueError(
                    f"Enter a valid {key.replace('_', ' ')} (up to {limit} characters)."
                )
            record[key] = value.strip()
            if key != "body" and any(ord(character) < 32 for character in record[key]):
                raise ValueError(f"Enter a single-line {key.replace('_', ' ')}.")
        source = record["source"]
        if source not in {connector.name for connector in self.adapters}:
            raise ValueError("Choose a simulated source.")
        account = organization_id(record["org"])
        if not account or not record["title"] or not record["body"]:
            raise ValueError("Enter an organization, a note title, and note content.")
        record["email"] = record["email"].casefold()
        if record["email"] and not re.fullmatch(
            r"[^\s@]+@[^\s@]+\.[^\s@]+", record["email"]
        ):
            raise ValueError("Enter an email address or leave it blank.")
        provider_id = record["source_id"] or uuid4().hex
        identity = f"import-{digest(source + chr(0) + provider_id)[:22]}"
        pending = remote.setdefault("_records", {})
        previous = pending.get(identity)
        if previous is None:
            row = db.execute(
                "select data from records where id=?", (identity,)
            ).fetchone()
            previous = json.loads(row[0]) if row else None
        if previous and previous["account"] != account:
            raise ValueError(
                "That source record ID already belongs to another account."
            )
        record.update(
            id=identity,
            source_id=provider_id,
            account=account,
            url="mock://record/" + quote(provider_id, safe=""),
            folder=SOURCE_FOLDERS.get(source, "docs"),
            version=previous["version"] + 1 if previous else 1,
        )
        if previous and all(
            value == previous.get(key)
            for key, value in record.items()
            if key != "version"
        ):
            return previous
        record.update(
            modified_at=datetime.now(UTC).isoformat(), modification_observed=True
        )
        pending[identity] = record
        return record

    def policy(self, db):
        row = db.execute("select data from vault_policy where singleton=1").fetchone()
        return (
            json.loads(row[0])
            if row
            else {
                "enabled_sources": [adapter.name for adapter in self.adapters],
                "retention_days": None,
            }
        )

    def configure_policy(self, db, enabled_sources, retention_days):
        permitted = {adapter.name for adapter in self.adapters}
        if not isinstance(enabled_sources, list) or any(
            not isinstance(source, str) or source not in permitted
            for source in enabled_sources
        ):
            raise ValueError("Choose from the sources listed in the workspace.")
        if retention_days is not None and (
            type(retention_days) is not int or retention_days < 1
        ):
            raise ValueError(
                "Enter a positive retention window in days, or leave it unlimited."
            )
        previous = self.policy(db)
        policy = {
            "enabled_sources": [
                adapter.name
                for adapter in self.adapters
                if adapter.name in enabled_sources
            ],
            "retention_days": retention_days,
        }
        if policy == previous:
            return
        db.execute(
            "insert or replace into vault_policy values (1,?)", (json.dumps(policy),)
        )
        prior = previous["retention_days"]
        if prior is not None and (retention_days is None or retention_days > prior):
            # Re-enumerate previously filtered records at the next online sync.
            db.execute("delete from vault_sync")
        write_file(
            self._target("_system/sync-policy.json"),
            json.dumps(policy, indent=2) + "\n",
        )
        self._purge_expired(db, retention_days)
        self._project_entities(db, now())

    def _active_rows(self, db):
        enabled = set(self.policy(db)["enabled_sources"])
        return [
            (row, path) for row, path in self._raw_rows(db) if row["source"] in enabled
        ]

    def _deactivate_note(self, db, path):
        current = self._read(path)
        prior = db.execute(
            "select hash from projection where path=?", (path,)
        ).fetchone()
        if current is not None and prior and digest(current) == prior[0]:
            self._target(path).unlink(missing_ok=True)
            db.execute("delete from projection where path=?", (path,))
            db.execute("delete from vault_projection where path=?", (path,))
        self._target(Path("_system/source-copies") / path).unlink(missing_ok=True)

    def _purge_expired(self, db, retention_days):
        if retention_days is None:
            return False
        stamps = dict(
            tuple(row)
            for row in db.execute("select identity,stamp from vault_raw_notes")
        )
        clock = datetime.now(UTC)
        changed = False
        for record, path in self._raw_rows(db):
            stamp = stamps.get(record["id"], clock.isoformat())
            if in_retention(record, stamp, retention_days, clock):
                continue
            self._deactivate_note(db, path)
            db.execute("delete from records where id=?", (record["id"],))
            db.execute("delete from vault_raw_notes where identity=?", (record["id"],))
            db.execute("delete from vault_index where identity=?", (record["id"],))
            changed = True
        return changed

    def _cursors(self, db):
        stored = {
            name: (json.loads(cursor), stamp)
            for name, cursor, stamp in db.execute(
                "select source,cursor,stamp from vault_sync"
            )
        }
        legacy = self._raw_rows(db)
        return {
            adapter.name: stored.get(adapter.name)
            or (
                {
                    r["id"]: r["version"]
                    for r, _ in legacy
                    if r["source"] == adapter.name
                },
                None,
            )
            for adapter in self.adapters
        }

    def sync(self, db, remote):
        self.prepare(db)
        cursors = self._cursors(db)
        initialized = db.execute(
            "select 1 from vault_flags where key='seeded'"
        ).fetchone()
        clock = datetime.now(UTC)
        stamp = clock.isoformat(timespec="seconds")
        policy = self.policy(db)
        count = 0
        dirty = False
        observed_changes = []
        if not initialized:
            for record, path in self._raw_rows(db):
                prior = db.execute(
                    "select hash from projection where path=?", (path,)
                ).fetchone()
                actual = self._read(path)
                if prior and actual is not None:
                    base = (
                        actual
                        if digest(actual) == prior[0]
                        else f"# {record['title']}\n\n{record['body']}\n"
                    )
                    db.execute(
                        "insert or ignore into vault_projection values (?,?)",
                        (path, base),
                    )
        for adapter in self.adapters:
            if adapter.name not in policy["enabled_sources"]:
                continue
            cursor, last_sync = cursors[adapter.name]
            pulled = adapter.pull(remote, cursor)
            if not last_sync or pulled.cursor != cursor:
                db.execute(
                    "insert or replace into vault_sync values (?,?,?)",
                    (adapter.name, json.dumps(pulled.cursor, sort_keys=True), stamp),
                )
                dirty = True
            for record in pulled.changes:
                if is_noise(record) or not in_retention(
                    record, stamp, policy["retention_days"], clock
                ):
                    continue
                folder, identity = record["folder"], record["id"]
                if folder not in ROUTABLE_FOLDERS or not re.fullmatch(
                    r"[A-Za-z0-9][A-Za-z0-9_-]*", identity
                ):
                    raise ValueError(
                        "A connector returned an invalid vault record path."
                    )
                path = f"{folder}/{identity}.md"
                db.execute(
                    "insert or replace into records values (?,?,?,?)",
                    (identity, record["version"], path, json.dumps(record)),
                )
                self._save_account(db, record)
                if record.get("modification_observed") is True:
                    observed_changes.append(record)
                count += 1
        # Remove stale pre-filtered demo mail from the index without discarding a human edit.
        for record, path in self._raw_rows(db):
            if is_noise(record):
                old = self._read(path)
                prior = db.execute(
                    "select hash from projection where path=?", (path,)
                ).fetchone()
                if old is not None and prior and digest(old) == prior[0]:
                    destination = self._target(Path("_system/filtered") / path)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    self._target(path).replace(destination)
                db.execute("delete from records where id=?", (record["id"],))
                dirty = True
        expired = self._purge_expired(db, policy["retention_days"])
        if dirty or count or expired:
            self._project_entities(db, stamp)
            self._sample_freshness(db, observed_changes)
            stored = {
                name: json.loads(cursor)
                for name, cursor in db.execute(
                    "select source,cursor from vault_sync order by source"
                )
            }
            write_file(
                self._target("_system/cursors.json"),
                json.dumps(stored, indent=2) + "\n",
            )
        if not initialized:
            db.execute("insert into vault_flags values ('seeded')")
        return count

    def _sample_freshness(self, db, records):
        indexed_at = datetime.now(UTC)
        for record in records:
            try:
                parsed = datetime.fromisoformat(record["modified_at"])
                if parsed.tzinfo is None:
                    continue
                modified_at = parsed.astimezone(UTC)
                seconds = (indexed_at - modified_at).total_seconds()
            except (KeyError, TypeError, ValueError):
                continue
            if seconds < 0:
                continue
            db.execute(
                """insert into vault_freshness values (?,?,?,?,?)
                on conflict(source) do update set
                    modified_at=excluded.modified_at, indexed_at=excluded.indexed_at,
                    record_id=excluded.record_id, seconds=excluded.seconds
                where excluded.modified_at >= vault_freshness.modified_at""",
                (
                    record["source"],
                    modified_at.isoformat(),
                    indexed_at.isoformat(),
                    record["id"],
                    seconds,
                ),
            )

    def sources(self, db):
        enabled = set(self.policy(db)["enabled_sources"])
        totals = {}
        samples = {
            provider: (seconds, indexed_at)
            for provider, seconds, indexed_at in db.execute(
                "select source,seconds,indexed_at from vault_freshness"
            )
        }
        for record, _ in self._active_rows(db):
            totals[record["source"]] = totals.get(record["source"], 0) + 1
        return [
            {
                "name": name,
                "cursor": cursor,
                "count": totals.get(name, 0),
                "last_sync": last_sync,
                "status": "simulated" if name in enabled else "paused",
                "freshness_seconds": samples.get(name, (None, None))[0],
                "freshness_measured_at": samples.get(name, (None, None))[1],
            }
            for name, (cursor, last_sync) in self._cursors(db).items()
        ]

    def _identities(self, record, merges, accounts):
        account = note_account(record)
        case = accounts.get(account, {})
        org = record.get("org", "")
        person = record.get("person", "")
        deal = record.get("deal") or case.get("deal", "")
        email = record.get("email", "").casefold().strip()
        same_person = bool(case) and (
            email == case["email"]
            if email
            else normalized(person) == normalized(case["person"])
        )
        account_id = record.get("org_id") or account
        canonical_deal_id = f"{account}-deal"
        deal_id = record.get("deal_id") or (
            canonical_deal_id
            if case and normalized(deal) == normalized(case["deal"])
            else normalized(org + " " + deal)
        )
        for kind, label, key, canonical in (
            (
                "org",
                org,
                account_id or normalized(org),
                case.get("org") if account_id == account else None,
            ),
            (
                "person",
                person,
                email or normalized(person),
                case.get("person") if same_person else None,
            ),
            (
                "deal",
                deal,
                deal_id,
                case.get("deal") if deal_id == canonical_deal_id else None,
            ),
        ):
            if not label:
                continue
            if canonical and account is not None:
                identity = f"{account}-{ENTITY_FOLDERS[kind]}"
                if kind == "deal":
                    identity += "-entity"
            else:
                identity = f"{kind}-{digest(kind + ':' + key)[:14]}"
            original = identity
            while identity in merges:
                identity = merges[identity]
            yield kind, identity, canonical or label, label, original != identity

    def _project_entities(self, db, stamp):
        raw = self._active_rows(db)
        enabled = set(self.policy(db)["enabled_sources"])
        for record, path in self._raw_rows(db):
            if record["source"] not in enabled:
                self._deactivate_note(db, path)
        merge_map = dict(
            tuple(row)
            for row in db.execute("select duplicate,survivor from vault_merges")
        )
        previous = {row["id"]: row for row in self.entities(db)}
        accounts = self.accounts(db, resolved=False)
        groups = {}
        record_links = {}
        for record, path in raw:
            related = []
            for kind, identity, title, alias, redirected in self._identities(
                record, merge_map, accounts
            ):
                group = groups.setdefault(
                    identity,
                    {
                        "id": identity,
                        "kind": kind,
                        "title": title,
                        "folder": ENTITY_FOLDERS[kind],
                        "account": note_account(record),
                        "records": [],
                        "aliases": set(),
                    },
                )
                if not redirected:
                    group["title"] = previous.get(identity, group)["title"]
                group["aliases"].add(alias)
                group["records"].append((record, path))
                related.append(identity)
            record_links[record["id"]] = related

        entities = {}
        for identity, group in groups.items():
            title = group["title"]
            folder = group["folder"]
            subpath = note_name(title)
            if identity.startswith(group["kind"] + "-"):
                subpath += " " + identity.rsplit("-", 1)[-1][:6]
            path = f"{folder}/{subpath}.md"
            account = group["account"]
            case = accounts.get(account, {})
            canonical_sources = sorted(
                group["records"],
                key=lambda item: (
                    item[0]["id"] not in FIXTURE_IDS,
                    -item[0]["version"],
                    item[0]["id"],
                ),
            )
            brief = []
            for record, source_path in canonical_sources[:5]:
                sentence = " ".join(record["body"].split())
                sentence = re.split(r"(?<=[.!?])\s+", sentence, maxsplit=1)[0][:240]
                brief.append(f"- {sentence} {wiki(source_path)}")
            summary = "\n".join(brief)
            related = sorted(
                {wiki(source_path) for _, source_path in canonical_sources}
            )
            old = previous.get(identity, {})
            old_stamp = old.get("last_synced")
            row = {
                "id": identity,
                "kind": group["kind"],
                "folder": folder,
                "title": title,
                "account": account,
                "source": "Local entity index",
                "authority": "derived",
                "note_path": path,
                "body": summary,
                "org": case.get("org", group["records"][0][0].get("org", "")),
                "person": title
                if group["kind"] == "person"
                else case.get("person", ""),
                "email": case.get("email", ""),
                "links": related,
                "aliases": sorted(group["aliases"] - {title}),
                "record_count": len(canonical_sources),
                "url": "local://entity/" + identity,
                "version": 1,
            }
            if old:
                revised = dict(old, last_synced=None, version=1) != dict(
                    row, last_synced=None
                )
                row["version"] = old["version"] + int(revised)
                row["last_synced"] = stamp if revised else old_stamp
            else:
                row["last_synced"] = stamp
            entities[identity] = row
            metadata = frontmatter(
                source=row["source"],
                source_id=identity,
                url=row["url"],
                last_synced=row["last_synced"],
                links=related,
                aliases=row["aliases"],
                account=account,
            )
            self.project(db, path, f"{metadata}# {title}\n\n{summary}\n")
            db.execute(
                "insert or replace into vault_entities values (?,?)",
                (identity, json.dumps(row)),
            )

        for identity in previous.keys() - entities.keys():
            old = previous[identity]
            replacement = entities.get(merge_map.get(identity))
            if replacement:
                link = wiki(replacement["note_path"])
                meta = frontmatter(
                    source="Local entity index",
                    source_id=identity,
                    url=old["url"],
                    last_synced=stamp,
                    links=[link],
                    account=old["account"],
                )
                self.project(
                    db,
                    old["note_path"],
                    f"{meta}# {old['title']}\n\nMerged into {link}.\n",
                )
            else:
                self._deactivate_note(db, old["note_path"])
            db.execute("delete from vault_entities where identity=?", (identity,))
            db.execute("delete from vault_index where identity=?", (identity,))
        for record, path in raw:
            previous_source = db.execute(
                "select version,stamp from vault_raw_notes where identity=?",
                (record["id"],),
            ).fetchone()
            last_synced = (
                previous_source[1]
                if previous_source and previous_source[0] == record["version"]
                else stamp
            )
            metadata = frontmatter(
                source=record["source"],
                source_id=record.get("source_id", record["id"]),
                url=record.get("url", "mock://record/" + record["id"]),
                last_synced=last_synced,
                links=sorted(
                    {
                        wiki(entities[link]["note_path"])
                        for link in record_links[record["id"]]
                    }
                ),
                account=note_account(record),
                version=record["version"],
            )
            markdown = f"{metadata}# {record['title']}\n\n{record['body']}\n"
            db.execute(
                "insert or replace into vault_raw_notes values (?,?,?,?)",
                (record["id"], record["version"], last_synced, markdown),
            )
            self.project(db, path, markdown)

    def entities(self, db, account=None):
        return [
            row
            for (data,) in db.execute(
                "select data from vault_entities order by identity"
            )
            if (row := json.loads(data))["account"] in (account, "all")
            or account is None
        ]

    def merge(self, db, kind, primary, duplicate):
        """Record an auditable alias merge and update the generated graph."""
        entities = {row["id"]: row for row in self.entities(db)}
        if (
            primary == duplicate
            or primary not in entities
            or duplicate not in entities
            or any(
                entities[identity]["kind"] != kind for identity in (primary, duplicate)
            )
        ):
            raise ValueError("Choose two distinct entries of the same entity type.")
        first, second = entities[primary], entities[duplicate]
        if (
            first["account"]
            and second["account"]
            and first["account"] != second["account"]
        ):
            raise ValueError("Review entity merges within one account.")
        db.execute("insert into vault_merges values (?,?)", (duplicate, primary))
        self._project_entities(db, now())

    def _human_edit(self, raw, path, projected):
        current = self._read(path)
        if current is None or (projected and digest(current) == projected[0]):
            return None
        attrs, title, new = split_note(current)
        original_meta, original_title, original = split_note(
            projected[1]
            if projected and projected[1]
            else f"# {raw['title']}\n\n{raw['body']}"
        )
        modified = distinctions(original, new)
        metadata_changed = note_links(attrs, new) != note_links(original_meta, original)
        title_changed = bool(title) and title != original_title
        if not modified and not metadata_changed and not title_changed:
            return None
        return dict(
            raw,
            id=f"annotation:{raw['id']}",
            note_path=path,
            authority="human",
            source="Local annotation",
            url="local://vault/" + path,
            version=raw["version"],
            title=f"Note on {title or raw['title']}",
            body=modified,
            links=[wiki(path), *note_links(attrs, new)],
        )

    def _local_rows(self, projected, managed, accounts):
        for folder in FOLDERS[:-1]:
            for file in sorted((self.root / folder).rglob("*.md")):
                path = file.relative_to(self.root).as_posix()
                if path in managed:
                    continue
                content = self._read(path)
                if not content:
                    continue
                attrs, title, body = split_note(content)
                original = projected.get(path)
                generated = folder in ("sessions", "outputs")
                if original and not generated:
                    if digest(content) == original[0]:
                        continue
                    if original[1]:
                        _, _, previous = split_note(original[1])
                        body = distinctions(previous, body)
                identity = f"local:{path}"
                links = note_links(attrs, body)
                info = {
                    name: attrs.get(name, "")
                    for name in ("account", "org", "person", "email")
                }
                account = note_account(info)
                if not account and isinstance(info["account"], str):
                    candidate = organization_id(info["account"])
                    account = candidate if candidate in accounts else None
                if not account and not generated:
                    # Authored Markdown can be scoped by an unambiguous wikilink.
                    scoped = [
                        key
                        for key, case in accounts.items()
                        if any(
                            normalized(label)
                            == normalized(
                                link.split("|", 1)[0].split("/")[-1].strip("[]")
                            )
                            for label in (case["org"], case["person"], case["deal"])
                            for link in links
                        )
                    ]
                    account = scoped[0] if len(scoped) == 1 else None
                case = accounts.get(account, {})
                if not body:
                    continue
                yield {
                    "id": identity,
                    "folder": folder,
                    "title": title or file.stem,
                    "body": body,
                    "source": "Fieldwork" if generated else "Local note",
                    "authority": "generated" if folder == "outputs" else "human",
                    "account": account,
                    "note_path": path,
                    "links": links,
                    "version": 1,
                    "note_kind": attrs.get("note_kind", ""),
                    "approval": attrs.get("approval", ""),
                    "url": "local://vault/" + path,
                    "org": case.get("org", ""),
                    "person": case.get("person", ""),
                    "email": case.get("email", ""),
                }

    def evidence(self, db, account=None):
        if self._purge_expired(db, self.policy(db)["retention_days"]):
            self._project_entities(db, now())
        projected = {
            path: (content_hash, base)
            for path, content_hash, base in db.execute(
                "select projection.path,hash,base from projection "
                "left join vault_projection on projection.path=vault_projection.path"
            )
        }
        raw = []
        raw_metadata = dict(
            tuple(row)
            for row in db.execute("select identity,markdown from vault_raw_notes")
        )
        for record, path in self._active_rows(db):
            metadata = split_note(raw_metadata.get(record["id"], ""))[0]
            raw.append(
                dict(
                    record,
                    authority="provider",
                    note_path=path,
                    url=metadata.get("url", "mock://record/" + record["id"]),
                    account=note_account(record),
                    links=note_links(metadata, record["body"]),
                    last_synced=metadata.get("last_synced"),
                )
            )
        rows = [*raw, *self.entities(db)]
        managed = {row["note_path"] for row in rows}
        annotations = [
            self._human_edit(row, row["note_path"], projected.get(row["note_path"]))
            for row in rows
        ]
        rows.extend(row for row in annotations if row)
        rows.extend(self._local_rows(projected, managed, self.accounts(db)))
        return [
            row for row in rows if row["account"] in (account, "all") or account is None
        ]

    def fixture_records(self, db):
        """Preserve shipped replay input, flagging edits through the old body field."""
        records = []
        for record, path in self._active_rows(db):
            if record["id"] not in FIXTURE_IDS:
                continue
            record.pop("modified_at", None)
            record.pop("modification_observed", None)
            prior = db.execute(
                "select hash from projection where path=?", (path,)
            ).fetchone()
            actual = self._read(path)
            if not prior or actual is None or digest(actual) != prior[0]:
                record["body"] = (
                    actual if actual is not None else "[Vault note is missing]"
                )
            records.append(record)
        return records

    def records(self, db):
        return self.fixture_records(db)

    def search(self, db, query, account=None, limit=8, purpose=None):
        if account is not None and account not in self.accounts(db):
            raise ValueError("Choose a known account.")
        if not isinstance(query, str) or len(query) > 8000:
            raise ValueError("Enter a search of up to 8,000 characters.")
        if type(limit) is not int or not 1 <= limit <= 30:
            raise ValueError("Choose between 1 and 30 search results.")
        rows = self.evidence(db, account)
        if purpose in ("draft", "prep"):
            rows = [
                row
                for row in rows
                if (row["folder"] != "sessions" or row.get("note_kind") == "decision")
                and (
                    row["folder"] != "outputs"
                    or (purpose == "draft" and row.get("approval") == "approved")
                )
            ]
        return search(db, rows, query, limit)
