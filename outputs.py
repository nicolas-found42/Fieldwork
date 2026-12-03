"""Offline output contracts, local file exports, and simulated approval payloads."""

import json
import re
from dataclasses import dataclass
from unicodedata import normalize

from renders import render_deck, render_document, render_pdf


@dataclass(frozen=True)
class OutputType:
    label: str
    destination: str
    formats: tuple[str, ...]


OUTPUTS = {
    "email": OutputType("Follow-up email", "Gmail drafts", ("md",)),
    "brief": OutputType("Internal brief", "Drive documents", ("md", "docx")),
    "partner_brief": OutputType(
        "Partner brief",
        "Drive documents",
        ("md", "docx"),
    ),
    "white_paper": OutputType(
        "White paper",
        "Drive documents",
        ("md", "docx", "pdf"),
    ),
    "deck": OutputType(
        "Sales presentation",
        "Google Slides",
        ("md", "pptx"),
    ),
    "messaging": OutputType(
        "Messaging and positioning",
        "Notion",
        ("md",),
    ),
    "task": OutputType(
        "Tasks and follow-ups",
        "Taming the Dragon",
        ("json", "md"),
    ),
    "crm_note": OutputType(
        "CRM notes",
        "HubSpot notes",
        ("json", "md"),
    ),
}

MIME_TYPES = {
    "md": "text/markdown",
    "json": "application/json",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

MAILBOX = re.compile(
    r"[^@\s<>,;\x00-\x1f\x7f]+@[^@\s<>,;\x00-\x1f\x7f]+\.[^@\s<>,;.\x00-\x1f\x7f]+"
)
NOTE_MARKER = re.compile(
    r"^\s*(?:\*\*)?speaker notes\s*(?::|\*\*|$)\s*(?:\*\*)?\s*", re.IGNORECASE
)
WIKILINK = re.compile(r"\[\[([^\]\n|]+)(?:\|[^\]\n]*)?\]\]")
INLINE_REFERENCE = re.compile(r"[ \t]*" + WIKILINK.pattern)
LIST_MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
TASK_LABEL = re.compile(r"^task:\s*", re.IGNORECASE)
COMMITMENT = re.compile(
    r"^\s*(?:I|We)\s*(?:will\s+|['’]ll\s+)"
    r"(?P<action>(?:send|share|deliver|provide|schedule|prepare|review|draft|"
    r"follow up|confirm|update|submit|arrange|book|call|email|introduce|check|ask|"
    r"collect|return|bring|reach out|reply|reserve|research|write)\b.*)",
    re.IGNORECASE,
)
DUE_SUFFIX = re.compile(
    r"\s+(?:by|on)\s+((?:Mon(?:day)?|Tue(?:sday)?|Wed(?:nesday)?|Thu(?:rsday)?|"
    r"Fri(?:day)?|Sat(?:urday)?|Sun(?:day)?|tomorrow|tonight|noon|"
    r"\d{4}-\d{2}-\d{2}|end of day)\b.*)$",
    re.IGNORECASE,
)
QUOTED = re.compile(r'“[^”]*”|"[^"]*"')
SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def source_ids(pack):
    return list(dict.fromkeys(record["id"] for record in pack))


def _entry(line, known_sources):
    citations = [item for item in WIKILINK.findall(line) if item in known_sources]
    clean = LIST_MARKER.sub("", WIKILINK.sub("", line)).strip()
    return clean, list(dict.fromkeys(citations))


def _action_lines(line, structured):
    if structured:
        yield TASK_LABEL.sub("", line), False
        return
    quotes = iter(QUOTED.finditer(line))
    quoted = next(quotes, None)
    start = 0
    for boundary in (*SENTENCE_BOUNDARY.finditer(line), None):
        if boundary:
            position = boundary.start()
            while quoted and quoted.end() <= position:
                quoted = next(quotes, None)
            if quoted and quoted.start() < position < quoted.end():
                continue
        sentence = line[start : boundary.start()] if boundary else line[start:]
        if match := COMMITMENT.match(sentence):
            yield match["action"], True
        if boundary:
            start = boundary.end()


def task_items(draft, evidence, explicit=False):
    """Recognize explicit task rows and direct commitments in reviewed copy."""
    items = {}
    for line in draft.splitlines():
        content, citations = _entry(line, evidence)
        if not content or content.startswith(("#", ">")):
            continue
        structured = explicit and bool(
            LIST_MARKER.match(line) or TASK_LABEL.match(content)
        )
        for action, commitment in _action_lines(content, structured):
            label, *fields = action.split("|")
            details = {
                key.strip().casefold(): value.strip()
                for field in fields
                if ":" in field
                for key, value in [field.split(":", 1)]
            }
            title = label.strip().rstrip(".!")
            due = details.get("due") or ""
            if (commitment or structured) and (suffix := DUE_SUFFIX.search(title)):
                title = title[: suffix.start()]
                due = due or suffix[1]
            if not title:
                continue
            owner = details.get("owner", "self" if commitment else "")
            key = (title.casefold(), due.casefold(), owner.casefold())
            task = items.setdefault(
                key,
                {
                    "title": title[0].upper() + title[1:],
                    "due": due,
                    "owner": owner,
                    "source_ids": [],
                },
            )
            task["source_ids"] = list(dict.fromkeys(task["source_ids"] + citations))
    return list(items.values())


def _notes(draft, evidence):
    return [
        {"text": content, "source_ids": citations}
        for line in draft.splitlines()
        for content, citations in [_entry(line, evidence)]
        if content and not content.startswith("#")
    ]


def _slides(draft, title):
    slides = []
    slide = {"title": title, "bullets": [], "notes": ""}
    speaking = False
    for line in draft.splitlines():
        line = line.strip()
        if not line or line.startswith("# "):
            continue
        if line.startswith("## "):
            if slide["bullets"] or slide["notes"]:
                slides.append(slide)
            slide = {"title": line[3:].strip(), "bullets": [], "notes": ""}
            speaking = False
            continue
        marker = NOTE_MARKER.match(line)
        if marker:
            speaking = True
            line = line[marker.end() :]
        if line and speaking:
            slide["notes"] += ("\n" if slide["notes"] else "") + line.strip("* ")
        elif line:
            slide["bullets"].append(LIST_MARKER.sub("", line))
    if slide["bullets"] or slide["notes"] or not slides:
        slides.append(slide)
    return slides


def destination(kind, *, send_email=False):
    return "Gmail sent" if kind == "email" and send_email else OUTPUTS[kind].destination


def email_recipients(account):
    """Expose only checked address fields from the selected vault account."""
    mailboxes = {}
    for contact in [account, *account.get("contacts", ())]:
        email = contact.get("email", "").strip()
        if MAILBOX.fullmatch(email):
            mailboxes.setdefault(
                email.casefold(), {"email": email, "person": contact.get("person", "")}
            )
    return list(mailboxes.values())


def normalize_email_headers(account, title, overrides=None):
    options = email_recipients(account)
    addresses = {option["email"].casefold(): option["email"] for option in options}
    if overrides is None:
        return {"to": next(iter(addresses.values()), ""), "cc": [], "subject": title}
    to = overrides.get("to")
    cc = overrides.get("cc", [])
    subject = overrides.get("subject")
    if not isinstance(to, str) or to.casefold() not in addresses:
        raise ValueError("Choose a recipient from this account's vault contacts.")
    if not isinstance(cc, list) or any(
        not isinstance(address, str) or address.casefold() not in addresses
        for address in cc
    ):
        raise ValueError("Choose Cc recipients from this account's vault contacts.")
    selected = {address.casefold() for address in cc}
    if to.casefold() in selected or len(selected) != len(cc):
        raise ValueError("Choose each recipient once, either in To or in Cc.")
    if (
        not isinstance(subject, str)
        or not 0 < len(subject.strip()) <= 200
        or len(subject.splitlines()) > 1
        or any(ord(character) < 32 or ord(character) == 127 for character in subject)
    ):
        raise ValueError("Enter a subject with 1 to 200 characters on one line.")
    if WIKILINK.search(subject):
        raise ValueError("Use a plain-text subject without vault links.")
    return {
        "to": addresses[to.casefold()],
        "cc": [addresses[address.casefold()] for address in cc],
        "subject": subject.strip(),
    }


def output_metadata(
    kind,
    account,
    title,
    draft,
    pack,
    *,
    send_email=False,
    headers=None,
    verified_source_ids=None,
):
    spec = OUTPUTS[kind]
    evidence = source_ids(pack)
    cited = list(
        dict.fromkeys(
            identity for identity in WIKILINK.findall(draft) if identity in evidence
        )
    )
    if verified_source_ids:
        cited = [identity for identity in verified_source_ids if identity in evidence]
    formats = list(spec.formats)
    unavailable = {}
    if "pdf" in formats:
        try:
            draft.encode("cp1252")
        except UnicodeEncodeError:
            formats.remove("pdf")
            unavailable["pdf"] = (
                "This PDF font cannot represent part of the draft. Download the Word file to preserve all characters."
            )
    metadata = {
        "destination": destination(kind, send_email=send_email),
        "formats": formats,
        "unavailable_formats": unavailable,
        "source_ids": cited or evidence,
        "tasks": task_items(draft, evidence, explicit=kind == "task"),
    }
    if kind == "email":
        try:
            envelope = normalize_email_headers(account, title, headers)
        except ValueError as exc:
            envelope = normalize_email_headers(account, title)
            metadata["delivery_issue"] = str(exc)
        if not envelope["to"]:
            metadata["delivery_issue"] = (
                "Sync a recipient email address before approving this draft."
            )
        metadata.update(envelope, recipient_options=email_recipients(account))
    if kind == "deck":
        metadata["slides"] = _slides(draft, title)
    if kind == "crm_note":
        metadata["notes"] = _notes(draft, evidence)
    return metadata


def approval_payloads(job, account, *, send_email=False, verified_source_ids=None):
    """Describe provider operations. The caller records them only after approval."""
    kind, title, body = (job[key] for key in ("kind", "title", "body"))
    meta = output_metadata(
        kind,
        account,
        title,
        body,
        job["pack"],
        send_email=send_email,
        headers=job.get("email_headers"),
        verified_source_ids=verified_source_ids,
    )
    if issue := meta.get("delivery_issue"):
        raise ValueError(issue)
    base = {
        "kind": kind,
        "title": title,
        "body": body,
        "source_ids": meta["source_ids"],
        "mode": "simulated",
    }
    dragon = {
        **base,
        "operation": "add_to_work_plan",
        "tasks": meta["tasks"],
    }
    if kind == "task":
        hubspot = {
            **base,
            "operation": "create_tasks",
            "tasks": meta["tasks"],
            "deal": account.get("deal", ""),
        }
        return {"Taming the Dragon": dragon, "HubSpot tasks": hubspot}
    if kind == "email":
        primary = {
            **base,
            "body": INLINE_REFERENCE.sub("", body),
            "operation": "send_email" if send_email else "create_draft",
            "to": meta["to"],
            "cc": meta["cc"],
            "subject": meta["subject"],
        }
    elif kind == "crm_note":
        primary = {
            **base,
            "operation": "create_note",
            "deal": account.get("deal", ""),
            "notes": meta["notes"],
        }
    elif kind == "deck":
        primary = {
            **base,
            "operation": "create_presentation",
            "slides": meta["slides"],
            "format": "pptx",
        }
    elif kind == "messaging":
        primary = {**base, "operation": "create_page", "format": "md"}
    else:
        primary = {**base, "operation": "create_document", "format": "docx"}
    return {meta["destination"]: primary, "Taming the Dragon": dragon}


def _markdown(draft, job, metadata):
    if job["kind"] == "email":
        draft = (
            f"To: {metadata['to']}\nCc: {', '.join(metadata['cc'])}\n"
            f"Subject: {metadata['subject']}\n\n{INLINE_REFERENCE.sub('', draft)}"
        )
    elif not draft.lstrip().startswith("# "):
        draft = f"# {job['title']}\n\n{draft}"
    if metadata["source_ids"]:
        draft += "\n\n## Sources\n\n" + "\n".join(
            f"- [[{identity}]]" for identity in metadata["source_ids"]
        )
    return draft + "\n"


def export_artifact(job, format):
    """Render the current reviewed revision in a supported offline format."""
    kind = job["kind"]
    if format not in OUTPUTS[kind].formats:
        raise ValueError("This file format is unavailable for the selected draft.")
    if not (draft := job.get("body", "").strip()):
        raise ValueError("This draft has no content to export yet.")
    metadata = job["output"]
    if reason := metadata.get("unavailable_formats", {}).get(format):
        raise ValueError(reason)
    name = normalize("NFKD", job["title"]).encode("ascii", "ignore").decode()
    slug = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-")[:80] or "fieldwork-draft"
    markdown = _markdown(draft, job, metadata)
    if format == "md":
        content = markdown.encode("utf-8")
    elif format == "json":
        payload = {
            "title": job["title"],
            "kind": kind,
            "body": draft,
            "source_ids": metadata["source_ids"],
        }
        field = "tasks" if kind == "task" else "notes"
        payload[field] = metadata[field]
        content = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode(
            "utf-8"
        )
    elif format == "docx":
        content = render_document(markdown)
    elif format == "pdf":
        content = render_pdf(markdown)
    else:
        content = render_deck(metadata["slides"], metadata["source_ids"])
    return f"{slug}.{format}", MIME_TYPES[format], content
