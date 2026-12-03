"""Measured outcomes for this installation, using only its local workflow database."""

import argparse
import json
import re
import sqlite3
import statistics
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from outputs import INLINE_REFERENCE

LIGHT_EDIT_THRESHOLD = 0.20


def fraction(numerator, denominator):
    return {
        "numerator": numerator,
        "denominator": denominator,
        "rate": numerator / denominator if denominator else None,
    }


WORD = re.compile(r"[^\W_]+(?:['’‐-][^\W_]+)*", re.UNICODE)


def email_body(text):
    """Remove internal source markers before measuring the approved copy."""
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
    """Count exact word edits for Activity without reconstructing the edit operations."""
    original, revised = words(email_body(before)), words(email_body(after))
    original_length = len(original)
    if original == revised:
        return 0, original_length
    pattern, text = sorted((original, revised), key=len)
    if not pattern:
        return len(text), original_length

    # Myers' bit-vector recurrence. A bit represents one word in the shorter text.
    # https://doi.org/10.1145/316542.316550
    positions = {}
    for index, word in enumerate(pattern):
        positions[word] = positions.get(word, 0) | (1 << index)
    distance = len(pattern)
    last_word = 1 << (distance - 1)
    positive, negative = -1, 0
    for word in text:
        matches = positions.get(word, 0)
        vertical = matches | negative
        horizontal = (((matches & positive) + positive) ^ positive) | matches
        greater = negative | ~(horizontal | positive)
        smaller = positive & horizontal
        distance += bool(greater & last_word) - bool(smaller & last_word)
        greater = (greater << 1) | 1
        smaller <<= 1
        positive = smaller | ~(vertical | greater)
        negative = greater & vertical
    return distance, original_length


def approved_edit_pairs(db, account, kind, *, limit=8):
    """Return one first-draft / approved-revision pair per job on this account."""
    rows = db.execute(
        """select j.kind,j.data,e.before
        from jobs j join edits e on e.id = (
            select first.id from edits first where first.job = j.id
            and first.before <> first.after and first.before <> ''
            and substr(first.before,1,4) <> '---' || char(10)
            order by first.id limit 1
        )
        where j.stage='approved' and j.account=?
        order by (j.kind=?) desc, (select max(last.id) from edits last where last.job=j.id) desc
        limit ?""",
        (account, kind, limit * 3),
    )
    examples = []
    unique = set()
    for output_kind, raw, first_edit in rows:
        data = json.loads(raw)
        before = INLINE_REFERENCE.sub(
            "", data.get("first_review_body") or first_edit
        ).strip()
        after = INLINE_REFERENCE.sub("", data.get("body", "")).strip()
        pair = (before, after)
        if before and after and before != after and pair not in unique:
            unique.add(pair)
            examples.append({"before": before, "after": after, "kind": output_kind})
            if len(examples) == limit:
                break
    return examples


def metric_target(reading, threshold, *, strict=False):
    rate = reading["rate"]
    if rate is None:
        return "unmeasured"
    return "pass" if (rate < threshold if strict else rate >= threshold) else "fail"


def readout(db):
    offline_requested = offline_finished = accepted_lightly = decided = 0
    context_complete = context_rated = blocked = 0
    edited = original = 0
    accepted = measured_approvals = 0
    claim_audits = unsupported = 0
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
        claim_count = data.get("unsupported_claims")
        if type(claim_count) is int and claim_count >= 0:
            claim_audits += 1
            unsupported += claim_count
        if kind == "email":
            email_decisions += 1
        if stage == "approved":
            accepted += 1
            final = data.get("body", "")
            initial = data.get("first_review_body") or edits.get(identity)
            if initial:
                changed, length = email_edit_count(initial, final)
                measured_approvals += bool(length)
                edited += changed
                original += length
                light = bool(length and changed / length < LIGHT_EDIT_THRESHOLD)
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
    metrics = {
        "unsupported_claims": {"audited_drafts": claim_audits, "count": unsupported},
        "sync_freshness": sync_freshness,
        "offline_completion": fraction(offline_finished, offline_requested),
        "light_edit_acceptance": fraction(accepted_lightly, decided),
        "edit_size": fraction(edited, original),
        "followup_words_changed": fraction(email_changed, email_words),
        "followup_light_acceptance": fraction(email_light, email_decisions),
        "context_hit_rate": fraction(context_complete, context_rated),
        "context_rating_coverage": fraction(context_rated, decided),
        "approval_baseline_coverage": fraction(measured_approvals, accepted),
        "currently_blocked": blocked,
        "time_to_ready": {
            kind: {"count": len(values), "median_seconds": statistics.median(values)}
            for kind, values in sorted(durations.items())
        },
    }
    metrics["targets"] = {
        "offline_completion": metric_target(metrics["offline_completion"], 1.0),
        "light_edit_acceptance": metric_target(metrics["light_edit_acceptance"], 0.8)
        if measured_approvals == accepted
        else "unmeasured",
        "edit_size": metric_target(
            metrics["edit_size"], LIGHT_EDIT_THRESHOLD, strict=True
        )
        if measured_approvals == accepted
        else "unmeasured",
        "context_hit_rate": metric_target(metrics["context_hit_rate"], 0.9)
        if context_rated == decided
        else "unmeasured",
    }
    return metrics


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
