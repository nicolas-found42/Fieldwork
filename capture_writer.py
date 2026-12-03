"""Build local writer controls for the fictional scenarios. Requires installed Ollama."""

import json

from judgments import context_pack, key, replay
from local_writer import CACHE, generate, payload
from scenarios import CASES, KINDS, source_records
from vault import write_file


def main():
    entries = {}
    for version in (0, 1):
        for account in CASES:
            pack = context_pack(
                account, source_records(dict.fromkeys(CASES, version)), replay()
            )
            for kind in KINDS:
                req = payload(account, kind, pack)
                entries[key(req)] = {"request": req, "draft": generate(req)}
                print(account, kind, version, flush=True)
    write_file(
        CACHE, json.dumps(entries, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )


if __name__ == "__main__":
    main()
