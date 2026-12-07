"""Check the hand-written Fieldwork reference against public entry points."""

import argparse
import re
import runpy
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/reference.md"
CLI = {
    "app": "app.py",
    "pages-docs": "pages/build_docs.py",
    "managed-devices": "managed_devices.py",
    "managed-workspace": "managed_workspace.py",
    "evaluation": "evaluation.py",
    "harness": "harness.py",
    "golden-eval": "golden_eval.py",
    "followup-eval": "followup_eval.py",
}
LEARN = {"workspace", "vault", "session", "draft", "review-queue", "delivery"}
ENTRY = re.compile(r'^(?:<a id="([\w-]+)"></a>\n)?### (.+)$', re.MULTILINE)
LINK = re.compile(r"\[[^\n]+?\]\(([^\s)]+)\)")
CODE = re.compile(r"`([^`]+)`")
LEARNING_PAGES = ("learn.md", "guides.md", "quick-starts.md")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
MARKDOWN_LINK = re.compile(r"\[([^\n\]]+)\]\(([^\s)]+)\)")

# Product terms that are more specific than the generic words used in the UI.
PRODUCT_TERMS = {
    "output-deck": ("sales deck", "PowerPoint deck"),
    "output-task": ("list of confirmed follow-ups",),
    "export-pptx": ("PowerPoint", ".pptx"),
    "export-docx": ("Word document", ".docx"),
    "export-pdf": ("PDF", ".pdf"),
    "export-json": ("JSON download", ".json export"),
    "export-md": ("Markdown download", ".md export"),
    "session-note": ("Save as note",),
    "connector-transcripts": ("Fireflies",),
    "desktop": ("Fieldwork.app",),
}


class ParserCaptured(Exception):
    def __init__(self, parser):
        self.parser = parser


def stop_before_parsing(parser, *args, **kwargs):
    raise ParserCaptured(parser)


def cli_parser(path):
    # Execute parser declarations, then stop before parse_args can launch a service.
    with patch.object(argparse.ArgumentParser, "parse_args", stop_before_parsing):
        try:
            runpy.run_path(str(ROOT / path), run_name="__main__")
        except ParserCaptured as captured:
            return captured.parser
    raise ValueError(f"{path} did not construct its CLI")


def cli_entries(prefix, parser, commands=None):
    entries = {prefix}
    if commands is not None:
        commands[prefix] = parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                entries.update(cli_entries(f"{prefix}-{name}", child, commands))
        elif action.dest != "help":
            for option in action.option_strings or (action.dest,):
                entries.add(f"{prefix}-{option.lstrip('-').replace('_', '-')}")
    return entries


def public_entries(commands=None, terms=None):
    sys.path.insert(0, str(ROOT))
    from cloud_sources import DEFINITIONS, LOCAL_SOURCE, READ_SCOPES
    from harness import COMMANDS
    from outputs import DELIVERY_OPTIONS, MIME_TYPES, OUTPUTS, destination

    native = (ROOT / "macos/Fieldwork.swift").read_text(encoding="utf-8")
    environment = "\n".join(
        (ROOT / path).read_text(encoding="utf-8")
        for path in ("macos/Fieldwork.swift", "macos/build.sh", "macos/package.sh", "voice.py")
    )
    entries = {
        "desktop", "macos-build", "macos-build-bundle", "macos-build-portable",
        "macos-package", "macos-package-disk-image", "macos-package-preview", "cli-help",
    }
    entries.update(
        f"desktop-{flag}"
        for flag in re.findall(
            r'CommandLine\.arguments\.contains\("--([\w-]+)"\)', native
        )
    )
    entries.update(
        name.lower().replace("_", "-")
        for name in re.findall(r"\bFIELDWORK_[A-Z_]+\b", environment)
    )
    for prefix, path in CLI.items():
        entries.update(cli_entries(prefix, cli_parser(path), commands))
    entries.update(f"session-{name}" for name in COMMANDS)

    contracts = {}
    for key, kind in OUTPUTS.items():
        alternates = set(DELIVERY_OPTIONS.get(key, {}).values()) - {kind.destination}
        if key == "email":
            alternates.add(destination(key, send_email=True))
        contracts[f"output-{key.replace('_', '-')}"] = {
            "Downloads": set(kind.formats),
            "Default delivery": {kind.destination},
            "Alternate delivery": alternates,
        }
    for name, mime in MIME_TYPES.items():
        contracts[f"export-{name}"] = {"Media type": {mime}}
    for key, (name, _, _, writable) in DEFINITIONS.items():
        contracts[f"connector-{key}"] = {
            "Source name": {name},
            "Access": {"read", "write"} if writable else {"read"},
            "Google OAuth": {"available"} if key in READ_SCOPES else set(),
        }
    contracts["connector-folders"] = {"Source name": {LOCAL_SOURCE}, "Access": {"read"}}
    if terms is not None:
        for key, details in contracts.items():
            for label in ("Source name", "Default delivery", "Alternate delivery"):
                for name in details.get(label, set()):
                    terms.setdefault(name.casefold(), set()).add(key)
        for key, kind in OUTPUTS.items():
            terms.setdefault(kind.label.casefold(), set()).add(
                f"output-{key.replace('_', '-')}"
            )
        for key, names in PRODUCT_TERMS.items():
            for name in names:
                terms.setdefault(name.casefold(), set()).add(key)
    return entries | contracts.keys(), contracts


def documented_entries(text):
    headings = list(ENTRY.finditer(text))
    entries = {}
    for index, match in enumerate(headings):
        key = match[1] or heading_anchor(match[2])
        if key in entries:
            raise ValueError(f"Duplicate reference entry #{key}")
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        entries[key] = text[match.end() : end].split("\n## ", 1)[0]
    return entries


def heading_anchor(heading):
    return re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")


def markdown_anchors(text):
    explicit = set(re.findall(r'<a id="([\w-]+)"></a>', text))
    headings = re.findall(r"^#{1,6} (.+)$", text, re.MULTILINE)
    return explicit | {heading_anchor(heading) for heading in headings}


def learning_sections(text):
    """Keep fenced commands with their heading, including lines starting with #."""
    heading, markdown, snippets, fence = "Introduction", [], [], ""
    for line in text.splitlines():
        if marker := FENCE.match(line):
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence) and not line[marker.end() :].strip():
                fence = ""
        elif fence:
            snippets.append(line)
        elif match := re.match(r"^#{1,6}\s+(.+)$", line):
            if markdown or snippets:
                yield heading, "\n".join(markdown), "\n".join(snippets)
            heading, markdown, snippets = match[1], [], []
        else:
            markdown.append(line)
    if markdown or snippets:
        yield heading, "\n".join(markdown), "\n".join(snippets)


def command_anchors(text, commands, expected, *, scope=()):
    """Read flags in the scope of their CLI and selected subcommand."""
    roots = {path: key for key, path in CLI.items()} | {
        "macos/build.sh": "macos-build", "macos/package.sh": "macos-package"
    }
    modules = {path[:-3]: key for key, path in CLI.items() if "/" not in path}
    names = "|".join(map(re.escape, roots))
    module_names = "|".join(map(re.escape, modules))
    invocation = re.compile(
        rf"(?<![\w./-])(?:(?P<script>{names})|(?<=-m )(?P<module>{module_names}))(?![\w./-])"
    )
    found = set()
    options = {}
    for key, parser in commands.items():
        for action in parser._actions:
            if action.dest != "help":
                for flag in action.option_strings:
                    options.setdefault(flag, set()).add(f"{key}-{flag.lstrip('-')}")
    for entry in expected:
        if entry.startswith("desktop-"):
            options[f"--{entry.removeprefix('desktop-')}"] = {entry}
    unscoped = set()
    for line in text.replace("\\\n", " ").splitlines():
        if re.search(r"(?<![\w-])(?:--help|-h)(?![\w-])", line):
            found.add("cli-help")
        scoped_flags = set()
        for match in invocation.finditer(line):
            key = (
                roots[match["script"]] if match["script"] else modules[match["module"]]
            )
            found.add(key)
            tail = re.split(r"[`;]|&&|\|\|", line[match.end() :], maxsplit=1)[0]
            parser = commands.get(key)
            if parser is None:
                continue
            subcommands = {
                name
                for action in parser._actions
                if isinstance(action, argparse._SubParsersAction)
                for name in action.choices
            }
            tokens = re.findall(r"(?<![\w-])[\w-]+", tail)
            command = next((token for token in tokens if token in subcommands), None)
            scopes = {key}
            if command:
                sub = f"{key}-{command}"
                found.add(sub)
                scopes.add(sub)
            for flag in re.findall(r"(?<![\w-])--[\w-]+", tail):
                matched = {
                    f"{scope}-{flag[2:]}"
                    for scope in scopes
                    if f"{scope}-{flag[2:]}" in options.get(flag, set())
                }
                if matched:
                    found.update(matched)
                    scoped_flags.add(flag)
        unscoped.update(set(re.findall(r"(?<![\w-])--[\w-]+", line)) - scoped_flags)
        for name in re.findall(r"\bFIELDWORK_[A-Z_]+\b", line):
            key = name.lower().replace("_", "-")
            if key in expected:
                found.add(key)
    for flag in unscoped:
        matches = options.get(flag, set())
        nearby = {
            key
            for key in matches
            if key.removesuffix(f"-{flag[2:]}") in found | set(scope)
        }
        if len(matches) == 1 or len(nearby) == 1:
            found.update(nearby or matches)
    return found


def product_anchors(text, labels, terms):
    return {
        next(iter(keys))
        for match in labels.finditer(text)
        if len(keys := terms[match[0].casefold()]) == 1
    }


def learning_link_issues(expected, commands, terms):
    problems = []
    labels = re.compile(
        r"(?<![\w-])(?:"
        + "|".join(map(re.escape, sorted(terms, key=len, reverse=True)))
        + r")(?![\w-])",
        re.IGNORECASE,
    )
    for name in LEARNING_PAGES:
        page = DOC.with_name(name)
        if not page.is_file():
            problems.append(f"Missing learning page {name}")
            continue
        for heading, markdown, snippets in learning_sections(
            page.read_text(encoding="utf-8")
        ):
            links = {
                target.removeprefix("reference.md#")
                for target in LINK.findall(markdown)
                if target.startswith("reference.md#")
            }
            citations = list(MARKDOWN_LINK.finditer(markdown))
            prose = MARKDOWN_LINK.sub(r"\1", markdown)
            required = command_anchors(f"{prose}\n{snippets}", commands, expected)
            required.update(product_anchors(prose, labels, terms))
            for code in CODE.finditer(markdown):
                value = code[1]
                direct = {
                    link[2].removeprefix("reference.md#")
                    for link in citations
                    if link.start(1) <= code.start() < code.end() <= link.end(1)
                    and link[2].startswith("reference.md#")
                }
                keys = command_anchors(value, commands, expected, scope=required)
                keys.update(product_anchors(value, labels, terms))
                if value in commands:
                    keys.add(value)
                if f"export-{value.casefold()}" in expected:
                    keys.add(f"export-{value.casefold()}")
                for key in sorted(keys - direct):
                    problems.append(
                        f"{name} § {heading}: link `{value}` directly to reference.md#{key}"
                    )
            for key in sorted(required - links):
                problems.append(
                    f"{name} § {heading}: link this mention to reference.md#{key}"
                )
    return problems


def check():
    commands, terms = {}, {}
    expected, contracts = public_entries(commands, terms)
    text = DOC.read_text(encoding="utf-8")
    documented = documented_entries(text)
    problems = [f"Missing entry #{key}" for key in sorted(expected - documented.keys())]
    problems.extend(
        f"Unknown entry #{key}" for key in sorted(documented.keys() - expected)
    )
    learn_path = DOC.with_name("learn.md")
    learn = (
        markdown_anchors(learn_path.read_text(encoding="utf-8"))
        if learn_path.is_file()
        else set()
    )
    for key, body in documented.items():
        links = {
            link.split("#", 1)[1]
            for link in LINK.findall(body)
            if link.startswith("learn.md#")
        }
        if not links or links - LEARN or links - learn:
            problems.append(f"#{key} needs a valid link to its concept in Learn")
        for label, values in contracts.get(key, {}).items():
            line = next(
                (line for line in body.splitlines() if line.startswith(label + " ")), ""
            )
            if set(CODE.findall(line)) != values:
                problems.append(
                    f"#{key} {label} must list {', '.join(sorted(values)) or '(none)'}"
                )
    for link in set(LINK.findall(text)):
        if "://" in link:
            continue
        path, _, fragment = link.partition("#")
        target = (DOC.parent / path) if path else DOC
        if not target.is_file():
            problems.append(f"Broken reference link {link}")
        elif fragment and fragment not in markdown_anchors(
            target.read_text(encoding="utf-8")
        ):
            problems.append(f"Broken reference anchor {link}")
    problems.extend(learning_link_issues(expected, commands, terms))
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print(f"Reference covers {len(expected)} public entries with valid Learn links.")
    return 0


if __name__ == "__main__":
    raise SystemExit(check())
