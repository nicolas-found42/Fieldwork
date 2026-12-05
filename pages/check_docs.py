"""Validate published documentation routes and check examples without running them."""

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from functools import cache
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote, unquote, urljoin, urlsplit

import markdown
from bs4 import BeautifulSoup

if __package__:
    from .check_reference import CLI, cli_parser
else:
    from check_reference import CLI, cli_parser

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / ".pages/fieldwork"
URLS = ROOT / "pages/docs-urls.txt"
PUBLIC = "https://nicolas-found42.github.io/Fieldwork/"
PROJECT_PATH = urlsplit(PUBLIC).path
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
PYTHON = re.compile(r"python(?:\d+(?:\.\d+)?)?$")


def github_slug(value, separator):
    """Keep GitHub's punctuation-free heading aliases, including doubled hyphens."""
    return re.sub(r"[^\w\- ]", "", value.lower()).replace(" ", separator)


@cache
def markdown_page(path):
    constructor = markdown.Markdown(
        extensions=["extra", "toc", "sane_lists"],
        extension_configs={"toc": {"slugify": github_slug}},
    )
    return BeautifulSoup(
        constructor.convert(path.read_text(encoding="utf-8")), "html.parser"
    )


def anchors(soup):
    return {node["id"] for node in soup.select("[id]") if node["id"]} | {
        node["name"] for node in soup.select("a[name]") if node["name"]
    }


def quoted_anchor(anchor):
    return quote(anchor, safe="-_.~")


class Site:
    def __init__(self, root):
        self.root = root.resolve()
        self.pages = {}

    def parse(self, path):
        if path not in self.pages:
            self.pages[path] = BeautifulSoup(
                path.read_text(encoding="utf-8"), "html.parser"
            )
        return self.pages[path]

    def url(self, path):
        relative = path.relative_to(self.root).as_posix()
        return quote(
            relative[:-10] if path.name == "index.html" else relative, safe="/"
        )

    def resolve(self, source, href):
        source_url = PUBLIC + quote(source.relative_to(self.root).as_posix(), safe="/")
        raw = urlsplit(href)
        if raw.scheme and raw.scheme.lower() not in ("http", "https"):
            return None, ""
        target = urlsplit(urljoin(source_url, href))
        fragment = unquote(target.fragment)
        if target.hostname != urlsplit(PUBLIC).hostname:
            return None, fragment
        target_path = unquote(target.path)
        if not target_path.startswith(PROJECT_PATH):
            if raw.scheme or raw.netloc:
                return None, fragment
            raise ValueError("the relative link leaves the published site")
        file = (self.root / target_path[len(PROJECT_PATH) :]).resolve()
        if not file.is_relative_to(self.root):
            raise ValueError("the URL resolves outside the build")
        if file.is_dir():
            file /= "index.html"
        if not file.is_file():
            raise ValueError(f"missing {file.relative_to(self.root)}")
        return file, fragment

    def follow(self, source, href):
        """Check a local target and anchor, following explicit HTML refreshes."""
        path, fragment = self.resolve(source, href)
        seen = set()
        while path and path.suffix.lower() == ".html":
            if path in seen:
                raise ValueError("redirect cycle")
            seen.add(path)
            if len(seen) > 30:
                raise ValueError("too many redirects")
            page = self.parse(path)
            refresh = [
                node
                for node in page.select("meta[http-equiv]")
                if node["http-equiv"].casefold() == "refresh"
            ]
            if fragment and fragment not in anchors(page) and not refresh:
                raise ValueError(
                    f"missing #{fragment} in {path.relative_to(self.root)}"
                )
            if not refresh:
                return
            match = re.fullmatch(
                r"\s*\d+(?:\.\d+)?\s*;\s*url\s*=\s*(.+?)\s*",
                refresh[0].get("content", ""),
                flags=re.IGNORECASE,
            )
            if len(refresh) != 1 or not match:
                raise ValueError(f"invalid redirect in {path.relative_to(self.root)}")
            path, destination_anchor = self.resolve(path, match[1].strip("'\""))
            if fragment and (path is None or destination_anchor != fragment):
                raise ValueError(f"redirect does not preserve #{fragment}")
            fragment = destination_anchor

    def validate(self):
        errors = []
        expected = {".nojekyll", "index.html", "404.html", "offline.js", "docs"}
        actual = {path.name for path in self.root.iterdir()}
        if actual != expected:
            errors.append(
                "The Pages artifact must contain only the manual and its entry files. "
                f"Missing: {sorted(expected - actual)}. Unexpected: {sorted(actual - expected)}."
            )
        for name in ("index.html", "404.html"):
            path = self.root / name
            if not path.is_file():
                continue
            try:
                self.follow(path, "")
                for link in self.parse(path).select("[href]"):
                    self.follow(path, link["href"])
            except ValueError as exc:
                errors.append(f"{name}: {exc}")
        index = self.root / "index.html"
        if index.is_file() and not self.parse(index).select_one('meta[http-equiv="refresh"]'):
            errors.append("index.html must redirect to the manual.")
        inventory = {"README.md"}
        inventory.update(
            f"README.md#{quoted_anchor(anchor)}"
            for anchor in anchors(markdown_page(ROOT / "README.md"))
        )
        docs = self.root / "docs"
        for path in sorted(docs.rglob("*.html")):
            page = self.parse(path)
            label = path.relative_to(self.root)
            ids = Counter(node["id"] for node in page.select("[id]"))
            for identity, count in ids.items():
                if count > 1:
                    errors.append(f"{label}: duplicate id {identity!r}")
            route = self.url(path)
            inventory.add(route)
            article = page.find("article")
            section_ids = anchors(article) if article else set()
            section_ids.update(
                node[attr]
                for node in page.select("a[id],a[name]")
                for attr in ("id", "name")
                if node.get(attr)
            )
            inventory.update(
                f"{route}#{quoted_anchor(anchor)}" for anchor in section_ids
            )
            for node in page.select("[href], [src]"):
                for attr in ("href", "src"):
                    if attr in node.attrs:
                        href = node[attr]
                        try:
                            self.follow(path, href)
                        except ValueError as exc:
                            errors.append(f"{label}: {href!r}: {exc}")
            try:
                # Validate standalone redirects even when nothing links to them.
                self.follow(path, "")
            except ValueError as exc:
                errors.append(f"{label}: {exc}")
        search = docs / "assets/search.json"
        try:
            rows = json.loads(search.read_text(encoding="utf-8"))
            for row in rows:
                href = row["url"]
                try:
                    self.follow(docs / "index.html", href)
                except ValueError as exc:
                    errors.append(f"docs/assets/search.json: {href!r}: {exc}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors.append(f"docs/assets/search.json: {exc}")
        return inventory, errors

    def previous(self, inventory, old_path):
        errors = []
        for href in sorted(read_urls(old_path) - inventory):
            try:
                if href.startswith("README.md"):
                    raise ValueError(
                        "preserve this heading or add a README anchor alias"
                    )
                self.follow(self.root / "index.html", href)
            except ValueError as exc:
                errors.append(f"{old_path}: published URL {href!r}: {exc}")
        return errors


def read_urls(path):
    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def readme_links(site):
    errors = []
    readme = ROOT / "README.md"
    for node in markdown_page(readme).select("a[href], img[src]"):
        href = node.get("href", node.get("src"))
        url = urlsplit(href)
        if url.scheme or url.netloc:
            if url.hostname == urlsplit(PUBLIC).hostname and url.path.startswith(
                PROJECT_PATH
            ):
                try:
                    site.follow(site.root / "index.html", href)
                except ValueError as exc:
                    errors.append(f"README.md: {href!r}: {exc}")
            continue
        file = (ROOT / unquote(url.path)).resolve() if url.path else readme
        if file.is_dir() and (file / "README.md").is_file():
            file /= "README.md"
        if not file.is_relative_to(ROOT) or not file.exists():
            errors.append(f"README.md: broken local link {href!r}")
        elif (
            url.fragment
            and file.suffix.lower() == ".md"
            and unquote(url.fragment) not in anchors(markdown_page(file))
        ):
            errors.append(f"README.md: missing anchor in {href!r}")
    return errors


def fences(text):
    """Yield the source line, language and content of ordinary fenced examples."""
    current = None
    for line, content in enumerate(text.splitlines(), 1):
        match = FENCE.match(content)
        if current is not None:
            marker, start, language, rows = current
            if (
                match
                and match[1][0] == marker[0]
                and len(match[1]) >= len(marker)
                and not match[2].strip()
            ):
                yield start, language, "\n".join(rows)
                current = None
            else:
                rows.append(content)
        elif match:
            language = match[2].strip().split()[:1]
            current = match[1], line, language[0].lower() if language else "text", []
    if current:
        raise ValueError(f"line {current[1]}: unclosed fenced example")


def shell_words(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>")
    lexer.whitespace_split = True
    words = []
    for word in lexer:
        if word and all(char in ";&|<>" for char in word):
            if (
                ("<" in word or ">" in word)
                and words
                and words[-1].isdigit()
                and re.search(r"(?<!\S)" + words[-1] + r"[<>]", command)
            ):
                words.pop()
            break
        if not words and re.match(r"^[A-Za-z_]\w*=", word):
            continue
        words.append(word)
    return words


@cache
def example_parser(script):
    with patch.object(sys, "path", [str(ROOT), *sys.path]):
        parser = cli_parser(script)
    remaining = [parser]
    while remaining:
        for action in remaining.pop()._actions:
            if type(action).__module__ != "argparse" or action.type not in (
                None,
                str,
                int,
                float,
                Path,
            ):
                raise ValueError(
                    f"{script.name} has an argument that cannot be safely checked"
                )
            if isinstance(action, argparse._SubParsersAction):
                remaining.extend(action.choices.values())
    return parser


def python_flags(words, source):
    """Validate known argument parsers without executing the example commands."""
    if not words or not PYTHON.fullmatch(Path(words[0]).name):
        return []
    args = words[1:]
    if not args:
        return []
    if args[0] == "-c" and len(args) > 1:
        compile(args[1], "<shell Python snippet>", "exec")
        return []
    if args[0] == "-m" and len(args) > 1:
        module = args[1]
        if "$" in module or module.split(".", 1)[0] in sys.stdlib_module_names | {
            "pip"
        }:
            return []
        package = source / module.replace(".", "/")
        script = package.with_suffix(".py")
        if not script.is_file():
            script = package / "__main__.py"
        if not script.is_file():
            return [f"unknown Python module {module!r}"]
        script = script.resolve()
        args = args[2:]
    elif not args[0].startswith("-") and args[0].endswith(".py") and "$" not in args[0]:
        script = (source / args[0]).resolve()
        if not script.is_file():
            return [f"missing Python script {args[0]!r}"]
        args = args[1:]
    else:
        return []
    if (
        not script.is_relative_to(source)
        or script.relative_to(source).as_posix() not in CLI.values()
    ):
        return []

    parser = example_parser(script)
    convert = argparse.ArgumentParser._get_value

    def get_value(arg_parser, action, value):
        if re.search(r"\$(?:[A-Za-z_{(]|[0-9])|^<[^<>]+>$", value):
            if action.choices:
                return next(iter(action.choices))
            if action.type in (int, float):
                return action.type(0)
        return convert(arg_parser, action, value)

    stderr = StringIO()
    with (
        redirect_stderr(stderr),
        redirect_stdout(StringIO()),
        patch.object(argparse.ArgumentParser, "_get_value", get_value),
    ):
        try:
            parser.parse_args(args)
        except SystemExit as exc:
            if exc.code:
                diagnostic = stderr.getvalue().strip().splitlines()[-1]
                return [f"{script.name}: {diagnostic.split(': error: ', 1)[-1]}"]
    return []


def examples(source):
    problems = []
    count = 0
    bash = shutil.which("bash")
    paths = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
    for path in paths:
        try:
            for line, language, snippet in fences(path.read_text(encoding="utf-8")):
                label = f"{path.relative_to(ROOT)}:{line}"
                try:
                    if language in ("sh", "bash", "shell"):
                        if not bash:
                            raise ValueError(
                                "Bash is required to validate shell syntax"
                            )
                        count += 1
                        result = subprocess.run(
                            [bash, "--noprofile", "--norc", "-n"],
                            input=snippet,
                            env={},
                            text=True,
                            capture_output=True,
                            check=False,
                            timeout=5,
                        )
                        if result.returncode:
                            raise ValueError(result.stderr.strip())
                        for command in snippet.replace("\\\n", " ").splitlines():
                            try:
                                words = shell_words(command)
                            except ValueError:
                                # Bash already checked syntax across line boundaries.
                                continue
                            problems.extend(
                                f"{label}: {problem}"
                                for problem in python_flags(words, source)
                            )
                    elif language in ("python", "py"):
                        count += 1
                        compile(snippet, label, "exec")
                    elif language == "json":
                        count += 1
                        json.loads(snippet)
                    # Plain text (including the PRD vault layout) is illustrative.
                except (ValueError, SyntaxError, subprocess.TimeoutExpired) as exc:
                    problems.append(f"{label}: {exc}")
        except ValueError as exc:
            problems.append(f"{path.relative_to(ROOT)}: {exc}")
    return count, problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=SITE, help="Built Pages artifact")
    parser.add_argument("--urls", type=Path, default=URLS, help="Checked URL inventory")
    parser.add_argument("--previous-urls", type=Path, help="Previous public inventory")
    parser.add_argument(
        "--write-urls", action="store_true", help="Regenerate inventory"
    )
    args = parser.parse_args()
    site = Site(args.site)
    if not (site.root / "docs/index.html").is_file():
        parser.error(f"documentation build missing at {site.root / 'docs/index.html'}")
    inventory, errors = site.validate()
    errors.extend(readme_links(site))
    count, example_errors = examples(ROOT)
    errors.extend(example_errors)
    expected = "".join(f"{url}\n" for url in sorted(inventory))
    if args.previous_urls:
        try:
            errors.extend(site.previous(inventory, args.previous_urls))
        except OSError as exc:
            errors.append(str(exc))
    if args.write_urls:
        if args.urls.exists():
            errors.extend(site.previous(inventory, args.urls))
        if not errors:
            args.urls.write_text(expected, encoding="utf-8")
    elif args.urls.exists():
        if args.urls.read_text(encoding="utf-8") != expected:
            saved = read_urls(args.urls)
            errors.extend(
                f"URL inventory lost {url}" for url in sorted(saved - inventory)
            )
            errors.extend(
                f"URL inventory gained {url}" for url in sorted(inventory - saved)
            )
            errors.append(f"{args.urls}: regenerate with --write-urls when intentional")
    else:
        errors.append(f"{args.urls}: missing inventory (run with --write-urls)")
    if errors:
        print("\n".join(dict.fromkeys(errors)), file=sys.stderr)
        return 1
    print(
        f"Checked {len(inventory)} public URLs and {count} shell, Python, or JSON examples."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
