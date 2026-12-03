"""Measured outcomes for this installation, using only its local workflow database."""

import argparse
import json
import sqlite3
import statistics
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path


def fraction(numerator, denominator):
    return {
        "numerator": numerator,
        "denominator": denominator,
        "rate": numerator / denominator if denominator else None,
    }


def changed_words(before, after):
    """Count a substitution once, insertion/deletion by word, preserving punctuation."""
    if before == after:
        return 0, len(before.split())
    left, right = before.split(), after.split()
    matcher = SequenceMatcher(a=left, b=right)
    return sum(
        max(j - i, n - m) for tag, i, j, m, n in matcher.get_opcodes() if tag != "equal"
    ), len(left)


def readout(db):
    offline_requested = offline_finished = accepted_lightly = decided = 0
    context_complete = context_rated = blocked = 0
    edited = original = 0
    durations = defaultdict(list)
    edits = {}
    for job, before in db.execute("select job,before from edits order by id"):
        # Older vault imports recorded a Markdown frontmatter snapshot as a separate history entry.
        if not before.startswith("---\n"):
            edits.setdefault(job, before)
    for identity, kind, stage, created, raw in db.execute(
        "select id,kind,stage,created,data from jobs"
    ):
        data = json.loads(raw)
        trace = data.get("trace", [])
        first_ready = next(
            (
                step["time"]
                for step in trace
                if step.get("stage") == "ready" and step.get("time")
            ),
            None,
        )
        if data.get("offline_requested") is True:
            offline_requested += 1
            if data.get("offline_completed") is True:
                offline_finished += 1
        if first_ready:
            seconds = (
                datetime.fromisoformat(first_ready) - datetime.fromisoformat(created)
            ).total_seconds()
            if seconds >= 0:
                durations[kind].append(seconds)
        if stage == "blocked":
            blocked += 1
        if stage not in ("approved", "rejected"):
            continue
        decided += 1
        if stage == "approved":
            final = data.get("body", "")
            initial = data.get("first_review_body", edits.get(identity, final))
            changed, length = changed_words(initial, final)
            edited += changed
            original += length
            if length and changed / length < 0.20:
                accepted_lightly += 1
        rating = data.get("context_complete")
        if type(rating) is bool:
            context_rated += 1
            context_complete += int(rating)
    sync_freshness = {}
    if db.execute(
        "select 1 from sqlite_master where name='vault_freshness' and type='table'"
    ).fetchone():
        sync_freshness = {
            source: {"seconds": seconds, "measured_at": indexed_at}
            for source, seconds, indexed_at in db.execute(
                "select source,seconds,indexed_at from vault_freshness order by source"
            )
        }
    return {
        "sync_freshness": sync_freshness,
        "offline_completion": fraction(offline_finished, offline_requested),
        "light_edit_acceptance": fraction(accepted_lightly, decided),
        "edit_size": fraction(edited, original),
        "context_hit_rate": fraction(context_complete, context_rated),
        "currently_blocked": blocked,
        "time_to_ready": {
            kind: {"count": len(values), "median_seconds": statistics.median(values)}
            for kind, values in sorted(durations.items())
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "workspace", type=Path, help="A local workspace folder, mounted if encrypted."
    )
    args = parser.parse_args()
    path = (args.workspace / "desk.sqlite3").resolve()
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            print(json.dumps(readout(db), indent=2))
    except sqlite3.Error as exc:
        parser.exit(1, f"Could not read Fieldwork measurements. {exc}\n")


if __name__ == "__main__":
    main()
