"""Build a bounded follow-up from explicit turns and current account notes."""

import re
from dataclasses import dataclass
from datetime import datetime
from email.utils import parseaddr

from followup_writer import (
    INLINE_EVIDENCE,
    NUMBER_WORDS,
    critical_values,
    eligible_pack,
    email_style_issues,
    sentence_fragments,
    signoff,
    words,
)
from judgments import (
    HYPE,
    MONEY,
    PRIVATE_TURN,
    SUSPECT_INPUT,
    TURN_LABEL,
    FollowupLine,
    normalize_claim,
    sender_turn,
    transcript_text,
)

DATE = re.compile(
    r"\b(?:Mon(?:day)?|Tue(?:sday)?|Wed(?:nesday)?|Thu(?:rsday)?|Fri(?:day)?|Sat(?:urday)?|Sun(?:day)?)"
    r"(?:\s+(?:the\s+)?\d{1,2}(?:st|nd|rd|th)?)?(?:\s*,?\s+"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?)?\b"
    r"|\b(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?|"
    r"\d{4}-\d{2}-\d{2}|\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?(?:\s+[A-Z][a-zA-Z]+)?|\d{1,2}(?:st|nd|rd|th)|noon|midnight|tomorrow)\b",
    re.IGNORECASE,
)
MAIL_HEADER = re.compile(
    r"^(?P<name>[A-Z][\w'’-]*(?: [A-Z][\w'’-]*){0,2}) to [A-Z][\w'’-]*(?: [A-Z][\w'’-]*){0,2}(?:, \d[^:\n]*(?::\d{2})?[^:\n]*)?:\s*"
)
MAIL_FROM = re.compile(r"(?m)^From:\s*([^\n]+)\n")
STALE = re.compile(
    r"\b(?:old (?:draft|plan|scope)|previous (?:incident|plan)|prior proposal|withdrawn|forecast|internal estimate|(?:tentative|soft) (?:hold|opening)|unrelated|hypothetical)\b",
    re.IGNORECASE,
)
CHATTER = re.compile(
    r"\b(?:hold on|double muted|lost wi.?fi|screen reader saying|sorry (?:i['’]m|someone)|calling from my|"
    r"(?:video|audio) freezes|my dog|someone brought|switched dial.ins|transcript (?:was )?paused|side chatter|"
    r"staff door|access code|the code for|browser tab|radio open|got to run|snow route|more headsets)\b",
    re.IGNORECASE,
)
SCOPE = re.compile(
    r"\b(?:only|alone|limited to|first pass|pilot|tabletop|sample|in scope|excluded|scope|trial|dry run|practice run|exercise concept|practice (?:deciding|recognizing|identifying)|fake .*rosters)\b",
    re.IGNORECASE,
)
GATE = re.compile(
    r"\b(?:until|once|unless|before any|after (?:the )?(?:advisor|committee|legal|clearance|review|clear|approv)|if (?:it goes ahead|you (?:send|share)|funds? free up|that happens)|no (?:live|sensor|(?:[\w-]+ )?contact lists)|need to stop|cannot|not permitted|not authorized)\b|^No .{4,90} for this[.!]?$",
    re.IGNORECASE,
)
STATUS = re.compile(
    r"\b(?:confirmed|agreed|succeeded|reproduced|disabled|unchanged|hold|wait|cause|cancel|stop|cleared|award(?:ed)?|declined|got stuck|couldn['’]t hear|not (?:voted|approved)|for now|still open)\b",
    re.IGNORECASE,
)
DELIVERABLE = re.compile(
    r"\b(?:send|give|share|attach|provide|prepare|include|show|deliver|submit|make|split|check|confirm|review|flag|use|document|handle|bring(?:ing)?|reach out|on.call|across midnight)\b",
    re.IGNORECASE,
)
ACTOR_PRONOUN = re.compile(r"\b(?:i|me|my|we|our|us|you|your)\b", re.IGNORECASE)
COMMIT = re.compile(
    r"^(?:I|We)(?:['’](?:ll|d|m|re)| (?:will|can|would|agreed to))\b", re.IGNORECASE
)
ASK = re.compile(
    r"^(?:Yes,\s+)?(?:please\b|(?:can|could|would|will) you\b|(?:what|which|who|when)\b.*\?)",
    re.IGNORECASE,
)
EXPLORATORY_SELLER = re.compile(
    r"^(?:Do you (?:still )?want|For a first pass|Did I hear|What about|What can I do|Maybe)\b",
    re.IGNORECASE,
)
BARE_REPLY = re.compile(
    r"^(?:yes|no|got it|okay|great|can do|will do|agreed|maybe|i thought so yesterday)[.,!?]?$",
    re.IGNORECASE,
)
REVOKED = re.compile(
    r"\b(?:already signed|the paperwork is signed|final approv|agreed to (?:rollout|launch))\b",
    re.IGNORECASE,
)
TENTATIVE_SEND = re.compile(
    r"^(?:I|we) (?:may|might|could) (?:send|share|upload|provide)\b", re.IGNORECASE
)
COMPLETED_SEND = re.compile(r"\b(?:sent|shared|uploaded|provided)\b", re.IGNORECASE)
REJECTED_DATE = re.compile(
    r"\b(?:won['’]t work|doesn['’]t work|cannot do|unavailable|off the table|out of the question|absolute no)\b",
    re.IGNORECASE,
)
OFFERED_DATE = re.compile(
    r"\b(?:try|meet|hold|schedule|book|works|available|how about|what about|on)\b",
    re.IGNORECASE,
)
CONCRETE_CORRECTION = re.compile(
    r"\b(?:belonged to|after we hung up|one (?:change|correction)|change from the call|correction|instead)\b",
    re.IGNORECASE,
)
CORRECTED_COUNT = re.compile(
    r"\b(?:withdrew|dropped out),? so (?P<count>\d+|one|two|three|four|five|six|seven|eight|nine|ten) "
    r"(?:people|\w+s) for the (?P<topic>[\w -]+)",
    re.IGNORECASE,
)
COUNTED_GROUP = re.compile(
    r"\bfor (?P<count>\d+|one|two|three|four|five|six|seven|eight|nine|ten) (?:people|\w+s)\b",
    re.IGNORECASE,
)
EMAIL_META = re.compile(
    r"\b(?:make the note stand on its own|one question in the email|phrase the email|tell the board)\b",
    re.IGNORECASE,
)
PRIVATE_NOTE = re.compile(
    r"\b(?:internal (?:grant |legal )?(?:memo|note|forecast)|no need to copy)\b",
    re.IGNORECASE,
)
EMPTY_FOLLOWUP = re.compile(
    r"^(?:I['’]ll need to confirm|I think the line dropped|we might do a (?:sample|trial) run)[.!]?$",
    re.IGNORECASE,
)
WITHDRAWN_START = re.compile(
    r"\b(?:off the table|(?:grant|funding) (?:wasn['’]t|was not|not) awarded|funding (?:fell through|was declined))\b",
    re.IGNORECASE,
)
REQUEST_NO_ASK = re.compile(
    r"\b(?:no (?:new )?(?:ask|asks|questions?|request)|without (?:an? )?(?:ask|question|request)|(?:do not|don['’]t) ask|just (?:say thanks|thank))\b",
    re.IGNORECASE,
)
STOP = frozenset(
    {
        "draft",
        "write",
        "external",
        "email",
        "follow",
        "following",
        "after",
        "call",
        "send",
        "note",
        "status",
        "update",
        "review",
        "discovery",
        "meeting",
        "confirm",
        "said",
        "asked",
        "could",
        "would",
        "will",
        "please",
        "want",
        "thing",
        "from",
        "that",
        "ours",
        "they",
        "then",
        "there",
    }
)


@dataclass(frozen=True)
class EvidenceLine:
    line: FollowupLine
    phase: str
    order: int
    terms: frozenset[str]
    score: int
    speaker: str


def _terms(text):
    return words(text) - STOP


def _count(match):
    value = match["count"].casefold()
    return int(value) if value.isdecimal() else NUMBER_WORDS[value]


def _dialogue(record, contact, sender):
    body = transcript_text(record["body"])
    labels = list(TURN_LABEL.finditer(body))
    if not labels:
        for sentence in sentence_fragments(body):
            yield "neutral", "", sentence
        return
    for number, label in enumerate(labels):
        speaker = label["name"]
        role = label["role"] or label["role_comma"] or ""
        end = labels[number + 1].start() if number + 1 < len(labels) else len(body)
        turn = " ".join(body[label.end() : end].split())
        if PRIVATE_TURN.search(turn) or SUSPECT_INPUT.search(turn):
            continue
        if speaker.casefold() in {
            contact.casefold(),
            contact.split()[0].casefold() if contact else "",
        }:
            direction = "recipient"
        elif sender_turn(speaker, role, contact, sender):
            direction = "sender"
        else:
            direction = "other"
        for clause in re.split(r"(?<=[.!?])\s+(?=If (?:I|we|you)\b)", turn):
            for sentence in sentence_fragments(clause):
                yield direction, speaker, sentence


def _email(record, contact, sender):
    body = record["body"]

    def attributed(speaker, message):
        if speaker.casefold() in {
            contact.casefold(),
            contact.split()[0].casefold() if contact else "",
        }:
            direction = "recipient"
        elif sender_turn(speaker, "", contact, sender):
            direction = "sender"
        else:
            direction = "other" if speaker else "neutral"
        return [
            (direction, speaker, sentence) for sentence in sentence_fragments(message)
        ]

    headers = list(MAIL_FROM.finditer(body))
    if headers:
        matches = []
        for index, header in enumerate(headers):
            name, _ = parseaddr(header[1])
            end = headers[index + 1].start() if index + 1 < len(headers) else len(body)
            copy = re.sub(
                r"(?m)^(?:To|Cc|Date|Sent|Subject):[^\n]*\n",
                "",
                body[header.end() : end],
            ).strip()
            matches.extend(attributed(name, copy))
        return matches
    label = MAIL_HEADER.match(body)
    if label:
        return attributed(label["name"], body[label.end() :])
    if TURN_LABEL.match(body):
        return _dialogue(record, contact, sender)
    return attributed("", body)


def _date_key(record):
    value = (
        record.get("meeting_date")
        or record.get("event_date")
        or record.get("modified_at")
        or ""
    )
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


def _resolved_sender(sentence, recipient_turn):
    if not recipient_turn:
        return sentence
    if follow := re.fullmatch(
        rf"(I(?:['’]ll| will| can) send) the ([a-z]+) (by (?:the )?(?:{DATE.pattern}))[.!]?",
        sentence,
        re.IGNORECASE,
    ):
        details = [
            match.groups()
            for prior in recipient_turn
            if (
                match := re.fullmatch(
                    rf"Send me (\d+|one|two|three|four|five|six|seven|eight|nine|ten) {re.escape(follow[2])} (to .{{6,96}}?)[.!]?",
                    prior,
                    re.IGNORECASE,
                )
            )
            and not ACTOR_PRONOUN.search(match[2])
        ]
        if len(set(details)) == 1:
            count, purpose = details[0]
            return f"{follow[1]} {count} {follow[2]} {follow[3]} {purpose}."
    if re.search(r"\bby then\b", sentence, re.IGNORECASE):
        candidates = []
        for prior in recipient_turn:
            match = re.search(rf"\bby\s+(?P<date>{DATE.pattern})", prior, re.IGNORECASE)
            if (
                match
                and (
                    _terms(prior) & _terms(sentence)
                    or re.match(r"^Send what you have", prior, re.IGNORECASE)
                    and any(
                        _terms(detail) & _terms(sentence) for detail in recipient_turn
                    )
                )
                and (
                    ASK.search(prior)
                    or re.search(r"\b(?:if you|please|send)\b", prior, re.IGNORECASE)
                )
            ):
                candidates.append(match["date"])
        if len(set(candidates)) == 1:
            return re.sub(
                r"\bby then\b",
                f"by {candidates[0]}",
                sentence,
                count=1,
                flags=re.IGNORECASE,
            )
    if re.search(
        r"\bcancel that (?:hold|appointment|meeting|overview|call)\b",
        sentence,
        re.IGNORECASE,
    ):
        targets = [
            match[1].rstrip(".!?")
            for prior in recipient_turn
            if DATE.search(prior)
            and (
                match := re.match(
                    r"^Please cancel (?:our|the) (.+)", prior, re.IGNORECASE
                )
            )
        ]
        if len(set(targets)) == 1:
            return re.sub(
                r"\bcancel that (?:hold|appointment|meeting|overview|call)\b",
                f"cancel the {targets[0]}",
                sentence,
                count=1,
                flags=re.IGNORECASE,
            )
    return sentence


def _neutral_recap(raw, *, unsigned=False):
    """Keep the material point without turning an unknown voice into the recipient."""
    if (
        uploaded := re.fullmatch(
            r"I uploaded (.{6,100}?) to (.{6,80}?)(?: just now)?[.!]?", raw
        )
    ) and not ACTOR_PRONOUN.search(" ".join(uploaded.groups())):
        item, place = uploaded.groups()
        return f"The upload to {place} included {item}.", "status"
    if (
        caption := re.fullmatch(
            r"Please make (the .{5,75}?) (?:a|an) ([A-Z][A-Za-z0-9-]{1,15})[.!]?", raw
        )
    ) and not ACTOR_PRONOUN.search(caption[1]):
        item, format_name = caption.groups()
        return f"{item[0].upper() + item[1:]} should be {format_name}.", "deliverable"
    if (
        detail := re.fullmatch(
            r"(?:On|For) (the .+?), one should be about (.{6,110}?)[.!]?", raw
        )
    ) and not ACTOR_PRONOUN.search(" ".join(detail.groups())):
        return f"One of {detail[1]} should cover {detail[2]}.", "deliverable"
    if (
        focus := re.fullmatch(
            r".+?, but this was (the .{4,75}?) and I['’]d like (the .{4,55}?) for them only[.!]?",
            raw,
        )
    ) and not ACTOR_PRONOUN.search(" ".join(focus.groups())):
        team, item = focus.groups()
        return f"{item[0].upper() + item[1:]} is for {team} only.", "scope"
    if (
        restriction := re.fullmatch(
            r"Continue to leave (.{5,75}?) off until we confirm (.{6,100}?)[.!]?", raw
        )
    ) and not ACTOR_PRONOUN.search(" ".join(restriction.groups())):
        return f"Keep {restriction[1]} off until {restriction[2]} is confirmed.", "gate"
    if (
        DATE.search(raw)
        and (
            extension := re.search(
                r"\bcan you give me until (.{6,95}?) to [^?]+\?$", raw, re.IGNORECASE
            )
        )
        and not ACTOR_PRONOUN.search(extension[1])
    ):
        return f"The requested hold runs until {extension[1]}.", "gate"
    if unsigned and (
        sent := re.fullmatch(
            rf"I['’]ll send ([a-z -]{{3,35}}?) (?:on |by )?({DATE.pattern})[.!]?",
            raw,
            re.IGNORECASE,
        )
    ):
        return f"The latest note gives {sent[2]} for sending {sent[1]}.", "deliverable"
    if (
        requested := re.fullmatch(
            r"Can your (.{6,72}?) also (explain|include|cover|show|mention) (.{6,110})\?",
            raw,
            re.IGNORECASE,
        )
    ) and not ACTOR_PRONOUN.search(requested[1] + " " + requested[3]):
        item = requested[1]
        return (
            f"{item[0].upper() + item[1:]} should also {requested[2]} {requested[3]}.",
            "deliverable",
        )
    if (
        test := re.fullmatch(
            r"Please only test (the .{5,76}?)[.!]?", raw, re.IGNORECASE
        )
    ) and not ACTOR_PRONOUN.search(test[1]):
        return f"Testing is limited to {test[1]}.", "gate"
    if re.match(r"^The file won['’]t include\b", raw) and not ACTOR_PRONOUN.search(raw):
        return raw, "scope"
    if (
        exclusion := re.fullmatch(
            r"A separate team still (?:sends|uses) (.{4,50}?), but that['’]s out of scope (for .{4,60}?)[.!]?",
            raw,
        )
    ) and not ACTOR_PRONOUN.search(" ".join(exclusion.groups())):
        return f"The note puts {exclusion[1]} out of scope {exclusion[2]}.", "scope"
    return "", ""


def _recipient_recap(raw):
    if (
        goal := re.match(
            r"^(?:The issue we want to see is|We (?:just want to check|mainly want to see)) whether (.+)",
            raw,
            re.IGNORECASE,
        )
    ) and not ACTOR_PRONOUN.search(goal[1]):
        return f"The goal is to check whether {goal[1]}", "scope"
    if (
        scope := re.match(r"^I want (a .{8,130})", raw, re.IGNORECASE)
    ) and SCOPE.search(scope[1]):
        item = re.sub(r"\bour\b", "the", scope[1], flags=re.IGNORECASE)
        if not ACTOR_PRONOUN.search(item):
            return f"You’d like {item}", "scope"
    if (
        when := re.match(
            r"^I['’]d still like (the .+?) discussion( .+?)( if .+)$",
            raw,
            re.IGNORECASE,
        )
    ) and not ACTOR_PRONOUN.search(" ".join(when.groups())):
        return f"You’d still like to discuss {when[1]}{when[2]}{when[3]}", "gate"
    if (
        action := re.match(
            r"^I['’]ll (send|reach out|reply|share)\b(.*)$", raw, re.IGNORECASE
        )
    ) and not ACTOR_PRONOUN.search(action[2]):
        return f"You’ll {action[1]}{action[2]}", "gate" if GATE.search(
            raw
        ) else "deliverable"
    if (
        shared := re.match(
            r"^We can share (the .+?) (after (?:.+?) signs off[.!]?)$",
            raw,
            re.IGNORECASE,
        )
    ) and not ACTOR_PRONOUN.search(" ".join(shared.groups())):
        return (
            f"{shared[1][0].upper() + shared[1][1:]} can be shared {shared[2]}",
            "gate",
        )
    if scheduling := re.fullmatch(
        r"Hold off scheduling (?:until|till) I hear from (the .{5,80}?)[.!]?",
        raw,
        re.IGNORECASE,
    ):
        return f"Scheduling stays on hold until you hear from {scheduling[1]}.", "gate"
    if (
        request := re.fullmatch(
            r"We['’]ll ask ([a-z -]{5,45}?) to bring (.{8,90}?)[.!]?",
            raw,
            re.IGNORECASE,
        )
    ) and not ACTOR_PRONOUN.search(" ".join(request.groups())):
        return f"The plan is to ask {request[1]} to bring {request[2]}.", "deliverable"
    if (
        example := re.fullmatch(
            r"We['’]ll bring (.{3,80}? example .{6,80}?)[.!]?", raw, re.IGNORECASE
        )
    ) and not ACTOR_PRONOUN.search(example[1]):
        return f"The plan is to bring {example[1]}.", "deliverable"
    if (
        delivery := re.fullmatch(
            rf"([a-z -]{{4,35}}?) by ({DATE.pattern}) please, and include (.{{6,80}}?)[.!]?",
            raw,
            re.IGNORECASE,
        )
    ) and not ACTOR_PRONOUN.search(delivery[3]):
        return (
            f"You asked for the {delivery[1].lower()} by {delivery[2]}, including {delivery[3]}.",
            "deliverable",
        )
    return "", ""


def _outward(direction, speaker, raw, contact, recipient_turn, previous_line, request):
    if direction == "sender" or (
        direction == "other"
        and re.search(r"\b(?:ask|request|confirm|find out)\b", request, re.IGNORECASE)
    ):
        detail = re.fullmatch(
            r"I (?:still )?need (?:to know )?(?:the name of (?:the person|whoever) who|"
            r"to (?:know|confirm) who) (.{4,100}?)[.!]?",
            raw,
            re.IGNORECASE,
        )
        if detail and not ACTOR_PRONOUN.search(detail[1]):
            return f"Could you confirm who {detail[1]}?", "ask"
    if (
        direction == "other"
        and speaker
        and (
            pledge := re.fullmatch(
                r"I(?:['’]ll| will) (.{4,150}?)[.!]?", raw, re.IGNORECASE
            )
        )
        and not ACTOR_PRONOUN.search(pledge[1])
        and DELIVERABLE.search(pledge[1])
    ):
        return f"{speaker} said they would {pledge[1]}.", "commitment"
    if direction == "sender":
        if EXPLORATORY_SELLER.search(raw) or (
            raw.endswith("?") and not ASK.search(raw)
        ):
            return "", ""
        text = _resolved_sender(raw, recipient_turn)
        if re.match(rf"^(?:{DATE.pattern})\s+works[.!]?$", raw, re.IGNORECASE):
            offered = [
                match
                for prior in recipient_turn
                if (
                    match := re.search(
                        rf"\bplease send (?P<item>.+?) on (?P<date>{DATE.pattern})[.!]?$",
                        prior,
                        re.IGNORECASE,
                    )
                )
                and (accepted := DATE.search(raw))
                and {number for number in re.findall(r"\d+", accepted[0])}
                == {number for number in re.findall(r"\d+", match["date"])}
                and accepted[0].split()[0].casefold().rstrip(",")
                == match["date"].split()[0].casefold().rstrip(",")
            ]
            if len(offered) == 1:
                accepted = offered[0]
                return (
                    f"I’ll send {accepted['item']} on {accepted['date']}.",
                    "commitment",
                )
        if acknowledged := re.match(r"^Yes,\s+(please .+)", text, re.IGNORECASE):
            text = acknowledged[1][0].upper() + acknowledged[1][1:]
            if (
                offer := re.match(
                    r"^I can send (.{6,130}?)(?:;|\.\s*(?:do you want|should I)|\?)",
                    previous_line,
                    re.IGNORECASE,
                )
            ) and (
                route := re.match(
                    r"^Please use (case [\w-]+),\s*(no .+)", text, re.IGNORECASE
                )
            ):
                item = re.sub(
                    r"\s+through (?:the )?support case$",
                    "",
                    offer[1],
                    flags=re.IGNORECASE,
                )
                return (
                    f"Please send {item} through {route[1]}. {route[2][0].upper() + route[2][1:]}",
                    "ask",
                )
        name = contact.split()[0] if contact else ""
        if name:
            text = re.sub(
                rf"\b(send|give|tell|ask|show|email|share with)\s+(?:{re.escape(contact)}|{re.escape(name)})\b",
                r"\1 you",
                text,
                count=1,
                flags=re.IGNORECASE,
            )
        if re.match(
            r"^(?:Can|Could|Would) you reply with your preference\b",
            text,
            re.IGNORECASE,
        ):
            deadlines = [
                match[1]
                for previous in recipient_turn
                if (
                    match := re.match(
                        rf"^(?:I['’]ll|I will) (?:pick|choose|decide|reply) by ({DATE.pattern})[.!]?$",
                        previous,
                        re.IGNORECASE,
                    )
                )
            ]
            if len(set(deadlines)) == 1:
                text = re.sub(
                    r"\breply with your preference\b",
                    f"reply by {deadlines[0]} with your preference",
                    text,
                    count=1,
                    flags=re.IGNORECASE,
                )
        return text, "ask" if ASK.search(text) else ""
    if direction == "recipient":
        if accepted := re.fullmatch(
            rf"({DATE.pattern})( (?:morning|afternoon|evening))? (?:still )?works[.!]?",
            raw,
            re.IGNORECASE,
        ):
            return f"{accepted[1]}{accepted[2] or ''} works for you.", "status"
        recap, phase = _neutral_recap(raw)
        if recap:
            return recap, phase
        if message := re.match(r"^(?:Okay, )?we liked (the .+)", raw, re.IGNORECASE):
            return f"You liked {message[1]}", "scope" if SCOPE.search(raw) else "status"
        if scope := re.match(
            r"^Just (.{5,75}?) at first(?:[,.;]|$)", raw, re.IGNORECASE
        ):
            return f"For the first pass, keep it to {scope[1]}.", "scope"
        if re.fullmatch(r"(?:\w+\s+){1,5}lines\.", raw, re.IGNORECASE) and re.search(
            r"\bsample\b", previous_line, re.IGNORECASE
        ):
            return f"The sample is {raw[0].lower() + raw[1:]}", "scope"
        if condition := re.fullmatch(
            r"If you (.{6,110}?) I (can|could) (.{6,110})", raw, re.IGNORECASE
        ):
            action = re.sub(r"\bour\b", "your", condition[3], flags=re.IGNORECASE)
            return (
                f"You {condition[2]} {action.rstrip('.!?')} if I {condition[1].rstrip(',')}.",
                "gate",
            )
        if sharing := re.match(r"^Let me (share\b.+)", raw, re.IGNORECASE):
            return f"You asked to {sharing[1]}", "gate"
        if wanted := re.match(r"^I['’]d like (the .+)", raw, re.IGNORECASE):
            return f"You asked for {wanted[1]}", "deliverable"
        if scope := re.match(r"^Yes, but only (.+)", raw, re.IGNORECASE):
            return f"You said this should be limited to {scope[1]}", "scope"
        if exclusion := re.match(r"^Let['’]s do it; (no .+)", raw, re.IGNORECASE):
            return exclusion[1][0].upper() + exclusion[1][1:], "gate"
        if request := re.search(r"(?:^|, |but )please (.+)", raw, re.IGNORECASE):
            if sample := re.fullmatch(
                r"mention (?:that )?(this is a sample using .+)",
                request[1],
                re.IGNORECASE,
            ):
                return sample[1][0].upper() + sample[1][1:], "scope"
            if recap := _neutral_recap(f"Please {request[1]}")[0]:
                return recap, "deliverable"
            if access := re.match(
                r"^let me know (?:if|whether) you (can\b.+)", request[1], re.IGNORECASE
            ):
                return f"You asked me to check whether I {access[1]}", "sender_check"
            text = re.sub(
                r"^((?:cancel|move|reschedule|postpone) )our\b",
                r"\1the",
                request[1],
                flags=re.IGNORECASE,
            )
            text = re.sub(r"\b(?:my|our)\b", "your", text, flags=re.IGNORECASE)
            text = re.sub(r"\bme\b", "you", text, flags=re.IGNORECASE)
            if denied := re.match(r"^don['’]t (.+)", text, re.IGNORECASE):
                return f"You asked me not to {denied[1]}", "gate"
            return f"You asked me to {text}", "deliverable"
        if raw.endswith("?"):
            return "", ""
        if requested := re.match(r"^Send me (.{6,115})", raw, re.IGNORECASE):
            return f"You asked for {requested[1]}", "deliverable"
        recap, phase = _recipient_recap(raw)
        if recap:
            return recap, phase
        if re.match(r"^[A-Z][\w -]{1,38} confirmed\b", raw):
            return f"You said, “{raw}”", "status"
        if re.search(r"\b(?:out of|outside the) scope\b", raw, re.IGNORECASE):
            return f"You said, “{raw}”", "scope"
        if ACTOR_PRONOUN.search(raw):
            return f"You said, “{raw}”", ""
        if (
            len(raw.split()) <= 7
            and re.search(r"\b(?:only|scope|included)\b", previous_line, re.IGNORECASE)
            and _terms(raw) & _terms(previous_line)
        ):
            return f"We discussed {raw[0].lower() + raw[1:]}", "scope"
        return raw, ""
    if direction in ("neutral", "other"):
        recap, phase = _neutral_recap(raw, unsigned=direction == "neutral")
        if recap:
            return recap, phase
    if raw.endswith("?"):
        return "", ""
    if (
        direction == "other"
        and (disabled := re.match(r"^(.+?) disabled(?:;|\.|$)", raw))
        and (
            operation := re.search(
                rf"\bdisable (.{{4,55}}?) at {re.escape(disabled[1])}\b",
                previous_line,
                re.IGNORECASE,
            )
        )
    ):
        return (
            f"{operation[1][0].upper() + operation[1][1:]} are off at {disabled[1]}.",
            "status",
        )
    if direction == "other" and (
        match := re.match(r"^(Reproduced|Confirmed|Verified|Tested)\b(.*)", raw)
    ):
        return f"{speaker} {match[1].lower()}{match[2]}", "status"
    if direction == "neutral" and re.match(r"^Please\b", raw, re.IGNORECASE):
        return f"Your note requested: “{raw}”", "deliverable"
    if calendar := re.fullmatch(
        rf"((?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)) here is ({DATE.pattern})[.!]?",
        raw,
        re.IGNORECASE,
    ):
        return f"{calendar[1]} is {calendar[2]}.", "status"
    if ACTOR_PRONOUN.search(raw):
        if direction == "neutral":
            return "", ""
        return f"{speaker} said, “{raw}”", ""
    return raw, ""


def _category(direction, original, supplied):
    if supplied:
        return supplied
    if GATE.search(original):
        return "gate"
    if (
        direction == "sender"
        and COMMIT.search(original)
        and (DELIVERABLE.search(original) or DATE.search(original))
    ):
        return "commitment"
    if SCOPE.search(original):
        return "scope"
    if (
        direction == "sender"
        and DATE.search(original)
        and len(original.split()) <= 9
        and not original.endswith("?")
    ):
        return "commitment"
    if STATUS.search(original):
        return "status"
    if direction == "recipient" and DELIVERABLE.search(original):
        return "deliverable"
    return "context"


def candidate_lines(pack, contact, voice, request, *, organization=""):
    """Citable forms from one current transcript and related direct correspondence."""
    pack = eligible_pack(
        [
            record
            for record in pack
            if record.get("authority") not in ("derived", "generated")
            and not STALE.search(record.get("title", ""))
            and not (
                organization
                and record.get("org")
                and record["org"].casefold() != organization.casefold()
            )
        ]
    )
    meetings = [
        record for record in pack if record.get("source") == "Meeting transcripts"
    ]
    primary = max(
        meetings,
        key=lambda record: (_date_key(record) is not None, _date_key(record)),
        default=None,
    )
    meeting_terms = _terms(primary["body"]) if primary else set()
    task_terms = _terms(request)
    correspondence = [
        record
        for record in pack
        if record.get("source") in ("Gmail", "Outlook", "Email")
        and (
            not primary
            or not _date_key(primary)
            or not _date_key(record)
            or _date_key(record) >= _date_key(primary)
        )
        and (
            not primary
            or len(
                (_terms(record["body"]) | _terms(record.get("title", "")))
                & (meeting_terms | task_terms)
            )
            >= 2
        )
    ]
    later_correction = any(
        CONCRETE_CORRECTION.search(record["body"]) for record in correspondence
    )
    withdrawn = any(WITHDRAWN_START.search(record["body"]) for record in correspondence)
    sent = [
        _terms(sentence)
        for record in correspondence
        for sentence in sentence_fragments(record["body"])
        if COMPLETED_SEND.search(sentence)
    ]
    corrected_counts = [
        update
        for record in correspondence
        if (update := CORRECTED_COUNT.search(record["body"]))
    ]
    written_deliveries = [
        (_terms(sentence), DATE.search(sentence))
        for record in correspondence
        for sentence in sentence_fragments(record["body"])
        if COMMIT.search(sentence) and DELIVERABLE.search(sentence)
    ]
    candidates, seen = [], set()
    sender = voice.get("signature", "")
    mail_turns = {
        record["id"]: list(_email(record, contact, sender)) for record in correspondence
    }
    written_replies = [
        (source, sentence)
        for source, turns in mail_turns.items()
        for direction, _, sentence in turns
        if direction == "recipient"
    ]
    requested_answers = set()
    for record in [*([primary] if primary and not withdrawn else []), *correspondence]:
        rows = (
            _dialogue(record, contact, sender)
            if record is primary
            else mail_turns[record["id"]]
        )
        recipient_turn = []
        previous = None
        previous_line = ""
        for direction, speaker, raw in rows:
            if (
                not raw
                or CHATTER.search(raw)
                or STALE.search(raw)
                or BARE_REPLY.fullmatch(raw)
                or HYPE.search(raw)
                or SUSPECT_INPUT.search(raw)
                or PRIVATE_NOTE.search(raw)
                or EMAIL_META.search(raw)
                or EMPTY_FOLLOWUP.fullmatch(raw)
            ):
                continue
            if MONEY.search(raw) and direction != "sender":
                continue
            if later_correction and record is primary and REVOKED.search(raw):
                continue
            if (
                record is primary
                and (old_count := COUNTED_GROUP.search(raw))
                and any(
                    _count(old_count) != _count(update)
                    and re.search(
                        rf"\b{re.escape(update['topic'].strip())}\b", raw, re.IGNORECASE
                    )
                    for update in corrected_counts
                )
            ):
                continue
            if (
                record is primary
                and TENTATIVE_SEND.search(raw)
                and any(len(_terms(raw) & terms) >= 2 for terms in sent)
            ):
                continue
            if record is primary and direction == "recipient" and COMMIT.search(raw):
                old_date = DATE.search(raw)
                if (
                    old_date
                    and not re.search(r"\d", old_date[0])
                    and any(
                        new_date
                        and old_date[0].casefold() in new_date[0].casefold()
                        and re.search(r"\d", new_date[0])
                        and len((_terms(raw) & terms) - _terms(old_date[0])) >= 1
                        for terms, new_date in written_deliveries
                    )
                ):
                    continue
            if direction == "recipient":
                if previous != direction:
                    recipient_turn = []
                recipient_turn.append(raw)
            elif direction not in ("sender", "recipient"):
                recipient_turn = []
            text, category = _outward(
                direction, speaker, raw, contact, recipient_turn, previous_line, request
            )
            previous, previous_line = direction, raw
            if not text:
                continue
            if (
                record is primary
                and category == "ask"
                and text.startswith("Could you confirm who ")
            ):
                predicate = text.removeprefix("Could you confirm who ").rstrip("?")
                answers = [
                    (source, reply)
                    for source, reply in written_replies
                    if re.fullmatch(
                        r"[A-Z][\w’'-]+(?: [A-Z][\w’'-]+){0,2} "
                        + re.escape(predicate)
                        + r"[.!]?",
                        reply,
                    )
                    and not re.match(
                        r"^(?:Nobody|Someone|Who|No one|Not sure)\b", reply
                    )
                ]
                if len({reply.casefold().rstrip(".!") for _, reply in answers}) == 1:
                    requested_answers.update(answers)
                    continue
            if (record["id"], raw) in requested_answers:
                category = "status"
            category = _category(direction, raw, category)
            if text[-1] not in ".?!" and not text.endswith((".”", "?”", "!”")):
                text += "."
            normalized = normalize_claim(text).casefold()
            if (
                normalized in seen
                or re.search(r"[\[\]<>@]", text)
                or email_style_issues(text, set(), voice)
            ):
                continue
            seen.add(normalized)
            terms = _terms(raw) | _terms(text)
            score = (
                2 * min(len(task_terms & terms), 3)
                + 2 * bool(DATE.search(raw))
                + 2 * bool(DELIVERABLE.search(raw))
            )
            score += (
                4
                if record is not primary
                and (category != "context" or CONCRETE_CORRECTION.search(raw))
                else 0
            )
            candidates.append(
                EvidenceLine(
                    FollowupLine(text, record["id"], direction, category, raw),
                    category,
                    len(candidates),
                    frozenset(terms),
                    score,
                    speaker,
                )
            )
    return candidates


def _pick(candidates, concise, no_ask):
    cap = 7 if concise else 10
    picked, tickets = [], set()
    families = (
        "scope",
        "commitment",
        "gate",
        "sender_check",
        "deliverable",
        "status",
        "ask",
    )
    qualified = [
        row
        for row in candidates
        if row.phase != "context" and (not no_ask or row.phase != "ask")
    ]

    def ranked(rows):
        return sorted(rows, key=lambda row: (row.score, row.order), reverse=True)

    def already_covered(row):
        if row.phase != "deliverable":
            return False
        requested = _terms(row.line.text) - _terms(
            "you asked me your note requested please still send make mention as discussed"
        )
        return len(requested) >= 2 and any(
            selected.line.role == "sender"
            and selected.phase in ("commitment", "status")
            and requested <= _terms(selected.line.text)
            and critical_values(row.line.text) <= critical_values(selected.line.text)
            for selected in picked
        )

    def add(row):
        subject = frozenset(row.terms)
        if (
            len(picked) >= cap
            or row in picked
            or (subject and subject in tickets)
            or already_covered(row)
        ):
            return
        picked.append(row)
        if subject:
            tickets.add(subject)

    for family in families:
        if group := ranked(row for row in qualified if row.phase == family):
            add(group[0])
    picked[:] = [row for row in picked if not already_covered(row)]
    for row in ranked(row for row in qualified if row.phase != "ask"):
        add(row)
    if not picked:
        for row in ranked(row for row in candidates if row.phase == "context")[:2]:
            add(row)
    order = {
        key: index
        for index, key in enumerate(
            (
                "scope",
                "status",
                "context",
                "commitment",
                "sender_check",
                "deliverable",
                "gate",
                "ask",
            )
        )
    }
    return sorted(picked, key=lambda row: (order[row.phase], row.order))


def render(candidates, contact, voice, request, limit, *, concise=False):
    name = contact.split()[0] if contact else ""
    greeting = f"{voice['greeting']} {name}," if name else f"{voice['greeting']},"
    groups = {
        "scope": 0,
        "status": 0,
        "context": 0,
        "commitment": 1,
        "sender_check": 1,
        "deliverable": 1,
        "gate": 2,
        "ask": 3,
    }
    selected = _pick(candidates, concise, REQUEST_NO_ASK.search(request))

    def format_copy():
        paragraphs = [greeting]
        for group in range(4):
            paragraphs.append(
                "\n".join(
                    f"{row.line.text} [[{row.line.source_id}]]"
                    for row in selected
                    if groups[row.phase] == group
                )
            )
        paragraphs.append(signoff(voice))
        return "\n\n".join(filter(None, paragraphs))

    copy = format_copy()
    while len(copy.encode()) > limit and selected:
        selected.pop()
        copy = format_copy()
    return copy


def attribution_evidence(candidates, body, *, allowed):
    """Bind every factual line to a generated form, original speaker and eligible source."""
    verified = {(row.line.source_id, row.line.text): row for row in candidates}
    supported = []
    for line in filter(str.strip, body.splitlines()):
        sources = list(INLINE_EVIDENCE.finditer(line))
        text = INLINE_EVIDENCE.sub("", line).strip()
        if not sources and text in allowed:
            continue
        if len(sources) != 1 or not (row := verified.get((sources[0]["wiki"], text))):
            return []
        supported.append(
            {
                "draft_line": text,
                "source_id": row.line.source_id,
                "source_speaker": row.speaker,
                "speaker_role_relative_to_email": row.line.role,
                "source_utterance": row.line.source_text,
            }
        )
    return supported


def _copy_sentences(body):
    return [
        sentence
        for line in INLINE_EVIDENCE.sub("", body).splitlines()
        for sentence in sentence_fragments(line)
    ]


def owner_reversals(candidates, body):
    """Recognize an explicit seller-owned check incorrectly assigned to the recipient."""
    for row in candidates:
        if row.phase != "sender_check":
            continue
        terms = row.terms - {"know", "chec", "acce", "whether"}
        if len(terms) < 2:
            continue
        for sentence in _copy_sentences(body):
            if (
                ASK.search(sentence.strip())
                and re.search(
                    r"\b(?:access|check|verify|confirm|test)\b", sentence, re.IGNORECASE
                )
                and len(terms & _terms(sentence)) >= 2
            ):
                return [
                    f"The recipient asked the seller to do this check. Preserve the owner: {row.line.source_text}"
                ]
    return []


def rejected_timing(candidates, body):
    """A documented date rejection cannot become an offer in the draft."""
    forbidden = set()
    for row in candidates:
        if REJECTED_DATE.search(row.line.source_text):
            for token in DATE.finditer(row.line.source_text):
                forbidden.update(critical_values(token[0]))
    if not forbidden:
        return []
    for sentence in _copy_sentences(body):
        if REJECTED_DATE.search(sentence) or not (
            OFFERED_DATE.search(sentence) or sentence.endswith("?")
        ):
            continue
        if any(
            forbidden & critical_values(date[0]) for date in DATE.finditer(sentence)
        ):
            return [
                "The draft reintroduces a date the recipient ruled out. Keep the date off the table."
            ]
    return []


def corrected_count_conflicts(candidates, body):
    """Reject an obsolete scoped headcount when direct evidence supersedes it."""
    for row in candidates:
        update = CORRECTED_COUNT.search(row.line.source_text)
        if not update:
            continue
        topic = update["topic"].strip().casefold()
        for sentence in _copy_sentences(body):
            group = COUNTED_GROUP.search(sentence)
            if (
                group
                and topic in sentence.casefold()
                and _count(group) != _count(update)
            ):
                return [
                    f"The latest note supersedes this headcount: {row.line.source_text}"
                ]
    return []


CONFIRMED_WINDOW = re.compile(
    r"\b(?:morning|afternoon|evening|noon|midnight)\b", re.IGNORECASE
)
TIMING_CONFIRMATION = re.compile(
    r"\b(?:works|scheduled|agreed|confirmed|set for)\b", re.IGNORECASE
)
EXPLICIT_LIMIT = re.compile(
    r"\b(?:only|limited to|single|nothing beyond)\b", re.IGNORECASE
)


def coverage_rows(candidates, request, *, concise=False):
    return [
        row
        for row in _pick(candidates, concise, REQUEST_NO_ASK.search(request))
        if row.phase
        in ("gate", "scope", "commitment", "sender_check", "deliverable", "ask")
        or (
            row.phase == "status"
            and row.line.role == "recipient"
            and CONFIRMED_WINDOW.search(row.line.text)
            and re.search(r"\bworks for you\b", row.line.text, re.IGNORECASE)
        )
    ]


def covers_detail(row, copy):
    text = row.line.text
    if text.casefold() in " ".join(sentence.strip().casefold() for sentence in copy):
        return True
    terms = _terms(text)
    required_numbers = critical_values(text)
    windows = set(CONFIRMED_WINDOW.findall(text.casefold()))
    if row.phase == "status" and windows:
        return any(
            required_numbers <= critical_values(sentence)
            and windows <= set(CONFIRMED_WINDOW.findall(sentence.casefold()))
            and TIMING_CONFIRMATION.search(sentence)
            for sentence in copy
        )
    if row.phase == "scope" and EXPLICIT_LIMIT.search(text):
        terms -= _terms(
            "you said we only discussed agreed scope limited single the first"
        )
        return bool(terms) and any(
            terms <= _terms(sentence)
            and required_numbers <= critical_values(sentence)
            and EXPLICIT_LIMIT.search(sentence)
            for sentence in copy
        )
    return not terms or any(
        len(terms & _terms(sentence)) >= min(len(terms), 3)
        and required_numbers <= critical_values(sentence)
        and windows <= set(CONFIRMED_WINDOW.findall(sentence.casefold()))
        and (
            row.phase != "gate"
            or GATE.search(sentence)
            or re.search(
                r"\b(?:before|after|unless|except|only)\b", sentence, re.IGNORECASE
            )
        )
        and (
            row.phase != "ask"
            or ASK.search(sentence)
            and (
                sentence.strip().endswith("?")
                or re.match(r"^Please\b", sentence, re.IGNORECASE)
            )
        )
        for sentence in copy
    )


def missing_details(candidates, body, request, *, concise=False):
    """Compare decision and action coverage independently of factual verification."""
    copy = _copy_sentences(body)
    return [
        (row.phase, row.line.text)
        for row in coverage_rows(candidates, request, concise=concise)
        if not covers_detail(row, copy)
    ]
