"""Project source records, canonical entities, and human work into a Markdown vault."""

import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from uuid import uuid4

from scenarios import CASES
from vault_index import SCHEMA as INDEX_SCHEMA
from vault_index import LocalEmbeddings, prepare_full_text, remove_index, search
from vault_sources import (
    FIXTURE_IDS,
    SHARING_FIELDS,
    SOURCE_NAMES,
    RetryablePull,
    SimulatedConnector,
    is_noise,
    mail_relevance,
    sharing_fields,
)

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
    """create table if not exists vault_source_errors(
        source text primary key, detail text not null
    )""",
    """create table if not exists vault_source_retry(
        source text primary key, failures integer not null, retry_at real not null,
        context text not null default ''
    )""",
    """create table if not exists vault_record_accounts(
        identity text primary key, account text, org text
    )""",
    """create table if not exists vault_record_scope(
        identity text not null, account text not null, primary key(identity, account)
    )""",
    """create table if not exists vault_record_revisions(
        identity text primary key, revision integer not null
    )""",
    """create table if not exists vault_manual_accounts(
        identity text primary key, title text not null
    )""",
    """create table if not exists vault_account_merges(
        duplicate text primary key, survivor text not null
    )""",
    """create table if not exists vault_applied_pulls(
        source text primary key, generation integer not null
    )""",
    """create table if not exists vault_source_scopes(
        source text primary key, connection_id text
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
PUBLIC_MAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "icloud.com",
        "me.com",
        "yahoo.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
    }
)


@dataclass(frozen=True)
class SyncPlan:
    policy: dict
    pulls: tuple
    online: bool = True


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
            active_list = None
            for line in text[4:split_at].splitlines():
                if active_list and re.match(r"^\s*-\s+", line):
                    attrs[active_list].append(frontmatter_value(line.strip()[2:]))
                    continue
                key, colon, value = line.partition(":")
                if colon and key.strip():
                    value = value.strip()
                    active_list = key.strip() if not value else None
                    attrs[key.strip()] = frontmatter_value(value) if value else []
            text = text[split_at + 5 :]
    text = text.strip()
    if text.startswith("# "):
        first, _, body = text.partition("\n")
        return attrs, first[2:], body.strip()
    return attrs, "", text


def frontmatter_value(value):
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        scalar = value.partition(" #")[0].strip()
        if scalar.startswith("[") and scalar.endswith("]"):
            return [
                item.strip().strip("\"'")
                for item in scalar[1:-1].split(",")
                if item.strip()
            ]
        return scalar.strip("\"'")


def normalized(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def organization_id(org, domain="", *, fixtures=True):
    name = normalized(org)
    if not name:
        return None
    if fixtures:
        for account, case in CASES.items():
            if name == normalized(case["org"]):
                return account
    slug = (
        re.sub(r"[^a-z0-9]+", "-", domain or name).strip("-")[:32].rstrip("-")
        or "account"
    )
    return f"org-{slug}-{digest(domain or name)[:10]}"


def email_domain(email):
    _, separator, domain = email.casefold().strip().rpartition("@")
    if separator and "." in domain and domain not in PUBLIC_MAIL_DOMAINS:
        return domain
    return ""


def contacts_of(record):
    listed = record.get("participants") or []
    if not isinstance(listed, list):
        listed = []
    people = ([record] if record.get("person") or record.get("email") else []) + listed
    seen = set()
    for person in people:
        if not isinstance(person, dict) or person.get("internal"):
            continue
        name = person.get("person") or person.get("name") or ""
        email = person.get("email") or ""
        if not isinstance(name, str) or not isinstance(email, str):
            continue
        email = email.casefold().strip()
        org = person.get("org") or ""
        domain = person.get("domain") or ""
        handle = email or normalized(name)
        if handle and handle not in seen:
            seen.add(handle)
            yield {
                "person": name.strip() or email,
                "email": email,
                "org": org if isinstance(org, str) else "",
                "domain": domain if isinstance(domain, str) else "",
            }


def survivor(identity, merges):
    while identity in merges:
        identity = merges[identity]
    return identity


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
    if "_resolved_account" in record:
        return record["_resolved_account"]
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


def older_than(record, previous):
    try:
        current = datetime.fromisoformat(record.get("modified_at") or "")
        saved = datetime.fromisoformat(previous.get("modified_at") or "")
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        if saved.tzinfo is None:
            saved = saved.replace(tzinfo=UTC)
        return current < saved
    except ValueError:
        return False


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


def summary_order(item):
    record, _ = item
    if not record["id"].startswith("src-"):
        return (record["id"] not in FIXTURE_IDS, 0, -record["version"], record["id"])
    modified = record.get("modified_at")
    try:
        parsed = datetime.fromisoformat(modified) if modified else None
        if parsed is not None and parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        recent = -parsed.timestamp() if parsed else 0
    except ValueError:
        recent = 0
    primary = record["source"] in {
        "HubSpot",
        "Gmail",
        "Meeting transcripts",
        "Google Calendar",
    }
    return (not primary, recent, -record["version"], record["id"])


class Vault:
    def __init__(self, root, adapters=None, *, include_fixtures=None, embeddings=None):
        self.root = Path(root)
        for folder in FOLDERS:
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        if adapters is None:
            self.adapters = [SimulatedConnector(name) for name in SOURCE_NAMES]
        elif isinstance(adapters, dict):
            self.adapters = list(adapters.values())
        else:
            self.adapters = list(adapters)
        self.include_fixtures = (
            any(isinstance(adapter, SimulatedConnector) for adapter in self.adapters)
            if include_fixtures is None
            else include_fixtures
        )
        self.embeddings = embeddings
        if self.embeddings is None and not self.include_fixtures:
            self.embeddings = LocalEmbeddings()

    def prepare(self, db):
        for schema in SCHEMAS:
            db.execute(schema)
        if not any(
            column[1] == "context"
            for column in db.execute("pragma table_info(vault_source_retry)")
        ):
            db.execute(
                "alter table vault_source_retry add context text not null default ''"
            )
        prepare_full_text(db)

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
            return self.sync(
                db, remote if online else dict.fromkeys(CASES, 0), online=online
            )
        if online or any(
            getattr(adapter, "offline", False) for adapter in self.adapters
        ):
            return self.sync(db, remote, online=online)
        return 0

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
            if self.include_fixtures
        }
        accounts.update(
            (
                identity,
                {
                    "org": title,
                    "person": "",
                    "email": "",
                    "deal": "",
                    "topic": title,
                    "contacts": [],
                },
            )
            for identity, title in db.execute(
                "select identity,title from vault_manual_accounts"
            )
        )
        accounts.update(
            (key, json.loads(data))
            for key, data in db.execute("select identity,data from vault_accounts")
        )
        merges = dict(
            tuple(row)
            for row in db.execute("select duplicate,survivor from vault_merges")
        )
        account_merges = dict(
            db.execute("select duplicate,survivor from vault_account_merges")
        )
        if resolved:
            for duplicate in account_merges:
                accounts.pop(duplicate, None)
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
                    canonical = survivor(key, merges)
                    if canonical not in candidates or canonical == key:
                        candidates[canonical] = contact
                case["contacts"] = list(candidates.values())
                if case["contacts"] and not any(
                    contact["email"] == case["email"]
                    and contact["person"] == case["person"]
                    for contact in case["contacts"]
                ):
                    case.update(case["contacts"][0])
        return accounts

    def ensure_account(self, db, label):
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 160:
            raise ValueError("Enter an account name of up to 160 characters.")
        if any(ord(char) < 32 for char in label):
            raise ValueError("Enter a single-line account name.")
        label = label.strip()
        accounts = self.accounts(db)
        if label in accounts:
            return label
        matching = [
            key
            for key, case in accounts.items()
            if normalized(case["org"]) == normalized(label)
        ]
        if len(matching) > 1:
            raise ValueError("Choose the matching account from the list.")
        if matching:
            return matching[0]
        identity = organization_id(label, fixtures=self.include_fixtures)
        if identity is None:
            raise ValueError("Include a letter or number in the account name.")
        db.execute("insert into vault_manual_accounts values (?,?)", (identity, label))
        return identity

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
        if "_resolved_account" in record:
            metadata["live"] = True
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
            cursors = self._cursors(db)
            db.execute("delete from vault_sync")
            for adapter in self.adapters:
                replay = getattr(adapter, "replay_cursor", None)
                cursor, stamp = cursors[adapter.name]
                if callable(replay) and stamp:
                    db.execute(
                        "insert into vault_sync values (?,?,?)",
                        (
                            adapter.name,
                            json.dumps(replay(cursor), sort_keys=True),
                            stamp,
                        ),
                    )
        write_file(
            self._target("_system/sync-policy.json"),
            json.dumps(policy, indent=2) + "\n",
        )
        self._purge_expired(db, retention_days)
        self._project_entities(db, now())

    def _active_rows(self, db):
        enabled = set(self.policy(db)["enabled_sources"])
        scopes = self._source_scopes()
        return [
            (row, path)
            for row, path in self._raw_rows(db)
            if row["source"] in enabled
            and (self.include_fixtures or row["id"].startswith("src-"))
            and self._in_scope(row, scopes)
        ]

    def _source_scopes(self):
        return {
            adapter.name: adapter.epoch()
            for adapter in self.adapters
            if callable(getattr(adapter, "epoch", None))
        }

    @staticmethod
    def _in_scope(record, scopes):
        source = record["source"]
        return source not in scopes or bool(
            scopes[source] and record.get("source_connection_id") == scopes[source]
        )

    def _update_source_scopes(self, db, stamp):
        scopes = self._source_scopes()
        previous = dict(
            db.execute("select source,connection_id from vault_source_scopes")
        )
        if scopes == previous:
            return
        db.execute("delete from vault_source_scopes")
        db.executemany("insert into vault_source_scopes values (?,?)", scopes.items())
        for source, epoch in scopes.items():
            if previous.get(source) != epoch:
                db.execute("delete from vault_source_errors where source=?", (source,))
                db.execute("delete from vault_source_retry where source=?", (source,))
        for record, path in self._raw_rows(db):
            if not self._in_scope(record, scopes):
                remove_index(db, record["id"])
                remove_index(db, f"annotation:{record['id']}")
                self._deactivate_note(db, path)
        self._project_entities(db, stamp)

    def _resolved_records(self, db, records):
        """Link strong IDs first, then accept unambiguous names within an account."""
        domains = defaultdict(set)
        names = defaultdict(set)
        account_labels = {}
        email_accounts = defaultdict(set)
        account_merges = dict(
            db.execute("select duplicate,survivor from vault_account_merges")
        )
        existing = self.accounts(db, resolved=False)
        manual = dict(db.execute("select identity,title from vault_manual_accounts"))
        prior_names = {}
        for identity, case in existing.items():
            prior_names.setdefault(normalized(case["org"]), set()).add(identity)
            account_labels[identity] = case["org"]
        for record, _ in records:
            org = record.get("org", "")
            if not org or not record["id"].startswith("src-"):
                continue
            domain = record.get("domain", "").casefold().removeprefix("www.")
            domain = domain or email_domain(record.get("email", ""))
            if domain:
                names[normalized(org)].add(domain)
                domains[domain].add(org)

        def label_for(domain):
            choices = domains.get(domain)
            if not choices:
                return domain
            return min(choices, key=lambda title: (-len(title), title.casefold()))

        def explicit_account(record):
            org = record.get("org", "")
            domain = record.get("domain", "").casefold().removeprefix("www.")
            domain = domain or email_domain(record.get("email", ""))
            if not domain and org and len(names[normalized(org)]) == 1:
                domain = next(iter(names[normalized(org)]))
            if domain:
                org = label_for(domain) if domains.get(domain) or not org else org
            if org and not domain and len(names[normalized(org)]) > 1:
                # A name alone cannot choose between unrelated companies with that name.
                return None, org
            account = organization_id(org, domain, fixtures=False)
            labels = prior_names.get(normalized(org), set())
            if len(labels) == 1:
                (saved,) = labels
                if saved in manual or (
                    domain and saved == organization_id(org, fixtures=False)
                ):
                    account = saved
            account = survivor(account, account_merges)
            if account in existing and account in account_merges.values():
                org = existing[account]["org"]
            return account, org

        explicit = {}
        for record, _ in records:
            if not record["id"].startswith("src-"):
                continue
            if record.get("org") or record.get("domain"):
                account, org = explicit_account(record)
                if not account:
                    continue
                explicit[record["id"]] = (account, org)
                account_labels.setdefault(account, org)
                prior_names.setdefault(normalized(org), set()).add(account)
                email = record.get("email", "").casefold()
                if email:
                    email_accounts[email].add(account)

        resolved = []
        for record, path in records:
            if not record["id"].startswith("src-"):
                resolved.append((record, path))
                continue
            people = list(contacts_of(record))
            candidates = {}
            affiliations = {}
            for contact in people:
                email = contact["email"]
                known = email_accounts.get(email, ())
                if len(known) == 1:
                    account = next(iter(known))
                    candidates[account] = account_labels[account]
                else:
                    account, org = explicit_account(contact)
                    if account:
                        candidates[account] = org
                if account:
                    affiliations[contact["email"] or contact["person"]] = account
            associations = dict(candidates)
            choice = explicit.get(record["id"])
            if not choice and len(candidates) == 1:
                choice = next(iter(candidates.items()))
            if not choice and not candidates and record["source"] == "Local folders":
                possible = set()
                title = " " + normalized(record["title"]) + " "
                body_refs = {
                    normalized(link.split("|", 1)[0].split("/")[-1])
                    for link in WIKILINK.findall(record["body"])
                }
                for name, identities in prior_names.items():
                    if name and (name in body_refs or f" {name} " in title):
                        possible.update(
                            survivor(key, account_merges) for key in identities
                        )
                if len(possible) == 1:
                    only = next(iter(possible))
                    choice = only, account_labels[only]
            account, org = choice or (None, record.get("org", ""))
            if account:
                associations[account] = org
            resolved.append(
                (
                    dict(
                        record,
                        _resolved_account=account,
                        _related_accounts=associations,
                        _affiliations=affiliations,
                        org=org,
                    ),
                    path,
                )
            )
        return resolved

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
            self._remove_record(db, record["id"], path)
            changed = True
        return changed

    def _cursors(self, db):
        stored = {
            name: (json.loads(cursor), stamp)
            for name, cursor, stamp in db.execute(
                "select source,cursor,stamp from vault_sync"
            )
        }
        legacy = (
            self._raw_rows(db)
            if any(
                adapter.name not in stored and getattr(adapter, "simulated", True)
                for adapter in self.adapters
            )
            else ()
        )
        return {
            adapter.name: stored.get(adapter.name)
            or (
                {
                    r["id"]: r["version"]
                    for r, _ in legacy
                    if r["source"] == adapter.name
                }
                if getattr(adapter, "simulated", True)
                else {},
                None,
            )
            for adapter in self.adapters
        }

    def _remove_record(self, db, identity, path):
        self._deactivate_note(db, path)
        db.execute("delete from records where id=?", (identity,))
        db.execute("delete from vault_raw_notes where identity=?", (identity,))
        db.execute("delete from vault_record_accounts where identity=?", (identity,))
        db.execute("delete from vault_record_scope where identity=?", (identity,))
        remove_index(db, identity)
        remove_index(db, f"annotation:{identity}")

    def clear_source_cache(self, db, source):
        removed = 0
        for row, path in self._raw_rows(db):
            if row["source"] == source:
                self._remove_record(db, row["id"], path)
                removed += 1
        db.execute("delete from vault_sync where source=?", (source,))
        db.execute("delete from vault_freshness where source=?", (source,))
        self._clear_sync_failure(db, source)
        self._project_entities(db, now())
        self._write_cursors(db)
        return removed

    def _record_change(self, db, adapter, incoming, stamp, policy, clock, epoch, moves):
        live = getattr(adapter, "simulated", True) is False
        record = dict(incoming)
        if live:
            provider_id = record.get("source_id")
            if (
                not isinstance(provider_id, str)
                or not provider_id
                or len(provider_id) > 2048
            ):
                raise ValueError("A connector returned an invalid provider ID.")
            connection_id = record.get("source_connection_id") or ""
            if not isinstance(connection_id, str):
                raise ValueError("A connector returned an invalid connection identity.")
            if (
                callable(getattr(adapter, "epoch", None))
                and not record.get("deleted")
                and (not epoch or connection_id != epoch)
            ):
                raise ValueError(
                    "A connector returned a record from another connection."
                )
            key = (
                (adapter.name, connection_id, provider_id)
                if connection_id
                else (adapter.name, provider_id)
            )
            identity = "src-" + digest("\0".join(key))[:24]
            record.update(id=identity, source=adapter.name)
        else:
            identity = record["id"]
        stored = db.execute(
            "select path,data from records where id=?", (identity,)
        ).fetchone()
        if record.get("deleted") is True:
            return 0, (identity, stored[0]) if stored else None, None
        self._validate_record(record)
        previous = json.loads(stored[1]) if stored else {}
        if live and epoch and older_than(record, previous):
            return 0, None, None
        if is_noise(record) or not in_retention(
            record, stamp, policy["retention_days"], clock
        ):
            return 0, (identity, stored[0]) if stored else None, None
        if live:
            version = previous.pop("version", 0)
            revision = db.execute(
                "select revision from vault_record_revisions where identity=?",
                (identity,),
            ).fetchone()
            if revision:
                version = max(version, revision[0])
            if record.get("modified_at") and not record.get("historical_snapshot"):
                record["modification_observed"] = True
            record["url"] = record.get("url") or "local://provider/" + identity
            if record["source"] == "Gmail":
                record["relevance"] = mail_relevance(record)
            if record == previous:
                return 0, None, None
            record["version"] = version + 1
            db.execute(
                "insert or replace into vault_record_revisions values (?,?)",
                (identity, version + 1),
            )
        path = f"{record['folder']}/{identity}.md"
        db.execute(
            "insert or replace into records values (?,?,?,?)",
            (identity, record["version"], path, json.dumps(record)),
        )
        if stored and stored[0] != path:
            moves.setdefault(identity, set()).add(stored[0])
        return 1, None, record if record.get("modification_observed") is True else None

    @staticmethod
    def _validate_record(record):
        if record["folder"] not in ROUTABLE_FOLDERS or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]*", record["id"]
        ):
            raise ValueError("A connector returned an invalid vault record path.")
        for field in ("source", "title", "body"):
            if not isinstance(record[field], str):
                raise TypeError(f"A connector returned an invalid {field}.")
        if not record["title"].strip():
            raise ValueError("A connector returned an empty title.")
        for field in (
            "org",
            "person",
            "email",
            "deal",
            "org_id",
            "deal_id",
            "domain",
            "url",
            "modified_at",
        ):
            if record.get(field) is None:
                record.pop(field, None)
            elif not isinstance(record[field], str):
                raise ValueError(f"A connector returned an invalid {field}.")
        if any(ord(char) < 32 for char in record["title"]):
            record["title"] = " ".join(record["title"].split())
        access = sharing_fields(record)
        for field in SHARING_FIELDS:
            record.pop(field, None)
        record.update(access)

    def plan_sync(self, db, online=True):
        self.prepare(db)
        self._update_source_scopes(db, now())
        cursors = self._cursors(db)
        policy = self.policy(db)
        generations = dict(
            db.execute("select source,generation from vault_applied_pulls")
        )
        scopes = self._source_scopes()
        waiting = dict(
            db.execute(
                "select source,context from vault_source_retry where retry_at > ?",
                (datetime.now(UTC).timestamp(),),
            )
        )
        for name, context in waiting.copy().items():
            adapter = next((item for item in self.adapters if item.name == name), None)
            if adapter is not None and self._retry_context(adapter) != context:
                self._clear_sync_failure(db, name)
                del waiting[name]
        pulls = tuple(
            (
                adapter,
                *cursors[adapter.name],
                generations.get(adapter.name, 0),
                scopes.get(adapter.name),
            )
            for adapter in self.adapters
            if adapter.name in policy["enabled_sources"]
            and adapter.name not in waiting
            and (
                online
                or getattr(adapter, "simulated", True)
                or self._offline_pending(adapter, cursors[adapter.name][0])
            )
        )
        return SyncPlan(policy, pulls, online)

    @staticmethod
    def _offline_pending(adapter, cursor):
        if not getattr(adapter, "offline", False):
            return False
        pending = getattr(adapter, "offline_pending", None)
        return pending(cursor) if callable(pending) else True

    def fetch_sync(self, plan, remote, *, on_progress=None):
        results = {}
        for adapter, cursor, _, _, _ in plan.pulls:
            name = adapter.name
            progress = None
            try:
                status = getattr(adapter, "status", None)
                offline_pull = getattr(adapter, "pull_offline", None)
                if (
                    not getattr(adapter, "simulated", True)
                    and callable(status)
                    and (
                        not getattr(adapter, "offline", False) or callable(offline_pull)
                    )
                    and status() != "connected"
                ):
                    results[name] = None
                    continue
                if on_progress and not getattr(adapter, "simulated", True):

                    def progress(source=name, **values):
                        on_progress(source, **values)

                    progress(phase="checking")
                tracked_pull = getattr(adapter, "pull_with_progress", None)
                if not plan.online and callable(offline_pull):
                    results[name] = (
                        offline_pull(cursor, progress=progress)
                        if progress and callable(tracked_pull)
                        else offline_pull(cursor)
                    )
                elif progress and callable(tracked_pull):
                    results[name] = tracked_pull(remote, cursor, progress)
                else:
                    results[name] = adapter.pull(remote, cursor)
            except Exception as exc:
                if getattr(adapter, "simulated", True):
                    raise
                # Provider and transport exceptions can contain credentials and URLs.
                classify = getattr(adapter, "failure", None)
                detail = "Sync failed. The previous cursor and cached notes were kept."
                results[name] = (
                    (classify(exc) or RetryablePull(detail))
                    if callable(classify)
                    else detail
                )
            finally:
                if progress:
                    progress(phase="saving")
        return results

    def sync(self, db, remote, *, online=True):
        plan = self.plan_sync(db, online)
        return self.apply_sync(db, plan, self.fetch_sync(plan, remote))

    @staticmethod
    def _retry_context(adapter):
        context = getattr(adapter, "retry_context", None)
        return context() if callable(context) else ""

    def _save_sync_failure(self, db, adapter, failure, clock):
        source = adapter.name
        context = self._retry_context(adapter)
        previous = db.execute(
            "select failures from vault_source_retry where source=? and context=?",
            (source, context),
        ).fetchone()
        failures = min((previous[0] if previous else 0) + 1, 7)
        delay = max(failure.delay, min(30 * 2 ** (failures - 1), 900))
        db.execute(
            "insert or replace into vault_source_retry values (?,?,?,?)",
            (source, failures, clock.timestamp() + delay, context),
        )
        Vault._save_sync_error(db, source, failure.detail)

    @staticmethod
    def _save_sync_error(db, source, detail):
        db.execute(
            "insert or replace into vault_source_errors values (?,?)",
            (source, detail),
        )

    @staticmethod
    def _clear_sync_failure(db, source):
        db.execute("delete from vault_source_errors where source=?", (source,))
        db.execute("delete from vault_source_retry where source=?", (source,))

    def apply_sync(self, db, plan, results):
        initialized = db.execute(
            "select 1 from vault_flags where key='seeded'"
        ).fetchone()
        clock = datetime.now(UTC)
        stamp = clock.isoformat(timespec="seconds")
        self._update_source_scopes(db, stamp)
        policy = self.policy(db)
        if plan.policy != policy:
            return 0
        saved = self._cursors(db)
        applied = dict(db.execute("select source,generation from vault_applied_pulls"))
        active_scopes = self._source_scopes()
        count = 0
        cursor_changed = False
        projection_needed = not initialized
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
        for adapter, cursor, last_sync, generation, epoch in plan.pulls:
            name = adapter.name
            live = getattr(adapter, "simulated", True) is False
            if (
                name not in results
                or applied.get(name, 0) != generation
                or saved[name] != (cursor, last_sync)
                or active_scopes.get(name) != epoch
            ):
                continue
            pulled = results[name]
            db.execute(
                "insert or replace into vault_applied_pulls values (?,?)",
                (name, generation + 1),
            )
            if pulled is None:
                self._clear_sync_failure(db, name)
                continue
            if isinstance(pulled, RetryablePull):
                self._save_sync_failure(db, adapter, pulled, clock)
                continue
            if isinstance(pulled, str):
                self._save_sync_error(db, name, pulled)
                continue
            db.execute("savepoint pull_source")
            try:
                synchronized = not last_sync or pulled.cursor != cursor
                if synchronized or (live and not pulled.retry):
                    db.execute(
                        "insert or replace into vault_sync values (?,?,?)",
                        (
                            adapter.name,
                            json.dumps(pulled.cursor, sort_keys=True),
                            stamp,
                        ),
                    )
                changed = 0
                removed = {}
                moves = {}
                observed = []
                for incoming in pulled.changes:
                    increment, deletion, sample = self._record_change(
                        db, adapter, incoming, stamp, policy, clock, epoch, moves
                    )
                    changed += increment
                    if deletion:
                        # A later upsert for the same ID can follow in the same feed.
                        identity, path = deletion
                        db.execute("delete from records where id=?", (identity,))
                        removed[identity] = path
                    if sample:
                        observed.append(sample)
                for identity, paths in moves.items():
                    destination = db.execute(
                        "select path from records where id=?", (identity,)
                    ).fetchone()
                    keep = destination[0] if destination else None
                    for path in paths - {keep}:
                        self._deactivate_note(db, path)
                deleted = 0
                for identity, path in removed.items():
                    destination = db.execute(
                        "select path from records where id=?", (identity,)
                    ).fetchone()
                    if not destination:
                        self._remove_record(db, identity, path)
                        deleted += 1
                    elif destination[0] != path:
                        self._deactivate_note(db, path)
                if pulled.retry:
                    self._save_sync_failure(db, adapter, pulled.retry, clock)
                else:
                    self._clear_sync_failure(db, name)
                db.execute("release pull_source")
            except Exception:
                db.execute("rollback to pull_source")
                db.execute("release pull_source")
                if not live:
                    raise
                # Provider and transport exceptions can contain credentials and URLs.
                self._save_sync_error(
                    db,
                    name,
                    "Sync failed. The previous cursor and cached notes were kept.",
                )
                continue
            cursor_changed |= synchronized
            projection_needed |= bool(changed or deleted)
            count += changed + deleted
            observed_changes.extend(observed)
        # New records are filtered on ingest. Clean up legacy rows once.
        legacy_filter = "mail-noise-filter-v1"
        if not db.execute(
            "select 1 from vault_flags where key=?", (legacy_filter,)
        ).fetchone():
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
                    self._remove_record(db, record["id"], path)
                    projection_needed = True
            db.execute("insert into vault_flags values (?)", (legacy_filter,))
        expired = self._purge_expired(db, policy["retention_days"])
        if projection_needed or expired:
            self._project_entities(db, stamp)
            self._sample_freshness(db, observed_changes)
        if cursor_changed:
            self._write_cursors(db)
        if not initialized:
            db.execute("insert into vault_flags values ('seeded')")
        return count

    def _write_cursors(self, db):
        stored = {
            name: json.loads(cursor)
            for name, cursor in db.execute(
                "select source,cursor from vault_sync order by source"
            )
        }
        write_file(
            self._target("_system/cursors.json"), json.dumps(stored, indent=2) + "\n"
        )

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

    def has_backlog(self, db):
        """Check whether any healthy cloud source has ready continuation work."""
        enabled = set(self.policy(db)["enabled_sources"])
        failed = {
            source for (source,) in db.execute("select source from vault_source_errors")
        }
        for adapter in self.adapters:
            catching_up = getattr(adapter, "catching_up", None)
            if (
                adapter.name not in enabled
                or adapter.name in failed
                or not callable(catching_up)
            ):
                continue
            status = db.execute(
                "select json_extract(cursor,'$.cloud_version','$.epoch','$.scope','$.backlog') "
                "from vault_sync where source=?",
                (adapter.name,),
            ).fetchone()
            snapshot = {}
            if status:
                version, epoch, scope, backlog = json.loads(status[0])
                if backlog is None and version == 1:
                    # Older cursors stored the continuation markers inside state.
                    row = db.execute(
                        "select cursor from vault_sync where source=?", (adapter.name,)
                    ).fetchone()
                    snapshot = json.loads(row[0])
                else:
                    snapshot = {
                        "cloud_version": version,
                        "epoch": epoch,
                        "scope": scope,
                        "backlog": backlog,
                    }
            if catching_up(snapshot):
                return True
        return False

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
        errors = dict(db.execute("select source,detail from vault_source_errors"))
        retries = dict(db.execute("select source,retry_at from vault_source_retry"))
        cursors = self._cursors(db)
        rows = []
        for adapter in self.adapters:
            name = adapter.name
            cursor, last_sync = cursors[name]
            status = getattr(adapter, "status", None)
            catching_up = getattr(adapter, "catching_up", None)
            backfill_progress = getattr(adapter, "backfill_progress", None)
            if name not in enabled:
                state = "paused"
            elif name in errors:
                state = "error"
            elif getattr(adapter, "simulated", True):
                state = "simulated"
            else:
                state = status() if callable(status) else "connected"
            rows.append(
                {
                    "name": name,
                    "cursor": cursor,
                    "count": totals.get(name, 0),
                    "last_sync": last_sync,
                    "status": state,
                    "catching_up": state == "connected"
                    and callable(catching_up)
                    and catching_up(cursor),
                    "backfill_progress": backfill_progress(cursor)
                    if callable(backfill_progress)
                    else None,
                    "freshness_seconds": samples.get(name, (None, None))[0],
                    "freshness_measured_at": samples.get(name, (None, None))[1],
                }
            )
            if name == "Local folders" and cursor.get("skipped_count"):
                rows[-1]["skipped_count"] = cursor["skipped_count"]
                rows[-1]["skipped_detail"] = (
                    "Some files exceed 32 MB, have no extractable text, or could not be read. Check file permissions and local PDF tools."
                )
            if name == "Google Drive":
                rows[-1]["cached_count"] = db.execute(
                    "select count(*) from records where json_extract(data,'$.source')=?",
                    (name,),
                ).fetchone()[0]
            if name in errors and state == "error":
                rows[-1]["detail"] = errors[name]
                if name in retries:
                    rows[-1]["retry_at"] = datetime.fromtimestamp(
                        retries[name], UTC
                    ).isoformat(timespec="seconds")
        return rows

    def _identities(self, record, merges, accounts, directory=None):
        account = note_account(record)
        case = accounts.get(account, {})
        org = record.get("org", "")
        if "_resolved_account" in record or case.get("live"):
            yield from self._live_identities(record, merges, account, directory or {})
            return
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
            selected = survivor(identity, merges)
            yield kind, selected, canonical or label, label, identity != selected

    @staticmethod
    def _live_identities(record, merges, account, directory):
        org = record.get("org", "")
        entities = []
        orgs = record.get("_related_accounts") or (
            {account: org} if account and org else {}
        )
        entities.extend(("org", key, name) for key, name in orgs.items())
        for contact in contacts_of(record):
            name, email = contact["person"], contact["email"]
            aliases = directory.get((account, normalized(name)), ())
            if not email and len(aliases) == 1:
                email = next(iter(aliases))
            key = email or f"{account or record.get('id')}:{normalized(name)}"
            entities.append(("person", key, name))
        deal = record.get("deal", "")
        if deal:
            match = directory.get((account, "deal", normalized(deal)), ())
            key = record.get("deal_id")
            if not key and len(match) == 1:
                key = next(iter(match))
            key = f"{account or record.get('id')}:{key or normalized(deal)}"
            entities.append(("deal", key, deal))
        for kind, key, title in entities:
            identity = f"{kind}-{digest(kind + ':' + key)[:14]}"
            current = survivor(identity, merges)
            yield kind, current, title, title, current != identity

    def _project_entities(self, db, stamp):
        raw = self._resolved_records(db, self._active_rows(db))
        enabled = set(self.policy(db)["enabled_sources"])
        for record, path in self._raw_rows(db):
            if record["source"] not in enabled or (
                not self.include_fixtures and not record["id"].startswith("src-")
            ):
                self._deactivate_note(db, path)
                remove_index(db, record["id"])
                remove_index(db, f"annotation:{record['id']}")
        merge_map = dict(
            tuple(row)
            for row in db.execute("select duplicate,survivor from vault_merges")
        )
        previous = {row["id"]: row for row in self.entities(db)}
        db.execute("delete from vault_record_accounts")
        db.execute("delete from vault_record_scope")
        db.execute("delete from vault_accounts")
        people_by_name = defaultdict(set)
        for record, _ in raw:
            account = note_account(record)
            db.execute(
                "insert into vault_record_accounts values (?,?,?)",
                (record["id"], account, record.get("org", "")),
            )
            if "_resolved_account" not in record:
                self._save_account(db, record)
                continue
            db.executemany(
                "insert into vault_record_scope values (?,?)",
                [(record["id"], related) for related in record["_related_accounts"]],
            )
            if record.get("deal_id") and record.get("deal"):
                people_by_name[(account, "deal", normalized(record["deal"]))].add(
                    record["deal_id"]
                )
            for key, name in record["_related_accounts"].items():
                self._save_account(
                    db,
                    dict(
                        record,
                        _resolved_account=key,
                        org=name,
                        person="",
                        email="",
                        deal=record.get("deal", "") if key == account else "",
                    ),
                )
            for contact in contacts_of(record):
                affiliated = record["_affiliations"].get(
                    contact["email"] or contact["person"], account
                )
                if contact["email"]:
                    for key in {account, affiliated}:
                        people_by_name[(key, normalized(contact["person"]))].add(
                            contact["email"]
                        )
                self._save_account(
                    db,
                    dict(
                        record,
                        _resolved_account=affiliated,
                        org=record["_related_accounts"].get(affiliated, record["org"]),
                        person=contact["person"],
                        email=contact["email"],
                        deal=record.get("deal", "") if affiliated == account else "",
                    ),
                )
        accounts = self.accounts(db, resolved=False)
        groups = {}
        record_links = {}
        emails_by_entity = defaultdict(set)
        for record, path in raw:
            related = set()
            if "_resolved_account" in record:
                for contact in contacts_of(record):
                    email = contact["email"]
                    if email:
                        original = f"person-{digest('person:' + email)[:14]}"
                        emails_by_entity[survivor(original, merge_map)].add(email)
            for kind, identity, title, alias, redirected in self._identities(
                record, merge_map, accounts, people_by_name
            ):
                account = note_account(record)
                if kind == "org":
                    account = next(
                        (
                            key
                            for key, name in record.get("_related_accounts", {}).items()
                            if title == name
                        ),
                        account,
                    )
                group = groups.setdefault(
                    identity,
                    {
                        "id": identity,
                        "kind": kind,
                        "title": title,
                        "folder": ENTITY_FOLDERS[kind],
                        "account": account,
                        "accounts": set(),
                        "records": [],
                        "aliases": set(),
                    },
                )
                if not redirected:
                    existing_title = previous.get(identity, group)["title"]
                    if group.get("redirected", True) or (
                        "@" in existing_title and "@" not in title
                    ):
                        group["title"] = title
                    else:
                        group["title"] = existing_title
                    group["redirected"] = False
                group["aliases"].add(alias)
                if account:
                    group["accounts"].add(account)
                group["accounts"].update(record.get("_related_accounts", ()))
                if identity not in related:
                    group["records"].append((record, path))
                related.add(identity)
            record_links[record["id"]] = related

        titles = Counter(
            (group["kind"], normalized(group["title"])) for group in groups.values()
        )
        entities = {}
        for identity, group in groups.items():
            title = group["title"]
            folder = group["folder"]
            subpath = note_name(title)
            if identity.startswith(group["kind"] + "-"):
                subpath += " " + identity.rsplit("-", 1)[-1][:6]
            path = (
                previous.get(identity, {}).get("note_path") or f"{folder}/{subpath}.md"
            )
            account = group["account"]
            if group["accounts"] and not account:
                account = min(group["accounts"])
            case = accounts.get(account, {})
            canonical_sources = sorted(group["records"], key=summary_order)
            brief = []
            for record, source_path in canonical_sources[:5]:
                sentence = " ".join(record["body"].split())
                sentence = re.split(r"(?<=[.!?])\s+", sentence, maxsplit=2)
                excerpt = (
                    sentence[0]
                    if not record["id"].startswith("src-")
                    else " ".join(sentence[:2])
                )
                if excerpt:
                    brief.append(f"- {excerpt[:360]} {wiki(source_path)}")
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
                "email": (
                    min(emails_by_entity[identity])
                    if group["kind"] == "person" and emails_by_entity[identity]
                    else case.get("email", "")
                ),
                "links": related,
                "aliases": sorted(group["aliases"] - {title}),
                "record_count": len(canonical_sources),
                "url": "local://entity/" + identity,
                "version": 1,
            }
            if len(group["accounts"]) > 1:
                row["accounts"] = sorted(group["accounts"])
            if titles[(group["kind"], normalized(title))] > 1:
                row["identity_review"] = "Several entities share this name."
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
                **({"related_accounts": row["accounts"]} if "accounts" in row else {}),
                **(
                    {"identity_review": row["identity_review"]}
                    if "identity_review" in row
                    else {}
                ),
            )
            self.project(db, path, f"{metadata}# {title}\n\n{summary}\n")
            db.execute(
                "insert or replace into vault_entities values (?,?)",
                (identity, json.dumps(row)),
            )

        for identity in previous.keys() - entities.keys():
            old = previous[identity]
            replacement = entities.get(survivor(identity, merge_map))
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
            remove_index(db, identity)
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
                **(
                    {"related_accounts": sorted(record["_related_accounts"])}
                    if len(record.get("_related_accounts", ())) > 1
                    else {}
                ),
                version=record["version"],
                **sharing_fields(record),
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
            or account in row.get("accounts", ())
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
            and kind == "deal"
        ):
            raise ValueError("Review entity merges within one account.")
        if (
            kind == "org"
            and first["account"]
            and second["account"]
            and first["account"] != second["account"]
        ):
            db.execute(
                "insert into vault_account_merges values (?,?)",
                (second["account"], first["account"]),
            )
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
        # A local edit can restrict the raw note without changing its body.
        # Restricting a projection cannot loosen the source system's own labels.
        raw.update(sharing_fields(raw, attrs))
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
                access = sharing_fields(attrs)
                original = projected.get(path)
                generated = folder in ("sessions", "outputs")
                if original and not generated:
                    if digest(content) == original[0]:
                        continue
                    if original[1]:
                        previous_meta, _, previous = split_note(original[1])
                        access = sharing_fields(previous_meta, attrs)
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
                    **access,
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
        self._update_source_scopes(db, now())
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
        resolved = {
            identity: (key, org)
            for identity, key, org in db.execute(
                "select identity,account,org from vault_record_accounts"
            )
        }
        scopes = defaultdict(list)
        for identity, key in db.execute(
            "select identity,account from vault_record_scope order by account"
        ):
            scopes[identity].append(key)
        for record, path in self._active_rows(db):
            metadata = split_note(raw_metadata.get(record["id"], ""))[0]
            resolved_account, resolved_org = resolved.get(
                record["id"], (note_account(record), record.get("org", ""))
            )
            raw.append(
                dict(
                    record,
                    authority="provider",
                    note_path=path,
                    url=metadata.get("url", "mock://record/" + record["id"]),
                    account=resolved_account,
                    **(
                        {"accounts": scopes[record["id"]]}
                        if scopes[record["id"]]
                        else {}
                    ),
                    org=resolved_org,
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
            row
            for row in rows
            if row["account"] in (account, "all")
            or account is None
            or account in row.get("accounts", ())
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
        return search(
            db,
            self.search_evidence(db, account, purpose),
            query,
            limit,
            self.embeddings,
        )

    def search_evidence(self, db, account, purpose):
        rows = self.evidence(db, account)
        if purpose in ("draft", "prep"):
            rows = [
                row
                for row in rows
                if (row["folder"] != "sessions" or row.get("note_kind") == "decision")
                and row.get("classification") != "travel_confirmation"
                and (
                    row["folder"] != "outputs"
                    or (purpose == "draft" and row.get("approval") == "approved")
                )
            ]
        return rows
