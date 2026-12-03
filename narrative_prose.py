"""Rewrite grounded narrative copy with local, bidirectional claim verification."""

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from time import monotonic
from unicodedata import normalize

from judgments import evidence_forms, evidence_from, normalize_claim

CONTRACT = "narrative-claim-receipt-v1"
NARRATIVE_KINDS = frozenset({"brief", "partner_brief", "white_paper", "messaging"})
CITATION = re.compile(r"\s*\[\[([\w./:-]+)\]\]\s*$")
WORDS = re.compile(r"[^\W\d_][\w’'−-]*", re.UNICODE)
FIRST_WORDS = frozenset(
    [
        "a",
        "an",
        "as",
        "at",
        "before",
        "by",
        "during",
        "for",
        "from",
        "in",
        "on",
        "one",
        "only",
        "our",
        "the",
        "their",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "under",
        "when",
        "while",
        "with",
    ]
)
QUANTITY = re.compile(
    r"(?<!\w)(?:[$€£¥]\s*)?[+-]?\d[\d,.]*(?:\s*(?:%|percent|USD|GBP|EUR|CAD|AUD))?"
    r"|\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"hundred|thousand|million|billion|half|quarter|third|fourth|first|second)\b",
    re.IGNORECASE,
)
MEASURE = re.compile(
    r"\b(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?|quarters?|"
    r"kilograms?|kilometers?|miles?|meters?|pounds?|tons?|bytes?|"
    r"dollars?|cents?|euros?|percent|each|every|per|daily|weekly|monthly|annually)\b",
    re.IGNORECASE,
)
TIME = re.compile(
    r"\b(?:mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?|"
    r"january|february|march|april|may|june|july|august|september|october|november|december|"
    r"today|tomorrow|yesterday|tonight|earlier|later|soon|before|after|until|since|"
    r"last|next|now|currently|previously|noon|midnight|morning|afternoon|evening)\b",
    re.IGNORECASE,
)
MODAL = re.compile(
    r"\b(?:must|shall|will|would|can|could|may|might|should|only|unless|until|except|"
    r"subject to|up to|at least|no more than|if|pending|proposed|planned|"
    r"agreed|approved|committed|decided|required|optional|guarantee(?:s|d)?|promise(?:s|d)?|unconfirmed|"
    r"not|never|no|without)\b|\b(?:won’t|won't|can’t|can't|isn’t|isn't|didn’t|didn't)\b",
    re.IGNORECASE,
)
DIRECT_PRONOUN = re.compile(
    r"\b(?:i|me|my|we|us|our|ours|you|your|yours)\b", re.IGNORECASE
)
QUOTED = re.compile(r'“[^”]+”|"[^"]+"')
WORD_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-Z“])")
CONTROL_OR_MARKUP = re.compile(
    r"[\x00-\x1f\x7f\[\]<>`*\\|—]|(?:https?://|@)", re.IGNORECASE
)
STATUSES = ("entailed", "complete", "actor", "stance")

WRITE = """Edit already grounded sentences for the stated audience. Each row corresponds to one fixed place and one source. Rewrite the sentence as short, direct, connected prose. Lead with the point relevant to that section. Use concrete nouns and verbs. Keep exact names, quantities, deadlines, constraints, state of agreement and speaker attribution. Do not turn a request, proposal, estimate or question into a decision or commitment. Prefer removing clutter and quoted filler to changing facts. Keep wording when it is already direct. Return only the same row IDs and each revised sentence. Do not insert headings, markup, sources or new facts."""
VERIFY = """Audit each proposed sentence independently. The source excerpt is the only factual authority and the previous copy describes the required material details. Return `entailed` true only if the excerpt supports the entire proposed sentence, including implicit claims. Return `complete` true only if the proposed sentence preserves all material details in the previous sentence. Return `actor` true only if people, organizations, roles and who did or said what are preserved. Return `stance` true only if negation, certainty, status, time, scope restrictions, conditions and requested or promised action are preserved. If a label is unclear, return false for it. Each row is independent. Return the supplied row IDs."""


@dataclass(frozen=True)
class Claim:
    id: int
    line: int
    heading: str
    source_id: str
    before: str
    excerpt: str
    owner: str
    indent: str


def _fold(text):
    return normalize("NFKC", text).casefold().replace("’", "'")


def _signature(text, pattern):
    tokens = {_fold(match[0]).strip("., ") for match in pattern.finditer(text)}
    if pattern is MEASURE and "every" in tokens:
        tokens.discard("every")
        tokens.add("each")
    return tokens


def _names(text):
    words = list(WORDS.finditer(text))
    return {
        _fold(match[0])
        for index, match in enumerate(words)
        if match[0][0].isupper()
        and (
            (index > 0 and not re.search(r"[.!?]\s*$", text[: match.start()]))
            or match[0].isupper()
            and len(match[0]) > 1
        )
        and _fold(match[0]) not in FIRST_WORDS
    }


def _problem(claim, sentence, limit):
    if not isinstance(sentence, str) or not sentence or len(sentence) > 450:
        return "invalid sentence length"
    if sentence.strip() != sentence or CONTROL_OR_MARKUP.search(sentence):
        return "control characters or markup"
    if sentence[-1] not in ".?!" and not sentence.endswith((".”", "?”", "!”")):
        return "missing sentence punctuation"
    if claim.before.rstrip('”"').endswith("?") != sentence.rstrip('”"').endswith("?"):
        return "changed question or statement"
    if len(sentence.split()) > limit or len(WORD_BOUNDARY.findall(sentence)) > 0:
        return "sentence or word budget"
    for pattern, name in (
        (QUANTITY, "quantity"),
        (MEASURE, "unit"),
        (TIME, "time"),
        (MODAL, "commitment or condition"),
    ):
        if _signature(claim.before, pattern) != _signature(sentence, pattern):
            return f"changed {name}"
    if not _names(claim.before) <= set(map(_fold, WORDS.findall(sentence))):
        return "lost a capitalized name or identifier"
    allowed = set(map(_fold, WORDS.findall(f"{claim.before} {claim.excerpt}")))
    if _names(sentence) - allowed:
        return "added a capitalized name or identifier"
    if (first := WORDS.match(sentence)) and _fold(
        first[0]
    ) not in allowed | FIRST_WORDS:
        return "added an unbound sentence subject"
    if (
        claim.owner
        and _fold(claim.owner) in _fold(claim.before)
        and _fold(claim.owner) not in _fold(sentence)
    ):
        return "lost explicit speaker attribution"
    outside_quotes = QUOTED.sub("", sentence)
    old_pronouns = DIRECT_PRONOUN.findall(QUOTED.sub("", claim.before))
    if set(map(_fold, DIRECT_PRONOUN.findall(outside_quotes))) - set(
        map(_fold, old_pronouns)
    ):
        return "changed personal point of view"
    if any(
        _fold(match[0][1:-1]) not in _fold(claim.excerpt)
        for match in QUOTED.finditer(sentence)
    ):
        return "changed cited quotation"
    return None


def _digest(value):
    raw = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def _binding(body, evidence, audience, model, verifier_model, revisions):
    return _digest(
        [CONTRACT, body, evidence, audience, model, verifier_model, revisions]
    )


def _bounded_claims(current, evidence, shape, kind, protected):
    table = defaultdict(set)
    authoritative = [
        row for row in evidence if row.get("authority") not in ("derived", "generated")
    ]
    for fact in evidence_from(authoritative):
        excerpt = f"{fact.owner}: {fact.text}" if fact.owner else fact.text
        for form in evidence_forms(fact, kind):
            key = (fact.source_id, normalize_claim(form))
            table[key].add((excerpt, fact.owner))
    protected = {
        (row["heading"], row["source_id"], normalize_claim(row["text"]))
        for row in protected
    }
    heading = ""
    findings = []
    valid_source_ids = {record["id"] for record in evidence}
    lines = current.splitlines()
    headings = []
    if not lines or lines[0] != f"# {shape['title']}":
        raise ValueError(
            "Narrative prose kept the source-based draft because the title changed."
        )
    for index, line in enumerate(lines):
        if line.startswith("## "):
            heading = line[3:]
            headings.append(heading)
            continue
        if not (cite := CITATION.search(line)):
            continue
        if not heading or cite[1] not in valid_source_ids:
            raise ValueError(
                "Narrative prose kept the source-based draft because a citation was unavailable."
            )
        prefix = "- " if line.startswith("- ") else ""
        before = line[len(prefix) : cite.start()].strip()
        cache_key = (cite[1], normalize_claim(before))
        matches = table[cache_key]
        if (
            len(matches) == 1
            and (heading, *cache_key) not in protected
            and len(findings) < 18
        ):
            excerpt, owner = next(iter(matches))
            findings.append(
                Claim(
                    len(findings) + 1,
                    index,
                    heading,
                    cite[1],
                    before,
                    excerpt,
                    owner,
                    prefix,
                )
            )
    if headings != list(shape["sections"]):
        raise ValueError(
            "Narrative prose kept the source-based draft because the section order changed."
        )
    return findings


def _rows(ids, properties):
    item = {
        "type": "object",
        "properties": {"id": {"type": "integer", "enum": sorted(ids)}, **properties},
        "required": ["id", *properties],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "rows": {
                "type": "array",
                "minItems": len(ids),
                "maxItems": len(ids),
                "items": item,
            }
        },
        "required": ["rows"],
        "additionalProperties": False,
    }


def _read(raw, ids, fields):
    value = json.loads(raw)
    if (
        not isinstance(value, dict)
        or set(value) != {"rows"}
        or not isinstance(value["rows"], list)
    ):
        raise ValueError("The narrative model returned invalid rows.")
    items = {}
    for row in value["rows"]:
        if not isinstance(row, dict) or set(row) != {"id", *fields}:
            raise ValueError("The narrative model returned invalid row fields.")
        identity = row["id"]
        if type(identity) is not int or identity not in ids or identity in items:
            raise ValueError(
                "The narrative model returned an unknown or repeated claim ID."
            )
        items[identity] = row
    if items.keys() != set(ids):
        raise ValueError("The narrative model omitted a required claim ID.")
    return items


def _remaining(deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("Narrative prose exhausted its local-model time budget.")
    return remaining


def compose(
    call,
    *,
    request,
    evidence,
    shape,
    audience,
    model,
    deadline,
    style,
    critique=None,
    current=None,
    protected=(),
    role="writer",
    verifier_model=None,
    kind="brief",
):
    """Return a verified rewrite and receipt, preserving any rejected or protected rows."""
    if kind not in NARRATIVE_KINDS or not current or not style:
        raise ValueError("This output has no eligible narrative draft to polish.")
    if not isinstance(model, str) or not model.startswith("ollama:"):
        raise ValueError("Narrative prose requires a local Ollama model.")
    verifier_model = verifier_model or model
    if not verifier_model.startswith("ollama:"):
        raise ValueError("Narrative prose requires a local Ollama verifier.")
    claims = _bounded_claims(current, evidence, shape, kind, protected)
    if not claims:
        raise ValueError(
            "The source-based draft has no eligible narrative claims to polish."
        )
    limit = min(
        style.get("max_sentence_words", 30),
        style.get("preferred_sentence_words", 30) + 4,
    )
    ids = {claim.id for claim in claims}
    request_text = {
        "request": request[:2400],
        "audience": audience,
        "max_sentence_words": limit,
        "critic_findings": json.dumps(critique or [], ensure_ascii=False)[:1400],
        "rows": [
            {
                "id": claim.id,
                "section": claim.heading,
                "sentence": claim.before,
                "source_excerpt": claim.excerpt,
            }
            for claim in claims
        ],
    }
    choices = _read(
        call(
            role,
            WRITE,
            request_text,
            _remaining(deadline) * 0.65,
            min(1050, 130 + 58 * len(claims)),
            _rows(ids, {"sentence": {"type": "string"}}),
        ),
        ids,
        ("sentence",),
    )
    candidates = []
    rejections = []
    for claim in claims:
        candidate = choices[claim.id]["sentence"]
        if candidate == claim.before:
            continue
        if reason := _problem(claim, candidate, limit):
            rejections.append({"id": claim.id, "reason": reason})
        else:
            candidates.append((claim, candidate))
    if not candidates:
        reasons = ", ".join(dict.fromkeys(row["reason"] for row in rejections))
        raise ValueError(
            f"Narrative model kept the source-based copy. {reasons or 'No supported wording changes were proposed.'}"
        )
    audit_input = [
        {
            "id": claim.id,
            "source_excerpt": claim.excerpt,
            "previous_sentence": claim.before,
            "proposed_sentence": candidate,
        }
        for claim, candidate in candidates
    ]
    checked_ids = {claim.id for claim, _ in candidates}
    schema = _rows(checked_ids, {key: {"type": "boolean"} for key in STATUSES})
    audited = _read(
        call(
            "verifier",
            VERIFY,
            {"rows": audit_input},
            _remaining(deadline),
            min(720, 90 + 52 * len(candidates)),
            schema,
        ),
        checked_ids,
        STATUSES,
    )
    revisions = []
    lines = current.splitlines()
    for claim, candidate in candidates:
        verdict = audited[claim.id]
        if missing := [key for key in STATUSES if verdict[key] is not True]:
            rejections.append(
                {
                    "id": claim.id,
                    "reason": "independent verifier: " + ", ".join(missing),
                }
            )
        else:
            rendered = f"{claim.indent}{candidate} [[{claim.source_id}]]"
            lines[claim.line] = rendered
            revisions.append(
                {
                    "line": claim.line,
                    "source_id": claim.source_id,
                    "owner": claim.owner,
                    "excerpt": claim.excerpt,
                    "before": claim.before,
                    "sentence": candidate,
                    "verdict": verdict,
                }
            )
    if not revisions:
        reasons = ", ".join(dict.fromkeys(row["reason"] for row in rejections))
        raise ValueError(f"Narrative prose kept the source-based copy. {reasons}.")
    body = "\n".join(lines)
    sources = tuple(
        dict.fromkeys(match[1] for line in lines if (match := CITATION.search(line)))
    )
    receipt = {
        "contract": CONTRACT,
        "binding": _binding(body, evidence, audience, model, verifier_model, revisions),
        "sources": sources,
        "revisions": revisions,
        "rejections": rejections,
        "model": model,
        "verifier_model": verifier_model,
        "body": body,
    }
    return body, receipt


def attested(receipt, body, evidence, audience, model, *, verifier_model=None):
    """Validate the exact bound draft; an edit, source change, or model change invalidates it."""
    verifier_model = verifier_model or model
    if (
        not isinstance(receipt, dict)
        or receipt.get("contract") != CONTRACT
        or receipt.get("body") != body
    ):
        return None
    if receipt.get("binding") != _binding(
        body, evidence, audience, model, verifier_model, receipt.get("revisions")
    ):
        return None
    if (
        receipt.get("model") != model
        or receipt.get("verifier_model") != verifier_model
        or not receipt.get("revisions")
    ):
        return None
    sources = tuple(
        dict.fromkeys(
            match[1] for line in body.splitlines() if (match := CITATION.search(line))
        )
    )
    if tuple(receipt.get("sources", [])) != sources or set(sources) - {
        row["id"] for row in evidence
    }:
        return None
    return sources or None


def attested_lines(
    receipt, edited_body, evidence, audience, model, *, verifier_model=None
):
    """Identify unchanged grounded rewrites in an edited revision by section and exact text."""
    original = receipt.get("body") if isinstance(receipt, dict) else None
    if not original or not attested(
        receipt, original, evidence, audience, model, verifier_model=verifier_model
    ):
        return {}
    previous = {}
    heading = ""
    revisions = {row["line"]: row for row in receipt["revisions"]}
    for index, line in enumerate(original.splitlines()):
        if line.startswith("## "):
            heading = line[3:]
        elif revision := revisions.get(index):
            previous[(heading, line)] = revision["source_id"]
    matched = {}
    heading = ""
    for index, line in enumerate(edited_body.splitlines()):
        if line.startswith("## "):
            heading = line[3:]
        elif source_id := previous.pop((heading, line), None):
            matched[index] = source_id
    return matched


def _section_lines(body):
    heading = ""
    for index, line in enumerate(body.splitlines()):
        if line.startswith("## "):
            heading = line[3:]
        elif index and line.strip():
            yield index, heading, line


def _source_line(line):
    marker = CITATION.search(line)
    if not marker:
        return "", ""
    return marker[1], line[: marker.start()].removeprefix("- ").strip()


def verify_existing(
    call,
    *,
    current,
    previous,
    receipt,
    evidence,
    shape,
    audience,
    model,
    deadline,
    style,
    kind="brief",
    verifier_model=None,
):
    """Verify fixed reviewer prose against eligible cited spans without changing the copy."""
    verifier_model = verifier_model or model
    if (
        kind not in NARRATIVE_KINDS
        or not model.startswith("ollama:")
        or not verifier_model.startswith("ollama:")
    ):
        raise ValueError("This review requires a local narrative verifier.")
    grounded = {
        claim.line: claim
        for claim in _bounded_claims(current, evidence, shape, kind, ())
    }
    checkpoints = {
        claim.line: claim
        for claim in _bounded_claims(previous, evidence, shape, kind, ())
    }
    old_lines = {
        index: (heading, line) for index, heading, line in _section_lines(previous)
    }
    carried = {}
    if attested(
        receipt, previous, evidence, audience, model, verifier_model=verifier_model
    ):
        if current == previous:
            return current, receipt
        for row in receipt["revisions"]:
            index = row["line"]
            heading, line = old_lines[index]
            claim = Claim(
                index,
                index,
                heading,
                row["source_id"],
                row["sentence"],
                row["excerpt"],
                row.get("owner", ""),
                "",
            )
            checkpoints[index] = claim
            carried[(heading, line)] = row
    by_scope = defaultdict(list)
    for claim in checkpoints.values():
        by_scope[(claim.heading, claim.source_id)].append(claim)
    old_copy = set(old_lines.values())
    new_receipts = []
    queries = []
    limit = style.get("max_sentence_words", 30)
    for index, heading, line in _section_lines(current):
        source, candidate = _source_line(line)
        if prior := carried.pop((heading, line), None):
            new_receipts.append({**prior, "line": index})
            continue
        exact = grounded.get(index)
        if exact and (heading, line) in old_copy:
            continue
        if not source:
            if (heading, line) in old_copy:
                continue
            raise ValueError(
                "Add a visible vault citation to each changed factual sentence."
            )
        eligible = by_scope.get((heading, source), [])
        matched_slot = checkpoints.get(index)
        if exact:
            base = exact
        elif matched_slot and matched_slot in eligible:
            base = matched_slot
        elif len(eligible) == 1:
            base = eligible[0]
        else:
            raise ValueError(
                "A changed sentence needs an unambiguous cited source passage."
            )
        if problem := _problem(base, candidate, limit):
            raise ValueError(
                f"A changed sentence did not pass the source checks ({problem})."
            )
        queries.append((index, base, candidate))
    if len(queries) > 18:
        raise ValueError("Verify a smaller batch of changed narrative sentences.")
    if queries:
        rows = [
            {
                "id": index,
                "source_excerpt": claim.excerpt,
                "previous_sentence": claim.before,
                "proposed_sentence": candidate,
            }
            for index, claim, candidate in queries
        ]
        ids = {row["id"] for row in rows}
        schema = _rows(ids, {key: {"type": "boolean"} for key in STATUSES})
        audited = _read(
            call(
                "verifier",
                VERIFY,
                {"rows": rows},
                _remaining(deadline),
                min(720, 90 + 52 * len(rows)),
                schema,
            ),
            ids,
            STATUSES,
        )
        for index, claim, candidate in queries:
            if any(audited[index][key] is not True for key in STATUSES):
                raise ValueError(
                    "The local verifier could not establish support for a changed sentence."
                )
            new_receipts.append(
                {
                    "line": index,
                    "source_id": claim.source_id,
                    "excerpt": claim.excerpt,
                    "owner": claim.owner,
                    "before": claim.before,
                    "sentence": candidate,
                    "verdict": audited[index],
                }
            )
    if not new_receipts:
        raise ValueError(
            "The edited draft has no narrative rewrites to attest. Run the extractive source checks."
        )
    revisions = sorted(new_receipts, key=lambda row: row["line"])
    sources = tuple(
        dict.fromkeys(
            match[1]
            for line in current.splitlines()
            if (match := CITATION.search(line))
        )
    )
    return current, {
        "contract": CONTRACT,
        "binding": _binding(
            current, evidence, audience, model, verifier_model, revisions
        ),
        "sources": sources,
        "revisions": revisions,
        "rejections": [],
        "model": model,
        "verifier_model": verifier_model,
        "body": current,
    }
