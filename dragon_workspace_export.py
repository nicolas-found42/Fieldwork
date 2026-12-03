"""Read a user-selected Dragon tasks and projects export."""

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from cloud_adapters import normalized_stamp

MAX_EXPORT_BYTES = 32 * 1024 * 1024
RECORD_ID = re.compile(r"[A-Za-z0-9-]{1,80}")
COMMON_FIELDS = {"status", "due"}
TASK_FIELDS = {
    "title",
    "category",
    "notes",
    "context",
    "firstStep",
    "waitingOn",
    "followUp",
}
PROJECT_FIELDS = {"name", "outcome", "purpose"}
INCOMPATIBLE = "Choose a Dragon JSON export containing tasks and projects."


class DragonExportError(ValueError):
    pass


def _unique_object(members):
    result = {}
    for name, value in members:
        if name in result:
            raise DragonExportError(INCOMPATIBLE)
        result[name] = value
    return result


def _read_bytes(filename):
    path = Path(filename).expanduser()
    if not path.is_absolute() or path.suffix.casefold() != ".json":
        raise DragonExportError("Enter the absolute path to the Dragon JSON export.")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise DragonExportError("Choose a regular Dragon JSON export file.")
            if before.st_size > MAX_EXPORT_BYTES:
                raise DragonExportError("Choose a Dragon export smaller than 32 MB.")
            raw = stream.read(MAX_EXPORT_BYTES + 1)
            after = os.fstat(stream.fileno())
    except OSError:
        raise DragonExportError(
            "Fieldwork could not open the selected Dragon export."
        ) from None
    if len(raw) > MAX_EXPORT_BYTES:
        raise DragonExportError("Choose a Dragon export smaller than 32 MB.")
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise DragonExportError(
            "The Dragon export changed during the read. Select it again."
        )
    return path, raw


def _export_item(kind, entry):
    if (
        not isinstance(entry, dict)
        or set(entry) != {"id", "data"}
        or not isinstance(entry["id"], str)
        or not RECORD_ID.fullmatch(entry["id"])
        or not isinstance(entry["data"], dict)
    ):
        raise DragonExportError(INCOMPATIBLE)
    row = entry["data"]
    item = {"id": entry["id"]}
    fields = COMMON_FIELDS | (TASK_FIELDS if kind == "tasks" else PROJECT_FIELDS)
    for name in fields:
        value = row.get(name)
        if value is not None and not isinstance(value, str):
            raise DragonExportError(
                "The Dragon export contains an unsupported task or project field."
            )
        if value:
            item[name] = value
    title = item.get("title" if kind == "tasks" else "name")
    if not title or not title.strip():
        raise DragonExportError(
            "The Dragon export contains a task or project without a title."
        )
    for field in ("updatedAt", "createdAt"):
        value = row.get(field)
        if value is not None and not isinstance(value, str):
            raise DragonExportError(
                "The Dragon export contains an unsupported record date."
            )
        if value and not normalized_stamp(value):
            raise DragonExportError(
                "The Dragon export contains an invalid record date."
            )
    if stamp := (row.get("updatedAt") or row.get("createdAt")):
        item["updatedAt"] = stamp
    if kind == "tasks":
        people = row.get("people")
        steps = row.get("steps")
        people = [] if people is None else people
        steps = [] if steps is None else steps
        if not isinstance(people, list) or any(
            not isinstance(name, str) for name in people
        ):
            raise DragonExportError(
                "The Dragon export contains an unsupported task participant."
            )
        if not isinstance(steps, list) or any(
            not isinstance(step, dict)
            or not isinstance(step.get("text"), str)
            or type(step.get("done", False)) is not bool
            for step in steps
        ):
            raise DragonExportError(
                "The Dragon export contains an unsupported task step."
            )
        item["people"] = people
        item["steps"] = [
            {"text": step["text"], "done": step.get("done", False)} for step in steps
        ]
    return item


def read_workspace_export(filename, *, expected_digest=None):
    path, raw = _read_bytes(filename)
    digest = hashlib.sha256(raw).hexdigest()
    if expected_digest and digest != expected_digest:
        raise DragonExportError(
            "The Dragon export changed. Confirm the file in Connections to import it."
        )
    try:
        document = json.loads(raw, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        raise DragonExportError(INCOMPATIBLE) from None
    if not isinstance(document, dict) or set(document) != {"tasks", "projects"}:
        raise DragonExportError(INCOMPATIBLE)
    records = {}
    for kind in ("tasks", "projects"):
        if not isinstance(document[kind], list):
            raise DragonExportError(INCOMPATIBLE)
        for raw_item in document[kind]:
            item = _export_item(kind, raw_item)
            key = f"{kind}/{item['id']}"
            if key in records:
                raise DragonExportError(
                    "The Dragon export contains duplicate record IDs."
                )
            records[key] = item
    return str(path), digest, records
