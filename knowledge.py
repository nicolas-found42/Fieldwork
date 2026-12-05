"""Cited answers over locally available written procedures and conversations."""

import re

from judgments import evidence_from
from vault import digest
from vault_index import tokens
from workflow_evidence import snapshot

WRITTEN = {"Google Drive", "Notion", "Local folders"}
CONVERSATIONS = {"Gmail", "Slack", "Meeting transcripts"}
SOURCES = WRITTEN | CONVERSATIONS
QUESTION_WORDS = {
    "what",
    "when",
    "where",
    "which",
    "how",
    "does",
    "should",
    "could",
    "can",
    "need",
    "get",
    "make",
    "work",
    "step",
    "steps",
    "policy",
    "procedure",
    "guidance",
    "internal",
    "use",
    "our",
}
INSTRUCTION = re.compile(
    r"\b(?:must|required|requires?|should|may|cannot|can(?:not)?|first|then|before|after|submit|file|open|"
    r"complete|record|send|check|attach|request|review|approve|signed?|schedule|assign|create|register)\b",
    re.IGNORECASE,
)
EXCEPTION = re.compile(
    r"\b(?:exceptions?|waiv(?:e|ed|er)|exempt(?:ed|ion)?|unless|only if|may skip|instead of)\b",
    re.IGNORECASE,
)
NEGATIVE = re.compile(
    r"\b(?:must not|should not|do not|cannot|can't|may not|no longer|not required|prohibited|skip)\b",
    re.IGNORECASE,
)
AMOUNT = re.compile(
    r"\b\d+\s+(?:business\s+)?(?:days?|hours?|weeks?|months?|minutes?)\b", re.IGNORECASE
)


def eligible(records):
    return {key: note for key, note in records.items() if note["source"] in SOURCES}


def _terms(text):
    words = set()
    for word in tokens(text):
        if word in QUESTION_WORDS or len(word) <= 2:
            continue
        words.add(
            word[:-3] if len(word) > 7 and word.endswith("ing") else word.rstrip("s")
        )
    return words


def _passages(note, wanted):
    title_terms = _terms(note["title"])
    title_hits = title_terms & wanted
    required = max(1, min(4, (len(wanted) + 1) // 2))
    ranked = []
    for position, fact in enumerate(evidence_from([note], brief=True)):
        body_hits = _terms(fact.text) & wanted
        hits = body_hits | title_hits
        complete = bool(wanted and len(hits) >= required)
        exception = bool(EXCEPTION.search(fact.text))
        instruction = bool(INSTRUCTION.search(fact.text)) and not fact.text.endswith(
            "?"
        )
        if body_hits or title_hits:
            ranked.append(
                {
                    "text": fact.text,
                    "speaker": fact.owner,
                    "direct": complete
                    and (instruction or exception)
                    and (bool(body_hits) or wanted <= title_hits),
                    "exception": exception and complete and not fact.text.endswith("?"),
                    "rank": (
                        int(complete),
                        int(instruction or exception),
                        len(body_hits),
                        len(hits),
                        -position,
                    ),
                }
            )
    ranked.sort(key=lambda row: row["rank"], reverse=True)
    return [
        {key: value for key, value in row.items() if key != "rank"}
        for row in ranked[:3]
    ]


def build(question, candidates):
    wanted = _terms(question)
    evidence = []
    for note in candidates:
        copy = snapshot(note)
        evidence.append(
            {
                **copy,
                "type": "Document" if note["source"] in WRITTEN else "Conversation",
                "passages": _passages(note, wanted)
                if copy["content_available"]
                else [],
            }
        )
    return {
        "title": question[:160],
        "question": question,
        "sources": evidence,
        "governing": [],
    }


def _conflicts(sources):
    cases = []
    for i, first in enumerate(sources):
        for second in sources[i + 1 :]:
            for left in first["passages"]:
                for right in second["passages"]:
                    if not (left["direct"] and right["direct"]):
                        continue
                    overlap = _terms(left["text"]) & _terms(right["text"])
                    changed_duty = bool(NEGATIVE.search(left["text"])) != bool(
                        NEGATIVE.search(right["text"])
                    )
                    changed_due = set(AMOUNT.findall(left["text"])) != set(
                        AMOUNT.findall(right["text"])
                    ) and (AMOUNT.search(left["text"]) and AMOUNT.search(right["text"]))
                    given_exception = left["exception"] or right["exception"]
                    if (
                        len(overlap) < 2
                        or given_exception
                        or not (changed_duty or changed_due)
                    ):
                        continue
                    cases.append(
                        {
                            "first": {"source": first["id"], "text": left["text"]},
                            "second": {"source": second["id"], "text": right["text"]},
                        }
                    )
                    if len(cases) == 8:
                        return cases
    return cases


def display(entry, records):
    visible = []
    for source in entry["sources"]:
        current = records.get(source["id"])
        if current is None:
            visible.append(
                {
                    "id": source["id"],
                    "source": source["source"],
                    "type": source["type"],
                    "observed": source["observed"],
                    "availability": "unavailable",
                    "passages": [],
                }
            )
        else:
            visible.append(
                {
                    **source,
                    "availability": "cached"
                    if digest(current["body"]) == source["digest"]
                    else "updated",
                    "governing": source["id"] in entry["governing"],
                }
            )
    visible.sort(
        key=lambda row: (not row.get("governing", False), row["type"] != "Document")
    )
    clauses = [
        {
            **passage,
            "source": source["id"],
            "type": source["type"],
            "governing": bool(source.get("governing")),
        }
        for source in visible
        for passage in source["passages"]
        if passage["direct"]
    ]
    conflicts = _conflicts(visible)
    gaps = []
    if not clauses:
        gaps.append("The available passages do not settle this question.")
    if sources_missing := any(
        source["availability"] == "unavailable" for source in visible
    ):
        gaps.append("Some previously cited sources are unavailable.")
    if any(source["availability"] == "updated" for source in visible):
        gaps.append(
            "Some cited records changed. Ask the question again to review the current guidance."
        )
    if conflicts:
        gaps.append("The excerpts may disagree. Review both before acting.")
    only_conversations = bool(clauses) and all(
        clause["type"] == "Conversation" for clause in clauses
    )
    if only_conversations:
        gaps.append("Relevant guidance was found in conversations.")
    return {
        **entry,
        "sources": visible,
        "clauses": clauses,
        "conflicts": conflicts,
        "gaps": gaps,
        "can_draft": only_conversations and not sources_missing and not conflicts,
    }


def designate(entry, identities):
    if (
        not isinstance(identities, list)
        or len(identities) > 8
        or any(not isinstance(key, str) for key in identities)
    ):
        raise ValueError("Select available written policy records.")
    available = {
        source["id"]
        for source in entry["sources"]
        if source["type"] == "Document" and source["content_available"]
    }
    if not set(identities) <= available:
        raise ValueError(
            "Choose a readable written record before identifying it as policy."
        )
    return {
        "title": entry["title"],
        "question": entry["question"],
        "sources": entry["sources"],
        "governing": list(dict.fromkeys(identities)),
    }


def handbook_pack(entry, records):
    state = display(entry, records)
    if not state["can_draft"]:
        raise ValueError(
            "Choose an answer with conversation-only guidance and no unresolved source conflict."
        )
    ids = {clause["source"] for clause in state["clauses"]}
    relevant = [source for source in state["sources"] if source["id"] in ids]
    if any(source["availability"] != "cached" for source in relevant):
        raise ValueError(
            "Ask the question again to review the updated sources before preparing a handbook draft."
        )
    pack = []
    for source in relevant:
        original = records[source["id"]]
        excerpts = [
            (f"{clause['speaker']}: " if clause["speaker"] else "") + clause["text"]
            for clause in state["clauses"]
            if clause["source"] == source["id"]
        ]
        pack.append(
            {
                **original,
                "body": "\n\n".join(dict.fromkeys(excerpts)),
                "source_digest": digest(original["body"]),
            }
        )
    return pack
