"""Slack threads, Fireflies transcripts, and Dragon tasks and projects."""

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from cloud_adapters import (
    CloudAdapter,
    continuation,
    data,
    escaped,
    labeled_body,
    list_option,
    normalized_stamp,
    people,
    record,
    rows,
)
from cloud_http import ProviderError
from dragon_workspace_export import DragonExportError, read_workspace_export
from vault_sources import RetryablePull

SLACK = "https://slack.com/api"
FIREFLIES = "https://api.fireflies.ai/graphql"
SLACK_EPOCH = "0"


def slack_call(request, method, **params):
    result = data(request(f"{SLACK}/{method}", query=params))
    if result.get("ok") is not True:
        error = result.get("error", "")
        status = {
            "message_not_found": 404,
            "thread_not_found": 404,
            "channel_not_found": 404,
            "not_in_channel": 403,
            "missing_scope": 403,
            "not_allowed_token_type": 403,
        }.get(error)
        if error in {"ratelimited", "rate_limited"}:
            status = 429
        raise ProviderError(f"Slack could not complete {method}.", status)
    return result


def slack_pages(request, method, key, **params):
    query = {"limit": 100, **params}
    seen = set()
    while True:
        result = slack_call(request, method, **query)
        batch = rows(result, key, required=True)
        yield from batch
        after = continuation(
            result.get("response_metadata", {}).get("next_cursor", "").strip(), seen
        )
        if after:
            query["cursor"] = after
        elif result.get("has_more") and batch and key == "messages":
            next_time = min(str(row.get("ts", "")) for row in batch)
            query.pop("cursor", None)
            query["latest"] = continuation(next_time, seen)
        else:
            return


def slack_text(value):
    if not isinstance(value, str):
        return ""
    return (
        re.sub(
            r"<(https?://[^>|]+)(?:\|([^>]+))?>",
            lambda match: match[2] or match[1],
            value,
        )
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&amp;", "&")
    )


def slack_message_text(row):
    content = slack_text(row.get("text", ""))
    attachments = [
        "\n".join(
            filter(None, (item.get("title"), item.get("text"), item.get("fallback")))
        )
        for item in row.get("attachments", [])
        if isinstance(item, dict)
    ]
    return "\n".join(filter(None, (content, *attachments)))


def slack_visible(row):
    return (
        bool(row.get("ts"))
        and not row.get("hidden")
        and not row.get("deleted_ts")
        and row.get("subtype")
        not in (
            "channel_join",
            "channel_leave",
            "channel_topic",
            "channel_purpose",
            "message_deleted",
        )
    )


def slack_thread(request, channel, name, message, tenant, workspace):
    stamp = str(message["ts"])
    thread = [message]
    if message.get("reply_count"):
        try:
            thread = list(
                slack_pages(
                    request,
                    "conversations.replies",
                    "messages",
                    channel=channel,
                    ts=stamp,
                )
            )
        except ProviderError as error:
            if error.status == 404:
                return None
            raise
    thread = [row for row in thread if slack_visible(row)]
    latest = max(
        (str(row.get("edited", {}).get("ts") or row["ts"]) for row in thread),
        default=stamp,
    )
    notes = []
    for row in thread:
        text = slack_message_text(row)
        if text:
            author = row.get("username") or row.get("user") or "Slack"
            notes.append(f"{author} ({normalized_stamp(row['ts'])})\n{text}")
    if not notes:
        return None
    source = urlsplit(workspace)
    if (
        source.scheme == "https"
        and source.hostname
        and source.hostname.endswith(".slack.com")
    ):
        url = f"https://{source.hostname}/archives/{escaped(channel)}/p{escaped(stamp.replace('.', ''))}"
    elif tenant:
        url = f"https://app.slack.com/client/{escaped(tenant)}/{escaped(channel)}"
    else:
        url = f"https://app.slack.com/open?channel={escaped(channel)}"
    return record(
        f"{channel}/{stamp}",
        "docs",
        f"{name} · Slack thread",
        "\n\n".join(notes),
        url=url,
        stamp=latest,
    )


def read_slack(request, settings, sync):
    configured = set(list_option(settings.get("channel_ids")))
    clock = datetime.now(UTC).timestamp()
    by_channel = sync.state.setdefault("channels", {})
    if not by_channel or clock - sync.state.get("discovered", 0) >= 3600:
        lookup = slack_call(request, "auth.test")
        if configured:
            channels = {key: {"name": key} for key in configured}
        else:
            channels = {
                item["id"]: {"name": item.get("name", item["id"])}
                for item in slack_pages(
                    request,
                    "conversations.list",
                    "channels",
                    types="public_channel,private_channel,im,mpim",
                    exclude_archived="false",
                )
                if item.get("id")
                and (item.get("is_member") or item.get("is_im") or item.get("is_mpim"))
            }
        by_channel = {
            key: {**by_channel.get(key, {}), **value} for key, value in channels.items()
        }
        sync.state.update(
            channels=by_channel,
            discovered=clock,
            team=lookup.get("team_id", ""),
            workspace=lookup.get("url", "") or "",
        )
        sync.reconcile(set(), belongs=lambda key: key.split("/", 1)[0] not in channels)
    candidates = sorted(
        by_channel, key=lambda key: (by_channel[key].get("checked", 0), key)
    )
    completed = {key for key, channel in by_channel.items() if channel.get("audited")}
    backfilling = len(completed) < len(by_channel)
    total = len(by_channel) if backfilling else len(candidates[:3])
    if not backfilling:
        completed.clear()
    sync.report_backfill(len(completed), "channels", total)

    def report_messages(current, checked, count):
        known = {key: by_channel[key].get("history_count") for key in completed}
        if not backfilling or None in known.values():
            return
        known[current] = count
        remaining_channels = len(by_channel) - len(known)
        known_total = sum(known.values())
        if known_total or not remaining_channels:
            estimate = round(known_total * len(by_channel) / len(known))
            sync.report_backfill(
                known_total - count + checked,
                "message threads",
                estimate,
                estimated=bool(remaining_channels),
            )

    # Persist complete channel scans independently to keep sync useful on rate-limited workspaces.
    for channel in candidates[:3]:
        state = by_channel[channel]
        full = clock - state.get("audited", 0) >= 24 * 3600
        lower = max(0.0, state.get("checked", 0) - 24 * 3600)
        oldest = SLACK_EPOCH if full else f"{lower:.6f}"
        try:
            history = list(
                slack_pages(
                    request,
                    "conversations.history",
                    "messages",
                    channel=channel,
                    oldest=oldest,
                )
            )
            roots = [
                message
                for message in history
                if slack_visible(message)
                and (
                    not message.get("thread_ts")
                    or message["thread_ts"] == message["ts"]
                )
            ]
            messages = []
            report_messages(channel, 0, len(roots))
            for checked, message in enumerate(roots, 1):
                row = slack_thread(
                    request,
                    channel,
                    state["name"],
                    message,
                    sync.state.get("team", ""),
                    sync.state.get("workspace", ""),
                )
                if row:
                    messages.append(row)
                report_messages(channel, checked, len(roots))
        except ProviderError as error:
            if error.status == 429 and channel != candidates[0]:
                sync.retry = CloudAdapter.failure(error)
                break
            raise
        for row in messages:
            sync.add(row)
        seen = {row["source_id"] for row in messages}
        prefix = channel + "/"
        sync.reconcile(
            seen,
            belongs=lambda key, prefix=prefix, full=full, lower=lower: (
                key.startswith(prefix)
                and (full or float(key.split("/", 1)[-1]) > lower)
            ),
        )
        state.update(checked=clock, audited=clock if full else state.get("audited", 0))
        if full:
            state["history_count"] = len(roots)
        completed.add(channel)
        if not sync.backfill or sync.backfill["unit"] != "message threads":
            sync.report_backfill(len(completed), "channels", total)


def fireflies_call(request, query, variables):
    result = data(request(FIREFLIES, payload={"query": query, "variables": variables}))
    if result.get("errors"):
        raise ProviderError("Fireflies did not complete the transcript query.")
    return data(result.get("data"))


def fireflies_pages(request, after=None):
    declaration = ", $from: DateTime" if after else ""
    condition = ", fromDate: $from" if after else ""
    query = (
        f"query Transcripts($skip:Int!, $limit:Int!{declaration}) "
        f"{{ transcripts(skip:$skip, limit:$limit{condition}) {{ id title date transcript_url }} }}"
    )
    limit = 50
    skip = 0
    seen = set()
    while True:
        variables = {"skip": skip, "limit": limit}
        if after:
            variables["from"] = after
        items = rows(
            fireflies_call(request, query, variables), "transcripts", required=True
        )
        if any(item.get("id") in seen for item in items):
            raise ProviderError("Fireflies returned a repeated page of transcripts.")
        seen.update(item.get("id") for item in items)
        yield from items
        if len(items) < limit:
            return
        skip += limit


FIREFLIES_DETAIL = """
query Transcript($id: String!) {
  transcript(id: $id) {
    id title date transcript_url participants
    speakers { name }
    summary { overview action_items }
    sentences { speaker_name text start_time }
  }
}
"""


def read_fireflies(request, settings, sync):
    clock = datetime.now(UTC)
    full = clock.timestamp() - sync.state.get("audited", 0) >= 24 * 3600
    after = (
        None
        if full
        else (clock - timedelta(days=3))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )
    latest = {}
    checked = sync.state.get("transcripts", {})
    for item in sync.track(list(fireflies_pages(request, after)), "transcripts"):
        identity = item.get("id")
        if not identity:
            continue
        fingerprint = hashlib.sha256(
            json.dumps(item, sort_keys=True).encode()
        ).hexdigest()
        previous = checked.get(identity, {})
        refresh = previous.get(
            "key"
        ) != fingerprint or clock.timestamp() - previous.get("at", 0) >= (
            24 * 3600 if full else 3600
        )
        if not refresh and identity in sync.inventory:
            latest[identity] = previous
            continue
        details = fireflies_call(request, FIREFLIES_DETAIL, {"id": identity}).get(
            "transcript"
        )
        if not details:
            sync.remove(identity)
            continue
        details = data(details)
        participants = people(
            [
                *(
                    {"name": person}
                    for person in details.get("speakers") or []
                    if isinstance(person, str)
                ),
                *(
                    {"email": email}
                    for email in details.get("participants") or []
                    if isinstance(email, str)
                ),
                *(
                    person
                    for person in details.get("speakers") or []
                    if isinstance(person, dict)
                ),
            ]
        )
        summary = details.get("summary") or {}
        supplemental = labeled_body(
            (
                ("Summary", summary.get("overview")),
                ("Action items", summary.get("action_items")),
            )
        )
        transcript = "\n".join(
            f"{line.get('speaker_name') or 'Speaker'}: {line['text']}"
            for line in details.get("sentences") or []
            if line.get("text")
        )
        sync.add(
            record(
                identity,
                "meetings",
                details.get("title") or item.get("title") or "Meeting transcript",
                "\n\n".join(filter(None, (supplemental, transcript))),
                url=details.get("transcript_url") or item.get("transcript_url") or "",
                stamp=details.get("date") or item.get("date"),
                participants=participants,
                transcript_available=bool(transcript),
            )
        )
        latest[identity] = {"key": fingerprint, "at": clock.timestamp()}
    if full:
        sync.reconcile(set(latest))
        sync.state.update(audited=clock.timestamp(), transcripts=latest)
    else:
        sync.state["transcripts"] = {**checked, **latest}


class DragonRecordMissing(ProviderError):
    """An authenticated Dragon tool confirmed a record ID is absent."""


def dragon_tool(request, settings, name, **arguments):
    endpoint = settings["base_url"]
    result = data(
        request(
            endpoint,
            headers={
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2025-03-26",
            },
            response="mcp",
            payload={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
        )
    )
    if "error" in result:
        raise ProviderError(f"Dragon could not complete {name}.")
    payload = data(result.get("result"))
    value = payload.get("structuredContent")
    if value is None:
        content = next(
            (
                entry.get("text")
                for entry in rows(payload, "content")
                if entry.get("type") == "text"
            ),
            "",
        )
        try:
            value = json.loads(content)
        except (TypeError, ValueError):
            raise ProviderError("Dragon returned an invalid tool response.") from None
    value = data(value)
    if payload.get("isError"):
        error = value.get("error") or {}
        if error.get("code") == "not_found" and name in ("tasks_get", "projects_get"):
            raise DragonRecordMissing(f"Dragon could not find a record for {name}.")
        raise ProviderError(f"Dragon could not complete {name}.")
    return value


def dragon_record(kind, item):
    title = item.get("title") or item.get("name") or "Dragon item"
    body = labeled_body(
        (
            ("Status", item.get("status")),
            ("Project", item.get("category")),
            ("Due", item.get("due")),
            ("Outcome", item.get("outcome")),
            ("Purpose", item.get("purpose")),
            ("Notes", item.get("notes")),
            ("Context", item.get("context")),
            ("First step", item.get("firstStep")),
            ("Waiting on", item.get("waitingOn")),
            ("Follow-up", item.get("followUp")),
        )
    )
    if item.get("steps"):
        body += "\n\n" + "\n".join(
            f"- [{'x' if step.get('done') else ' '}] {step.get('text', '')}"
            for step in item["steps"]
            if isinstance(step, dict)
        )
    return record(
        f"{kind}/{item['id']}",
        "docs" if kind == "tasks" else "plans",
        title,
        body,
        url="https://taming-the-dragon.web.app/",
        stamp=item.get("updatedAt"),
        participants=people([{"name": person} for person in item.get("people", [])]),
    )


class DragonAdapter(CloudAdapter):
    offline = True

    def retry_context(self):
        selected = self.connections.dragon_export()
        selection = hashlib.sha256(
            json.dumps(selected, sort_keys=True).encode()
        ).hexdigest()
        return f"{super().retry_context()}:{selection}"

    def offline_pending(self, cursor):
        selected = self.connections.dragon_export()
        return bool(selected) and (
            cursor.get("epoch") != selected["epoch"]
            or cursor.get("state", {}).get("export_digest") != selected["digest"]
        )

    def catching_up(self, cursor):
        return self.offline_pending(cursor) or super().catching_up(cursor)

    def _state_has_backlog(self, state):
        return (
            not state.get("mcp_checked", "items" in state)
            or bool(state.get("export_review"))
            or bool(state.get("replay_live"))
        )

    def pull(self, remote, cursor, *, progress=None):
        if self.offline_pending(cursor):
            return self.pull_offline(cursor, progress=progress)
        return super().pull(remote, cursor, progress=progress)

    def pull_offline(self, cursor, *, progress=None):
        return self._pull(cursor, self._read_export, progress=progress)

    def _read_export(self, settings, sync):
        selected = self.connections.dragon_export()
        if not selected or selected["epoch"] != settings["connection_id"]:
            raise DragonExportError(
                "Select a Dragon export for the current connection."
            )
        _, fingerprint, records = read_workspace_export(
            selected["path"], expected_digest=selected["digest"]
        )
        seen = sync.state.get("items", {})
        deleted = set(sync.state.get("dragon_deleted", []))
        historical = sync.state.setdefault("historical_versions", {})
        pending = set(sync.state.get("export_review", []))
        replay = sync.state.pop("replay_export", False)
        for key, item in sync.track(records.items(), "export records"):
            if key in seen or key in deleted:
                continue
            stamp = normalized_stamp(item.get("updatedAt"))
            previous = historical.get(key)
            if previous is not None and (
                stamp < previous or stamp == previous and not replay
            ):
                continue
            record = dragon_record(key.split("/", 1)[0], item)
            sync.add({**record, "historical_snapshot": True}, force=replay)
            historical[key] = stamp
            pending.add(key)
        sync.state.update(export_digest=fingerprint, export_review=sorted(pending))

    @staticmethod
    def failure(error):
        if isinstance(error, DragonExportError):
            return RetryablePull(str(error))
        return CloudAdapter.failure(error)

    @staticmethod
    def replay_cursor(cursor):
        """Replay filtered records without losing authority and deletion history."""
        state = dict(cursor.get("state", {}))
        state.pop("export_digest", None)
        state.update(replay_export=True, replay_live=sorted(state.get("items", {})))
        return {**cursor, "state": state, "backlog": True}


def read_dragon(request, settings, sync):
    previous = sync.state.get("items", {})
    latest = dict(previous)
    deleted = set(sync.state.get("dragon_deleted", []))
    pending = set(sync.state.get("export_review", []))
    replay = set(sync.state.get("replay_live", []))
    projects = {}
    tasks = {}

    def load(kind, inventory, **filters):
        result = dragon_tool(request, settings, f"{kind}_list", limit=50, **filters)
        page = rows(result, kind, required=True)
        inventory.update((item["id"], item) for item in page if item.get("id"))
        return len(page) >= 50 or result.get("truncated", False)

    capped = []
    if load("projects", projects):
        for status in ("active", "someday", "done"):
            if load("projects", projects, status=status):
                capped.append(f"{status} projects")
    if load("tasks", tasks):
        for status in ("todo", "doing", "waiting", "done"):
            for bucket in ("inbox", "next", "someday", "reference"):
                if load("tasks", tasks, status=status, bucket=bucket):
                    for category in sorted(
                        {
                            item.get("name")
                            for item in projects.values()
                            if item.get("name")
                        }
                    ):
                        load(
                            "tasks",
                            tasks,
                            status=status,
                            bucket=bucket,
                            category=category,
                        )
                    capped.append(f"{status} tasks in {bucket}")
    visible = {f"tasks/{key}" for key in tasks} | {
        f"projects/{key}" for key in projects
    }
    # Validate newly imported IDs first. For previously verified records that
    # fell off the bounded lists, rotate through direct authenticated reads.
    historical = set(sync.state.get("historical_versions", {}))
    outside = set(previous) - visible - pending
    regular = outside - historical
    rotating_candidates = sorted(outside & historical)
    last = sync.state.get("dragon_review_after", "")
    rotated = [key for key in rotating_candidates if key > last] + [
        key for key in rotating_candidates if key <= last
    ]
    recheck = sorted(pending - visible)[:12]
    rotating = rotated[: 12 - len(recheck)]
    if rotating:
        sync.state["dragon_review_after"] = rotating[-1]
    recheck.extend(rotating)
    recheck.extend(regular)
    work = [
        (kind, identity)
        for kind, items in (("projects", projects), ("tasks", tasks))
        for identity in sorted(
            set(items)
            | {key.split("/", 1)[1] for key in recheck if key.startswith(kind + "/")}
        )
    ]
    queued = len((pending | replay) - {f"{kind}/{identity}" for kind, identity in work})
    for kind, identity in sync.track(
        work, "tasks and projects", queued=queued, complete_inventory=not capped
    ):
        source_id = f"{kind}/{identity}"
        items = projects if kind == "projects" else tasks
        summary = items.get(identity) or {}
        stamp = summary.get("updatedAt")
        if (
            stamp
            and previous.get(source_id) == stamp
            and source_id in sync.inventory
            and source_id not in replay
        ):
            latest[source_id] = stamp
            continue
        try:
            item = dragon_tool(request, settings, f"{kind}_get", id=identity)
        except DragonRecordMissing:
            latest.pop(source_id, None)
            deleted.add(source_id)
            pending.discard(source_id)
            replay.discard(source_id)
            sync.remove(source_id)
            continue
        item = {**item, "id": identity}
        latest[source_id] = item.get("updatedAt")
        sync.add(dragon_record(kind, item), force=source_id in replay)
        deleted.discard(source_id)
        pending.discard(source_id)
        replay.discard(source_id)
    sync.state.update(
        items=latest,
        capped=capped,
        mcp_checked=True,
        dragon_deleted=sorted(deleted),
        replay_live=sorted(replay),
        export_review=sorted(pending),
    )
