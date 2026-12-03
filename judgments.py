"""The offline application only reads exact Jev decisions. No network client lives here."""

import hashlib
import json
import math
import re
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
