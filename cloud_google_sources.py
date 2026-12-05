"""Gmail, Calendar, and Drive read adapters using Google provider cursors."""

import base64
import io
import json
import posixpath
import re
import zipfile
from email.utils import getaddresses
from xml.etree import ElementTree

from cloud_adapters import (
    CloudAdapter,
    continuation,
    data,
    escaped,
    list_option,
    normalized_stamp,
    people,
    plain_html,
    record,
    rows,
    tombstone,
)
from cloud_http import ProviderError

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR = "https://www.googleapis.com/calendar/v3"
DRIVE = "https://www.googleapis.com/drive/v3"
DRIVE_IMPORT_BATCH = 10
DRIVE_EXPORT_TIMEOUT = 60
DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"
GMAIL_TRAVEL_QUERY = (
    '{subject:confirmation subject:confirmed subject:booking subject:reservation '
    'subject:itinerary subject:"e-ticket"}'
)
BOOKING_SUBJECT = re.compile(
    r"\b(?:confirmation|confirmed|booking|reservation|itinerary|e-ticket)\b", re.IGNORECASE
)
TRAVEL_CONTENT = re.compile(
    r"\b(?:flight|hotel|airline|boarding pass|passenger|departure airport|arrival airport|check-in)\b",
    re.IGNORECASE,
)


DRIVE_FIELDS = (
    "id,name,mimeType,description,modifiedTime,webViewLink,trashed,size,"
    "owners(displayName,emailAddress),version"
)
WORKSPACE_DOCUMENTS = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    ),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    ),
}
OFFICE_DOCUMENTS = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "word",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xl",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "ppt",
}
DRIVE_DOCUMENTS = (
    set(WORKSPACE_DOCUMENTS)
    | set(OFFICE_DOCUMENTS)
    | {
        "text/plain",
        "text/markdown",
        "text/csv",
    }
)


def google_pages(request, url, params=None):
    query = dict(params or {})
    seen = set()
    while True:
        page = data(request(url, query=query))
        yield page
        after = continuation(page.get("nextPageToken"), seen)
        if not after:
            return
        query["pageToken"] = after


def _decode(payload):
    if not payload:
        return ""
    try:
        return base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode(
            errors="replace"
        )
    except (TypeError, ValueError):
        return ""


def gmail_body(part, attachment=None):
    if part.get("filename"):
        return ""
    kind = part.get("mimeType", "")
    body = part.get("body") or {}
    if kind in ("text/html", "text/plain"):
        raw = body.get("data")
        if not raw and body.get("attachmentId") and attachment:
            raw = attachment(body["attachmentId"])
        text = _decode(raw)
        return plain_html(text) if kind == "text/html" else text
    parts = part.get("parts", [])
    if kind == "multipart/alternative":
        parts = sorted(parts, key=lambda item: item.get("mimeType") != "text/plain")
        return next(
            (value for child in parts if (value := gmail_body(child, attachment))), ""
        )
    return "\n\n".join(
        value for child in parts if (value := gmail_body(child, attachment))
    )


def gmail_thread(request, identity, own_email):
    thread = data(
        request(f"{GMAIL}/threads/{escaped(identity)}", query={"format": "full"})
    )
    content, contacts, times = [], [], []
    title = "Email thread"
    travel_confirmation = False
    for message in rows(thread, "messages"):
        part = message.get("payload") or {}
        headers = {
            str(header["name"]).casefold(): header.get("value", "")
            for header in part.get("headers", [])
            if isinstance(header, dict) and "name" in header
        }
        labels = set(message.get("labelIds", []))
        if labels & {"DRAFT", "SPAM", "TRASH"}:
            continue
        groups = getaddresses([headers.get(name, "") for name in ("from", "to", "cc")])
        sender = groups[0][1].casefold() if groups else ""
        category = ""
        if headers.get("list-unsubscribe") or headers.get(
            "precedence", ""
        ).casefold() in ("list", "bulk"):
            category = "newsletter"
        elif headers.get("auto-submitted", "").casefold() not in (
            "",
            "no",
        ) or sender.startswith(
            ("no-reply@", "noreply@", "mailer-daemon@", "notifications@")
        ):
            category = "automation"
        subject = headers.get("subject", "")
        maybe_travel = BOOKING_SUBJECT.search(subject) and "CATEGORY_PROMOTIONS" not in labels
        if category == "newsletter" or (category and not maybe_travel):
            continue

        def attachment(attachment_id, message_id=message["id"]):
            return data(
                request(
                    f"{GMAIL}/messages/{escaped(message_id)}/attachments/{escaped(attachment_id)}"
                )
            ).get("data")

        body = gmail_body(part, attachment) or message.get("snippet", "")
        booking = bool(maybe_travel and TRAVEL_CONTENT.search(subject + "\n" + body))
        if category and not booking:
            continue
        travel_confirmation |= booking
        contacts.extend({"name": name, "email": email} for name, email in groups)
        times.append(normalized_stamp(message.get("internalDate")))
        title = subject or title
        section = [f"From: {headers.get('from', '')}", f"To: {headers.get('to', '')}"]
        if headers.get("cc"):
            section.append(f"Cc: {headers['cc']}")
        if times[-1]:
            section.append(f"Date: {times[-1]}")
        content.append("\n".join(section) + "\n\n" + body)
    if not content:
        return None
    return record(
        identity,
        "email",
        title,
        "\n\n---\n\n".join(content),
        stamp=max(times, default=""),
        participants=() if travel_confirmation else people(contacts, excluded=own_email),
        url=f"https://mail.google.com/mail/?authuser={escaped(own_email)}#all/{escaped(identity)}",
        classification="travel_confirmation" if travel_confirmation else "correspondence",
    )


def read_gmail(request, settings, sync):
    profile = data(request(f"{GMAIL}/profile"))
    own_email = profile.get("emailAddress", "")
    cursor = sync.state.get("history")
    pending_history = sync.state.get("gmail_history_pages")
    full_sync = None
    seen = None
    if cursor:
        try:
            identities, high_water, pending_history = gmail_history_page(
                request, cursor, pending_history
            )
        except ProviderError as error:
            if error.status != 404:
                raise
            cursor = ""
            sync.state.pop("history", None)
            sync.state.pop("gmail_history_pages", None)
    if cursor and not sync.state.get("travel_confirmations"):
        identities.update(gmail_confirmation_page(request, sync.state))
    if not cursor:
        full_sync = sync.state.get("gmail_backfill") or {
            "baseline": profile.get("historyId"),
            "next": "",
            "seen": [],
        }
        high_water = full_sync["baseline"]
        if not high_water:
            raise ProviderError("Gmail did not return a synchronization cursor.")
        options = {"maxResults": 50}
        if full_sync["next"]:
            options["pageToken"] = full_sync["next"]
        try:
            page = data(request(f"{GMAIL}/threads", query=options))
        except ProviderError as error:
            if not full_sync["next"] or error.status not in (400, 404, 410):
                raise
            # Expired mailbox enumeration tokens can safely restart from the head.
            sync.state.pop("gmail_backfill", None)
            return read_gmail(request, settings, sync)
        identities = {item["id"] for item in rows(page, "threads") if item.get("id")}
        seen = set(full_sync["seen"])
        estimate = page.get("resultSizeEstimate", full_sync.get("total"))
        total = estimate if isinstance(estimate, int) and estimate >= 0 else None
        sync.report_backfill(len(seen), "threads", total, estimated=total is not None)
    for identity in sorted(identities):
        try:
            result = gmail_thread(request, identity, own_email)
        except ProviderError as error:
            if error.status != 404:
                raise
            result = None
        if result:
            sync.add(result)
        else:
            sync.remove(identity)
        if seen is not None:
            seen.add(identity)
            sync.report_backfill(
                len(seen), "threads", total, estimated=total is not None
            )
    if full_sync is not None:
        tokens = set(full_sync.get("tokens", ()))
        if full_sync["next"]:
            tokens.add(full_sync["next"])
        next_page = continuation(page.get("nextPageToken"), tokens)
        if next_page:
            sync.state["gmail_backfill"] = {
                "baseline": high_water,
                "next": next_page,
                "seen": sorted(seen),
                "tokens": sorted(tokens),
                "total": total,
            }
            return
        sync.report_backfill(len(seen), "threads", len(seen))
        sync.reconcile(seen)
        sync.state.pop("gmail_backfill", None)
        sync.state["gmail_initial_delta"] = True
        sync.state["travel_confirmations"] = 1
        sync.state.pop("travel_confirmation_page", None)
    elif pending_history:
        sync.state["gmail_history_pages"] = pending_history
        return
    else:
        sync.state.pop("gmail_initial_delta", None)
        sync.state.pop("gmail_history_pages", None)
    sync.state["history"] = high_water


def gmail_confirmation_page(request, state):
    options = {"q": GMAIL_TRAVEL_QUERY, "maxResults": 50}
    token = state.get("travel_confirmation_page")
    if token:
        options["pageToken"] = token
    try:
        page = data(request(f"{GMAIL}/threads", query=options))
    except ProviderError as error:
        if not token or error.status not in (400, 404, 410):
            raise
        state.pop("travel_confirmation_page")
        return gmail_confirmation_page(request, state)
    next_page = continuation(page.get("nextPageToken"), {token} if token else set())
    if next_page:
        state["travel_confirmation_page"] = next_page
    else:
        state["travel_confirmations"] = 1
        state.pop("travel_confirmation_page", None)
    return {item["id"] for item in rows(page, "threads") if item.get("id")}


def gmail_history_page(request, cursor, pending):
    query = {"startHistoryId": cursor, "maxResults": 50}
    if pending:
        query["pageToken"] = pending["next"]
    try:
        page = data(request(f"{GMAIL}/history", query=query))
    except ProviderError as error:
        if not pending or error.status != 400:
            raise
        return gmail_history_page(request, cursor, None)
    identities = set()
    for entry in rows(page, "history"):
        identities.update(
            item["threadId"] for item in rows(entry, "messages") if item.get("threadId")
        )
        for name in (
            "messagesAdded",
            "messagesDeleted",
            "labelsAdded",
            "labelsRemoved",
        ):
            identities.update(
                item["message"]["threadId"]
                for item in rows(entry, name)
                if isinstance(item.get("message"), dict)
                and item["message"].get("threadId")
            )
    tokens = set(pending["tokens"]) if pending else set()
    next_page = continuation(page.get("nextPageToken"), tokens)
    return (
        identities,
        page.get("historyId", cursor),
        {"next": next_page, "tokens": sorted(tokens)} if next_page else None,
    )


def calendar_record(calendar, item):
    identity = f"{calendar}/{item['id']}"
    if item.get("status") == "cancelled":
        return tombstone(identity)
    start = item.get("start", {})
    end = item.get("end", {})
    entries = [
        ("Starts", start.get("dateTime") or start.get("date")),
        ("Ends", end.get("dateTime") or end.get("date")),
        ("Location", item.get("location")),
        (
            "Organizer",
            item.get("organizer", {}).get("displayName")
            or item.get("organizer", {}).get("email"),
        ),
    ]
    details = [f"{name}: {value}" for name, value in entries if value]
    notes = plain_html(item.get("description", ""))
    if notes:
        details += ["", notes]
    participants = people(
        [
            attendee
            for attendee in item.get("attendees", [])
            if not attendee.get("self")
        ],
    )
    return record(
        identity,
        "meetings",
        item.get("summary") or "Calendar event",
        "\n".join(details),
        url=item.get("htmlLink", ""),
        stamp=item.get("updated"),
        participants=participants,
    )


def read_calendar(request, settings, sync):
    calendars = list(list_option(settings.get("calendar_ids")))
    if not calendars:
        calendars = [
            item["id"]
            for page in google_pages(request, f"{CALENDAR}/users/me/calendarList")
            for item in rows(page, "items")
            if item.get("id")
        ]
    calendars = sorted(set(calendars))
    previous = sync.state.get("calendars", {})
    checkpoints = sync.state.get("calendar_pages", {})
    backfilling = bool(checkpoints or set(calendars) - previous.keys())
    finished = (
        (set(calendars) & previous.keys()) - checkpoints.keys()
        if backfilling
        else set()
    )
    estimate = sync.state.get("calendar_backfill_estimate", {}) if backfilling else {}
    if backfilling and estimate.get("calendars") != calendars:
        sync.report_backfill(len(finished), "calendars", len(calendars))
        estimate = {
            "calendars": calendars,
            "counts": calendar_event_counts(request, calendars),
        }
    counts = estimate.get("counts")
    prior_scanned = sync.state.get("calendar_backfill_scanned", {})
    scanned = (
        {
            calendar: prior_scanned[calendar]
            for calendar in calendars
            if calendar in prior_scanned
        }
        if counts
        else {}
    )
    if counts:
        for calendar in calendars:
            scanned.setdefault(
                calendar,
                counts[calendar]
                if calendar in finished
                else len(checkpoints.get(calendar, {}).get("seen", ())),
            )

    def report_progress():
        if counts:
            sync.report_backfill(
                sum(scanned.values()), "events", sum(counts.values()), estimated=True
            )
        else:
            sync.report_backfill(len(finished), "calendars", len(calendars))

    report_progress()
    latest, pending = {}, {}
    for calendar in calendars:
        url = f"{CALENDAR}/calendars/{escaped(calendar)}/events"
        options = {"showDeleted": "true", "maxResults": 100}
        cursor = previous.get(calendar)
        checkpoint = checkpoints.get(calendar)
        try:
            changes, token, next_page = calendar_page(
                request, url, options, calendar, cursor, checkpoint
            )
        except ProviderError as error:
            if error.status == 410 and (cursor or checkpoint):
                cursor = None
                checkpoint = None
                if counts:
                    scanned[calendar] = 0
                changes, token, next_page = calendar_page(
                    request, url, options, calendar, cursor, checkpoint
                )
            else:
                raise
        for row in changes:
            if row.get("deleted"):
                sync.remove(row["source_id"])
            else:
                sync.add(row)
        if next_page:
            pending[calendar] = next_page
            finished.discard(calendar)
        elif not cursor:
            sync.reconcile(
                set(checkpoint.get("seen", ()) if checkpoint else ())
                | {row["source_id"] for row in changes},
                belongs=lambda key, calendar=calendar: (
                    key.rsplit("/", 1)[0] == calendar
                ),
            )
        if not next_page:
            finished.add(calendar)
        if counts and not cursor:
            scanned[calendar] += len(changes)
        report_progress()
        if token:
            latest[calendar] = token
    allowed = {*latest, *pending}
    sync.reconcile(set(), belongs=lambda key: key.rsplit("/", 1)[0] not in allowed)
    sync.state["calendars"] = latest
    sync.state["calendar_pages"] = pending
    if pending and estimate:
        sync.state.update(
            calendar_backfill_estimate=estimate, calendar_backfill_scanned=scanned
        )
    else:
        sync.state.pop("calendar_backfill_estimate", None)
        sync.state.pop("calendar_backfill_scanned", None)


def calendar_event_counts(request, calendars):
    pages_left = 24
    result = {}
    for calendar in calendars:
        url = f"{CALENDAR}/calendars/{escaped(calendar)}/events"
        ids = set()
        try:
            for page in google_pages(
                request,
                url,
                {
                    "showDeleted": "true",
                    "maxResults": 2500,
                    "fields": "nextPageToken,items(id)",
                },
            ):
                ids.update(row["id"] for row in rows(page, "items") if row.get("id"))
                pages_left -= 1
                if not pages_left:
                    return None
        except ProviderError as error:
            if error.status == 429 or error.retry_after:
                raise
            return None
        result[calendar] = len(ids)
    return result


def calendar_page(request, url, options, calendar, cursor, checkpoint):
    if cursor:
        options = {**options, "syncToken": cursor}
    if checkpoint:
        options = {**options, "pageToken": checkpoint["next"]}
    page = data(request(url, query=options))
    changes = [
        calendar_record(calendar, item)
        for item in rows(page, "items")
        if item.get("id")
    ]
    tokens = set(checkpoint["tokens"]) if checkpoint else set()
    next_page = continuation(page.get("nextPageToken"), tokens)
    if next_page:
        pending = {"next": next_page, "tokens": sorted(tokens)}
        if not cursor:
            pending["seen"] = sorted(
                set(checkpoint.get("seen", ()) if checkpoint else ())
                | {row["source_id"] for row in changes}
            )
        return changes, cursor, pending
    latest = page.get("nextSyncToken")
    if not latest:
        raise ProviderError("Google Calendar did not return a synchronization cursor.")
    return changes, latest, None


def office_text(raw, kind):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            if (
                sum(
                    member.file_size
                    for member in package.infolist()
                    if member.filename.endswith(".xml")
                )
                > 48 * 1024 * 1024
            ):
                raise ProviderError("A downloaded document is too large to import.")

            filenames = set(package.namelist())

            def xml(path):
                with package.open(path) as member:
                    content = member.read(16 * 1024 * 1024 + 1)
                if len(content) > 16 * 1024 * 1024:
                    raise ProviderError(
                        "A downloaded document section is too large to import."
                    )
                return ElementTree.fromstring(content)

            def relationships(part, kind):
                folder, filename = posixpath.split(part)
                path = posixpath.join(folder, "_rels", filename + ".rels")
                if path not in filenames:
                    return {}
                targets = {}
                for item in xml(path):
                    target = item.get("Target", "")
                    if (
                        not item.get("Type", "").endswith("/" + kind)
                        or item.get("TargetMode") == "External"
                    ):
                        continue
                    target = (
                        target.lstrip("/")
                        if target.startswith("/")
                        else posixpath.normpath(posixpath.join(folder, target))
                    )
                    if target in filenames and item.get("Id"):
                        targets[item.get("Id")] = target
                return targets

            def relationship_id(element):
                return next(
                    (
                        value
                        for key, value in element.attrib.items()
                        if key.endswith("}id")
                    ),
                    "",
                )

            def numbered(pattern):
                return sorted(
                    (int(match[1]), path)
                    for path in filenames
                    if (match := re.fullmatch(pattern, path))
                )

            if kind == "word":
                root = xml("word/document.xml")
                return "\n".join(
                    "".join(node.text or "" for node in group.iterfind(".//{*}t"))
                    for group in root.iterfind(".//{*}p")
                )
            if kind == "ppt":
                presentation = "ppt/presentation.xml"
                slides = relationships(presentation, "slide")
                ordered = (
                    [
                        slides[identity]
                        for item in xml(presentation).iterfind(".//{*}sldId")
                        if (identity := relationship_id(item)) in slides
                    ]
                    if presentation in filenames
                    else []
                )
                if not ordered:
                    ordered = [
                        path for _, path in numbered(r"ppt/slides/slide(\d+)\.xml")
                    ]
                sections = []
                for number, path in enumerate(ordered, 1):
                    details = "\n".join(
                        node.text or "" for node in xml(path).iterfind(".//{*}t")
                    )
                    sections.append(f"Slide {number}\n{details}")
                    notes = next(iter(relationships(path, "notesSlide").values()), "")
                    if not notes and not slides:
                        slide_number = re.search(r"slide(\d+)\.xml$", path)
                        candidate = (
                            f"ppt/notesSlides/notesSlide{slide_number[1]}.xml"
                            if slide_number
                            else ""
                        )
                        notes = candidate if candidate in filenames else ""
                    if notes:
                        content = "\n".join(
                            node.text or "" for node in xml(notes).iterfind(".//{*}t")
                        )
                        sections.append(f"Notes for slide {number}\n{content}")
                return "\n\n".join(sections)
            shared = []
            if "xl/sharedStrings.xml" in filenames:
                shared = [
                    "".join(t.text or "" for t in item.iterfind(".//{*}t"))
                    for item in xml("xl/sharedStrings.xml").iterfind(".//{*}si")
                ]
            workbook = "xl/workbook.xml"
            worksheets = relationships(workbook, "worksheet")
            declared = list(xml(workbook).iterfind(".//{*}sheet"))
            ordered = [
                (sheet.get("name", ""), worksheets[identity])
                for sheet in declared
                if (identity := relationship_id(sheet)) in worksheets
            ]
            if not ordered and not worksheets:
                ordered = [
                    (
                        declared[number - 1].get("name", "")
                        if number <= len(declared)
                        else f"Sheet {number}",
                        path,
                    )
                    for number, path in numbered(r"xl/worksheets/sheet(\d+)\.xml")
                ]
            sections = []
            for name, path in ordered:
                lines = [name]
                for row in xml(path).iterfind(".//{*}row"):
                    cells = []
                    for cell in row.findall("{*}c"):
                        value = cell.findtext("{*}v") or cell.findtext(".//{*}t") or ""
                        if (
                            cell.get("t") == "s"
                            and value.isdigit()
                            and int(value) < len(shared)
                        ):
                            value = shared[int(value)]
                        address = cell.get("r", "")
                        cells.append(
                            f"{address}: {value}" if address and value else value
                        )
                    lines.append(" | ".join(cells).strip())
                sections.append("\n".join(lines))
            return "\n\n".join(sections)
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError):
        raise ProviderError(
            "A downloaded Office document could not be parsed."
        ) from None


DRIVE_CONTENT_UNAVAILABLE = "[The provider did not make this document's contents available for download.]"


def drive_record(request, file):
    identity = file["id"]
    endpoint = f"{DRIVE}/files/{escaped(identity)}"
    mime = file.get("mimeType", "")
    export = WORKSPACE_DOCUMENTS.get(mime)
    url = (
        file.get("webViewLink")
        or f"https://drive.google.com/open?id={escaped(identity)}"
    )
    try:
        if export:
            raw = request(
                f"{endpoint}/export",
                query={"mimeType": export},
                response="bytes",
                timeout=DRIVE_EXPORT_TIMEOUT,
            )
        else:
            raw = request(
                endpoint,
                query={"alt": "media", "supportsAllDrives": "true"},
                response="bytes",
            )
        dialect = OFFICE_DOCUMENTS.get(export or mime)
        body = (
            office_text(raw, dialect)
            if dialect
            else raw.decode("utf-8-sig", errors="replace")
        )
    except ProviderError as error:
        if error.status in (404, 410):
            return tombstone(identity)
        if error.status != 403 and "download" not in str(error).lower():
            raise
        body = DRIVE_CONTENT_UNAVAILABLE
    if file.get("description"):
        body = f"{file['description']}\n\n{body}"
    return record(
        identity,
        "docs",
        file.get("name"),
        body,
        url=url,
        stamp=file.get("modifiedTime"),
        participants=people(file.get("owners", [])),
    )


def drive_folder_inventory(request, folders):
    pending = {}
    for identity in folders:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", identity) or identity == "root":
            raise ProviderError("Select specific Google Drive folders in Connections.")
        folder = data(
            request(
                f"{DRIVE}/files/{escaped(identity)}",
                query={
                    "fields": "id,mimeType,trashed,driveId",
                    "supportsAllDrives": "true",
                },
            )
        )
        if folder.get("mimeType") != DRIVE_FOLDER_MIME or folder.get("trashed"):
            raise ProviderError("A selected Google Drive item is no longer a folder.")
        pending[identity] = folder.get("driveId")
    visited = set()
    files = {}
    types = " or ".join(
        f"mimeType = '{kind}'" for kind in sorted(DRIVE_DOCUMENTS | {DRIVE_FOLDER_MIME})
    )
    while pending:
        folder, drive = pending.popitem()
        if folder in visited:
            continue
        visited.add(folder)
        query = {
            "q": f"'{folder}' in parents and trashed = false and ({types})",
            "fields": f"nextPageToken,incompleteSearch,files({DRIVE_FIELDS},parents)",
            "pageSize": 1000,
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
            **(
                {"corpora": "drive", "driveId": drive} if drive else {"corpora": "user"}
            ),
        }
        for page in google_pages(request, f"{DRIVE}/files", query):
            if page.get("incompleteSearch"):
                raise ProviderError(
                    "Google Drive returned an incomplete folder inventory."
                )
            for item in rows(page, "files", required=True):
                identity = item.get("id", "")
                if (
                    not re.fullmatch(r"[A-Za-z0-9_-]+", identity)
                    or folder not in item.get("parents", ())
                    or item.get("trashed")
                ):
                    continue
                if item.get("mimeType") == DRIVE_FOLDER_MIME:
                    pending.setdefault(identity, drive)
                elif item.get("mimeType") in DRIVE_DOCUMENTS:
                    files[identity] = item
    return files


def read_drive(request, settings, sync):
    folders = list_option(settings.get("source_folder_ids"))
    if not folders:
        return
    files = drive_folder_inventory(request, folders)
    versions = {
        identity: str(
            file.get("version")
            or file.get("modifiedTime")
            or json.dumps(file, sort_keys=True)
        )
        for identity, file in files.items()
    }
    previous = sync.state.get("drive_file_versions", {})
    checked = {
        identity: version
        for identity, version in versions.items()
        if previous.get(identity) == version
    }
    pending = sorted(files.keys() - checked.keys())
    sync.report_backfill(len(checked), "files", len(files))
    sync.reconcile(files)
    for identity in pending[:DRIVE_IMPORT_BATCH]:
        try:
            row = drive_record(request, files[identity])
        except ProviderError as error:
            retry = CloudAdapter.failure(error)
            if not retry:
                raise
            sync.retry = retry
            break
        if row.get("deleted"):
            sync.remove(identity)
        else:
            sync.add(row)
        checked[identity] = versions[identity]
        sync.report_backfill(len(checked), "files", len(files))
    sync.state.update(
        drive_file_versions=checked, drive_pending=len(files) - len(checked)
    )
