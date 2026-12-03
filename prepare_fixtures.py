"""Explicit developer operation. Its only inputs are the shipped fictional scenarios."""

import json
import os
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from judgments import (
    MODEL,
    ROOT,
    context_pack,
    critique_request,
    key,
    plan_request,
    relevance_request,
    validate,
    verify_request,
)
from local_writer import fixture_draft
from scenarios import CASES, KINDS, REQUESTS, source_records, writer

OUTPUT = ROOT / "fixtures/jev.json"
LOCK = threading.Lock()


def main():
    credential = os.environ.get("OPENROUTER_API_KEY")
    if not credential:
        raise SystemExit("Set OPENROUTER_API_KEY for synthetic fixture preparation.")
    entries = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else {}

    used = set()

    def record(payload):
        fingerprint = key(payload)
        with LOCK:
            used.add(fingerprint)
        if fingerprint not in entries:
            req = urllib.request.Request(
                "https://openrouter.ai/api/alpha/decisions",
                data=json.dumps(payload).encode(),
                headers={
                    "Authorization": "Bearer " + credential,
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=60) as result:
                response = json.load(result)
            validate(payload, response)
            with LOCK:
                entries[fingerprint] = {"request": payload, "response": response}
                tmp = OUTPUT.with_suffix(".tmp")
                tmp.write_text(
                    json.dumps(entries, indent=2, ensure_ascii=False, sort_keys=True)
                    + "\n"
                )
                tmp.replace(OUTPUT)
        return validate(payload, entries[fingerprint]["response"])

    def batch(payloads):
        unique = {key(p): p for p in payloads}
        with ThreadPoolExecutor(6) as pool:
            list(pool.map(record, unique.values()))

    snapshots = [source_records(dict.fromkeys(CASES, n)) for n in range(2)]
    batch(
        [plan_request(p) for p in REQUESTS]
        + [
            relevance_request(a, r)
            for a in CASES
            for records in snapshots
            for r in records
            if r["org"] in ("", CASES[a]["org"])
        ]
    )
    drafts = []
    for rev, records in enumerate(snapshots):
        for account in CASES:
            pack = context_pack(account, records, record)
            for kind in KINDS:
                for concise in (False, True):
                    first = fixture_draft(account, kind, pack)
                    final = writer(account, kind, rev, concise)
                    drafts.extend(
                        [
                            critique_request(account, kind, pack, first),
                            verify_request(account, kind, pack, first),
                            critique_request(account, kind, pack, final),
                            verify_request(account, kind, pack, final),
                        ]
                    )
    batch(drafts)
    entries = {fingerprint: entries[fingerprint] for fingerprint in sorted(used)}
    OUTPUT.write_text(
        json.dumps(entries, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    )
    print(f"{len(entries)} recorded Jev requests. Model requested: {MODEL}")


if __name__ == "__main__":
    main()
