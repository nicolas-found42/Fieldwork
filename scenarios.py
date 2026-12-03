"""Fictional connector records and the bounded offline drafting vocabulary."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CASES = json.loads((ROOT / "fixtures/scenarios.json").read_text())
KINDS = {"email": "Follow-up email", "brief": "Internal brief"}
DEST = {"email": "Gmail drafts", "brief": "Drive documents"}
REQUESTS = {
    "Draft the follow-up email.": ["email"],
    "Prepare an internal account brief.": ["brief"],
    "Draft a follow-up and an internal brief.": ["email", "brief"],
    "What’s in the queue?": ["queue"],
    "Keep this as a session note.": ["note"],
}
ADAPTERS = ("Gmail", "HubSpot", "Meeting transcripts")


def source_records(revisions):
    records = []
    for key, c in CASES.items():
        rev = revisions[key]
        for suffix, provider, folder, title, body, version in [
            (
                "mail",
                "Gmail",
                "email",
                "Customer thread",
                c["update" if rev else "thread"],
                rev,
            ),
            ("deal", "HubSpot", "deals", c["deal"], c["crm"], 0),
            (
                "call",
                "Meeting transcripts",
                "meetings",
                "Discovery meeting",
                c["change" if rev else "meeting"],
                rev,
            ),
        ]:
            records.append(
                {
                    "id": f"{key}-{suffix}",
                    "org": c["org"],
                    "person": c["person"],
                    "email": c["email"],
                    "source": provider,
                    "folder": folder,
                    "title": title,
                    "body": body,
                    "version": version + 1,
                }
            )
    records.append(
        {
            "id": "digest",
            "org": "",
            "person": "",
            "email": "",
            "source": "Gmail",
            "folder": "email",
            "title": "Weekly newsletter",
            "body": "Subscribe to our events digest for weekly product news.",
            "version": 1,
        }
    )
    return records


def writer(account, kind, rev, concise=False):
    c = CASES[account]
    if kind == "email":
        context, detail, ask = c["facts"][rev]
        paragraphs = [f"Hi {c['person'].split()[0]},", context]
        if not concise:
            paragraphs[-1] += " " + detail
        paragraphs += [ask, "Thanks," + chr(10) + "Alex"]
    else:
        context, detail, ask = c["brief"][rev]
        paragraphs = [
            f"# {c['org']} account brief",
            "## Context" + chr(10) + context,
            "## Discussion" + chr(10) + detail,
            "## Next step" + chr(10) + ask,
        ]
        if concise:
            paragraphs = [paragraphs[0], context, detail, ask]
    return "\n\n".join(paragraphs)


def heading(account, kind):
    return (
        CASES[account]["topic"] + " follow-up"
        if kind == "email"
        else CASES[account]["org"] + " account brief"
    )
