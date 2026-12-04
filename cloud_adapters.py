"""Connector pull contract, normalization, and change projection for the vault."""

import hashlib
import json
import re
from copy import deepcopy
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit

from cloud_http import ProviderError
from vault_sources import Pull, RetryablePull

PUBLIC_EMAIL = {
    "gmail.com",
    "outlook.com",
    "yahoo.com",
    "icloud.com",
    "hotmail.com",
    "proton.me",
}


def escaped(value):
    return quote(str(value), safe="")


def list_option(value):
    return dict.fromkeys(piece for piece in re.split(r"[,\s]+", value or "") if piece)


def normalized_stamp(value):
    if not value:
        return ""
    try:
        if isinstance(value, (int, float)) or str(value).replace(".", "", 1).isdigit():
            seconds = float(value)
            if seconds > 100_000_000_000:
                seconds /= 1000
            stamp = datetime.fromtimestamp(seconds, UTC)
        else:
            stamp = datetime.fromisoformat(str(value))
        return (
            stamp.astimezone(UTC).isoformat()
            if stamp.tzinfo
            else stamp.replace(tzinfo=UTC).isoformat()
        )
    except (ValueError, OSError, OverflowError):
        return ""


def person_identity(account):
    name = str(account.get("name") or account.get("displayName") or "").strip()
    email = (
        str(account.get("email") or account.get("emailAddress") or "").strip().lower()
    )
    if email and "@" not in email:
        email = ""
    domain = email.rsplit("@", 1)[-1] if email else ""
    return {
        "name": name or email,
        "email": email,
        **({"domain": domain} if domain and domain not in PUBLIC_EMAIL else {}),
    }


def people(items, *, excluded=""):
    result = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        person = person_identity(item)
        identity = person["email"] or person["name"].casefold()
        if identity and identity not in seen and identity != excluded.casefold():
            seen.add(identity)
            result.append(person)
    return result


def record(
    source_id, folder, title, body, *, url="", stamp="", participants=(), **extra
):
    origin = urlsplit(url) if isinstance(url, str) else None
    if not origin or origin.scheme != "https" or origin.username or origin.password:
        url = ""
    result = {
        "source_id": str(source_id),
        "folder": folder,
        "title": " ".join(str(title or "Untitled").split())[:300],
        "body": str(body or "").strip(),
        "url": url,
        **extra,
    }
    result["participants"] = list(participants)
    if participants:
        first = participants[0]
        result.setdefault("person", first["name"])
        result.setdefault("email", first["email"])
        if first.get("domain"):
            result.setdefault("domain", first["domain"])
    stamp = normalized_stamp(stamp)
    if stamp:
        result["modified_at"] = stamp
    return result


def tombstone(source_id):
    return {"source_id": str(source_id), "deleted": True}


class Sync:
    def __init__(self, source, cursor, progress=None):
        self.source = source
        self.prior = cursor.get("inventory", {})
        self.inventory = dict(self.prior)
        self.state = deepcopy(cursor.get("state", {}))
        self.changed = {}
        self.initial = not cursor
        self.retry = None
        self.progress = progress
        self.backfill = None
        self.records_checked = 0
        self.requests_completed = 0

    def report_backfill(
        self, checked, unit, total=None, *, estimated=False, known_remaining=None
    ):
        self.backfill = {"checked": checked, "unit": unit, "total": total}
        if estimated:
            self.backfill["estimated"] = True
        if known_remaining is not None:
            self.backfill["known_remaining"] = known_remaining
        if self.progress:
            self.progress(backfill=self.backfill)

    def track(self, items, unit, *, queued=0, complete_inventory=True):
        total = len(items) + queued

        def report(checked):
            if complete_inventory:
                self.report_backfill(checked, unit, total)
            else:
                self.report_backfill(checked, unit, known_remaining=total - checked)

        report(0)
        for checked, item in enumerate(items, 1):
            yield item
            report(checked)

    def add(self, row, *, force=False):
        self.records_checked += 1
        if self.progress:
            self.progress(records_checked=self.records_checked)
        key = row["source_id"]
        fingerprint = hashlib.sha256(
            json.dumps(row, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        self.inventory[key] = fingerprint
        if not force and self.prior.get(key) == fingerprint:
            self.changed.pop(key, None)
            return
        self.changed[key] = {
            **row,
            **(
                {"modification_observed": True}
                if not self.initial
                and row.get("modified_at")
                and not row.get("historical_snapshot")
                else {}
            ),
        }

    def remove(self, key):
        self.inventory.pop(key, None)
        if key in self.prior:
            self.changed[key] = tombstone(key)
        else:
            self.changed.pop(key, None)

    def reconcile(self, seen, *, belongs=None):
        for key in tuple(self.inventory):
            if key not in seen and (belongs is None or belongs(key)):
                self.remove(key)

    def pull(self, scope):
        return Pull(
            [{**row, "source": self.source} for row in self.changed.values()],
            {
                "cloud_version": 1,
                "scope": scope,
                "state": self.state,
                "inventory": self.inventory,
            },
            self.retry,
        )


class CloudAdapter:
    simulated = False

    def __init__(self, connections, key, reader):
        self.connections = connections
        self.key = key
        self.name = connections.options(key)["name"]
        self.reader = reader

    def status(self):
        return self._sync_status(self.connections.options(self.key))

    def _sync_status(self, settings):
        if (
            self.key == "drive"
            and settings["status"] == "connected"
            and not settings.get("source_folder_ids")
        ):
            return "setup required"
        return settings["status"]

    def epoch(self):
        settings = self.connections.options(self.key)
        return settings["connection_id"] if settings["status"] == "connected" else None

    def retry_context(self):
        return scope_hash(self.connections.options(self.key))

    def catching_up(self, cursor):
        settings = self.connections.options(self.key)
        if self._sync_status(settings) != "connected":
            return False
        if (
            cursor.get("cloud_version") != 1
            or cursor.get("epoch") != settings["connection_id"]
            or cursor.get("scope") != scope_hash(settings)
        ):
            return True
        if cursor.get("backlog") is not None:
            return bool(cursor["backlog"])
        return self._state_has_backlog(cursor.get("state", {}))

    def backfill_progress(self, cursor):
        settings = self.connections.options(self.key)
        if (
            self._sync_status(settings) == "connected"
            and cursor.get("epoch") == settings["connection_id"]
            and cursor.get("scope") == scope_hash(settings)
        ):
            return cursor.get("backfill_progress")
        return None

    def _state_has_backlog(self, state):
        if self.key == "gmail":
            return bool(
                state.get("gmail_backfill")
                or state.get("gmail_initial_delta")
                or state.get("gmail_history_pages")
            )
        if self.key == "drive":
            return bool(state.get("drive_pending"))
        if self.key == "calendar":
            return bool(state.get("calendar_pages"))
        if self.key == "slack":
            return any(
                not channel.get("audited")
                for channel in state.get("channels", {}).values()
            )
        return False

    @staticmethod
    def failure(error):
        if isinstance(error, ProviderError):
            if error.status == 429:
                return RetryablePull(
                    "The provider rate limit was reached. Cached notes were kept.",
                    error.retry_after,
                )
            if error.transient or error.status in {408, 500, 502, 503, 504}:
                return RetryablePull(
                    "The provider is temporarily unavailable. Cached notes were kept.",
                    error.retry_after,
                )
        return None

    def pull_with_progress(self, remote, cursor, progress):
        return self.pull(remote, cursor, progress=progress)

    def pull(self, remote, cursor, *, progress=None):
        return self._pull(cursor, self._read_online, progress=progress)

    def _read_online(self, settings, sync):
        token = self.connections.token(self.key)
        drive_scope = scope_hash(settings) if self.key == "drive" else None

        def request(url, **options):
            if drive_scope and self.retry_context() != drive_scope:
                raise ProviderError("Drive folder selections changed during sync.")
            result = self.connections.http(url, token=token, **options)
            if sync.progress:
                sync.requests_completed += 1
                sync.progress(requests_completed=sync.requests_completed)
            return result

        self.reader(request, settings, sync)

    def _pull(self, cursor, read, *, progress=None):
        settings = self.connections.options(self.key)
        if self._sync_status(settings) != "connected":
            return Pull([], cursor)
        scope = scope_hash(settings)
        compatible = cursor.get("cloud_version") == 1
        epoch = settings["connection_id"]
        old_epoch = cursor.get("epoch") if compatible else None
        same_account = compatible and old_epoch == epoch
        sync = Sync(self.name, cursor if same_account else {}, progress)
        if same_account and cursor.get("scope") != scope:
            sync.state.clear()
            sync.initial = True
        elif same_account and cursor.get("backlog"):
            saved_progress = cursor.get("backfill_progress")
            if not saved_progress or saved_progress["unit"] == "records":
                sync.records_checked = (
                    saved_progress["checked"] if saved_progress else len(sync.inventory)
                )
        context = self.retry_context()
        read(settings, sync)
        if (
            scope_hash(self.connections.options(self.key)) != scope
            or self.retry_context() != context
        ):
            raise ProviderError(
                "The connection changed during sync. The next sync will retry."
            )
        pulled = sync.pull(scope)
        backlog = self._state_has_backlog(pulled.cursor["state"])
        if backlog and sync.backfill is None:
            sync.report_backfill(sync.records_checked, "records")
        retired = (
            [
                {
                    "source": self.name,
                    "source_id": key,
                    "source_connection_id": old_epoch,
                    "deleted": True,
                }
                for key in cursor.get("inventory", {})
            ]
            if old_epoch and not same_account
            else []
        )
        return Pull(
            retired
            + [{**row, "source_connection_id": epoch} for row in pulled.changes],
            {
                **pulled.cursor,
                "epoch": epoch,
                "backlog": backlog,
                **({"backfill_progress": sync.backfill} if backlog else {}),
            },
            pulled.retry,
        )


def scope_hash(settings):
    scope = {
        key: settings.get(key, "")
        for key in (
            "connection_id",
            "base_url",
            "workspace_id",
            "project_ids",
            "channel_ids",
            "calendar_ids",
        )
    }
    if "source_folder_ids" in settings:
        scope["source_folder_ids"] = settings["source_folder_ids"]
    return hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()


def data(value):
    if not isinstance(value, dict):
        raise ProviderError("The provider returned an unexpected response format.")
    return value


def rows(value, key, *, required=False):
    items = data(value).get(key, None if required else [])
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ProviderError("The provider returned an unexpected list.")
    return items


def continuation(current, seen):
    if not current:
        return ""
    if current in seen:
        raise ProviderError("The provider returned a repeated continuation token.")
    seen.add(current)
    return current


class PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script", "head"}:
            self.hidden += 1
        if tag in {"br", "div", "li", "p"} and not self.hidden:
            self.chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in {"style", "script", "head"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, text):
        if not self.hidden:
            self.chunks.append(text)


def plain_html(value):
    parser = PlainHTML()
    parser.feed(value or "")
    return "".join(parser.chunks).strip()


def labeled_body(values):
    return "\n".join(f"{label}: {value}" for label, value in values if value)
