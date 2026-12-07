"""Start the bundled service without passing Python's runtime paths to external tools."""

import os
import runpy

if __name__ == "__main__":
    os.environ.pop("PYTHONHOME", None)
    os.environ.pop("PYTHONNOUSERSITE", None)
    runpy.run_module("app", run_name="__main__", alter_sys=True)
