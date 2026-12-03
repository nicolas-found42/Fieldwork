"""Copy app entry points and the local Python modules they import."""

import ast
import shutil
import sys
from pathlib import Path


def copy_modules(source, resources):
    remaining = {"app", "harness", "managed_devices", "managed_workspace"}
    copied = set()
    while remaining:
        module = remaining.pop()
        path = source / f"{module}.py"
        if not path.is_file() or module in copied:
            continue
        shutil.copy2(path, resources)
        copied.add(module)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                remaining.update(name.name.split(".")[0] for name in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                remaining.add(node.module.split(".")[0])


if __name__ == "__main__":
    copy_modules(Path(sys.argv[1]), Path(sys.argv[2]))
