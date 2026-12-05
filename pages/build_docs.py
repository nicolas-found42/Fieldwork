"""Build the Fieldwork documentation site."""

import argparse
import json
import posixpath
import shutil
import subprocess
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import markdown
from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SITE = ROOT / ".pages/fieldwork"
OUT = SITE / "docs"
THEME = ROOT / "pages/docs-theme"
REPO = "https://github.com/nicolas-found42/Fieldwork"
PUBLIC = "https://nicolas-found42.github.io/Fieldwork/"
GROUPS = {
    "Get started": {
        "quick-starts.md": "Quick starts",
        "learn.md": "Learn",
    },
    "Use Fieldwork": {
        "guides.md": "Guides",
        "connect-account-sources.md": "Connect sources",
        "managed-pilot.md": "Manage a pilot",
        "golden-evaluation.md": "Evaluate private drafts",
        "reference.md": "Reference",
    },
    "Evidence and design": {
        "workspace-review/offline-acceptance.md": "Offline acceptance",
        "workspace-review/README.md": "Screenshot gallery",
        "followup-quality.md": "Follow-up evaluation",
        "prototype-research.md": "Research and benchmarks",
        "gtm-agent-prd.md": "Product requirements",
    },
}
PAGES = {"index.md", *(name for group in GROUPS.values() for name in group)}
SCREENSHOTS = {
    "screenshots/fieldwork-home.png": (1440, 900),
    "23-installed-local-models.jpg": (1280, 1192),
}


def route(name):
    path = Path(name)
    directory = (
        path.parent if path.stem in ("index", "README") else path.with_suffix("")
    )
    return (directory / "index.html").as_posix()


def relative_page(target, current):
    result = posixpath.relpath(target, posixpath.dirname(current) or ".")
    if posixpath.basename(target) == "index.html":
        return result.removesuffix("index.html") or "./"
    return result


def link_to(raw, name, revision):
    url = urlsplit(raw)
    if raw.startswith(PUBLIC):
        relative = raw[len(PUBLIC) :]
        return (
            posixpath.relpath("..", posixpath.dirname(route(name)) or ".")
            + "/"
            + relative
        )
    if url.scheme or url.netloc or not url.path:
        return raw
    source = (DOCS / name).parent / unquote(url.path)
    target = source.resolve()
    if not target.is_relative_to(ROOT):
        raise ValueError(f"{name}: missing linked file {raw}")
    if target.is_relative_to(DOCS):
        key = target.relative_to(DOCS).as_posix()
        if target.is_dir() and (target / "README.md").is_file():
            key = (target.relative_to(DOCS) / "README.md").as_posix()
        if key in PAGES:
            href = relative_page(route(key), route(name))
        elif target.suffix.lower() in (".png", ".jpg", ".jpeg", ".zip"):
            destination = OUT / key
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(target, destination)
            href = relative_page(key, route(name))
        else:
            raise ValueError(f"{name}: undocumented asset {raw}")
        return urlunsplit(("", "", href, url.query, url.fragment))
    if not target.exists():
        raise ValueError(f"{name}: missing source link {raw}")
    kind = "tree" if target.is_dir() else "blob"
    href = f"{REPO}/{kind}/{revision}/{quote(target.relative_to(ROOT).as_posix())}"
    return href + ("#" + url.fragment if url.fragment else "")


def render(name, template, revision):
    parser = markdown.Markdown(extensions=["extra", "toc", "sane_lists"])
    content = BeautifulSoup(parser.convert((DOCS / name).read_text()), "html.parser")
    title = content.h1.get_text(strip=True)
    home = name == "index.md"
    current = route(name)
    base = relative_page("index.html", current)
    for node in content.select("a[href], img[src]"):
        attribute = "href" if node.name == "a" else "src"
        if node.name == "img":
            dimensions = SCREENSHOTS.get(node[attribute])
            if dimensions:
                node["width"], node["height"] = map(str, dimensions)
            node["decoding"] = "async"
        node[attribute] = link_to(node[attribute], name, revision)
    for table in content.find_all("table"):
        wrapper = content.new_tag(
            "div", attrs={"class": "table-scroll", "tabindex": "0"}
        )
        table.wrap(wrapper)
    for block in content.find_all("pre"):
        block["tabindex"] = "0"
    if home:
        paragraph = content.select("p")[1]
        paragraph["class"] = "actions"
        for text in paragraph.find_all(string=True, recursive=False):
            text.extract()
        content.img.find_parent("p")["class"] = "preview"
    navigation = [
        (
            group,
            [
                {
                    "label": label,
                    "href": relative_page(route(page), current),
                    "current": page == name,
                }
                for page, label in links.items()
            ],
        )
        for group, links in GROUPS.items()
    ]
    section = next((group for group, pages in GROUPS.items() if name in pages), "")
    toc = [
        {"id": heading["id"], "text": heading.get_text(" ", strip=True)}
        for heading in content.select("h2[id]")
    ]
    intro = content.find("p")
    description = intro.get_text(" ", strip=True)[:240] if intro else title
    article_intro = ""
    if toc and not home:
        article_intro = "".join(
            str(node.extract()) for node in reversed(list(content.h2.previous_siblings))
        )
    dest = OUT / current
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        template.render(
            title=title,
            home=home,
            article_intro=article_intro,
            body=str(content),
            group=section,
            section_label=GROUPS.get(section, {}).get(name),
            description=description,
            canonical=PUBLIC + "docs/" + current.removesuffix("index.html"),
            navigation=navigation,
            toc=toc if not home else [],
            base=base,
            repo=REPO,
            edit_url=f"{REPO}/blob/{revision}/docs/{name}",
        )
    )
    url = current.removesuffix("index.html") or "./"
    label = GROUPS.get(section, {}).get(name, title)
    return [
        {"title": title, "label": label, "section": "", "url": url},
        *[
            {
                "title": title,
                "section": h.get_text(" ", strip=True),
                "url": url + "#" + h["id"],
            }
            for h in content.select("h2[id],h3[id],h4[id]")
        ],
    ]


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    if SITE.exists():
        shutil.rmtree(SITE)
    assets = OUT / "assets"
    assets.mkdir(parents=True)
    for file in ("docs.css", "search.js"):
        shutil.copyfile(THEME / file, assets / file)
    shutil.copyfile(ROOT / "public/favicon.svg", assets / "favicon.svg")
    shutil.copyfile(THEME.parent / "offline.js", SITE / "offline.js")
    (SITE / ".nojekyll").touch()
    env = Environment(
        loader=FileSystemLoader(THEME), autoescape=select_autoescape(["html"])
    )
    template = env.get_template("page.html")
    entries = [
        entry for name in sorted(PAGES) for entry in render(name, template, revision)
    ]
    (assets / "search.json").write_text(json.dumps(entries, ensure_ascii=False) + "\n")
    landing = env.get_template("landing.html")
    (SITE / "index.html").write_text(landing.render(redirect=True, base="./"))
    (SITE / "404.html").write_text(
        landing.render(redirect=False, base=urlsplit(PUBLIC).path)
    )
    print(f"Built {len(PAGES)} documentation pages in {OUT}")


if __name__ == "__main__":
    main()
