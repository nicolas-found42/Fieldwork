"""Replay Jev's development citation audit using public source paragraphs."""

import argparse
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path(__file__).resolve().with_name("development_evidence")
PUBLIC_SOURCES = {
    "docs/gtm-agent-prd.md",
    "docs/workspace-review/offline-acceptance.md",
}
MODEL = "typesafe/jev-1.14"
REVISIONS = {MODEL, "typesafe/jev-1.14-20261014"}
CRITERIA = {
    "supports": "The cited passage states or directly implies the claim.",
    "contradicts": "The cited passage states a fact incompatible with the claim.",
    "says_nothing": "The cited passage leaves the claim unresolved.",
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def build_request(cases, root=ROOT):
    state, questions = {}, {}
    seen = set()
    for case in cases:
        name, source, excerpt = (case[k] for k in ("id", "source", "excerpt"))
        if name in seen or not name.isidentifier():
            raise ValueError(f"Invalid or duplicate citation case: {name}")
        seen.add(name)
        if source not in PUBLIC_SOURCES:
            raise ValueError(
                f"{name}: choose a public source from the audit's allowlist"
            )
        path = root / source
        if path.resolve() != path:
            raise ValueError(f"{name}: use the checked-in public file at {source}")
        paragraphs = path.read_text(encoding="utf-8").split("\n\n")
        found = bool(excerpt.strip()) and excerpt in [row.strip() for row in paragraphs]
        if case["expected"] == "missing_quote":
            if found or not excerpt.strip():
                raise ValueError(
                    f"{name}: the missing-quote control must quote absent text"
                )
            continue
        if not found:
            raise ValueError(f"{name}: quoted paragraph missing or changed in {source}")
        if case["expected"] not in CRITERIA:
            raise ValueError(f"{name}: unknown expected relation")
        state[name] = {"source": source, "excerpt": excerpt, "claim": case["claim"]}
        questions[name] = {
            "type": "choice",
            "instructions": (
                f"How does `{name}.excerpt` relate to `{name}.claim`? "
                "Use this case's excerpt as evidence and take its scope literally."
            ),
            "criteria": CRITERIA,
        }
    if not questions:
        raise ValueError("At least one citation must reach the model")
    return {"model": MODEL, "state": state, "questions": questions}


def fingerprint(request):
    data = json.dumps(
        request, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def replay(cases, request, receipt):
    if receipt["request_sha256"] != fingerprint(request):
        raise ValueError("The recorded Jev receipt is for a different request")
    response = receipt["response"]
    if not isinstance(response, dict):
        raise TypeError("Expected a Jev response object")
    model = response.get("model")
    if not isinstance(model, str) or model not in REVISIONS:
        raise ValueError("Unexpected Jev model revision in the receipt")
    answers = response.get("answers")
    if not isinstance(answers, dict):
        raise TypeError("Expected an object of Jev answers keyed by question ID")
    if answers.keys() != request["questions"].keys():
        raise ValueError("Receipt answer IDs differ from the citation questions")
    for case in cases:
        name, expected = case["id"], case["expected"]
        if expected == "missing_quote":
            yield f"{name}: missing quote (checked in code)"
            continue
        answer = answers[name]
        probabilities = (
            answer.get("probabilities") if isinstance(answer, dict) else None
        )
        if (
            not isinstance(probabilities, dict)
            or answer.get("type") != "choice"
            or probabilities.keys() != CRITERIA.keys()
            or any(
                type(p) not in (int, float) or not 0 <= p <= 1
                for p in probabilities.values()
            )
            or not math.isclose(sum(probabilities.values()), 1, abs_tol=0.02)
        ):
            raise ValueError(f"{name}: malformed Choice answer")
        verdict = answer.get("choice")
        if verdict != expected or probabilities[expected] < 0.8:
            raise ValueError(
                f"{name}: review required (expected {expected}, got {verdict}, {probabilities})"
            )
        yield f"{name}: {verdict} ({probabilities[expected]:.2f})"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--request", action="store_true", help="Print the exact hosted request"
    )
    mode.add_argument(
        "--record",
        nargs=2,
        type=Path,
        metavar=("REQUEST", "RESPONSE"),
        help="Check a fresh response and print a new receipt",
    )
    args = parser.parse_args()
    try:
        cases = load(EVIDENCE / "citations.json")
        request = build_request(cases)
        if args.request:
            print(json.dumps(request, indent=2, ensure_ascii=False))
            return
        if args.record:
            sent_request, response = args.record
            receipt = {
                "request_sha256": fingerprint(load(sent_request)),
                "response": load(response),
            }
        else:
            receipt = load(EVIDENCE / "citation-receipt.json")
        results = list(replay(cases, request, receipt))
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"Development citation audit: {exc}\n")
    if args.record:
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
    else:
        print(f"Replayed {receipt['response']['model']} development citation audit")
        print(*results, sep="\n")


if __name__ == "__main__":
    main()
