"""Select a bounded, verbatim passage from each source for a drafting job."""

import re
from collections import Counter
from hashlib import sha256
from itertools import pairwise

from vault_index import tokens

MAX_SOURCE_CHARS = 4000
CHANGE_BLOCK = 1024
_SENTENCE_BREAK = re.compile(r"\n+|(?<=[.!?])\s+(?=\S)")
_SPEAKER_TURN = re.compile(r"(?m)^(?=[^\s:\n][^:\n]{0,75}:\s)")


def block_fingerprints(body):
    return [
        sha256(body[start : start + CHANGE_BLOCK].encode()).hexdigest()[:16]
        for start in range(0, len(body), CHANGE_BLOCK)
    ]


def changed_passage(previous, current, snapshot):
    """Locate changed material even when it falls beyond the saved draft excerpt."""
    before = previous["body"][:4000]
    start = previous.get("excerpt_start") or 0
    after = current[start : start + len(before)]
    blocks = snapshot.get("body_blocks")
    if not blocks or after != before and previous.get("excerpt_start", 0) is not None:
        return before, after
    fresh = block_fingerprints(current)
    index = next(
        (i for i, (a, b) in enumerate(zip(blocks, fresh)) if a != b),
        min(len(blocks), len(fresh)),
    )
    start = index * CHANGE_BLOCK
    if start >= len(current):
        return (
            "The previous source extended past this point.",
            "The updated source ends here.",
        )
    return "The change falls outside the saved passage.", current[
        start : start + CHANGE_BLOCK
    ]


def _units(body, meeting):
    turns = [match.start() for match in _SPEAKER_TURN.finditer(body)] if meeting else []
    if turns:
        boundaries = sorted({0, *turns, len(body)})
        return list(pairwise(boundaries))
    breaks = re.finditer(r"\n+", body) if meeting else _SENTENCE_BREAK.finditer(body)
    spans = []
    start = 0
    for separator in breaks:
        if separator.start() > start:
            spans.append((start, separator.start()))
        start = separator.end()
    if start < len(body):
        spans.append((start, len(body)))
    return spans


def excerpt(body, query, *, meeting=False, limit=MAX_SOURCE_CHARS):
    if len(body) <= limit:
        return body, 0
    # Keep transcript turns and sentences intact. A cut-off qualification can
    # change the meaning of a statement even if the copied words are verbatim.
    spans = _units(body, meeting)
    wanted = set(tokens(query))
    matches = [set(tokens(body[start:end])) & wanted for start, end in spans]
    active = Counter()
    best_score = (-1, -1)
    best = (0, 0)
    right = 0
    for left, (start, end) in enumerate(spans):
        right = max(right, left)
        while right < len(spans) and spans[right][1] - start <= limit:
            active.update(matches[right])
            right += 1
        if right == left:
            continue
        end = spans[right - 1][1]
        score = (len(active), end - start)
        if score > best_score:
            best_score, best = score, (start, end)
        for term in matches[left]:
            active[term] -= 1
            if not active[term]:
                del active[term]
    start, end = best
    return body[start:end], start
