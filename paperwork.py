"""Local, attributed reimbursement packets and exportable receipt bundles."""

import io
import json
import re
import subprocess
import tempfile
import zipfile
from datetime import date
from decimal import Decimal
from hashlib import sha256
from html import escape
from pathlib import Path
from uuid import uuid4

from local_folder_connector import pdf_text
from vault import now

SCHEMA = """
create table if not exists paperwork_files(
    digest text primary key, content blob not null
);
"""
MAX_FILE = 8_000_000
MAX_PACKET_BYTES = 32_000_000
MAX_ATTACHMENTS = 20
TEMPLATE = {"id": "reimbursement-v1", "title": "Reimbursement", "version": 1}
FIELDS = {
    "vendor": "Vendor",
    "date": "Receipt date",
    "currency": "Currency",
    "amount": "Total amount",
    "tax": "Tax",
    "purpose": "Expense purpose",
}
REQUIRED = {"vendor", "date", "currency", "amount", "purpose"}
MATCH = re.compile(
    r"^\s*(?P<label>grand total|total amount|amount paid|amount due|total|sales tax|"
    r"tax amount|tax|vendor|merchant|seller|receipt date|transaction date|invoice date|date|"
    r"currency)\s*(?::\s*|\s+)\s*(?P<value>.+?)\s*$",
    re.IGNORECASE,
)
PAGE = re.compile(r"^## Page \d+ \((?:text|OCR)\)$")
CODE = re.compile(r"[A-Z]{3}")
AMOUNT = re.compile(r"(?:0|[1-9]\d{0,11})(?:\.\d{1,4})?")
RECEIPT_AMOUNT = re.compile(
    r"(?:(?P<prefix>[A-Z]{3})\s+)?[$€£¥]?\s*"
    r"(?P<value>\d{1,12}|\d{1,3}(?:,\d{3}){1,3})(?P<fraction>\.\d{1,4})?"
    r"(?:\s+(?P<suffix>[A-Z]{3}))?"
)


def text_value(value, label, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"Enter {label.lower()} with at most {limit} characters.")
    return value.strip()


def field_value(key, value):
    value = text_value(value, FIELDS[key], 400)
    if not value:
        return ""
    if key in {"tax", "amount"} and not AMOUNT.fullmatch(value):
        raise ValueError(
            f"Enter {FIELDS[key].lower()} as a nonnegative decimal number."
        )
    if key in {"tax", "amount"}:
        whole, _, fraction = value.partition(".")
        return whole + "." + fraction.rstrip("0").ljust(2, "0")
    if key == "date":
        try:
            return (
                date.fromisoformat(value).isoformat()
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
                else ""
            )
        except ValueError:
            return ""
    if key == "currency":
        value = value.upper()
        if not CODE.fullmatch(value):
            raise ValueError("Enter a three-letter currency code such as USD or EUR.")
    return value


def _empty():
    return {"value": "", "origin": "unresolved", "candidates": []}


def _read(name, content):
    suffix = Path(name).suffix.casefold()
    if suffix == ".txt":
        try:
            return content.decode("utf-8-sig")[:18000], ""
        except UnicodeError:
            return (
                "",
                "This text receipt is unreadable as UTF-8. Enter its values manually.",
            )
    if suffix != ".pdf":
        return (
            "",
            "This format supports attachment only. Enter its receipt values manually.",
        )
    if not content.startswith(b"%PDF-"):
        return (
            "",
            "The file could not be read as a PDF. Enter its receipt values manually.",
        )
    try:
        with tempfile.TemporaryDirectory(prefix="fieldwork-receipt-") as directory:
            receipt = Path(directory) / "receipt.pdf"
            receipt.write_bytes(content)
            text = pdf_text(receipt, max_pages=12)[:18000]
        return (
            text,
            ""
            if text.strip()
            else "No readable PDF text was found. Enter its values manually.",
        )
    except ValueError as error:
        return "", f"{error} The attachment was retained for manual entry."
    except (OSError, subprocess.SubprocessError):
        return (
            "",
            "Local PDF extraction failed. The attachment was retained for manual entry.",
        )


def _candidates(text):
    candidates = {key: [] for key in FIELDS}
    section = "Receipt text"

    def add(key, value, excerpt, location):
        try:
            normalized = field_value(key, value)
        except ValueError:
            normalized = ""
        if normalized:
            candidates[key].append(
                {"value": normalized, "location": location, "excerpt": excerpt[:400]}
            )

    for index, row in enumerate(text.splitlines(), 1):
        if PAGE.fullmatch(row):
            section = row.removeprefix("## ")
            continue
        match = MATCH.fullmatch(row)
        if not match:
            continue
        label, value = match["label"].lower(), match["value"]
        location = f"{section} · extracted line {index}"
        if label in {"vendor", "merchant", "seller"}:
            add("vendor", value, row, location)
        elif "date" in label:
            add("date", value, row, location)
        elif label == "currency":
            add("currency", value, row, location)
        elif match := RECEIPT_AMOUNT.fullmatch(value):
            raw = match["value"].replace(",", "") + (match["fraction"] or "")
            add("tax" if "tax" in label else "amount", raw, row, location)
            for currency in dict.fromkeys(
                filter(None, (match["prefix"], match["suffix"]))
            ):
                add("currency", currency, row, location)
            if "€" in value:
                add("currency", "EUR", row, location)
    return {
        key: {
            "value": rows[0]["value"]
            if len({row["value"] for row in rows}) == 1
            else "",
            "origin": "receipt"
            if len({row["value"] for row in rows}) == 1
            else "unresolved",
            "candidates": rows[:12],
        }
        for key, rows in candidates.items()
    }


def capture(name, content):
    name = text_value(name, "attachment name", 160)
    if not name or any(mark in name for mark in ("/", "\\", "\x00", "\r", "\n")):
        raise ValueError("Choose an attachment with a simple file name.")
    if not 0 < len(content) <= MAX_FILE:
        raise ValueError("Choose an attachment of at most 8 MB.")
    text, issue = _read(name, content)
    return {
        "id": uuid4().hex,
        "name": name,
        "size": len(content),
        "digest": sha256(content).hexdigest(),
        "extracted": text,
        "extraction_issue": issue,
        "included": True,
        "keep_duplicate": False,
        "fields": _candidates(text),
    }


def add_attachment(packet, item):
    lines = packet["lines"]
    if (
        len(lines) >= MAX_ATTACHMENTS
        or sum(row["size"] for row in lines) + item["size"] > MAX_PACKET_BYTES
    ):
        raise ValueError(
            "A packet can hold up to 20 attachments and 32 MB of receipts."
        )
    return {**packet, "lines": [*lines, item], "reviewed": "", "mixed_reviewed": False}


def _entry(key, value, previous):
    normalized = field_value(key, value)
    if key == "date" and value.strip() and not normalized:
        raise ValueError("Enter receipt date as a valid YYYY-MM-DD date.")
    if normalized == previous["value"]:
        return previous
    return {
        **previous,
        "value": normalized,
        "origin": "user" if normalized else "unresolved",
    }


def normalize(fields, previous=None):
    if not isinstance(fields, dict):
        raise TypeError("Enter reimbursement packet details.")
    title = text_value(fields.get("title", ""), "packet name", 160)
    if not title or fields.get("template") != TEMPLATE["id"]:
        raise ValueError(
            "Enter a packet name and choose the Reimbursement v1 template."
        )
    claimant = text_value(fields.get("claimant", ""), "claimant", 160)
    originals = {row["id"]: row for row in (previous or {}).get("lines", [])}
    supplied = fields.get("lines", [])
    if not isinstance(supplied, list) or len(supplied) != len(originals):
        raise ValueError("Open the latest set of packet attachments before saving.")
    lines = []
    for update in supplied:
        if not isinstance(update, dict) or not isinstance(update.get("id"), str):
            raise TypeError("Choose a packet receipt to edit.")
        row = originals.pop(update["id"], None)
        values = update.get("fields")
        if (
            row is None
            or not isinstance(values, dict)
            or values.keys() != FIELDS.keys()
        ):
            raise ValueError(
                "Keep each saved receipt once and supply its editable fields."
            )
        lines.append(
            {
                **row,
                "included": update.get("included") is True,
                "keep_duplicate": update.get("keep_duplicate") is True,
                "fields": {
                    key: _entry(key, values[key], row["fields"][key]) for key in FIELDS
                },
            }
        )
    selected = fields.get("mixed_reviewed") is True
    packet = {
        "title": title,
        "template": TEMPLATE["id"],
        "claimant": claimant,
        "lines": lines,
        "mixed_reviewed": selected,
        "reviewed": "",
    }
    if previous and all(
        packet[key] == previous[key] for key in packet if key != "reviewed"
    ):
        packet["reviewed"] = previous["reviewed"]
    return packet


def summary(packet):
    totals = {}
    expenses = []
    seen_hashes = {}
    seen_fields = {}
    blockers = []
    if not packet["claimant"]:
        blockers.append("Claimant is required.")
    if not any(row["included"] for row in packet["lines"]):
        blockers.append("Include at least one receipt.")
    for row in packet["lines"]:
        values = {key: field["value"] for key, field in row["fields"].items()}
        date_value, currency, amount = (
            values[key] for key in ("date", "currency", "amount")
        )
        signature = (
            (values["vendor"].casefold(), date_value, currency, Decimal(amount))
            if (values["vendor"] and date_value and currency and amount)
            else None
        )
        duplicate = ""
        if row["included"]:
            duplicate = seen_hashes.get(row["digest"], "")
            seen_hashes.setdefault(row["digest"], row["id"])
            if signature:
                duplicate = duplicate or seen_fields.get(signature, "")
                seen_fields.setdefault(signature, row["id"])
        unresolved = [
            FIELDS[key] for key in FIELDS if key in REQUIRED and not values[key]
        ]
        tax_issue = bool(
            amount and values["tax"] and Decimal(values["tax"]) > Decimal(amount)
        )
        if row["included"]:
            if unresolved:
                blockers.append(f"{row['name']} needs {', '.join(unresolved)}.")
            if duplicate and not row["keep_duplicate"]:
                blockers.append(
                    f"Review the potential duplicate for {row['name']}. It is excluded from the current total."
                )
            if tax_issue:
                blockers.append(
                    f"{row['name']} reports tax greater than its total amount."
                )
        counted = bool(
            row["included"]
            and (not duplicate or row["keep_duplicate"])
            and currency
            and amount
        )
        if counted:
            totals[currency] = totals.get(currency, Decimal("0.00")) + Decimal(amount)
        expenses.append(
            {
                "id": row["id"],
                "duplicate": duplicate,
                "unresolved": unresolved,
                "counted": counted,
            }
        )
    if len(totals) > 1 and not packet["mixed_reviewed"]:
        blockers.append("Review the separate currency totals.")
    return {
        "totals": {
            currency: format(amount, "f") for currency, amount in sorted(totals.items())
        },
        "expenses": expenses,
        "blockers": blockers,
        "status": "Reviewed packet"
        if packet["reviewed"] and not blockers
        else "Draft packet",
    }


def review(packet):
    blockers = summary(packet)["blockers"]
    if blockers:
        raise ValueError(
            "Resolve the required fields and receipt checks before marking the packet reviewed."
        )
    return {**packet, "reviewed": packet["reviewed"] or now()}


def _form(packet, checked, files):
    lines = [
        "<!doctype html><html lang='en'><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        "<title>Reimbursement packet</title>",
        (
            "<style>body{font:16px/1.5 system-ui;margin:2rem;max-width:70ch}li{overflow-wrap:anywhere}"
            "article{border-top:1px solid #777;margin-block:1rem}dt{font-weight:bold}dd{margin:0 0 0.5rem}</style>"
        ),
        f"<h1>{escape(packet['title'])}</h1>",
        f"<p>{escape(checked['status'])} · Reimbursement template v1 · Saved revision {packet['revision']}</p>",
        f"<p>Claimant · {escape(packet['claimant'] or 'Unresolved')}{' · User entry' if packet['claimant'] else ''}</p>",
        "<h2>Checked amounts by currency</h2><ul>",
        *[
            f"<li>{escape(currency)} {escape(amount)}</li>"
            for currency, amount in checked["totals"].items()
        ],
        "</ul>",
    ]
    if not checked["totals"]:
        lines.append("<p>No currency total available.</p>")
    if checked["blockers"]:
        lines.extend(
            [
                "<h2>Unresolved checks</h2><ul>",
                *[f"<li>{escape(reason)}</li>" for reason in checked["blockers"]],
                "</ul>",
            ]
        )
    for row, status in zip(packet["lines"], checked["expenses"], strict=True):
        filename = files[row["id"]]
        lines.extend(
            [
                f"<article><h2>{escape(row['name'])}</h2>",
                f"<p>Receipt attachment · {escape(filename)}</p>",
                "<p>Included in currency total</p>"
                if status["counted"]
                else "<p>Excluded from currency totals</p>",
                "<dl>",
            ]
        )
        for key, field in row["fields"].items():
            label = "User entry" if field["origin"] == "user" else "Unresolved"
            if field["origin"] == "receipt":
                item = field["candidates"][0]
                label = f"Receipt · {item['location']} · {item['excerpt']}"
            lines.append(
                f"<dt>{escape(FIELDS[key])}</dt><dd>{escape(field['value'] or 'Unresolved')} · {escape(label)}</dd>"
            )
        lines.append("</dl></article>")
    return "\n".join([*lines, "</html>"])


def bundle(packet, get_blob):
    files = {
        row["id"]: f"receipts/{index:02d}-{safe_filename(row['name'])}"
        for index, row in enumerate(packet["lines"], 1)
    }
    checked = summary(packet)
    manifest = {**packet, "checks": checked, "attachment_paths": files}
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("reimbursement.html", _form(packet, checked, files))
        archive.writestr(
            "packet.json", json.dumps(manifest, ensure_ascii=False, indent=2)
        )
        for row in packet["lines"]:
            content = get_blob(row["digest"])
            if sha256(content).hexdigest() != row["digest"]:
                raise ValueError("A receipt attachment failed its integrity check.")
            archive.writestr(files[row["id"]], content)
    return result.getvalue()


def safe_filename(name):
    return re.sub(r"[^A-Za-z0-9._-]", "_", name).lstrip(".") or "receipt"
