"""Incremental, local-only source for user-selected business documents."""

import csv
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree

from vault_sources import Pull, sharing_fields

TEXT_SUFFIXES = {
    ".md",
    ".txt",
    ".csv",
    ".tsv",
    ".vtt",
    ".srt",
    ".rst",
    ".json",
    ".html",
    ".htm",
}
OFFICE_SUFFIXES = {".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"}
FOLDERS_TO_SKIP = {"node_modules", "vendor", "__pycache__"}
DRAGON_EXPORT_NAME = re.compile(
    r"dragon-tasks-and-projects-\d{4}-\d{2}-\d{2}(?: \(\d+\))?\.json"
)
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TEXT_CHARS = 500_000
MARKDOWN_DECODER = 2


def fingerprint(value):
    return sha256(value.encode()).hexdigest()


def safe_note_title(text):
    return " ".join(text.split())[:240]


class DocumentText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif tag in {"br", "li", "div", "p", "tr", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def office_text(path):
    def included(name):
        return (
            name in {"word/document.xml", "xl/sharedStrings.xml", "content.xml"}
            or re.fullmatch(
                r"ppt/(?:slides/slide|notesSlides/notesSlide)\d+\.xml", name
            )
            or re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)
        )

    def local_name(node):
        return node.tag.rsplit("}", 1)[-1]

    with zipfile.ZipFile(path) as archive:
        files = [info for info in archive.infolist() if included(info.filename)]
        if sum(info.file_size for info in files) > MAX_FILE_BYTES:
            raise ValueError(
                "Office document content exceeds the local indexing limit."
            )
        files.sort(
            key=lambda info: (
                not info.filename.endswith("sharedStrings.xml"),
                int(match[0])
                if (match := re.search(r"\d+(?=\.xml$)", info.filename))
                else 0,
                info.filename,
            )
        )
        parts = []
        shared = []
        for info in files:
            root = ElementTree.fromstring(archive.read(info))
            if info.filename.endswith("sharedStrings.xml"):
                shared = [
                    "".join(
                        node.text or ""
                        for node in item.iter()
                        if local_name(node) == "t"
                    )
                    for item in root
                    if local_name(item) == "si"
                ]
            elif info.filename.startswith("xl/"):
                for row in root.iter():
                    if local_name(row) != "row":
                        continue
                    values = []
                    for cell in row:
                        value = " ".join(
                            node.text
                            for node in cell.iter()
                            if local_name(node) in {"v", "t"} and node.text
                        )
                        if (
                            cell.get("t") == "s"
                            and value.isdigit()
                            and int(value) < len(shared)
                        ):
                            value = shared[int(value)]
                        values.append(value)
                    parts.append(" | ".join(values))
            elif info.filename == "content.xml":
                parts.extend(
                    "".join(node.itertext())
                    for node in root.iter()
                    if local_name(node) in {"p", "h"}
                )
            else:
                parts.extend(
                    "".join(
                        child.text or ""
                        for child in node.iter()
                        if local_name(child) == "t"
                    )
                    for node in root.iter()
                    if local_name(node) == "p"
                )
        return "\n".join(part for part in parts if part.strip())


def pdf_text(path, *, max_pages=None):
    binary = shutil.which("pdftotext")
    if not binary:
        raise ValueError("Install Poppler to read PDF documents.")
    pages_option = ["-l", str(max_pages)] if max_pages is not None else []
    result = subprocess.run(
        [binary, "-q", *pages_option, "-enc", "UTF-8", str(path), "-"],
        capture_output=True,
        check=True,
        timeout=30,
    )
    pages = result.stdout.decode("utf-8", errors="replace").split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    raster, ocr = shutil.which("pdftocairo"), shutil.which("tesseract")
    sections = []
    remaining = MAX_TEXT_CHARS
    for page, text in enumerate(pages, 1):
        text = text.strip()
        method = "text"
        if not text:
            if not raster or not ocr:
                raise ValueError("Scanned PDF pages need Poppler and Tesseract.")
            number = str(page)
            picture = subprocess.run(
                [
                    raster,
                    "-q",
                    "-f",
                    number,
                    "-l",
                    number,
                    "-singlefile",
                    "-scale-to",
                    "2300",
                    "-gray",
                    "-png",
                    str(path),
                    "-",
                ],
                capture_output=True,
                check=True,
                timeout=30,
            )
            recognized = subprocess.run(
                [ocr, "stdin", "stdout", "-l", "eng"],
                input=picture.stdout,
                capture_output=True,
                check=True,
                timeout=30,
            )
            text = recognized.stdout.decode("utf-8", errors="replace").strip()
            method = "OCR"
        if text:
            section = f"## Page {page} ({method})\n\n{text}"
            sections.append(section[:remaining])
            remaining -= len(section) + 2
            if remaining <= 0:
                break
    return "\n\n".join(sections)


def read_document(path):
    suffix = path.suffix.casefold()
    if suffix in OFFICE_SUFFIXES:
        return office_text(path)[:MAX_TEXT_CHARS]
    if suffix == ".pdf":
        return pdf_text(path)
    content = path.read_text(encoding="utf-8-sig", errors="replace")[:MAX_TEXT_CHARS]
    if suffix in {".html", ".htm"}:
        parser = DocumentText()
        parser.feed(content)
        return "".join(parser.parts)
    if suffix in {".csv", ".tsv"}:
        return "\n".join(
            " | ".join(row)
            for row in csv.reader(
                content.splitlines(), delimiter="\t" if suffix == ".tsv" else ","
            )
        )
    return content


def markdown_fields(content):
    from vault import split_note

    attrs, title, body = split_note(content)
    fields = {
        key: value
        for key, value in attrs.items()
        if key in {"org", "person", "email", "domain", "deal", "org_id", "deal_id"}
        and isinstance(value, str)
    }
    fields.update(sharing_fields(attrs))
    return title, body, fields


class FolderConnector:
    """Watch selected folder paths using an incremental file-fingerprint cursor."""

    name = "Local folders"
    simulated = False
    offline = True

    def __init__(self, paths, *, exclude=(), reserved_files=None):
        self.paths = paths if callable(paths) else lambda: paths
        self.exclude = tuple(Path(path).resolve() for path in exclude)
        self.reserved_files = reserved_files

    def status(self):
        return "connected" if self.paths() else "setup required"

    def _roots(self, old_roots):
        roots = {}
        for directory in self.paths():
            source = Path(directory).expanduser().absolute()
            path = source.resolve(strict=True)
            if not path.is_dir():
                raise ValueError("Choose a folder to watch.")
            if any(
                path == forbidden or path.is_relative_to(forbidden)
                for forbidden in self.exclude
            ):
                raise ValueError("Choose a folder outside the current workspace.")
            info = path.stat()
            key = str(source)
            identity = [info.st_dev, info.st_ino]
            if key in old_roots and identity != old_roots[key]:
                raise ValueError(
                    "A watched folder changed identity. Reconnect its original volume."
                )
            roots[key] = (path, identity)
        return roots

    def _paths_under(self, root):
        def unreadable(error):
            raise error

        for current, directories, names in os.walk(
            root, followlinks=False, onerror=unreadable
        ):
            current = Path(current)
            directories[:] = sorted(
                name
                for name in directories
                if not name.startswith(".")
                and name not in FOLDERS_TO_SKIP
                and not (current / name).is_symlink()
                and current / name not in self.exclude
            )
            for name in sorted(names):
                if name.startswith("."):
                    continue
                path = current / name
                if (
                    path.suffix.casefold() in TEXT_SUFFIXES | OFFICE_SUFFIXES | {".pdf"}
                    and not path.is_symlink()
                    and path.is_file()
                ):
                    yield path

    def pull_with_progress(self, remote, cursor, progress):
        return self.pull(remote, cursor, progress=progress)

    def pull(self, remote, cursor, *, progress=None):
        from datetime import UTC, datetime

        old_files = cursor.get("files", {})
        roots = self._roots(cursor.get("roots", {}))
        files = {}
        changes = []
        clock = time.time()
        reserved = (
            {Path(value).resolve() for value in self.reserved_files() if value}
            if self.reserved_files
            else set()
        )
        paths = list(
            dict.fromkeys(
                path
                for root, _ in roots.values()
                for path in self._paths_under(root)
                if path not in reserved
                and not DRAGON_EXPORT_NAME.fullmatch(path.name.casefold())
            )
        )
        for checked, path in enumerate(paths):
            if progress:
                progress(
                    backfill={"checked": checked, "total": len(paths), "unit": "files"}
                )
            identity = "file-" + fingerprint(str(path))[:32]
            info = path.stat()
            prior = old_files.get(identity, {})
            signature = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]
            files[identity] = {"stat": signature}
            markdown = path.suffix.casefold() == ".md"
            decoder_matches = not markdown or prior.get("decoder") == MARKDOWN_DECODER
            if prior.get("stat") == signature and (
                decoder_matches
                and not prior.get("issue")
                or prior.get("issue")
                and clock < prior.get("retry_at", 0)
            ):
                files[identity] = prior
                continue
            if info.st_size > MAX_FILE_BYTES:
                # Preserve a previously imported copy if a file grows unexpectedly.
                files[identity] = {
                    **prior,
                    "stat": signature,
                    "issue": "exceeds 32 MB",
                    "retry_at": clock + 3600,
                }
                continue
            try:
                contents = read_document(path)
            except (
                OSError,
                ValueError,
                subprocess.SubprocessError,
                zipfile.BadZipFile,
                ElementTree.ParseError,
            ):
                # Keep the last valid copy and retry after an extraction failure.
                files[identity] = {
                    **prior,
                    "stat": signature,
                    "issue": "could not be read",
                    "retry_at": clock + 300,
                }
                continue
            # A write during extraction can expose a partial document.
            latest = path.stat()
            if signature != [
                latest.st_dev,
                latest.st_ino,
                latest.st_size,
                latest.st_mtime_ns,
            ]:
                files[identity] = {
                    **prior,
                    "issue": "changed during import",
                    "retry_at": clock,
                }
                continue
            title, body, metadata = ("", contents, {})
            if markdown:
                title, body, metadata = markdown_fields(contents)
                files[identity]["decoder"] = MARKDOWN_DECODER
            if (
                not body.strip()
                and info.st_size
                and path.suffix.casefold() in OFFICE_SUFFIXES | {".pdf"}
            ):
                files[identity] = {
                    **prior,
                    "stat": signature,
                    "issue": "has no extractable text",
                    "retry_at": clock + 300,
                }
                continue
            current = fingerprint(json.dumps([title, body, metadata], sort_keys=True))
            files[identity]["hash"] = current
            if prior.get("hash") == current:
                continue
            if body.strip():
                changes.append(
                    {
                        "source_id": identity,
                        "source": self.name,
                        "title": safe_note_title(title or path.stem),
                        "body": body.strip(),
                        "url": "file://" + quote(str(path)),
                        "folder": "meetings"
                        if path.suffix.casefold() in {".srt", ".vtt"}
                        else "plans",
                        "modified_at": datetime.fromtimestamp(
                            info.st_mtime, UTC
                        ).isoformat(),
                        **metadata,
                    }
                )
            elif prior.get("hash"):
                changes.append(
                    {"source_id": identity, "source": self.name, "deleted": True}
                )
        if progress:
            progress(
                backfill={"checked": len(paths), "total": len(paths), "unit": "files"}
            )
        changes.extend(
            {"source_id": identity, "source": self.name, "deleted": True}
            for identity in old_files.keys() - files.keys()
        )
        return Pull(
            changes,
            {
                "version": 1,
                "files": files,
                "skipped_count": sum("issue" in item for item in files.values()),
                "roots": {key: identity for key, (_, identity) in roots.items()},
            },
        )
