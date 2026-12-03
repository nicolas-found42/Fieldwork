"""Measured outcomes for this installation, using only its local workflow database."""

import argparse
import json
import re
import sqlite3
import statistics
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from outputs import INLINE_REFERENCE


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


WORD = re.compile(r"[^\W_]+(?:['’‐-][^\W_]+)*", re.UNICODE)


def email_body(text):
    """Use the same inline evidence cleanup as the email export and delivery."""
    return INLINE_REFERENCE.sub("", text).strip()


def words(text):
    return [
        word.casefold().replace("’", "'").replace("‐", "-")
        for word in WORD.findall(text)
    ]


def word_edits(before, after):
    """Count the fewest word substitutions, insertions and deletions."""
    left, right = words(before), words(after)
    left_length, right_length = len(left), len(right)
    prefix = 0
    while prefix < min(left_length, right_length) and left[prefix] == right[prefix]:
        prefix += 1
    left_end, right_end = left_length, right_length
    while (
        left_end > prefix
        and right_end > prefix
        and left[left_end - 1] == right[right_end - 1]
    ):
        left_end -= 1
        right_end -= 1
    left, right = left[prefix:left_end], right[prefix:right_end]
    if not set(left).intersection(right):
        substitutions = min(len(left), len(right))
        insertions = len(right) - substitutions
        deletions = len(left) - substitutions
    else:
        # The second tuple field prefers substitutions when minimum-cost paths tie.
        previous = [(i, i, 0, i, 0) for i in range(len(right) + 1)]
        for i, word in enumerate(left, start=1):
            current = [(i, i, 0, 0, i)]
            for j, target in enumerate(right, start=1):
                if word == target:
                    current.append(previous[j - 1])
                else:
                    cost, moves, replace, add, remove = previous[j - 1]
                    substitute = cost + 1, moves, replace + 1, add, remove
                    cost, moves, replace, add, remove = current[j - 1]
                    insert = cost + 1, moves + 1, replace, add + 1, remove
                    cost, moves, replace, add, remove = previous[j]
                    delete = cost + 1, moves + 1, replace, add, remove + 1
                    current.append(min(substitute, insert, delete))
            previous = current
        _, _, substitutions, insertions, deletions = previous[-1]
    return {
        "distance": substitutions + insertions + deletions,
        "draft_words": left_length,
        "edited_words": right_length,
        "substitutions": substitutions,
        "insertions": insertions,
        "deletions": deletions,
    }


@lru_cache(maxsize=64)
def email_edit_count(before, after):
    counts = word_edits(email_body(before), email_body(after))
    return counts["distance"], counts["draft_words"]


def readout(db):
    offline_requested = offline_finished = accepted_lightly = decided = 0
    context_complete = context_rated = blocked = 0
    edited = original = 0
    email_decisions = email_light = email_changed = email_words = 0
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
        if kind == "email":
            email_decisions += 1
        if stage == "approved":
            final = data.get("body", "")
            initial = data.get("first_review_body", edits.get(identity, final))
            changed, length = (
                email_edit_count(initial, final)
                if kind == "email"
                else changed_words(initial, final)
            )
            edited += changed
            original += length
            light = bool(length and changed / length < 0.20)
            accepted_lightly += int(light)
            if kind == "email":
                email_changed += changed
                email_words += length
                email_light += int(light)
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
        "followup_words_changed": fraction(email_changed, email_words),
        "followup_light_acceptance": fraction(email_light, email_decisions),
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
