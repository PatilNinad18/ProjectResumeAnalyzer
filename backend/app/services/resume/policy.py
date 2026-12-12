"""JD-specific screening policy, validation and score contributions."""
from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Category = Literal["technical_skills", "relevant_experience", "domain_expertise", "analytical_ability",
                   "communication", "leadership", "ai_proficiency", "other_role_specific"]
Importance = Literal["CRITICAL", "MUST_HAVE", "IMPORTANT", "PREFERRED", "OPTIONAL", "NOT_IMPORTANT"]
CATEGORIES = {
    "technical_skills": "Technical skills", "relevant_experience": "Relevant experience",
    "domain_expertise": "Domain expertise", "analytical_ability": "Analytical ability",
    "communication": "Communication", "leadership": "Leadership", "ai_proficiency": "AI proficiency",
    "other_role_specific": "Other role-specific criteria",
}
MULTIPLIERS = {"CRITICAL": 2.0, "MUST_HAVE": 1.5, "IMPORTANT": 1.2, "PREFERRED": .8,
               "OPTIONAL": .4, "NOT_IMPORTANT": 0.0}


class CategoryWeightConfig(BaseModel):
    category: Category
    label: str = Field(max_length=100)
    weight_percent: float = Field(ge=0, le=100, allow_inf_nan=False)
    enabled: bool = True
    suggested_weight_percent: float = Field(default=0, ge=0, le=100, allow_inf_nan=False)
    rationale: str = Field(default="", max_length=400)


class CriterionPolicyItem(BaseModel):
    requirement_id: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=4000)
    category: Category
    importance: Importance
    minimum_years: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    weight_multiplier: float = 0
    effective_weight_percent: float = 0
    critical: bool = False


class OptionalModulesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    communication: bool = False
    ai_proficiency: bool = False
    similarity: bool = False
    anomalies: bool = False
    accept_ekg_equivalents: bool = False


class JDEvaluationPolicy(BaseModel):
    policy_version: int = Field(default=1, ge=1)
    status: Literal["SUGGESTED", "APPROVED"] = "SUGGESTED"
    categories: list[CategoryWeightConfig] = Field(max_length=8)
    criteria: list[CriterionPolicyItem]
    optional_modules: OptionalModulesConfig = Field(default_factory=OptionalModulesConfig)
    approved_by: str | None = Field(default=None, max_length=255)
    approved_at: datetime | None = None

    @model_validator(mode="after")
    def validate_policy(self):
        keys = {row.category for row in self.categories}
        if len(keys) != len(self.categories):
            raise ValueError("Each category can appear only once.")
        if len({row.requirement_id for row in self.criteria}) != len(self.criteria):
            raise ValueError("Each requirement can appear only once.")
        if any(row.category not in keys for row in self.criteria):
            raise ValueError("Each requirement needs a configured category.")
        if self.status == "APPROVED":
            if not (self.approved_by or "").strip() or self.approved_at is None:
                raise ValueError("An explicit recruiter approval is required.")
            total = sum(row.weight_percent for row in self.categories if row.enabled)
            if not math.isclose(total, 100, abs_tol=1e-6):
                raise ValueError("Enabled category weights must total 100%.")
        return self


def category_for(text: str) -> Category:
    patterns = (
        ("other_role_specific", r"\b(?:degree|bachelor|master|certification|work authoriz|location)"),
        ("ai_proficiency", r"\b(?:llm|rag|ai|copilot|cursor|fine.tuning|machine learning)\b"),
        ("communication", r"\b(?:communicat\w*|writing|written|documentation|presentations?|stakeholders?)\b"),
        ("leadership", r"\b(?:leader\w*|mentor\w*|manag\w* a team)\b"),
        ("relevant_experience", r"\b\d+\+?\s+years?\b"),
        ("analytical_ability", r"\b(?:analytical|analysis|experiment\w*|problem.solving)\b"),
        ("domain_expertise", r"\b(?:domain|industry|sector|healthcare|banking|insurance)\b"),
    )
    return next((category for category, pattern in patterns if re.search(pattern, text, re.I)), "technical_skills")


def suggest_policy(spec: dict) -> JDEvaluationPolicy:
    from app.services.resume.evaluator import _extract_requirements_from_spec

    required, preferred, years = _extract_requirements_from_spec(spec)
    evidence = {row.get("requirement"): row for row in spec.get("evidence_requirements", []) if isinstance(row, dict)}
    criteria = []
    for requirements, level in ((required, "MUST_HAVE"), (preferred, "PREFERRED")):
        for text in requirements:
            if any(row.text == text for row in criteria):
                continue
            row = evidence.get(text, {})
            key = row.get("requirement_id") or "req_" + hashlib.sha256(text.encode()).hexdigest()[:24]
            criteria.append(CriterionPolicyItem(requirement_id=key, text=text, category=category_for(text),
                                               importance="CRITICAL" if level == "MUST_HAVE" and row.get("critical") else level))
    if years and math.isfinite(years) and years > 0:
        criteria.append(CriterionPolicyItem(requirement_id="overall_experience", text=f"At least {years:g} years of overall experience",
                                           category="relevant_experience", importance="MUST_HAVE", minimum_years=years))
    counts = {category: sum(MULTIPLIERS[row.importance] for row in criteria if row.category == category) for category in CATEGORIES}
    total = sum(counts.values())
    weights = {cat: round(100 * count / total, 4) if total else 0 for cat, count in counts.items()}
    if total:
        first = next(cat for cat, count in counts.items() if count)
        weights[first] = round(weights[first] + 100 - sum(weights.values()), 4)
    categories = [CategoryWeightConfig(category=cat, label=label, weight_percent=weights[cat],
                                       suggested_weight_percent=weights[cat], enabled=bool(counts[cat]),
                                       rationale="Based on the importance of this JD's extracted criteria.")
                  for cat, label in CATEGORIES.items()]
    modules = OptionalModulesConfig(communication=bool(counts["communication"]), ai_proficiency=bool(counts["ai_proficiency"]))
    policy = JDEvaluationPolicy(categories=categories, criteria=criteria, optional_modules=modules)
    return with_contributions(policy)


def active_criteria(policy: JDEvaluationPolicy) -> list[CriterionPolicyItem]:
    enabled = {row.category for row in policy.categories if row.enabled and row.weight_percent > 0}
    return [row for row in policy.criteria if row.category in enabled and MULTIPLIERS[row.importance] > 0
            and (row.category not in ("communication", "ai_proficiency") or getattr(policy.optional_modules, row.category))]


def with_contributions(policy: JDEvaluationPolicy) -> JDEvaluationPolicy:
    active = active_criteria(policy)
    totals: dict[str, float] = {}
    for row in active:
        totals[row.category] = totals.get(row.category, 0) + MULTIPLIERS[row.importance]
    weights = {row.category: row.weight_percent for row in policy.categories if row.category in totals}
    total = sum(weights.values())
    active_ids = {row.requirement_id for row in active}
    criteria = []
    for row in policy.criteria:
        multiplier = MULTIPLIERS[row.importance]
        points = 100 * weights[row.category] / total * multiplier / totals[row.category] if row.requirement_id in active_ids else 0
        criteria.append(row.model_copy(update={"weight_multiplier": multiplier, "effective_weight_percent": points,
                                               "critical": row.importance == "CRITICAL"}))
    return policy.model_copy(update={"criteria": criteria})


def apply_weighted_scores(policy: JDEvaluationPolicy, results: list[dict]) -> list[dict]:
    by_id = {row.requirement_id: row for row in with_contributions(policy).criteria}
    categories: dict[str, dict] = {}
    for result in results:
        criterion = by_id[result["requirement_id"]]
        available = criterion.effective_weight_percent
        earned = available * result["score_weight"]
        result.update(points_available=available, points_earned=earned)
        summary = categories.setdefault(criterion.category, {"category": criterion.category,
            "label": CATEGORIES[criterion.category], "points_available": 0.0, "points_earned": 0.0, "subscore": 0.0})
        summary["points_available"] += available
        summary["points_earned"] += earned
        summary["subscore"] = summary["points_earned"] / summary["points_available"]
    return list(categories.values())


def prepare_policy(spec, prior: dict | None = None) -> None:
    """Populate a new canonical specification and retain approval for the same source criteria."""
    suggested = suggest_policy(spec.model_dump(mode="json"))
    previous = (prior or {}).get("evaluation_policy")
    if previous:
        existing = JDEvaluationPolicy.model_validate(previous)
        sources = lambda policy: {(row.requirement_id, row.text, row.minimum_years) for row in policy.criteria}
        if sources(existing) == sources(suggested):
            spec.evaluation_policy = existing
            return
        suggested.policy_version = existing.policy_version + 1
    spec.evaluation_policy = suggested
