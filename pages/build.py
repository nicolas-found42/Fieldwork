"""Build the public, self-contained Pages artifact from an explicit source allowlist."""

import argparse
import ast
import base64
import hashlib
import io
import json
import shutil
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".pages/fieldwork"
VERSION = "0.27.7"
DIST = f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full/"
INTEGRITY = "RUSVJlhQdfWfgO9hVHCiXoG+nVZQRS5D9FzgpLJ/VcgGBLSAKoPL8kTiOikxbHQm1kRISeWUBdulEgO26qpSRA=="
RUNTIME = [
    "pyodide.mjs",
    "pyodide.asm.js",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
]
ENGINE = [
    "desk.py",
    "context_excerpt.py",
    "document_plan.py",
    "white_paper_plan.py",
    "evaluation.py",
    "vault.py",
    "scenarios.py",
    "judgments.py",
    "local_writer.py",
    "followup_edit.py",
    "followup_fallback.py",
    "followup_writer.py",
    "harness.py",
    "harness_checkpoint.py",
    "inference_trace.py",
    "narrative_prose.py",
    "outputs.py",
    "renders.py",
    "vault_index.py",
    "vault_sources.py",
    "fixtures/scenarios.json",
    "fixtures/harness-eval.json",
    "fixtures/jev.json",
    "fixtures/local-writer.json",
]


def check_runtime_imports():
    """A missing startup dependency breaks the demo before it can show a view."""
    for name in ENGINE:
        if not name.endswith(".py"):
            continue
        for node in ast.parse((ROOT / name).read_text()).body:
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports = [node.module]
            else:
                continue
            for module in imports:
                dependency = module.split(".")[0] + ".py"
                if (ROOT / dependency).is_file() and dependency not in ENGINE:
                    raise ValueError(
                        f"{name} imports {dependency}, which is missing from the browser build."
                    )


def download(url):
    with urllib.request.urlopen(url, timeout=90) as response:
        return response.read()


def install_runtime(runtime):
    archive = download(f"https://registry.npmjs.org/pyodide/-/pyodide-{VERSION}.tgz")
    if base64.b64encode(hashlib.sha512(archive).digest()).decode() != INTEGRITY:
        raise ValueError("Pyodide archive integrity check failed")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for name in RUNTIME:
            (runtime / name).write_bytes(tar.extractfile("package/" + name).read())
    package = json.loads((runtime / "pyodide-lock.json").read_text())["packages"][
        "sqlite3"
    ]
    wheel = download(DIST + package["file_name"])
    if hashlib.sha256(wheel).hexdigest() != package["sha256"]:
        raise ValueError("SQLite package integrity check failed")
    (runtime / package["file_name"]).write_bytes(wheel)
    (runtime / "LICENSE-Pyodide").write_bytes(
        download(f"https://raw.githubusercontent.com/pyodide/pyodide/{VERSION}/LICENSE")
    )
    (runtime / "LICENSE-Python").write_bytes(
        download("https://raw.githubusercontent.com/python/cpython/v3.12.7/LICENSE")
    )
    # Build-only cache. The runtime can now be reused with the network disabled.
    manifest = {
        name: hashlib.sha256((runtime / name).read_bytes()).hexdigest()
        for name in [
            *RUNTIME,
            package["file_name"],
            "LICENSE-Pyodide",
            "LICENSE-Python",
        ]
    }
    (runtime / "verified.json").write_text(
        json.dumps({"version": VERSION, "sha256": manifest}, indent=2)
    )


def runtime_package(runtime):
    return json.loads((runtime / "pyodide-lock.json").read_text())["packages"][
        "sqlite3"
    ]["file_name"]


def cached_runtime_ok(runtime):
    try:
        manifest = json.loads((runtime / "verified.json").read_text())
        names = {
            *RUNTIME,
            runtime_package(runtime),
            "LICENSE-Pyodide",
            "LICENSE-Python",
        }
        return (
            manifest["version"] == VERSION
            and set(manifest["sha256"]) == names
            and all(
                hashlib.sha256((runtime / n).read_bytes()).hexdigest()
                == manifest["sha256"][n]
                for n in names
            )
        )
    except (FileNotFoundError, ValueError, KeyError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Require an intact previously verified local runtime.",
    )
    args = parser.parse_args()
    check_runtime_imports()
    runtime = OUT / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    if not cached_runtime_ok(runtime):
        if args.offline:
            parser.exit(
                1, "Run the initial build online to cache the pinned runtime.\n"
            )
        install_runtime(runtime)
    assets = [
        "app.js",
        "favicon.svg",
        "style.css",
        "survey.js",
        "fonts/fraunces.woff2",
        "fonts/geist.woff2",
        "fonts/lucide.woff2",
        "voice-session.js",
        "voice-processor.js",
    ]
    (OUT / "fonts").mkdir(exist_ok=True)
    for name in assets:
        shutil.copyfile(ROOT / "public" / name, OUT / name)
    for name in ("Fraunces-OFL.txt", "Geist-OFL.txt", "Lucide-LICENSE.txt"):
        shutil.copyfile(ROOT / "public/fonts" / name, OUT / "fonts" / name)
    html = (
        (ROOT / "public/index.html")
        .read_text()
        .replace('<html lang="en">', '<html lang="en" data-runtime="browser">')
    )
    html = html.replace("Local workspace</span>", "Browser demo</span>").replace(
        "Opening your local workspace…", "Loading the sample workspace for offline use…"
    )
    html = html.replace(
        "</nav>",
        '<a href="./docs/"><span class="glyph i-docs" aria-hidden="true"></span>Docs</a></nav>',
        1,
    )
    (OUT / "index.html").write_text(html)
    for name in ("browser-client.js", "desk-worker.js"):
        shutil.copyfile(ROOT / "pages" / name, OUT / name)
    with zipfile.ZipFile(
        OUT / "desk.zip", "w", compression=zipfile.ZIP_DEFLATED
    ) as bundle:
        for name in ENGINE:
            bundle.writestr(
                zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)),
                (ROOT / name).read_bytes(),
                compress_type=zipfile.ZIP_DEFLATED,
            )
    files = [
        "index.html",
        *assets,
        "desk.zip",
        "browser-client.js",
        "desk-worker.js",
        *["runtime/" + f for f in [*RUNTIME, runtime_package(runtime)]],
    ]
    version = hashlib.sha256(
        b"".join((OUT / f).read_bytes() for f in files)
    ).hexdigest()[:16]
    sw = (
        (ROOT / "pages/offline.js")
        .read_text()
        .replace("__VERSION__", version)
        .replace("__FILES__", json.dumps(files))
    )
    (OUT / "offline.js").write_text(sw)
    (OUT / ".nojekyll").touch()
    print(f"Built {len(files)} offline assets in {OUT}")


if __name__ == "__main__":
    main()
