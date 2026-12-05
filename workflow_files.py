"""Capture and store original files attached to local workflow records."""

import re
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from local_folder_connector import pdf_text

MAX_FILE = 8_000_000
MAX_TOTAL = 32_000_000


def prepare(db):
    db.execute(
        "create table if not exists original_documents(digest text primary key, content blob not null)"
    )
    if db.execute(
        "select 1 from sqlite_schema where name='paperwork_files' and type='table'"
    ).fetchone():
        db.execute(
            "insert or ignore into original_documents select * from paperwork_files"
        )
        db.execute("drop table paperwork_files")


def store(db, key, value):
    db.execute("insert or ignore into original_documents values (?,?)", (key, value))


def available(db, key):
    return bool(
        db.execute("select 1 from original_documents where digest=?", (key,)).fetchone()
    )


def read(db, key):
    row = db.execute(
        "select content from original_documents where digest=?", (key,)
    ).fetchone()
    if row is None:
        raise ValueError("An original document is unavailable.")
    content = row["content"]
    if sha256(content).hexdigest() != key:
        raise ValueError("An original document failed its integrity check.")
    return content


def safe_filename(name):
    return re.sub(r"[^A-Za-z0-9._-]", "_", name).lstrip(".") or "document"


def _extract(name, content):
    suffix = Path(name).suffix.casefold()
    if suffix == ".txt":
        try:
            return content.decode("utf-8-sig")[:18000], ""
        except UnicodeError:
            return (
                "",
                "This text file is unreadable as UTF-8. Enter its values manually.",
            )
    if suffix != ".pdf":
        return "", "This format supports attachment only. Enter its values manually."
    if not content.startswith(b"%PDF-"):
        return "", "The file could not be read as a PDF. Enter its values manually."
    try:
        with tempfile.TemporaryDirectory(prefix="fieldwork-document-") as directory:
            attachment = Path(directory) / "document.pdf"
            attachment.write_bytes(content)
            text = pdf_text(attachment, max_pages=12)[:18000]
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


def capture(name, content):
    if not isinstance(name, str) or len(name) > 160:
        raise ValueError("Choose an attachment name of at most 160 characters.")
    name = name.strip()
    if not name or any(mark in name for mark in ("/", "\\", "\x00", "\r", "\n")):
        raise ValueError("Choose an attachment with a simple file name.")
    if not 0 < len(content) <= MAX_FILE:
        raise ValueError("Choose an attachment of at most 8 MB.")
    text, issue = _extract(name, content)
    return {
        "id": uuid4().hex,
        "name": name,
        "size": len(content),
        "digest": sha256(content).hexdigest(),
        "extracted": text,
        "extraction_issue": issue,
    }
