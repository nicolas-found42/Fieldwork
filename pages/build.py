"""Build the public, self-contained Pages artifact from an explicit source allowlist."""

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
OUT = ROOT / ".pages/gtm-agent-demo"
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
    "vault.py",
    "scenarios.py",
    "judgments.py",
    "local_writer.py",
    "fixtures/scenarios.json",
    "fixtures/jev.json",
    "fixtures/local-writer.json",
]


def download(url):
    with urllib.request.urlopen(url, timeout=90) as response:
        return response.read()


def main():
    runtime = OUT / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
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
    for name in ("app.js", "favicon.svg", "style.css"):
        shutil.copyfile(ROOT / "public" / name, OUT / name)
    html = (
        (ROOT / "public/index.html")
        .read_text()
        .replace('<html lang="en">', '<html lang="en" data-runtime="browser">')
    )
    html = html.replace("Local workspace</span>", "Browser demo</span>").replace(
        "Opening your local workspace…", "Loading the sample workspace for offline use…"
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
        "app.js",
        "style.css",
        "favicon.svg",
        "desk.zip",
        "browser-client.js",
        "desk-worker.js",
        *["runtime/" + f for f in [*RUNTIME, package["file_name"]]],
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
