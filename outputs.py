"""Offline output contracts, local file exports, and approved delivery payloads."""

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

DELIVERY_OPTIONS = {
    "brief": {"drive": "Drive documents", "notion": "Notion"},
    "deck": {"slides": "Google Slides", "drive": "Drive presentations"},
    "task": {"hubspot": "HubSpot tasks", "asana": "Asana tasks"},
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
    r"^\s*(?:#{3,6}\s+)?(?:\*\*)?speaker notes\s*(?::|\*\*|$)\s*"
    r"(?:\*\*|:)?\s*",
    re.IGNORECASE,
)
WIKILINK = re.compile(r"\[\[([^\]\n|]+)(?:\|[^\]\n]*)?\]\]")
INLINE_REFERENCE = re.compile(r"[ \t]*" + WIKILINK.pattern)
CITATION_CHAIN = re.compile(r"(?:[ \t]*" + WIKILINK.pattern + r")+")
LIST_MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
TASK_LABEL = re.compile(r"^task:\s*", re.IGNORECASE)
COMMITMENT = re.compile(
    r"^\s*(?:I|We)\s*(?:will\s+|['’]ll\s+)"
    r"(?P<action>(?:send|share|deliver|provide|schedule|prepare|review|draft|"
    r"follow up|confirm|update|submit|arrange|book|call|email|introduce|check|ask|"
    r"collect|return|bring|reach out|reply|reserve|research|write)\b.*)",
    re.IGNORECASE,
)
REPORTED_COMMITMENT = re.compile(
    r"^(?P<owner>[^\W\d_][\w.'’\-]*(?: [^\W\d_][\w.'’\-]*){0,4}) "
    r"(?:said|confirmed)(?: that)? (?:they|she|he) (?:would|will) (?P<action>.+)$",
    re.IGNORECASE,
)
UNNAMED_ACTOR = re.compile(
    r"^(?:a|an|the|someone|somebody|anyone|nobody|no one|he|she|they|we|i|you)\b",
    re.IGNORECASE,
)
TENTATIVE_ACTION = re.compile(
    r"^(?:not|never|maybe|probably|try to|like to|prefer to|consider|hope to|be able to)\b"
    r"|\b(?:unless|provided that|assuming|depending on|subject to|only (?:if|after|once)|as long as|if)\b",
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
EMPTY_ACTION = re.compile(
    r"^(?:confirm what should be included in this section|none(?: identified)?|n/?a|tbd)\.?$",
    re.IGNORECASE,
)
CODE_FENCE = re.compile(r"^\s{0,3}(?P<delimiter>`{3,}|~{3,})")


def source_ids(pack):
    return list(dict.fromkeys(record["id"] for record in pack))


def _entry(line, known_sources):
    citations = [item for item in WIKILINK.findall(line) if item in known_sources]
    clean = LIST_MARKER.sub("", WIKILINK.sub("", line)).strip()
    return clean, list(dict.fromkeys(citations))


def _action_lines(line, structured):
    if structured:
        line = TASK_LABEL.sub("", line)
        if declaration := COMMITMENT.match(line):
            yield declaration["action"], "self"
        elif not EMPTY_ACTION.fullmatch(line):
            owner = ""
            if (
                (
                    reported := REPORTED_COMMITMENT.fullmatch(
                        line.split("|", 1)[0].strip()
                    )
                )
                and reported["owner"][0].isupper()
                and not UNNAMED_ACTOR.match(reported["owner"])
                and not TENTATIVE_ACTION.search(reported["action"])
            ):
                owner = reported["owner"]
            yield line, owner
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
            yield match["action"], "self"
        if boundary:
            start = boundary.end()


def task_items(draft, evidence, explicit=False):
    """Recognize explicit task rows and direct commitments in reviewed copy."""
    items = {}
    fence = ""
    for line in draft.splitlines():
        if marker := CODE_FENCE.match(line):
            delimiter = marker["delimiter"]
            if not fence:
                fence = delimiter
            elif delimiter.startswith(fence) and not line[marker.end() :].strip():
                fence = ""
            continue
        if fence:
            continue
        content, citations = _entry(line, evidence)
        if not content or content.startswith(("#", ">")):
            continue
        structured = explicit and bool(
            LIST_MARKER.match(line) or TASK_LABEL.match(content)
        )
        for action, inferred_owner in _action_lines(content, structured):
            label, *fields = action.split("|")
            details = {
                key.strip().casefold(): value.strip()
                for field in fields
                if ":" in field
                for key, value in [field.split(":", 1)]
            }
            title = label.strip().rstrip(".!")
            due = details.get("due") or ""
            if (inferred_owner or structured) and (suffix := DUE_SUFFIX.search(title)):
                title = title[: suffix.start()]
                due = due or suffix[1]
            if not title:
                continue
            owner = details.get("owner", inferred_owner)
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


def _slides(draft, title, evidence, *, numbers=None):
    slides = []
    slide = {"title": title, "bullets": [], "notes": "", "source_ids": []}
    speaking = False
    deliberate_slide = False
    fence = ""
    for raw_line in draft.splitlines():
        if marker := CODE_FENCE.match(raw_line):
            delimiter = marker["delimiter"]
            if not fence:
                fence = delimiter
            elif delimiter.startswith(fence) and not raw_line[marker.end() :].strip():
                fence = ""
            continue
        line = raw_line.strip()
        if not fence and line.startswith("## "):
            if deliberate_slide or slide["bullets"] or slide["notes"]:
                slides.append(slide)
            heading, citations = _entry(line[3:], evidence)
            slide = {
                "title": _with_citations(heading, citations, numbers) or title,
                "bullets": [],
                "notes": "",
                "source_ids": citations,
            }
            deliberate_slide = True
            speaking = False
            continue
        if not line or (not fence and line.startswith("# ")):
            continue
        if not fence and (marker := NOTE_MARKER.match(line)):
            speaking = True
            line = line[marker.end() :]
        line, citations = _entry(line, evidence)
        slide["source_ids"] = list(dict.fromkeys([*slide["source_ids"], *citations]))
        line = _with_citations(line, citations, numbers)
        if line and speaking:
            slide["notes"] += ("\n" if slide["notes"] else "") + line
        elif line:
            slide["bullets"].append(line)
    if deliberate_slide or slide["bullets"] or slide["notes"] or not slides:
        slides.append(slide)
    return slides


def _citation_label(source_names, numbers):
    if not numbers:
        return ""
    labels = list(
        dict.fromkeys(str(numbers[name]) for name in source_names if name in numbers)
    )
    return f" [{', '.join(labels)}]" if labels else ""


def _with_citations(text, source_names, numbers):
    return text + _citation_label(source_names, numbers) if text else text


def _numbered(draft, numbers):
    return CITATION_CHAIN.sub(
        lambda match: _citation_label(WIKILINK.findall(match[0]), numbers), draft
    )


def _source_type(value):
    return " ".join(value.split())[:60] if isinstance(value, str) else ""


def _references(ids, pack, *, pdf=False):
    records = {record["id"]: record for record in pack}
    labels = []
    for index, identity in enumerate(ids, 1):
        record = records.get(identity, {})
        source = _source_type(record.get("source"))
        title = record.get("title", "")
        title = " ".join(title.split())[:150] if isinstance(title, str) else ""
        if title == identity:
            title = ""
        label = (
            f"{title} ({source})"
            if title and source and title != source
            else title or source or "Vault note"
        )
        if pdf:
            try:
                label.encode("cp1252")
            except UnicodeEncodeError:
                label = (source or "Vault note").encode(
                    "cp1252", errors="ignore"
                ).decode("cp1252") or "Vault note"
        labels.append(f"[{index}] {label}")
    return labels


def destination(kind, *, send_email=False, delivery_provider=None):
    if delivery_provider is not None:
        choices = DELIVERY_OPTIONS.get(kind, {})
        if not isinstance(delivery_provider, str) or delivery_provider not in choices:
            raise ValueError("Choose a supported delivery destination for this draft.")
        return choices[delivery_provider]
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
    delivery_provider=None,
):
    spec = OUTPUTS[kind]
    evidence = source_ids(pack)
    cited = list(
        dict.fromkeys(
            identity for identity in WIKILINK.findall(draft) if identity in evidence
        )
    )
    if verified_source_ids is not None:
        cited = list(
            dict.fromkeys(
                identity for identity in verified_source_ids if identity in evidence
            )
        )
    else:
        cited = cited or evidence
    formats = list(spec.formats)
    unavailable = {}
    if "pdf" in formats:
        try:
            INLINE_REFERENCE.sub("", draft).encode("cp1252")
            if not draft.lstrip().startswith("# "):
                title.encode("cp1252")
        except UnicodeEncodeError:
            formats.remove("pdf")
            unavailable["pdf"] = (
                "This PDF font cannot represent part of the draft. Download the Word file to preserve all characters."
            )
    metadata = {
        "destination": destination(
            kind, send_email=send_email, delivery_provider=delivery_provider
        ),
        "delivery_provider": delivery_provider
        or next(iter(DELIVERY_OPTIONS.get(kind, {})), None),
        "delivery_options": [
            {"provider": provider, "destination": target}
            for provider, target in DELIVERY_OPTIONS.get(kind, {}).items()
        ],
        "formats": formats,
        "unavailable_formats": unavailable,
        "source_ids": cited,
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
        metadata["slides"] = _slides(draft, title, cited)
    if kind == "crm_note":
        metadata["notes"] = _notes(draft, evidence)
    return metadata


def approval_payloads(
    job, account, *, send_email=False, verified_source_ids=None, delivery_provider=None
):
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
        delivery_provider=job.get("delivery_provider")
        if delivery_provider is None
        else delivery_provider,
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
    provider = meta["delivery_provider"]
    base = {**base, "body": INLINE_REFERENCE.sub("", body)}
    if provider:
        base["delivery_provider"] = provider
    if kind == "task":
        primary = {
            **base,
            "operation": "create_tasks",
            "tasks": meta["tasks"],
            "deal": account.get("deal", ""),
        }
        return {"Taming the Dragon": dragon, DELIVERY_OPTIONS[kind][provider]: primary}
    if kind == "email":
        primary = {
            **base,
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
        numbers = {identity: i for i, identity in enumerate(meta["source_ids"], 1)}
        primary = {
            **base,
            "operation": "create_presentation",
            "slides": [
                {key: slide[key] for key in ("title", "bullets", "notes")}
                for slide in _slides(body, title, meta["source_ids"], numbers=numbers)
            ],
            "format": "pptx",
        }
    elif kind == "messaging" or provider == "notion":
        primary = {**base, "operation": "create_page", "format": "md"}
    else:
        numbers = {identity: i for i, identity in enumerate(meta["source_ids"], 1)}
        primary = {
            **base,
            "body": _numbered(body, numbers),
            "operation": "create_document",
            "format": "docx",
        }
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
    if format == "md":
        content = _markdown(draft, job, metadata).encode("utf-8")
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
    else:
        ids = list(dict.fromkeys(metadata.get("source_ids", ())))
        references = _references(ids, job.get("pack", ()), pdf=format == "pdf")
        numbers = {identity: i for i, identity in enumerate(ids, 1)}
        if format == "pptx":
            # Saved destination payloads carry formatted slides and never carry source titles.
            slides = (
                _slides(draft, job["title"], ids, numbers=numbers)
                if WIKILINK.search(draft) or not metadata.get("slides")
                else metadata["slides"]
            )
            content = render_deck(slides, references, source_ids=ids)
        else:
            copy = _numbered(draft, numbers)
            if not copy.lstrip().startswith("# "):
                copy = f"# {job['title']}\n\n{copy}"
            if references:
                copy += "\n\n## Sources\n\n" + "\n\n".join(references)
            render = render_document if format == "docx" else render_pdf
            content = render(copy, source_ids=ids)
    return f"{slug}.{format}", MIME_TYPES[format], content
