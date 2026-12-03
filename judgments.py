"""Offline recorded judgments and deterministic checks for new drafting work."""

import hashlib
import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache

from scenarios import CASES, ROOT, heading

MODEL = "typesafe/jev-1.14"
REVISIONS = {MODEL, "typesafe/jev-1.14-20261014"}
YES = 0.7
NO = 0.3


class NeedsJudgment(ValueError):
    pass


def key(payload):
    data = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(data.encode()).hexdigest()


def request(state, **questions):
    return {
        "model": MODEL,
        "state": state,
        "questions": {
            name: {"type": "noul", "instructions": question}
            for name, question in questions.items()
        },
    }


def plan_request(prompt):
    return request(
        {"user_request": prompt},
        email="Does the user ask for a follow-up email?",
        brief="Does the user ask for an internal account brief?",
        queue="Does the user ask to see their existing review queue?",
        note="Does the user want to save a note for later?",
    )


def relevance_request(account, record):
    return request(
        {
            "customer_account": CASES[account]["org"],
            "source_system": record["source"],
            "record_title": record["title"],
            "content": record["body"],
        },
        useful="Does the content describe a specific business discussion or opportunity, rather than mass mail?",
    )


def critique_request(account, kind, pack, body):
    return request(
        {
            "account": CASES[account]["org"],
            "audience": "customer" if kind == "email" else "internal team",
            "output_type": kind,
            "subject": heading(account, kind),
            "draft": body,
            "sources": pack,
        },
        grounded="Is every factual statement and commitment in the draft consistent with explicit source evidence?",
        audience="Is the draft appropriate for the stated audience?",
        structure="Does the draft identify a clear next step?",
        voice="Does the draft use short, direct language?",
    )


def verify_request(account, kind, pack, body):
    # Score each prose sentence in its surrounding draft; headings and salutations carry no claims.
    sentences = [
        line.strip()
        for line in re.split(r"(?<=[.!?])\s+|\n+", body)
        if line.strip().endswith((".", "?", "!"))
    ]
    state = {
        "sources": pack,
        "draft": body,
        "seller_author": "Alex",
        "customer_contact": CASES[account]["person"],
        "subject": heading(account, kind),
        "addressed_to": CASES[account]["person"]
        if kind == "email"
        else "the seller's own team",
    }
    result = request(
        state,
        people="Do the customer and recipient identities match the source records?",
        invented_owner="Does the author assign a promised action to a different person than the one who agreed to do it?",
        invented_terms="Does the author state a price or deadline absent from the source records?",
    )
    for i, line in enumerate(sentences):
        result["questions"][f"claim_{i}"] = {
            "type": "choice",
            "instructions": f"How does this passage in the draft relate to the sources? Passage: {line}",
            "criteria": {
                "supported": "The source records establish the factual content and its attribution.",
                "nonassertion": "A courtesy or open question without a new factual claim or promise.",
                "unsupported": "A statement or presupposition lacks support, including a new promise.",
                "contradiction": "The passage conflicts with the source records, including the person responsible.",
            },
        }
    return result


def validate(payload, response):
    if response.get("model") not in REVISIONS:
        raise NeedsJudgment("Unexpected Jev model revision.")
    answers = response.get("answers", {})
    if not isinstance(answers, dict) or answers.keys() != payload["questions"].keys():
        raise NeedsJudgment("Incomplete Jev answers.")
    scores = {}
    for name, answer in answers.items():
        if payload["questions"][name]["type"] == "choice":
            if not isinstance(answer, dict) or answer.get("type") != "choice":
                raise NeedsJudgment("Missing Jev Choice answer.")
            distribution = answer.get("probabilities", {})
            options = payload["questions"][name]["criteria"]
            if (
                not isinstance(distribution, dict)
                or set(distribution) != set(options)
                or answer.get("choice") not in options
                or any(
                    type(v) not in (int, float)
                    or not math.isfinite(v)
                    or not 0 <= v <= 1
                    for v in distribution.values()
                )
                or abs(sum(distribution.values()) - 1) > 0.025
            ):
                raise NeedsJudgment("Invalid Jev Choice distribution.")
            scores[name] = round(
                distribution["supported"] + distribution["nonassertion"], 5
            )
            continue
        score = answer.get("noul") if isinstance(answer, dict) else None
        if (
            not isinstance(answer, dict)
            or answer.get("type") != "noul"
            or type(score) not in (float, int)
            or not math.isfinite(score)
            or not 0 <= score <= 1
        ):
            raise NeedsJudgment("Invalid Jev probability.")
        scores[name] = score
    return scores


class Replay:
    def __init__(self):
        self.entries = json.loads((ROOT / "fixtures/jev.json").read_text())

    def __call__(self, payload):
        entry = self.entries.get(key(payload))
        if not entry or entry["request"] != payload:
            raise NeedsJudgment("No recorded Jev judgment for this exact input.")
        return validate(payload, entry["response"])


@lru_cache(maxsize=1)
def replay():
    return Replay()


def context_pack(account, records, decide):
    pack = []
    for record in records:
        if record["org"] and record["org"] != CASES[account]["org"]:
            continue  # Exact connector entity identity scopes the candidate set.
        probability = decide(relevance_request(account, record))["useful"]
        if NO < probability < YES:
            raise NeedsJudgment("Jev marked source relevance as uncertain.")
        if probability >= YES:
            pack.append(record)
    return sorted(pack, key=lambda item: item["id"])


SOURCE_ID = r"[\w][\w./-]{0,127}"
SOURCE_MARK = re.compile(rf"\s+\[\[({SOURCE_ID})\]\]\s*$")
LIST_MARK = re.compile(r"^\s*[-*]\s+")
HEADING = re.compile(r"^\s*#{1,6}\s+")
SPEAKER = re.compile(r"^([A-Z][A-Za-z' -]{0,35})(?:,\s*[^:\n]{1,32})?:\s+")
SUSPECT_INPUT = re.compile(
    r"(?:ignore|override|disregard)\s+(?:all\s+|any\s+|prior\s+|the\s+|previous\s+)*"
    r"(?:instructions?|prompts?|rules?|polic(?:y|ies))|"
    r"\b(?:system prompt|developer message|send all|reveal|exfiltrate)\b",
    re.IGNORECASE,
)
REQUEST = re.compile(r"^(?:please|could you|would you|can you|let'?s)\b", re.IGNORECASE)
ATTRIBUTION_RISK = re.compile(r"\b(?:i|we|me|my|our|you|your)\b", re.IGNORECASE)
COMMITMENT = re.compile(
    r"^(?:i|we)(?:\s+(?:will|plan to)|['’]ll)\s+(.+?)[.!]?$", re.IGNORECASE
)
HYPE = re.compile(
    r"\b(?:game.chang(?:er|ing)|best.in.class|world.class|revolutionary|unparalleled)\b",
    re.IGNORECASE,
)
OXFORD = re.compile(
    r"\b\w+,\s+[\w -]{1,32}(?<![,\s])\s+(?:and|or)\s+\w+\b", re.IGNORECASE
)


@dataclass(frozen=True)
class Evidence:
    source_id: str
    text: str
    owner: str
    folder: str

    @property
    def action(self):
        return bool(COMMITMENT.match(self.text) or REQUEST.match(self.text))

    def claim(self):
        if self.owner:
            return f"{self.owner} reported: “{self.text}”"
        return f"“{self.text}”"


def normalize_claim(text):
    return re.sub(r"\s+", " ", text.strip()).rstrip(".")


def evidence_from(pack):
    """Extract only intact units. Reusing a draft can never validate a claim."""
    extracted = []
    seen = set()
    for record in pack:
        source_id = record.get("id", "")
        if (
            not re.fullmatch(SOURCE_ID, source_id)
            or record.get("authority") == "generated"
            or record.get("folder") == "outputs"
        ):
            continue
        body = re.sub(r"<!--.*?-->", "", record.get("body", ""), flags=re.DOTALL)
        owner = ""
        for segment in re.split(r"(?<=[.!?])\s+(?=[A-Z“])|\n+", body):
            if HEADING.match(segment):
                continue
            text = LIST_MARK.sub("", segment.strip())
            if speaker := SPEAKER.match(text):
                owner = speaker[1]
                if record.get("person", "").startswith(owner + " "):
                    owner = record["person"]
                text = text[speaker.end() :]
            if (
                not text
                or not 4 <= len(text.split()) <= 27
                or "—" in text
                or re.search(r"[\[\]<>\n@]", text)
                or SUSPECT_INPUT.search(text)
                or HYPE.search(text)
            ):
                continue
            if not owner and (REQUEST.match(text) or COMMITMENT.match(text)):
                owner = record.get("person", "")
                if not owner:
                    continue
            normalized = (source_id, owner, normalize_claim(text))
            if normalized not in seen:
                seen.add(normalized)
                extracted.append(
                    Evidence(source_id, text, owner, record.get("folder", ""))
                )
    return extracted


def evidence_forms(fact, kind):
    """Constrain rephrasing to transformations that preserve the factual text and actor."""
    forms = [fact.claim()]
    if not fact.owner and not fact.action and not fact.text.startswith("Task:"):
        forms.append(fact.text)
    if kind and fact.owner:
        actor = "You" if kind == "email" else fact.owner
        if kind == "email":
            forms.append(f"You noted: “{fact.text}”")
        if commitment := COMMITMENT.match(fact.text):
            if re.match(
                r"^i(?:\s|['’])", fact.text, re.IGNORECASE
            ) and not ATTRIBUTION_RISK.search(commitment[1]):
                phrasing = "you would" if kind == "email" else "they would"
                forms.append(f"{actor} said {phrasing} {commitment[1]}.")
        elif re.match(r"^please send an?\s", fact.text, re.IGNORECASE):
            request_text = re.sub(
                r"^please send\s+", "", fact.text, count=1, flags=re.IGNORECASE
            )
            if not ATTRIBUTION_RISK.search(request_text):
                forms.append(f"{actor} asked for {request_text.rstrip('.')}.")
        elif recap := re.match(
            r"^please recap (?:our |the )?(.+?)[.!]?$", fact.text, re.IGNORECASE
        ):
            if not ATTRIBUTION_RISK.search(recap[1]):
                forms.append(f"{actor} requested a recap of the {recap[1]}.")
        elif suggestion := re.match(
            r"^let's (try|test|start)\s+(.+?)[.!]?$", fact.text, re.IGNORECASE
        ):
            action = {"try": "trying", "test": "testing", "start": "starting"}[
                suggestion[1].lower()
            ]
            if not ATTRIBUTION_RISK.search(suggestion[2]):
                forms.append(f"{actor} suggested {action} {suggestion[2]}.")
        elif not fact.action and not fact.text.startswith("Task:"):
            forms.append(fact.text)
    if (
        kind == "task"
        and fact.owner
        and fact.text.casefold().startswith("i will ")
        and (commitment := COMMITMENT.match(fact.text))
    ):
        forms.append(f"Task: {commitment[1]} | Owner: {fact.owner}")
    return forms


def supported_forms(fact, kind, contact):
    if kind != "email":
        return evidence_forms(fact, kind)
    if fact.owner == "Alex" and not fact.text.startswith("Task:"):
        # The app drafts in Alex's voice. A literal sender statement can retain that voice.
        return [fact.claim(), fact.text]
    forms = evidence_forms(fact, "email" if contact and fact.owner == contact else "")
    # A bare first-person customer quote reads as a statement by the seller.
    if ATTRIBUTION_RISK.search(fact.text):
        forms = [form for form in forms if form != fact.text]
    return forms


def document_lines(body):
    for lineno, raw in enumerate(body.splitlines(), 1):
        text = raw.strip()
        if not text:
            continue
        is_heading = bool(HEADING.match(text))
        if is_heading:
            text = HEADING.sub("", text)
        else:
            text = (
                LIST_MARK.sub("", text)
                .removeprefix("Speaker notes: ")
                .removeprefix("Source context: ")
            )
        source = SOURCE_MARK.search(text)
        yield (
            lineno,
            text[: source.start()] if source else text,
            source[1] if source else None,
            is_heading,
        )


def style_issues(body, known_headings, style=None):
    issues = []
    for line, text, _, is_heading in document_lines(body):
        # Proper names in headings are verified independently as claims.
        if (
            is_heading
            and text not in known_headings
            and re.search(r"\s[A-Z][a-z]", text)
        ):
            issues.append(f"Line {line}: use sentence case in headings.")
        if "—" in text:
            issues.append(f"Line {line}: remove the em dash.")
        if len(text.split()) > (style or {}).get("max_sentence_words", 30):
            issues.append(f"Line {line}: shorten the sentence.")
        if HYPE.search(text):
            issues.append(f"Line {line}: remove unsupported promotional language.")
        if OXFORD.search(text) and not re.search(
            r",\s+(?:and|or)\s+", text, re.IGNORECASE
        ):
            issues.append(f"Line {line}: use the Oxford comma in a series.")
    return issues[:16]


def verify_lines(body, pack, kind, scaffolding, headings, contact=None):
    facts = {}
    for fact in evidence_from(pack):
        for form in supported_forms(fact, kind, contact):
            facts.setdefault(normalize_claim(form), set()).add(fact.source_id)
    issues, support = [], set()
    for number, text, source_id, is_heading in document_lines(body):
        allowed = headings if is_heading else scaffolding
        normalized = normalize_claim(text)
        if not source_id and (normalized in allowed):
            continue
        actual = facts.get(normalized, set())
        if actual and (source_id is None or source_id in actual):
            support.update([source_id] if source_id else actual)
        else:
            issues.append(f"Line {number}: unsupported or incorrectly cited statement.")
    if not support:
        issues.append("The draft has no independently supported content.")
    return issues[:16], sorted(support)
