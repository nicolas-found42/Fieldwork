"""Source-based exercises and comparable attempts using a reviewed local rubric."""

import json
import re
from collections import defaultdict

from vault import digest, now
from workflow_evidence import snapshot

SOURCES = {"Google Drive", "Notion", "Local folders"}
SCHEMA = """
create table if not exists practice_attempts(
    entry text not null, position integer not null, revision integer not null,
    saved text not null, data text not null, primary key(entry, position)
);
"""
DEFAULT_QUESTION = "What does the selected material require you to do or check?"
WORDS = re.compile(r"[a-z0-9]+", re.IGNORECASE)
STATEMENTS = re.compile(r"(?<=[.!?])\s+|[;\n]+")
LIST_PREFIX = re.compile(r"^\s*(?:\d+[.)]\s+|[-*•]\s+)")
NEGATIVE = re.compile(
    r"\b(?:not|never|avoid|skip|without|don['’]t|mustn['’]t)\b", re.IGNORECASE
)
HEDGE = re.compile(
    r"\b(?:maybe|might|perhaps|unsure|uncertain|unless)\b", re.IGNORECASE
)
STOP = set(
    """a an and are as at be before by can could did do does for from had has have how if
    in into is it its just may must of on or please should so that the their then there
    these they this those to turn up use was were what when where which who why will with
    would you your after next required following step steps procedure during always due turns turned
    about using according need needs say said says under over from selected material
    before finally no not never avoid skip without don't mustn't maybe might perhaps""".split()  # noqa: SIM905
)
FAMILIES = {
    "restart": {"reboot", "reboots", "rebooted", "restarting", "restarted", "restarts"},
    "verify": {
        "check",
        "checks",
        "checking",
        "confirm",
        "verified",
        "verifying",
        "verification",
        "inspect",
        "validation",
        "validate",
        "ensure",
        "ensures",
        "ensuring",
    },
    "record": {"document", "log", "recording", "records", "recorded", "write"},
    "remove": {"removing", "removed", "detach", "disconnect"},
    "install": {"installing", "installed", "attach", "connect"},
    "stop": {"stopped", "stopping", "halt"},
    "open": {"opened", "opening", "unseal"},
    "close": {"closed", "closing", "shut"},
    "equipment": {"device", "machine", "unit"},
    "light": {"lights", "lamp", "indicator"},
}
ALIASES = {alias: cue for cue, aliases in FAMILIES.items() for alias in aliases}
COLORS = {"red", "green", "blue", "yellow", "white", "amber", "orange", "purple"}


def _tokens(text):
    return list(
        dict.fromkeys(
            ALIASES.get(word, word)
            for word in WORDS.findall(text.casefold())
            if (word not in STOP and len(word) > 1) or word.isdecimal()
        )
    )


def _negative(text, predicate):
    words = list(WORDS.finditer(text.lower()))
    for index, word in enumerate(words):
        if ALIASES.get(word[0], word[0]) == predicate:
            return bool(
                NEGATIVE.search(text[words[max(0, index - 4)].start() : word.start()])
            )
    return False


def _readable_sources(identities, notes):
    if (
        not isinstance(identities, list)
        or not 1 <= len(identities) <= 4
        or any(not isinstance(key, str) for key in identities)
    ):
        raise ValueError("Choose one to four documents for this exercise.")
    result = []
    for key in dict.fromkeys(identities):
        note = notes.get(key)
        if not note or note["source"] not in SOURCES:
            raise ValueError("Choose documents available in the local Vault.")
        captured = snapshot(note)
        if not captured["content_available"]:
            raise ValueError(
                "A selected document has no readable text in the local Vault."
            )
        result.append(captured)
    return result


def _candidate(passage, source):
    cues = _tokens(passage)
    if len(cues) < 2 or len(cues) > 24 or len(passage) > 400:
        return None
    return {
        "source": source,
        "passage": passage,
        "cues": cues,
        "negative": _negative(passage, cues[0]),
    }


def propose(fields, records):
    if not isinstance(fields, dict):
        raise TypeError("Choose the materials and question for this exercise.")
    question = fields.get("question", "")
    if not isinstance(question, str) or len(question) > 400:
        raise ValueError("Enter a question of at most 400 characters.")
    question = question.strip() or DEFAULT_QUESTION
    packet = _readable_sources(fields.get("sources"), records)
    candidates = []
    terms = set(_tokens(question))
    for source in packet:
        for line in source["body"].splitlines():
            stripped = LIST_PREFIX.sub("", line.strip())
            if not stripped or stripped.startswith(("#", "|", "`")):
                continue
            for passage in STATEMENTS.split(stripped):
                passage = passage.strip()
                if passage.endswith(("?", ":")):
                    continue
                item = _candidate(passage, source["id"])
                if item and item not in candidates:
                    candidates.append(item)
    if question != DEFAULT_QUESTION:
        evidence = set().union(
            *(
                set(_tokens(source["title"] + "\n" + source["body"]))
                for source in packet
            )
        )
        relevant = [item for item in candidates if terms.intersection(item["cues"])]
        if re.match(r"^how (?:long|many|much|often)\b", question, re.IGNORECASE):
            relevant = [
                item
                for item in relevant
                if any(word.isdecimal() for word in item["cues"])
            ]
        elif re.match(r"^why\b", question, re.IGNORECASE):
            relevant = [
                item
                for item in relevant
                if re.search(
                    r"\b(?:because|in order to|so that|since|reason)\b",
                    item["passage"],
                    re.IGNORECASE,
                )
            ]
        if not terms or not terms <= evidence or not relevant:
            return {
                "question": question,
                "packet": packet,
                "rubric": [],
                "issue": "The captured materials do not establish an answer to this question. Replace the question or add a document.",
            }
        candidates = relevant
    return {
        "question": question,
        "packet": packet,
        "rubric": candidates[:12],
        "issue": ""
        if candidates
        else "The selected materials do not contain a usable answer passage. Add a readable document.",
    }


def save_rubric(fields, records):
    exercise = propose(fields, records)
    if exercise["issue"]:
        raise ValueError(exercise["issue"])
    title = fields.get("title")
    if not isinstance(title, str) or not title.strip() or len(title) > 160:
        raise ValueError("Enter an exercise name of at most 160 characters.")
    digests = fields.get("digests")
    if digests != [row["digest"] for row in exercise["packet"]]:
        raise ValueError(
            "The material changed after the rubric was prepared. Prepare it again."
        )
    indices = fields.get("criteria")
    if (
        not isinstance(indices, list)
        or not indices
        or len(indices) > len(exercise["rubric"])
        or any(
            type(index) is not int or not 0 <= index < len(exercise["rubric"])
            for index in indices
        )
        or fields.get("reviewed") is not True
    ):
        raise ValueError(
            "Choose the criteria and confirm you reviewed the question and passages."
        )
    return {
        "title": title.strip(),
        "question": exercise["question"],
        "packet": exercise["packet"],
        "rubric": [exercise["rubric"][index] for index in sorted(set(indices))],
    }


def _finding(index, criterion, statements):
    cues = set(criterion["cues"])
    exact = []
    ambiguous = []
    conflict = []
    related = []
    for order, line, words in statements:
        shared = cues & words
        if not shared:
            continue
        numbers = {word for word in cues if word.isdecimal()}
        incompatible = bool(
            numbers - words
            and {word for word in words if word.isdecimal()} - numbers
            or (cues & COLORS) - words
            and (words & COLORS) - cues
        )
        if cues <= words:
            observations = (
                ambiguous
                if HEDGE.search(line) or ((cues & COLORS) and ((words & COLORS) - cues))
                else conflict
                if criterion["negative"] != _negative(line, criterion["cues"][0])
                else exact
            )
            observations.append((order, line))
        elif incompatible and cues - numbers - COLORS <= words:
            conflict.append((order, line))
        elif len(shared) >= min(2, len(cues) - 1):
            related.append((order, line))
    if exact and conflict or ambiguous:
        status, matches = "unresolved", exact + conflict + ambiguous
    elif exact:
        status, matches = "supported", exact
    elif conflict:
        status, matches = "inaccurate", conflict
    elif related:
        status, matches = "unresolved", related
    else:
        status, matches = "missing", []
    return {
        "criterion": index,
        "status": status,
        "answer_passages": [line for _, line in matches],
    }, {order for order, _ in matches}


def assess(rubric, answer, target=None):
    statements = [
        (index, line.strip(), set(_tokens(line)))
        for index, line in enumerate(STATEMENTS.split(answer))
        if line.strip()
    ]
    findings = []
    observed = set()
    indices = range(len(rubric)) if target is None else [target]
    for index in indices:
        finding, matched = _finding(index, rubric[index], statements)
        observed.update(matched)
        findings.append(finding)
    unmatched = [
        line for index, line, terms in statements if index not in observed and terms
    ]
    return findings, unmatched


def _availability(source, records):
    note = records.get(source["id"])
    if not note:
        return "unavailable"
    return "updated" if digest(note["body"]) != source["digest"] else "cached"


def require_available(exercise, records):
    if any(_availability(row, records) == "unavailable" for row in exercise["packet"]):
        raise ValueError(
            "An exercise document is unavailable under the current Vault settings."
        )


def assess_attempt(db, identity, exercise, fields, records):
    if not isinstance(fields, dict):
        raise TypeError("Enter a reviewed answer before evaluation.")
    answer = fields.get("answer", "")
    method = fields.get("method", "typed")
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 8000:
        raise ValueError("Enter a reviewed answer of at most 8,000 characters.")
    if method not in ("typed", "dictated") or fields.get("reviewed") is not True:
        raise ValueError("Review the complete answer before evaluation.")
    require_available(exercise, records)
    target = None
    retry = fields.get("retry")
    if retry is not None:
        criterion = fields.get("target")
        if type(retry) is not int or type(criterion) is not int:
            raise ValueError("Choose an earlier finding to retry.")
        saved = db.execute(
            "select revision,data from practice_attempts where entry=? and position=?",
            (identity, retry),
        ).fetchone()
        if (
            not saved
            or saved["revision"] != exercise["revision"]
            or not any(
                row["criterion"] == criterion and row["status"] != "supported"
                for row in json.loads(saved["data"])["findings"]
            )
        ):
            raise ValueError(
                "Choose an unresolved finding from this version of the exercise."
            )
        target = criterion
    revision = exercise["revision"]
    findings, unmatched = assess(exercise["rubric"], answer, target)
    position = db.execute(
        "select coalesce(max(position),0)+1 from practice_attempts where entry=?",
        (identity,),
    ).fetchone()[0]
    receipt = {
        "answer": answer.strip(),
        "method": method,
        "retry": retry,
        "target": target,
        "findings": findings,
        "unresolved_answer_passages": unmatched,
    }
    db.execute(
        "insert into practice_attempts values (?,?,?,?,?)",
        (identity, position, revision, now(), json.dumps(receipt)),
    )
    return position


def display(db, identity, versions, records):
    attempts = defaultdict(list)
    for row in db.execute(
        "select position,revision,saved,data from practice_attempts where entry=? order by position desc",
        (identity,),
    ):
        attempts[row["revision"]].append(
            {
                "position": row["position"],
                "saved": row["saved"],
                **json.loads(row["data"]),
            }
        )
    result = []
    for version in versions:
        unviewable = set()
        packet = []
        for source in version["packet"]:
            status = _availability(source, records)
            if status == "unavailable":
                unviewable.add(source["id"])
                packet.append(
                    {
                        "id": source["id"],
                        "source": source["source"],
                        "availability": status,
                    }
                )
            else:
                packet.append({**source, "availability": status})
        rubric = [
            {"source": row["source"], "unavailable": True}
            if row["source"] in unviewable
            else row
            for row in version["rubric"]
        ]
        result.append(
            {
                **version,
                "packet": packet,
                "rubric": rubric,
                "can_attempt": not unviewable,
                "attempts": attempts[version["revision"]],
            }
        )
    return result
