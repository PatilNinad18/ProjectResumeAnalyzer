"""Presentation-time redaction. Screening scores are shared across display modes."""
from pathlib import PurePath
import re
from typing import Literal

from app.services.resume.evaluator import anonymize_resume

BlindMode = Literal["off", "standard", "strict", "true", "false"]


def candidate_label(resume_id: str) -> str:
    return f"Candidate {resume_id[:8]}"


def redact_detail(detail, resume, strict: bool) -> None:
    profile = detail.candidate_profile
    name = profile.candidate_name if profile else None
    email = profile.email if profile else None
    phone = profile.phone if profile else None
    detail.candidate_label = candidate_label(resume.id)
    detail.filename = None
    detail.has_resume_profile = False

    def mask(value: str | None) -> str | None:
        if not value:
            return value
        if resume.filename:
            stem = PurePath(resume.filename).stem
            for text in (resume.filename, stem):
                if len(text) >= 3:
                    value = re.sub(re.escape(text), "[RESUME FILE]", value, flags=re.I)
        for identifier in (name, email, phone):
            if identifier and len(identifier) >= 3:
                value = re.sub(re.escape(identifier), "[CANDIDATE IDENTITY]", value, flags=re.I)
        return anonymize_resume(value, name or " ", email, phone)[0]

    if profile:
        profile.candidate_name = None
        profile.email = None
        profile.phone = None
        profile.current_or_last_title = None if strict else mask(profile.current_or_last_title)
        profile.companies = [] if strict else [mask(value) for value in profile.companies]
        profile.skills = [mask(value) for value in profile.skills]

    for row in detail.detailed_evaluations:
        row.evidence_quote = None if strict else mask(row.evidence_quote)
        row.evidence_quotes = [] if strict else [mask(value) for value in row.evidence_quotes]
        row.reasoning = "Evidence text is hidden in strict blind mode." if strict else mask(row.reasoning)
    for signal in detail.review_signals:
        signal.message = mask(signal.message)
        if signal.related_candidate_id:
            signal.related_candidate_id = candidate_label(signal.related_candidate_id)
    if detail.score_breakdown:
        detail.score_breakdown.tenure_evidence = [] if strict else [mask(value) for value in detail.score_breakdown.tenure_evidence]
    if strict:
        detail.timeline_observations = []
        detail.tailored_interview_questions = []
        detail.validation_checkpoints = []
        detail.override_history = []
        detail.override_reason = None
    else:
        detail.timeline_observations = [mask(value) for value in detail.timeline_observations]
        detail.tailored_interview_questions = [mask(value) for value in detail.tailored_interview_questions]
        for checkpoint in detail.validation_checkpoints:
            checkpoint.interview_question = mask(checkpoint.interview_question)
        for event in detail.override_history:
            event.reason = mask(event.reason)
            event.reviewer = mask(event.reviewer)
        detail.override_reason = mask(detail.override_reason)
    detail.review_reason = mask(detail.review_reason)
    detail.overridden_by = mask(detail.overridden_by)
