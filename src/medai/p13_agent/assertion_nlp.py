"""Deterministic clinical assertion scoping (negation, uncertainty, historical & family context).

Prevents negated mentions ("denies chest pain"), family history ("father had heart attack"),
and conditional advice ("seek care if chest pain develops") from triggering false clinical alerts,
emergency escalations, or contradictory citations.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel


class AssertionSpan(BaseModel):
    target: str
    matched_text: str
    polarity: Literal["affirmed", "negated"] = "affirmed"
    certainty: Literal["definite", "possible", "conditional"] = "definite"
    experiencer: Literal["patient", "family"] = "patient"
    temporality: Literal["current", "historical"] = "current"

    @property
    def is_active_patient_assertion(self) -> bool:
        return (
            self.polarity == "affirmed"
            and self.certainty == "definite"
            and self.experiencer == "patient"
        )


_CLAUSE_BREAK = re.compile(r"[.;!?]|\b(?:but|however|although|though|except|yet|whereas|while)\b", re.IGNORECASE)

_PSEUDO_NEGATION = re.compile(
    r"\b(?:no\s+(?:change|increase|decrease|further|significant\s+change)|not\s+only|without\s+delay|gram\s+negative)\b",
    re.IGNORECASE,
)

_PRE_NEGATION = re.compile(
    r"\b(?:no|not|denies|denied|deny|without|absent|negative\s+for|free\s+of|ruled\s+out|"
    r"rules\s+out|never\s+had|no\s+history\s+of|no\s+evidence\s+of|no\s+signs?\s+of|non-?|"
    r"resolved|asymptomatic\s+for|neither|nor)\b",
    re.IGNORECASE,
)

_POST_NEGATION = re.compile(
    r"\b(?:is\s+absent|are\s+absent|absent|ruled\s+out|not\s+present|negative|denied|excluded)\b",
    re.IGNORECASE,
)

_UNCERTAINTY = re.compile(
    r"\b(?:possible|possibly|probable|probably|suspected|suspect|rule\s+out|r/o|differential|"
    r"likely|unlikely|questionable|uncertain|query|cannot\s+exclude|may\s+represent)\b",
    re.IGNORECASE,
)

_CONDITIONAL = re.compile(
    r"\b(?:if|in\s+case\s+of|should\s+\w+\s+occur|return\s+if|seek\s+care\s+if|monitor\s+for|watch\s+for)\b",
    re.IGNORECASE,
)

_FAMILY = re.compile(
    r"\b(?:family\s+history|mother|father|maternal|paternal|sibling|brother|sister|grandmother|grandfather|parent)\b",
    re.IGNORECASE,
)

_HISTORICAL = re.compile(
    r"\b(?:history\s+of|past\s+history|previously|prior|former|years?\s+ago|in\s+(?:19|20)\d{2})\b",
    re.IGNORECASE,
)


def _split_clauses(text: str) -> list[str]:
    return [part.strip() for part in _CLAUSE_BREAK.split(text) if part.strip()]


def analyze_clinical_assertion(text: str, target_phrase: str) -> AssertionSpan | None:
    """Analyze the assertion status of `target_phrase` inside `text` within its local clause."""
    if not text or not target_phrase:
        return None
    target_re = re.compile(re.escape(target_phrase), re.IGNORECASE)
    for clause in _split_clauses(text):
        match = target_re.search(clause)
        if not match:
            continue
        left = clause[: match.start()]
        right = clause[match.end() :]
        # Mask pseudo-negations so "no change in chest pain" stays affirmed
        left_clean = _PSEUDO_NEGATION.sub(" ", left)
        # Keep a tight pre/post window (up to 7 words) to avoid bleeding across long clauses
        left_window = " ".join(left_clean.split()[-7:])
        right_window = " ".join(right.split()[:5])

        polarity: Literal["affirmed", "negated"] = "affirmed"
        if _PRE_NEGATION.search(left_window) or _POST_NEGATION.search(right_window):
            polarity = "negated"

        certainty: Literal["definite", "possible", "conditional"] = "definite"
        if _CONDITIONAL.search(left_window):
            certainty = "conditional"
        elif _UNCERTAINTY.search(left_window) or _UNCERTAINTY.search(right_window):
            certainty = "possible"

        experiencer: Literal["patient", "family"] = (
            "family" if _FAMILY.search(left_window) or _FAMILY.search(right_window) else "patient"
        )
        temporality: Literal["current", "historical"] = (
            "historical" if _HISTORICAL.search(left_window) else "current"
        )
        return AssertionSpan(
            target=target_phrase,
            matched_text=match.group(0),
            polarity=polarity,
            certainty=certainty,
            experiencer=experiencer,
            temporality=temporality,
        )
    return None


def has_affirmed_patient_mention(text: str, phrases: tuple[str, ...] | list[str]) -> list[str]:
    """Return all phrases from `phrases` that are affirmed, non-conditional, and apply to the patient."""
    affirmed: list[str] = []
    for phrase in phrases:
        span = analyze_clinical_assertion(text, phrase)
        if span is not None and span.polarity == "affirmed" and span.certainty != "conditional" and span.experiencer == "patient":
            affirmed.append(phrase)
    return affirmed


def detect_polarity_contradiction(claim_text: str, evidence_text: str, clinical_terms: list[str]) -> list[str]:
    """Detect semantic polarity contradictions where `claim_text` affirms a term that `evidence_text` negates (or vice versa)."""
    contradictions: list[str] = []
    for term in clinical_terms:
        c_span = analyze_clinical_assertion(claim_text, term)
        e_span = analyze_clinical_assertion(evidence_text, term)
        if c_span is None or e_span is None:
            continue
        if c_span.polarity != e_span.polarity:
            contradictions.append(
                f"Polarity contradiction on '{term}': claim={c_span.polarity}, evidence={e_span.polarity}"
            )
        elif c_span.experiencer == "patient" and e_span.experiencer == "family":
            contradictions.append(
                f"Experiencer mismatch on '{term}': claim attributes family history to patient"
            )
    return contradictions
