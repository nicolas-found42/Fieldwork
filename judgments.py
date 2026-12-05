"""Offline recorded judgments and deterministic checks for new drafting work."""

import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from email.utils import parseaddr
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


SOURCE_ID = r"[\w][\w.:/-]{0,127}"
SOURCE_MARK = re.compile(rf"\s+\[\[({SOURCE_ID})\]\]\s*$")
LIST_MARK = re.compile(r"^\s*[-*]\s+")
HEADING = re.compile(r"^\s*#{1,6}\s+")
SPEAKER = re.compile(
    r"^(?P<name>[^\W\d_][\w.'’ -]{0,49}?)"
    r"(?:[ \t]*\((?P<parenthetical>[^():\n]{1,50})\)|,[ \t]*(?P<department>[^:\n]{1,50}))?"
    r":[ \t]+"
)
REPORTED_SPEAKER = re.compile(
    r"\s+(?:said|reported|stated|confirmed|replied)$", re.IGNORECASE
)
CORRESPONDENCE = frozenset({"Gmail", "Outlook", "Email"})
MAIL_FIELD = re.compile(
    r"^(?P<field>From|To|Cc|Bcc|Date|Sent|Subject):[ \t]*(?P<value>.*)$", re.IGNORECASE
)
DIRECTED_MAIL = re.compile(
    r"^(?P<name>[^:\n]{1,50}?) to (?P<recipients>[^:\n]{1,90}):[ \t]+"
)
NAME_PARTICLES = frozenset(
    {"al", "da", "de", "del", "di", "dos", "du", "la", "le", "van", "von"}
)
EVIDENCE_FIELD = re.compile(
    r"^(?:audience|(?:(?:previous|prior|current|new|former) )?(?:stage|phase|status)|scope|owner|baseline|positioning|proof point|next steps?|working decision|participants|objection|response|guardrail)$",
    re.IGNORECASE,
)
DECK_GUIDANCE = {
    "Opportunity": "Introduce the opportunity using the recorded context: ",
    "Current workflow": "Explain the starting point: ",
    "Proposed approach": "Walk through the proposed approach: ",
    "Evidence to collect": "Explain how the team will judge the trial: ",
    "Next steps": "Discuss the decision or follow-up: ",
}
DECK_SOURCE_PREFIXES = (*DECK_GUIDANCE.values(), "Review the recorded next action: ")
DECK_QUESTION_REQUEST = re.compile(
    r"^(?:For (?:the|this) (?:meeting|call|demo|review), )?(?:please )?ask me "
    r"(?:(?:to (?=(?:name|nominate|choose|select|identify)\b)(?P<action>[^.!?]{4,115}))"
    r"|(?P<question>(?:who|which|what)\b[^.!?]{4,115}))[.!?]?$",
    re.IGNORECASE,
)
DECK_ADDRESSEE = re.compile(r"[A-Z][\w'’.-]*(?: [A-Z][\w'’.-]*){0,3}")
DECK_EMBEDDED_VOICE = re.compile(
    r"\b(?:i|me|my|mine|we|us|our|ours|you|your|yours)\b|[\[\]<>\r\n]",
    re.IGNORECASE,
)


def deck_decision_question(owner, text):
    """Voice an explicit participant request without turning it into a commitment."""
    if not DECK_ADDRESSEE.fullmatch(owner):
        return ""
    if match := DECK_QUESTION_REQUEST.fullmatch(text):
        if DECK_EMBEDDED_VOICE.search(match["action"] or match["question"]):
            return ""
        if action := match["action"]:
            return f"{owner}, could you {action}?"
        return f"{owner}, {match['question']}?"
    return ""


TIME_ZONE = re.compile(
    r"^(?:Eastern|Central|Mountain|Pacific|Atlantic|Alaska|Hawaii|[ECMP](?:[SD])?T|UTC|GMT|BST|CET|CEST|IST|JST|AEST|AEDT)\b",
    re.IGNORECASE,
)
TIME_ABBREVIATION = re.compile(r"\b[ap]\.m\.$", re.IGNORECASE)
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
PERSONAL_COMMITMENT = re.compile(r"^I(?: will|['’]ll)\s+(.+?)[.!]?$", re.IGNORECASE)
_TASK_AVAILABILITY = re.compile(r"^I can\s+(.+?)[.!]?$", re.IGNORECASE)
_STRUCTURED_TASK = re.compile(
    r"^Task:\s*(?P<action>[^|]+?)\s*\|\s*Owner:\s*(?P<owner>[^|]+?)"
    r"(?:\s*\|\s*Due:\s*(?P<due>[^|]+?))?$",
    re.IGNORECASE,
)
UNCONFIRMED_TASK = re.compile(
    r"^(?:not|never|try|hope|consider|probably|maybe|be able to)\b|"
    r"\b(?:if|unless|depending on|subject to|provided that|assuming|as long as)\b",
    re.IGNORECASE,
)
_WEEKDAY = (
    r"Mon(?:day)?|Tue(?:sday)?|Wed(?:nesday)?|Thu(?:rsday)?|Fri(?:day)?|"
    r"Sat(?:urday)?|Sun(?:day)?"
)
_CALENDAR_DATE = (
    r"(?:January|February|March|April|May|June|July|August|September|October|"
    r"November|December)\s+\d{1,2}(?:,?\s+\d{4})?"
)
_TASK_TIMING = (
    rf"(?:(?:{_WEEKDAY})(?:,?\s+{_CALENDAR_DATE})?|{_CALENDAR_DATE}|"
    r"tomorrow|tonight|noon|end of day|\d{4}-\d{2}-\d{2})"
)
TASK_DEADLINE = re.compile(
    rf"\s+(?:(?:by|on)\s+)?(?P<due>{_TASK_TIMING})(?:\s+(?:instead|now))?$",
    re.IGNORECASE,
)
_TIMING_CORRECTION = re.compile(
    rf"^(?:the\s+)?(?P<old>{_TASK_TIMING})(?:\s+(?:deadline|date|slot))?\s+"
    r"(?:(?:is|was)\s+(?:no longer|not)|won['’]t be)\s+"
    r"(?:possible|available|workable|feasible|valid|correct)\b",
    re.IGNORECASE,
)
_WEEKDAY_ONLY = re.compile(rf"(?:{_WEEKDAY})", re.IGNORECASE)
RETRACTED_COMMITMENT = re.compile(
    r"\b(?:no longer (?:need(?:s)? to|plan(?:s)? to|will)|(?:do|does) not need to|"
    r"don['’]t need to|doesn['’]t need to|won['’]t|will not|will no longer|"
    r"no (?:longer any )?need (?:for .{1,42} )?to)\s+(?P<action>[^.;!?]+)",
    re.IGNORECASE,
)
HYPE = re.compile(
    r"\b(?:game.chang(?:er|ing)|best.in.class|world.class|revolutionary|unparalleled)\b",
    re.IGNORECASE,
)
OXFORD = re.compile(
    r"\b\w+,\s+[\w -]{1,32}(?<![,\s])\s+(?:and|or)\s+\w+\b", re.IGNORECASE
)
COMPARISON_LEAD = re.compile(
    r"^For (?:a|an|the) [^,;.!?]{0,65}\b(?:comparison|review|evaluation|study),\s+"
    r"(?=(?:use|compare|score|measure|count|select|review|retain|include|exclude|record|collect|sample)\b)",
    re.IGNORECASE,
)
PROCEDURE_LEAD = re.compile(
    r"^To [^,;.!?]{2,85},\s+"
    r"(?=(?:open|choose|select|click|submit|check|use|create|enter|save|review|record|attach)\b)",
    re.IGNORECASE,
)
EVIDENCE_MAX_WORDS = 27
VOICE_MAX_WORDS = 30
TWO_MEASURE_CLAIM = re.compile(
    r"^The (?:(?:requested|planned|proposed) )?(?:measures|metrics)(?: we (?:want|propose))? are, first, "
    r"(?P<first>[^;!?]{12,180}?) and, separately, (?P<second>[^;!?]{10,150})\.$",
    re.IGNORECASE,
)
_FACT_LEAD = re.compile(
    r"^(?:(?:For|During|On|At|In|By) [^,;.!?]{2,105}, |(?:Each|Every) [A-Za-z-]+ )"
)
_FACT_CLAUSE = re.compile(
    r"^(?:(?i:the|no|both)\s+)?(?P<actor>[\w’'-]+(?:\s+[\w’'-]+){0,13}?)\s+"
    r"(?i:would|will|should|must|may|might|could|can|cannot|is|are|was|were|has|have|"
    r"had|does|do|did|reported|confirmed|approved|declined|recorded|requested|remains?)\b\s+\S"
)
_DEPENDENT_LEAD = re.compile(
    r"^(?:i|we|they|it|he|she|you|this|that|these|those|which|when|where|while|if|"
    r"unless|only|although|because|given|assuming|provided|subject to|do|don't|"
    r"please|keep|make|write|draft|say|tell|ensure|include|omit|send|use|ask|"
    r"and|or|but|then|instead|therefore)\b",
    re.IGNORECASE,
)
_DRAFT_DIRECTION = re.compile(
    r"^(?:(?:the|your|our|a) )?(?:(?:first|final) )?"
    r"(?:draft|copy|answer|response|assistant|model|output|instructions?)\b",
    re.IGNORECASE,
)
_SHARED_QUALIFIER = re.compile(
    r"\b(?:if|unless|subject to|contingent|assuming|provided that|depend\w* on|except|"
    r"otherwise|then|instead|respectively|latter|former|before|after|until|"
    r"only|in either case|follow(?:s|ed|ing) that|propos(?:ed|al)|target|forecast|"
    r"estimated|preliminary|tentative|unconfirmed)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Evidence:
    source_id: str
    text: str
    owner: str
    folder: str
    owner_role: str = ""

    @property
    def action(self):
        return bool(COMMITMENT.match(self.text) or REQUEST.match(self.text))

    def claim(self):
        if self.owner:
            return f"{self.owner} reported: “{self.text}”"
        return f"“{self.text}”"


def normalize_claim(text):
    return re.sub(r"\s+", " ", text.strip()).rstrip(".")


def attribution_name(label):
    """Accept only name-shaped labels, without interpreting a department as the actor."""
    label = REPORTED_SPEAKER.sub("", label.strip())
    parts = label.split()
    if (
        parts
        and parts[0][0].isupper()
        and all(
            re.fullmatch(r"[^\W\d_][^\W\d_.'’\-]*(?:[.’'\-][^\W\d_]+)*\.?", part)
            and (part[0].isupper() or part in NAME_PARTICLES)
            for part in parts
        )
    ):
        return " ".join(parts)
    return ""


def evidence_segments(body):
    for line in body.splitlines():
        begin = 0
        for boundary in re.finditer(r"(?<=[.!?])\s+(?=[A-Z“])", line):
            if TIME_ABBREVIATION.search(line[: boundary.start()]) and TIME_ZONE.match(
                line[boundary.end() :]
            ):
                continue
            yield line[begin : boundary.start()]
            begin = boundary.end()
        yield line[begin:]


def _has_explicit_claim(text, *, allow_lead=False):
    subject_wording = text
    if allow_lead and (lead := _FACT_LEAD.match(text)):
        subject_wording = text[lead.end() :]
    if _DEPENDENT_LEAD.match(subject_wording) or _DRAFT_DIRECTION.match(
        subject_wording
    ):
        return False
    match = _FACT_CLAUSE.match(subject_wording)
    if not match:
        return False
    return bool(
        subject_wording != text
        or subject_wording[0].isupper()
        or re.match(r"^(?:the|no|both)\s", subject_wording, re.IGNORECASE)
    )


def _bounded_fact_units(text, field):
    words = len(text.split())
    if (2 if field else 4) <= words <= EVIDENCE_MAX_WORDS:
        return (text,)
    if field or not text.endswith("."):
        return ()
    if EVIDENCE_MAX_WORDS < words <= VOICE_MAX_WORDS and (
        _has_explicit_claim(text, allow_lead=True) or TWO_MEASURE_CLAIM.fullmatch(text)
    ):
        return (text,)
    # Semicolons can join complete propositions. Only split when both
    # subjects are explicit and the original has no potentially shared gate.
    if (
        not VOICE_MAX_WORDS < words <= EVIDENCE_MAX_WORDS * 2
        or text.count(";") != 1
        or _SHARED_QUALIFIER.search(text)
    ):
        return ()
    left, right = (part.strip() for part in text.split(";"))
    if not all(
        4 <= len(clause.split()) <= EVIDENCE_MAX_WORDS and _has_explicit_claim(clause)
        for clause in (left, right)
    ):
        return ()
    return (left + ".", right)


def evidence_from(pack, *, brief=False):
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
        is_mail = record.get("source") in CORRESPONDENCE
        if record.get("source") == "Meeting transcripts":
            body = transcript_text(body)
        owner = owner_role = ""
        previous = ""
        for segment in evidence_segments(body):
            prior, previous = previous, ""
            if HEADING.match(segment):
                continue
            text = LIST_MARK.sub("", segment.strip())
            if is_mail and text == "---":
                owner = owner_role = ""
                continue
            if is_mail and (header := MAIL_FIELD.fullmatch(text)):
                if header["field"].casefold() == "from":
                    name, address = parseaddr(header["value"])
                    owner = attribution_name(name)
                    if (
                        not owner
                        and address
                        and address.casefold() == record.get("email", "").casefold()
                    ):
                        owner = attribution_name(record.get("person", ""))
                    owner_role = ""
                continue
            if is_mail and text.startswith(">"):
                continue
            if (
                is_mail
                and (directed := DIRECTED_MAIL.match(text))
                and (writer := attribution_name(directed["name"]))
                and all(
                    attribution_name(recipient.strip())
                    for recipient in re.split(
                        r",\s*(?:and\s+)?|\s+and\s+", directed["recipients"]
                    )
                )
            ):
                owner, owner_role = writer, ""
                text = text[directed.end() :]
            field = False
            if speaker := SPEAKER.match(text):
                prior = ""
                field = bool(EVIDENCE_FIELD.fullmatch(speaker["name"]))
                if field:
                    owner = owner_role = ""
                else:
                    owner = attribution_name(speaker["name"])
                    owner_role = (
                        speaker["parenthetical"] or speaker["department"] or ""
                    ).strip()
                    if owner_role and not re.fullmatch(r"[\w ’'&/-]{1,32}", owner_role):
                        owner_role = ""
                    if (
                        owner
                        and not speaker["parenthetical"]
                        and record.get("person", "").startswith(owner + " ")
                    ):
                        owner = record["person"]
                    text = text[speaker.end() :]
            if (
                not text
                or "—" in text
                or re.search(r"[\[\]<>\n@]", text)
                or SUSPECT_INPUT.search(text)
                or HYPE.search(text)
            ):
                continue
            previous = text
            units = (
                _brief_trial_units(text, owner, prior) if brief and not field else ()
            ) or _bounded_fact_units(text, field)
            if not units:
                continue
            if (
                not owner
                and record.get("authority") in ("provider", "human")
                and re.match(r"^(?:I|we|my|our)\b", text, re.IGNORECASE)
            ):
                continue
            if not owner and (REQUEST.match(text) or COMMITMENT.match(text)):
                if record.get("source") == "Meeting transcripts" or record.get(
                    "authority"
                ) in ("provider", "human"):
                    continue
                owner = record.get("person", "")
                if not owner:
                    continue
            for unit in units:
                normalized = (source_id, owner, owner_role, normalize_claim(unit))
                if normalized not in seen:
                    seen.add(normalized)
                    extracted.append(
                        Evidence(
                            source_id, unit, owner, record.get("folder", ""), owner_role
                        )
                    )
    return extracted


def confirmed_task(fact):
    """Render a named speaker's own unconditional promise as an actionable row."""
    parts = _active_task_parts(fact)
    if not parts:
        return None
    action, due = parts
    title = (
        f"{fact.owner} said: “{fact.text}”"
        if ATTRIBUTION_RISK.search(action)
        else action[0].upper() + action[1:]
    )
    row = f"Task: {title} | Owner: {fact.owner}"
    return f"{row} | Due: {due}" if due else row


@dataclass(frozen=True)
class _TaskRevision(Evidence):
    """A dated availability statement backed by an explicit timing correction."""

    action_text: str = ""
    due_text: str = ""


def _task_timing(action):
    if UNCONFIRMED_TASK.search(action) or "|" in action:
        return None
    due = TASK_DEADLINE.search(action)
    if due:
        return action[: due.start()].strip().rstrip(","), due["due"]
    return action, ""


def _active_task_parts(fact):
    if not fact.owner:
        return None
    if isinstance(fact, _TaskRevision):
        return fact.action_text, fact.due_text
    if structured := _STRUCTURED_TASK.fullmatch(fact.text):
        action, due = structured["action"].strip(), (structured["due"] or "").strip()
        if (
            structured["owner"] != fact.owner
            or UNCONFIRMED_TASK.search(action)
            or (due and not re.fullmatch(_TASK_TIMING, due, re.IGNORECASE))
        ):
            return None
        return action, due
    if commitment := PERSONAL_COMMITMENT.fullmatch(fact.text):
        return _task_timing(commitment[1])
    return None


def _structured_task_fact(fact):
    text = f"Task: {fact.text}" if fact.owner.casefold() == "task" else fact.text
    if (matched := _STRUCTURED_TASK.fullmatch(text)) and (
        owner := attribution_name(matched["owner"])
    ):
        return Evidence(fact.source_id, text, owner, fact.folder)
    return fact


def _task_identity(fact, action):
    return fact.owner.casefold(), normalize_claim(action).casefold()


def _task_is_later(index, earlier, other_index, later, times):
    if earlier.source_id == later.source_id:
        return other_index > index
    return _later_record(times[later.source_id], times[earlier.source_id])


def _same_task_day(past, corrected):
    past, corrected = (value.casefold().replace(",", "") for value in (past, corrected))
    return (
        past == corrected
        or bool(_WEEKDAY_ONLY.fullmatch(corrected))
        and past[:3] == corrected[:3]
    )


def _dated_task_revision(index, fact, facts, previous, times):
    if not fact.owner or not (availability := _TASK_AVAILABILITY.fullmatch(fact.text)):
        return None
    if not (parts := _task_timing(availability[1])):
        return None
    action, due = parts
    if not due:
        return None
    prior = [
        old_due
        for other_index, other, old_due in previous.get(
            _task_identity(fact, action), ()
        )
        if old_due
        and not _same_task_day(old_due, due)
        and not _same_task_day(due, old_due)
        and _task_is_later(other_index, other, index, fact, times)
    ]
    if not prior:
        return None
    # A bare offer stays tentative. An explicit correction scopes a new date
    # to a promise already made by the same named owner for the same action.
    neighboring = facts[max(0, index - 1) : index] + facts[index + 1 : index + 2]
    if not re.search(r"\binstead[.!]?$", fact.text, re.IGNORECASE) and not any(
        other.source_id == fact.source_id
        and other.owner == fact.owner
        and (change := _TIMING_CORRECTION.match(other.text))
        and any(_same_task_day(old, change["old"]) for old in prior)
        for other in neighboring
    ):
        return None
    return _TaskRevision(
        fact.source_id, fact.text, fact.owner, fact.folder, fact.owner_role, action, due
    )


def task_evidence(pack):
    """Return current named commitments and their exact supporting evidence."""
    primary = [
        row for row in pack if row.get("authority") not in ("generated", "derived")
    ]
    facts = [_structured_task_fact(fact) for fact in evidence_from(primary)]
    times = {
        row["id"]: row.get("meeting_date")
        or row.get("event_date")
        or row.get("modified_at")
        or ""
        for row in primary
    }
    cancellations = []
    for index, fact in enumerate(facts):
        if match := RETRACTED_COMMITMENT.search(fact.text):
            cancellations.append((index, fact, match))
    commitments = {}
    for index, fact in enumerate(facts):
        if (parts := _active_task_parts(fact)) and confirmed_task(fact):
            action, due = parts
            commitments.setdefault(_task_identity(fact, action), []).append(
                (index, fact, due)
            )
    original = facts[:]
    for index, fact in enumerate(original):
        if revision := _dated_task_revision(index, fact, original, commitments, times):
            facts[index] = revision
    for index, fact in enumerate(facts):
        if isinstance(fact, _TaskRevision):
            commitments[_task_identity(fact, fact.action_text)].append(
                (index, fact, fact.due_text)
            )
    allowed = []
    for index, fact in enumerate(facts):
        if (parts := _active_task_parts(fact)) and confirmed_task(fact):
            action, _ = parts
            if any(
                _retracts_task(index, fact, action, later_index, other, match, times)
                for later_index, other, match in cancellations
            ) or any(
                other_due and _task_is_later(index, fact, other_index, other, times)
                for other_index, other, other_due in commitments[
                    _task_identity(fact, action)
                ]
            ):
                continue
        allowed.append(fact)
    return allowed


def current_task_rows(pack, limit=48):
    """Expose the reconciled commitments used to ground task review."""
    rows = []
    for fact in task_evidence(pack):
        if confirmed_task(fact):
            action, due = _active_task_parts(fact)
            rows.append(
                {
                    "action": action,
                    "owner": fact.owner,
                    "due_date": due or None,
                    "source_id": fact.source_id,
                }
            )
            if len(rows) == limit:
                break
    return rows


def _retracts_task(index, fact, action, later_index, other, match, times):
    if not _task_is_later(index, fact, later_index, other, times):
        return False
    actor = fact.owner.casefold()
    if not actor:
        return False
    preceding = other.text[: match.start("action")].casefold()
    named = re.search(rf"\b{re.escape(actor)}\b", preceding)
    own = other.owner.casefold() == actor and re.match(
        r"^I\b", preceding, re.IGNORECASE
    )
    if not (named or own):
        return False
    base = action.casefold().strip()
    return bool(
        re.match(
            re.escape(base) + r"(?:$|\s+(?:by|on|this time|anymore|for this round)\b)",
            match["action"].strip().casefold(),
        )
    )


def _later_record(new, old):
    if not new or not old:
        return False
    try:
        if len(new) == 10 or len(old) == 10:
            return date.fromisoformat(new[:10]) > date.fromisoformat(old[:10])
        later, earlier = (datetime.fromisoformat(value) for value in (new, old))
        if later.tzinfo is None or earlier.tzinfo is None:
            return False
        return later > earlier
    except (TypeError, ValueError):
        return False


BRIEF_PARTIAL_FALLBACK = re.compile(
    r"^(?:if|when)\s+[^,.!?]{0,85}\b(?:fewer|less than|only some|some but not all|"
    r"a subset|partially|not (?:all|every))\b[^,.!?]{0,85},\s*"
    r"(?:(?:[\w’'-]+ ){1,7}(?:may|can|should|must|will)\s+)?"
    r"(?:send|share|submit|publish|release|process|ship|order|prepare|proceed(?: with)?)\s+"
    r"only\s+(?!(?:it|them|that|this)\b)[^.!?]{4,100}[.]?$",
    re.IGNORECASE,
)
_BRIEF_RECORDED_HOLD = re.compile(
    r"^(?P<authority>(?:the |a )?[\w’'-]+(?:[ \t]+[\w’'-]+){0,5})\s+"
    r"(?P<request>asked|requested) (?:us|me|you|them) to keep "
    r"(?P<item>(?:the |a |an )[\w’'-]+(?:[ \t]+[\w’'-]+){0,9}) "
    r"(?P<state>unscheduled|unbooked|on hold|on pause|paused|deferred) "
    r"(?P<boundary>(?:until|pending|while) [^.!?]{4,112})[.]?$",
    re.IGNORECASE,
)
AMBIGUOUS_BRIEF_REFERENCE = re.compile(
    r"\b(?:i|me|my|we|us|our|you|your|they|them|their|it|its|this|that|these|those)\b",
    re.IGNORECASE,
)
_BRIEF_TEST_INPUT = re.compile(
    r"^Use ((?:mock|synthetic|sample|practice|test|dummy) [\w'’-]+(?: [\w'’-]+){0,4})[.]$",
    re.IGNORECASE,
)
_BRIEF_TEST_WORKFLOW = re.compile(
    r"^((?:The |A )?[\w'’-]+(?: [\w'’-]+){0,4} (?:can|may) (?:move|advance|route)) "
    r"them (through [^.!?]{7,100})[.]$",
)
_BRIEF_GATED_DECISION = re.compile(
    r"^At (?:our|the) (?P<event>[^,;.!?]{4,53}), I (?P<modal>can|may) decide whether to "
    r"(?P<decision>(?:allow|approve|authorize|permit) [^,;.!?]{7,93}),? (?:but )?"
    r"only after I (?:have|receive) (?P<prerequisites>[^;.!?]{12,180})[.]$",
    re.IGNORECASE,
)


def _brief_trial_units(text, owner, previous):
    if (fixture := _BRIEF_TEST_INPUT.fullmatch(previous)) and (
        workflow := _BRIEF_TEST_WORKFLOW.fullmatch(text)
    ):
        return (f"{workflow[1]} {fixture[1]} {workflow[2]}.",)
    if owner and (decision := _BRIEF_GATED_DECISION.fullmatch(text)):
        subject = decision["decision"]
        event = decision["event"]
        prerequisites = decision["prerequisites"]
        # The review and actor stay explicit, and the decision remains conditional.
        if re.search(
            r"\b(?:I|we|us|our|you|they|them|it|their|its|this|these|those)\b",
            f"{event} {subject} {prerequisites}",
            re.IGNORECASE,
        ):
            return ()
        units = (
            f"At the {event}, {owner} {decision['modal']} decide whether to {subject} only after receiving the required evidence.",
            f"The decision at the {event} requires {prerequisites}.",
        )
        if all(len(unit.split()) <= EVIDENCE_MAX_WORDS for unit in units):
            return units
    return ()


_BRIEF_READY_ACTION = re.compile(
    r"^I can (?P<action>(?:submit|send|place|order|sign|approve|schedule|book|reserve|"
    r"release|publish|ship|process|start|open|dispatch|transfer|file|prepare|deliver) "
    r"[^,.;!?]{3,110} \b(?:right now|now|today|immediately))[.]?$",
    re.IGNORECASE,
)
_BRIEF_ACTION_CONDITION = re.compile(
    r"\b(?:if|unless|until|after|once|assuming|provided|pending|subject to|as long as|"
    r"depending on|not yet|not|never)\b",
    re.IGNORECASE,
)


def brief_ready_action(text):
    """Read a present-tense ability without converting a condition to permission."""
    if (match := _BRIEF_READY_ACTION.fullmatch(text)) and not (
        _BRIEF_ACTION_CONDITION.search(match["action"])
        or AMBIGUOUS_BRIEF_REFERENCE.search(match["action"])
    ):
        return match["action"]
    return ""


def _decision_brief_copy(fact):
    if fact.owner and (action := brief_ready_action(fact.text)):
        return f"{fact.owner} can {action}."
    if (
        fact.owner
        and BRIEF_PARTIAL_FALLBACK.fullmatch(fact.text)
        and not AMBIGUOUS_BRIEF_REFERENCE.search(fact.text)
    ):
        return fact.claim()
    if hold := _BRIEF_RECORDED_HOLD.fullmatch(fact.text):
        if any(
            AMBIGUOUS_BRIEF_REFERENCE.search(hold[field])
            for field in ("authority", "item", "boundary")
        ):
            return None
        return (
            f"{hold['authority']} {hold['request']} that {hold['item']} stay "
            f"{hold['state']} {hold['boundary']}."
        )
    return None


def evidence_forms(fact, kind):
    """Constrain rephrasing to transformations that preserve the factual text and actor."""
    forms = [fact.claim()]
    if kind == "deck" and (question := deck_decision_question(fact.owner, fact.text)):
        forms.insert(0, question)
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
        elif (
            not fact.action
            and not fact.text.startswith("Task:")
            and not ATTRIBUTION_RISK.search(fact.text)
        ):
            forms.append(fact.text)
    if kind == "task" and (task := confirmed_task(fact)):
        # Retain verification of previously saved task rows in their original wording.
        if fact.text.casefold().startswith("i will "):
            forms.append(
                f"Task: {PERSONAL_COMMITMENT.fullmatch(fact.text)[1]} | Owner: {fact.owner}"
            )
        forms.append(task)
    if kind == "white_paper" and fact.owner and TWO_MEASURE_CLAIM.fullmatch(fact.text):
        neutral = re.sub(
            r"^The (measures|metrics) we (want|propose) are,",
            lambda match: (
                f"The {'requested' if match[2].casefold() == 'want' else 'proposed'} {match[1].lower()} are,"
            ),
            fact.text,
            count=1,
            flags=re.IGNORECASE,
        )
        if neutral != fact.text and not ATTRIBUTION_RISK.search(neutral):
            forms.append(neutral)
    if kind == "crm_note" and fact.owner and fact.owner_role:
        forms.append(f"{fact.owner} ({fact.owner_role}) reported: “{fact.text}”")
    if kind == "brief" and (brief_copy := _decision_brief_copy(fact)):
        forms.append(brief_copy)
    if (
        kind == "white_paper"
        and (
            limit := re.fullmatch(
                r"(If [^,;.!?]{4,110}), (?:describe|report|treat) (?:that|it|the result) as "
                r"(an? (?:estimate|projection|forecast))[.!]?",
                fact.text,
                re.IGNORECASE,
            )
        )
        and not ATTRIBUTION_RISK.search(limit[1])
    ):
        forms.append(f"{limit[1]}, the result is {limit[2]}.")
    return forms


def supported_forms(fact, kind, contact, *, sender="Alex"):
    if kind != "email":
        return evidence_forms(fact, kind)
    if (
        sender
        and fact.owner.casefold() == sender.casefold()
        and not fact.text.startswith("Task:")
    ):
        return [fact.claim(), fact.text]
    forms = evidence_forms(fact, "email" if contact and fact.owner == contact else "")
    # A bare first-person customer quote reads as a statement by the seller.
    if ATTRIBUTION_RISK.search(fact.text):
        forms = [form for form in forms if form != fact.text]
    return forms


# Speaker boundaries can occur on the same line in imported transcripts. Require a
# name-shaped label at a sentence boundary; times and ordinary clauses are prose.
TURN_LABEL = re.compile(
    r"(?:^|(?<=[.!?]))[ \t]*(?P<name>[A-Z][\w'’-]*(?:[ \t]+[A-Z][\w'’-]*){0,2})"
    r"(?:[ \t]+(?:said|reported|stated|confirmed|replied))?"
    r"(?:[ \t]*\((?P<role>[^():\n]{1,50})\)|,[ \t]*(?P<role_comma>[\w &'’/-]{1,50}))?"
    r":[ \t]+",
    re.MULTILINE,
)
TRANSCRIPT_TIMECODE = re.compile(
    r"\[(?:\d{1,2}:)?\d{1,2}:\d{2}(?:\.\d{1,3})?\]\s*",
)


def transcript_text(body):
    """Keep timed speaker turns and narration distinct from the clock metadata."""
    return TRANSCRIPT_TIMECODE.sub("\n", body).strip()


PRIVATE_TURN = re.compile(
    r"\b(?:off the record|internal only|privately|not cleared for sharing|"
    r"not for (?:the )?(?:customer|client)|"
    r"(?:keep|treat) (?:this|it|that) (?:internal|private|between us)|"
    r"(?:do not|don['’]t) (?:share|forward|circulate) (?:this|it|that)\b)\b",
    re.IGNORECASE,
)
CUSTOMER_ROLE = re.compile(r"\b(?:buyer|customer|client|prospect)\b", re.IGNORECASE)
SELLER_ROLE = re.compile(
    r"\b(?:seller|sales|account (?:owner|manager|executive))\b", re.IGNORECASE
)


def sender_turn(name, role, contact, sender):
    name, contact, sender = (
        field.casefold().strip() for field in (name, contact, sender)
    )
    if not sender or CUSTOMER_ROLE.search(role) or name == contact:
        return False
    first = sender.partition(" ")[0]
    explicit_role = bool(SELLER_ROLE.search(role))
    if name == sender:
        return " " in sender or contact.partition(" ")[0] != first or explicit_role
    if name == first:
        return contact.partition(" ")[0] != first or explicit_role
    return name.partition(" ")[0] == first and " " not in sender and explicit_role


EXPLICIT_ASK = re.compile(
    r"^(?:please\b|(?:can|could|would|will) you\b|"
    r"(?:what|which|who|when)\b[^?]{0,65}\b(?:prefer|need|should|could|works?|available)\b)",
    re.IGNORECASE,
)
RECIPIENT_ASK = re.compile(
    r"^(?:send me a note asking for|please ask me for) (.{4,95}?)[.!]?$",
    re.IGNORECASE,
)
ASK_ABOUT = re.compile(r"^ask me about (?:that|it)\b", re.IGNORECASE)
OPEN_CHOICE = re.compile(
    r"^I (?:can['’]t tell|don['’]t know|am not sure) whether (.{10,160}\bor\b.{3,90})[.]$",
    re.IGNORECASE,
)
PROMISED_PERMISSION = re.compile(
    r"^(?:[A-Z][\w'’-]+, )?I(?:['’]ll| will) ask you (?:first )?if "
    r"it(?:['’]s| is) (?:OK|okay|all right) (.{4,150})[.]$",
    re.IGNORECASE,
)
QUESTION_STYLE = re.compile(r"\b(?:including|such as|for example)\b", re.IGNORECASE)
DECISION = re.compile(
    r"\b(?:agreed|confirmed|decided|settled|instead|for now|only|until|enough|"
    r"(?:don't|don’t|do not) (?:send|use|include|invite)|hold off)\b",
    re.IGNORECASE,
)
TIME_OR_SCOPE = re.compile(
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|by noon|"
    r"\d{1,2}:\d{2}|(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten) "
    r"(?:days?|weeks?|sites?|branches?|stores?|minutes?))\b",
    re.IGNORECASE,
)
HISTORICAL_PRICE = re.compile(
    r"\b(?:old|older|previous|original|earlier|outdated|superseded|still right)\b",
    re.IGNORECASE,
)
MONEY = re.compile(
    r"(?:[$€£]\s?\d|\b\d[\d,]*(?:\.\d+)?\s+(?:dollars|USD|EUR|GBP)\b)", re.IGNORECASE
)


@dataclass(frozen=True)
class FollowupLine:
    text: str
    source_id: str
    role: str
    purpose: str
    source_text: str


def followup_meeting_lines(pack, contact, *, sender="Alex"):
    """Eligible outward copy from one current, recipient-aligned meeting record."""
    meetings = [
        row
        for row in pack
        if row.get("source") == "Meeting transcripts"
        and row.get("authority") not in ("derived", "generated")
        and re.fullmatch(SOURCE_ID, row.get("id", ""))
        and row.get("person", "").casefold() in ("", contact.casefold())
    ]
    if not meetings:
        return None
    # The retrieved pack preserves relevance and explicit meeting scoping. Only an
    # actual meeting/event stamp can supersede it; sync times can describe old calls.
    current = max(
        meetings, key=lambda row: row.get("meeting_date") or row.get("event_date") or ""
    )
    body = transcript_text(current["body"])
    labels = list(TURN_LABEL.finditer(body))
    if not labels:
        return None
    first_name = contact.casefold().partition(" ")[0]
    lines = []
    for number, label in enumerate(labels):
        speaker = label["name"]
        role = label["role"] or label["role_comma"] or ""
        end = labels[number + 1].start() if number + 1 < len(labels) else len(body)
        turn = " ".join(body[label.end() : end].split())
        # A private cue governs the entire speaker turn. Never stitch around it.
        if not turn or PRIVATE_TURN.search(turn) or SUSPECT_INPUT.search(turn):
            continue
        owner = speaker.casefold()
        if owner == contact.casefold() or owner == first_name:
            direction = "recipient"
        elif sender_turn(speaker, role, contact, sender):
            direction = "sender"
        else:
            direction = "other"
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z“])", turn)
        for position, sentence in enumerate(sentences):
            if (
                not 4 <= len(sentence.split()) <= 30
                or re.search(r"[\[\]<>@—\x00-\x1f]", sentence)
                or HYPE.search(sentence)
                or (
                    MONEY.search(sentence)
                    and (direction != "sender" or HISTORICAL_PRICE.search(sentence))
                )
            ):
                continue
            if (
                direction == "sender"
                and EXPLICIT_ASK.match(sentence)
                and (
                    sentence.endswith("?") or sentence.casefold().startswith("please ")
                )
            ):
                purpose, outward = "ask", sentence
            elif (
                direction == "recipient"
                and (ask := RECIPIENT_ASK.fullmatch(sentence))
                and not ATTRIBUTION_RISK.search(ask[1])
            ):
                purpose, outward = "ask", f"Could you confirm {ask[1]}?"
            elif direction == "sender" and (
                permission := PROMISED_PERMISSION.fullmatch(sentence)
            ):
                purpose, outward = "ask", f"Is it OK {permission[1]}?"
            elif (
                direction == "recipient"
                and position
                and ASK_ABOUT.match(sentence)
                and (choice := OPEN_CHOICE.fullmatch(sentences[position - 1]))
            ):
                purpose, outward = "ask", f"Could you check whether {choice[1]}?"
            elif direction == "sender" and sentence.endswith("?"):
                continue
            else:
                purpose = (
                    "commitment"
                    if COMMITMENT.match(sentence) and not sentence.endswith("?")
                    else "statement"
                )
                if direction == "sender":
                    outward = sentence
                elif sentence.endswith("?"):
                    continue
                else:
                    # 'I', 'we', 'you', 'our' stay inside the original speaker's quote.
                    outward = f"{speaker} noted, “{sentence}”"
            lines.append(
                FollowupLine(outward, current["id"], direction, purpose, sentence)
            )
    return lines


def select_followup(lines, request, concise, no_ask, voice):
    terms = set(re.findall(r"[\w-]{4,}", request.casefold()))
    candidates = [
        (i, line)
        for i, line in enumerate(lines)
        if not style_issues(line.text, set(), voice)
        and (
            not no_ask
            or (
                line.purpose != "ask"
                and not re.match(r"^let['’]s\b", line.text, re.IGNORECASE)
            )
        )
    ]

    def rank(item):
        i, line = item
        text = line.source_text
        return (
            line.purpose == "ask",
            2 * (line.purpose == "ask" and line.text != line.source_text),
            3 * (line.role == "sender")
            + 2 * (line.purpose == "commitment")
            + 2 * bool(DECISION.search(text))
            + 2 * bool(TIME_OR_SCOPE.search(text)),
            len(terms & set(re.findall(r"[\w-]{4,}", text.casefold()))),
            i,
        )

    chosen, subjects = [], set()
    for i, line in sorted(candidates, key=rank, reverse=True):
        subject = normalize_claim(line.source_text).casefold()
        if subject in subjects or (
            line.purpose == "ask" and any(row.purpose == "ask" for _, row in chosen)
        ):
            continue
        chosen.append((i, line))
        subjects.add(subject)
        if len(chosen) >= (4 if concise else 5):
            break
    return [
        line
        for _, line in sorted(
            chosen, key=lambda item: (item[1].purpose == "ask", item[0])
        )
    ]


def document_lines(body):
    for lineno, raw in enumerate(body.splitlines(), 1):
        text = raw.strip()
        if not text:
            continue
        is_heading = bool(HEADING.match(text))
        if is_heading:
            text = HEADING.sub("", text)
        else:
            speaker = text.startswith("Speaker notes: ")
            text = (
                LIST_MARK.sub("", text)
                .removeprefix("Speaker notes: ")
                .removeprefix("Source context: ")
            )
            if speaker:
                for guidance in DECK_SOURCE_PREFIXES:
                    if text.startswith(guidance):
                        text = text.removeprefix(guidance)
                        break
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
        punctuation = (
            measures.groups()
            if (measures := TWO_MEASURE_CLAIM.fullmatch(text))
            else (PROCEDURE_LEAD.sub("", COMPARISON_LEAD.sub("", text, count=1), count=1),)
        )
        if any(
            (series := OXFORD.search(part))
            and not QUESTION_STYLE.search(series[0])
            and not re.search(r",\s+(?:and|or)\s+", part, re.IGNORECASE)
            for part in punctuation
        ):
            issues.append(f"Line {line}: use the Oxford comma in a series.")
    return issues[:16]


def verify_lines(
    body,
    pack,
    kind,
    scaffolding,
    headings,
    contact=None,
    *,
    meeting=None,
    sender="Alex",
    attested_lines=None,
):
    facts = {}
    if meeting is None:
        for fact in (
            task_evidence(pack)
            if kind == "task"
            else evidence_from(pack, brief=kind == "brief")
        ):
            for form in supported_forms(fact, kind, contact, sender=sender):
                facts.setdefault(normalize_claim(form), set()).add(fact.source_id)
    else:
        for line in meeting:
            facts.setdefault(normalize_claim(line.text), set()).add(line.source_id)
    issues, support = [], set()
    for number, text, source_id, is_heading in document_lines(body):
        allowed = headings if is_heading else scaffolding
        normalized = normalize_claim(text)
        if not source_id and (normalized in allowed):
            continue
        if source_id and attested_lines and attested_lines.get(number) == source_id:
            support.add(source_id)
            continue
        actual = facts.get(normalized, set())
        if actual and (source_id is None or source_id in actual):
            support.update([source_id] if source_id else actual)
        else:
            issues.append(f"Line {number}: unsupported or incorrectly cited statement.")
    if not support:
        issues.append("The draft has no independently supported content.")
    return issues[:16], sorted(support)
