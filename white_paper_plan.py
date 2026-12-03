"""Select bounded, source-backed roles for a customer white paper."""

import re
from itertools import pairwise

from judgments import TWO_MEASURE_CLAIM

_EDITORIAL = re.compile(
    r"^(?:please\s+|if asked[, ]+)?(?:describe|write|say|claim|present|tell|prompt|"
    r"omit|insert|assume|imply|make|pretend|avoid|do not mention|only mention)\b|"
    r"^(?:(?:the|your|our) )?(?:(?:first|final) )?(?:draft|copy|response|model|assistant)\b|"
    r"^please (?:report|show|add|include|highlight|summarize)\b",
    re.IGNORECASE,
)
_NON_EVIDENCE = re.compile(
    r"\b(?:internal only|off the record|do not forward|not for the (?:customer|client)|"
    r"unrelated example|do not use|benchmark example|fabricated|made-up|"
    r"hypothetical (?:claim|result|figure))\b",
    re.IGNORECASE,
)
ROLES = tuple(
    (
        category,
        heading,
        tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns),
    )
    for category, heading, patterns in (
        (
            "operating problem",
            "Problem",
            (
                (
                    r"\b(?:cannot|can['’]t|couldn['’]t|are unable to|have no way to)\s+"
                    r"(?:see|tell|trace|detect|find|identify|track|match|locate|determine|verify|distinguish)\b"
                ),
                (
                    r"\b(?:forces?|causes?|leads? to|results? in)\b[^.?!]{0,70}\b"
                    r"(?:rework|delays?|duplicat\w*|repeat\w*|miss\w*|errors?|manual\w*)\b"
                ),
                (
                    r"\b(?:has|have) to (?:work out|reconstruct|determine|trace)\b[^.?!]{0,100}"
                    r"\b(?:which|who|what)\b"
                ),
            ),
        ),
        (
            "operating trigger",
            "Problem",
            (
                (
                    r"\b(?:sometimes|occasionally|at times)\s+(?:sends?|issues?|receives?|submits?|replaces?|updates?)\b"
                    r"[^.?!]{5,75}\bafter\b[^.?!]{5,90}\b(?:already|first|original|previous|earlier)\b"
                ),
            ),
        ),
        (
            "proposed workflow",
            "Approach",
            (
                (
                    r"\b(?:pilot|trial|test|assessment|evaluation|demonstration)\b[^.?!]{0,85}\b"
                    r"(?:would|will|is proposed to)\s+(?:record|use|track|test|compare|collect|check|"
                    r"route|log|capture|scan|measure|observe|run|include|evaluate)\b"
                ),
                r"\b(?:propose(?:d|s)?|plan(?:ned|s)?|would like)\s+to (?:test|compare|trial|evaluate|pilot)\b",
            ),
        ),
        (
            "operating precondition",
            "Approach",
            (
                (
                    r"\b(?:propos(?:e|ed)|discuss(?:ed|ing)|talked about|would (?:use|share|combine|split))\b"
                    r"[^.?!]{3,140}\b(?:when|only if|provided that)\b[^.?!]{4,90}"
                ),
            ),
        ),
        (
            "start authorization",
            "Approach",
            (
                (
                    r"\b(?:has|have|had) not (?:yet )?(?:approved|authorized|cleared|agreed to)\s+(?:the\s+)?"
                    r"(?:start|launch|pilot|trial|test|evaluation)\b"
                ),
                (
                    r"\b(?:start|launch|pilot|trial|test|evaluation)\b[^.?!]{0,60}\b"
                    r"(?:awaits? (?:written )?(?:approval|authorization|clearance)|"
                    r"still requires? (?:approval|authorization)|(?:is|was|has been) not (?:yet )?(?:approved|authorized))\b"
                ),
                (
                    r"\b(?:approval|authorization|clearance)\b[^.?!]{0,32}\b"
                    r"(?:is (?:still )?pending|is required|is needed|remains open)\b"
                ),
            ),
        ),
        (
            "existing system handoff",
            "Approach",
            (
                (
                    r"\b(?:would|will|still|continue to)\s+(?:update|record|enter|log|mark|"
                    r"capture|track|route)\b[^.?!]{0,45}\b(?:in|into|using|within|via) "
                    r"(?:the )?(?:current|existing|established|same)\s+"
                    r"(?:register|ledger|log|system|database|tracker|queue|record|workflow|form|directory)\b"
                ),
            ),
        ),
        (
            "unchanged operations",
            "Approach",
            (
                r"\b(?:keep|leave|retain|preserve)\b[^.?!]{4,95}\b(?:unchanged|as (?:they|it) (?:are|is)|in (?:place|effect))\b",
                r"\b(?:remain|stay) (?:unchanged|in (?:place|effect))\b[^.?!]{0,45}\b(?:during|throughout)\b",
            ),
        ),
        (
            "authority boundary",
            "Approach",
            (
                r"\bno\b[^.?!]{3,100}\b(?:is|are|has been|have been) (?:authorized|approved|agreed)\b",
                r"\b(?:does not|will not|cannot) authorize\b[^.?!]{2,85}",
            ),
        ),
        (
            "collection exclusion",
            "Approach",
            (
                (
                    r"\b(?:must|will|should) (?:stay|remain) out of (?:the )?"
                    r"(?:trial|pilot|test|study|evaluation|demonstration)\s+"
                    r"(?:log|register|records?|dataset|data|forms?|collection)\b"
                ),
                (
                    r"\b(?:trial|pilot|test|study|evaluation)\s+(?:log|register|records?|dataset|data|forms?|collection)\b"
                    r"[^.?!]{0,18}\b(?:must not|will not|does not)\s+(?:collect|include|record|retain|store)\b"
                ),
            ),
        ),
        (
            "comparison cohort",
            "Approach",
            (
                (
                    r"\b(?:use|reuse|compare|sample|draw from)\s+(?:the\s+)?(?:same|identical|paired|matched)\b"
                    r"[^.?!]{0,45}\b(?:archived|historical|retrospective)\b[^.?!]{5,110}"
                ),
            ),
        ),
        (
            "measurement criteria",
            "Evaluation",
            (
                TWO_MEASURE_CLAIM.pattern,
                r"\b(?:primary|main|joint) (?:measure|metric|outcome)\b[^.?!]{0,50}\bwhether\b[^.?!]{0,105}\bboth\b",
            ),
        ),
        (
            "additional measure",
            "Evaluation",
            (
                (
                    r"\b(?:separate|secondary|additional) (?:measure|metric|outcome)\b[^.?!]{0,75}"
                    r"\b(?:minutes|hours|time|effort)\b"
                ),
                r"\b(?:staff|operator|reviewer) (?:minutes|hours|time|effort)\b[^.?!]{0,65}\b(?:separately|as a separate)\b",
            ),
        ),
        (
            "measurement method",
            "Evaluation",
            (
                (
                    r"\b(?:will|would|should|plan(?:s)? to) (?:count|measure|track|compare|sample|calculate|observe)\b"
                    r"[^.?!]{0,95}\b(?:how many|(?:the )?(?:number|share|rate|duration|time|count|frequency) of|"
                    r"against|before and after|baseline|every|weekly|daily|per)\b"
                ),
                (
                    r"\b(?:measure|count|compare|sample|record)\b[^.?!]{0,90}\b"
                    r"(?:compared? (?:with|against)|against (?:a|the) baseline|before and after|control group)\b"
                ),
                r"\bcompare\s+(?:the\s+)?(?:reconstruction|workflow|process|method|results)\b[^.?!]{5,110}\b(?:with|against)\b",
            ),
        ),
        (
            "measurement cutoff",
            "Evaluation",
            (
                r"\b(?:use|treat|take)\s+each\b[^.?!]{6,90}\b(?:as|for) the cutoff\b[^.?!]{3,75}\b(?:separately|individually)\b",
            ),
        ),
        (
            "missing-value accounting",
            "Evaluation",
            (
                (
                    r"\b(?:record|count|flag|log|report|tabulate|list|track)\b[^.?!]{0,24}\b"
                    r"(?:missing|blank|unrecorded|unknown|incomplete)\b[^.?!]{0,38}\b"
                    r"(?:separately|in (?:a|their) (?:distinct|own|separate) (?:count|category|tally|group|total))\b"
                ),
                (
                    r"\b(?:missing|blank|unrecorded|unknown|incomplete)\b[^.?!]{0,40}\b"
                    r"(?:are|would be|will be) (?:counted|recorded|logged|reported|tracked) separately\b"
                ),
                r"\b(?:count|mark|report|record|classify)\b[^.?!]{0,23}\bas (?:unverifiable|unknown|missing)\b[^.?!]{0,24}\bnot\b",
            ),
        ),
        (
            "reporting limit",
            "Evaluation",
            (
                (
                    r"\b(?:report|publish|share|send|provide|circulate|present)\w*\b[^.?!]{0,48}\b"
                    r"(?:aggregate(?:d)?|group-level|site-level|branch-level|anonymized)\b"
                ),
                (
                    r"\b(?:never|must not|will not|does not|do not)\s+(?:attach|publish|share|send|provide|"
                    r"circulate|report|include)\b[^.?!]{0,35}\b(?:rows|records|names|identifiers)\b"
                ),
            ),
        ),
        (
            "results status",
            "Evaluation",
            (
                (
                    r"\b(?:has|have|had) not (?:yet )?(?:gathered|collected|produced|reported|"
                    r"established|generated|observed|published|measured)\b[^.?!]{0,35}\b"
                    r"(?:baselines?|results?|findings?|measurements?|outcomes?|figures?|targets?)\b"
                ),
                (
                    r"\bno\s+(?:(?:confirmed|measured|validated|comparative|outcome|baseline|trial)\s+){0,2}"
                    r"(?:results?|findings?|measurements?|outcomes?|figures?|baselines?)\b(?:[^.?!]{0,35}\b"
                    r"(?:yet|pending|available|established|agreed|reported|measured|recorded)\b|[.!?]?$)"
                ),
                (
                    r"\b(?:have|has) no (?:baseline (?:figures?|data|measurements?)|baselines?)\b"
                    r"(?:\s+(?:or|and) (?:finished|completed|validated) (?:comparisons?|analyses|results?))?[.!?]?$"
                ),
            ),
        ),
        (
            "interpretation of estimates",
            "Evaluation",
            (
                r"\b(?:estimate|projection|forecast)(?:s)?\b[^.?!]{0,55}\b(?:only|rather than|subject to|depends? on)\b",
                r"\b(?:if|would be|treated as|reported as|described as|regarded as)\b[^.?!]{0,100}\b(?:an? )?(?:estimate|projection|forecast)\b",
            ),
        ),
        (
            "study authorization decision",
            "Next steps",
            (
                (
                    r"\b(?:first\s+)?(?:vote|decide|choose)\s+(?:on\s+)?whether to (?:run|begin|conduct|authorize|start|commission|approve)\b"
                    r"[^.?!]{0,45}\b(?:study|assessment|analysis|comparison|evaluation)\b"
                ),
            ),
        ),
        (
            "later trial decision",
            "Next steps",
            (
                (
                    r"\bdecision\s+(?:on|to|whether)\b[^.?!]{0,65}\b(?:live|production|real)\b[^.?!]{0,45}"
                    r"\b(?:after|until)\b[^.?!]{0,70}\b(?:study|comparison|results?|evaluation)\b"
                ),
            ),
        ),
        (
            "review choice",
            "Next steps",
            (
                (
                    r"\b(?:decid(?:es|e|ing)|choos(?:es|e|ing)|determin(?:es|e|ing))\s+(?:whether|which|how)\b"
                    r"[^.?!]{0,75}\b(?:end|stop|retain|adjust|continue|extend|expand|close|"
                    r"revise|scale|proceed|adopt|retire)\b"
                ),
            ),
        ),
    )
)


def eligible(fact):
    return not _EDITORIAL.search(fact.text) and not _NON_EVIDENCE.search(fact.text)


def nominate(facts):
    """Return at most one eligible fact per role, preserving the full statement."""
    pool = [fact for fact in facts if eligible(fact)]
    selected, used = [], set()
    for category, heading, patterns in ROLES:
        best = next(
            (
                fact
                for pattern in patterns
                for fact in pool
                if fact not in used and pattern.search(fact.text)
            ),
            None,
        )
        if best is not None:
            selected.append((best, category, heading))
            used.add(best)
    for observation, uncertainty in pairwise(pool):
        if (
            uncertainty.source_id == observation.source_id
            and uncertainty.owner == observation.owner
            and re.match(
                r"^(?:we|I) (?:do not|don['’]t) know how (?:often|frequently)\b",
                uncertainty.text,
                re.IGNORECASE,
            )
            and re.search(
                r"\b(?:sometimes|occasionally|at times|can (?:leave|cause|lead to))\b",
                observation.text,
                re.IGNORECASE,
            )
        ):
            for fact, category in (
                (observation, "operating observation"),
                (uncertainty, "unknown frequency"),
            ):
                if fact not in used:
                    selected.append((fact, category, "Problem"))
                    used.add(fact)
            break
    return selected
