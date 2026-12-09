"""
JD-Specific Evaluation Policy Engine (v2.2)
===========================================
Manages configurable evaluation weights across 8 competency categories and 6 importance
levels, deterministic JD policy suggestion from JDMasterContext / JobEvaluationSpecification,
weight validation & normalization, and live effective-weight calculation per requirement.

Single Source of Truth:
  Active policy lives inside JobSpecificationVersion.canonical_json["evaluation_policy"].
  Agent-suggested policies start with status="SUGGESTED" and NEVER run screening until
  explicitly approved by a recruiter (status="APPROVED").
"""
from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional, Tuple

from app.schemas.screening import (
    CategoryWeightConfig,
    CriterionPolicyItem,
    EvaluationCategoryKey,
    ImportanceLevel,
    JDEvaluationPolicy,
    OptionalModulesConfig,
)
from app.services.resume.evaluator import _extract_requirements_from_spec

IMPORTANCE_MULTIPLIERS: Dict[ImportanceLevel, float] = {
    ImportanceLevel.CRITICAL:      2.0,
    ImportanceLevel.MUST_HAVE:     1.5,
    ImportanceLevel.IMPORTANT:     1.2,
    ImportanceLevel.PREFERRED:     0.8,
    ImportanceLevel.OPTIONAL:      0.4,
    ImportanceLevel.NOT_IMPORTANT: 0.0,
}

CATEGORY_LABELS: Dict[EvaluationCategoryKey, str] = {
    EvaluationCategoryKey.TECHNICAL_SKILLS:    "Technical Skills",
    EvaluationCategoryKey.RELEVANT_EXPERIENCE: "Relevant Experience",
    EvaluationCategoryKey.DOMAIN_EXPERTISE:    "Domain Expertise",
    EvaluationCategoryKey.ANALYTICAL_ABILITY:  "Analytical Ability",
    EvaluationCategoryKey.COMMUNICATION:       "Communication",
    EvaluationCategoryKey.LEADERSHIP:          "Leadership",
    EvaluationCategoryKey.AI_PROFICIENCY:      "AI Proficiency",
    EvaluationCategoryKey.OTHER_ROLE_SPECIFIC: "Other Role-Specific",
}

_COMM_RE = re.compile(
    r"\b(?:communicat\w*|present(?:ing|ations?)?|stakeholder\w*|client[\s\-]facing|"
    r"documentation|rfc|technical writing|collaborat\w*|cross[\s\-]functional|articulate|verbal|written)\b",
    re.I,
)
_ANALYTICAL_RE = re.compile(
    r"\b(?:analyt\w*|problem[\s\-]solving|debug\w*|root[\s\-]cause|troubleshoot\w*|"
    r"data[\s\-]driven|metrics|a/b test|experimentation|quantitative|statistics|modeling|algorithm\w*)\b",
    re.I,
)
_LEADERSHIP_RE = re.compile(
    r"\b(?:lead(?:ing|ership)?|mentor\w*|coach\w*|architect(?:ed|ing)?|manage[ds]?|manager|"
    r"team lead|tech lead|owner(?:ship)?|stakeholder management|hire|hiring|strategy|roadmap)\b",
    re.I,
)
_AI_RE = re.compile(
    r"\b(?:ai|llm|llms|large language model|generative ai|genai|rag|langchain|llamaindex|"
    r"prompt engineering|copilot|cursor|windsurf|claude code|mlops|fine[\s\-]tuning|embeddings?|vector db|agentic)\b",
    re.I,
)
_DOMAIN_RE = re.compile(
    r"\b(?:fintech|healthcare|hipaa|pci[\s\-]?dss|e[\-\s]?commerce|saas|b2b|b2c|banking|insurance|"
    r"compliance|regulatory|domain|embedded|telecom|logistics|retail|supply chain|security|cybersecurity|payments?)\b",
    re.I,
)
_EXP_RE = re.compile(
    r"\b(?:\d+\+?\s*(?:years?|yrs?)|tenure|seniority|proven track record|hands-on experience)\b",
    re.I,
)
_OTHER_RE = re.compile(
    r"\b(?:bachelor|master|ph\.?d|degree|b\.?s|m\.?s|b\.?tech|certified|certification|"
    r"onsite|hybrid|relocation|travel|shift|clearance|visa|authorization)\b",
    re.I,
)


def classify_criterion_category(
    text: str,
    *,
    category_hint: Optional[str] = None,
) -> EvaluationCategoryKey:
    """Deterministically map a JD requirement string into one of the 8 competency categories."""
    hint = (category_hint or "").strip().lower()
    if hint in {"communication", "client_facing"}:
        return EvaluationCategoryKey.COMMUNICATION
    if hint in {"domain_knowledge", "domain"}:
        return EvaluationCategoryKey.DOMAIN_EXPERTISE
    if hint in {"leadership", "ownership"}:
        return EvaluationCategoryKey.LEADERSHIP
    if hint in {"education", "certification", "languages", "location", "work_authorization"}:
        return EvaluationCategoryKey.OTHER_ROLE_SPECIFIC

    if _AI_RE.search(text):
        return EvaluationCategoryKey.AI_PROFICIENCY
    if _COMM_RE.search(text):
        return EvaluationCategoryKey.COMMUNICATION
    if _LEADERSHIP_RE.search(text):
        return EvaluationCategoryKey.LEADERSHIP
    if _ANALYTICAL_RE.search(text):
        return EvaluationCategoryKey.ANALYTICAL_ABILITY
    if _DOMAIN_RE.search(text):
        return EvaluationCategoryKey.DOMAIN_EXPERTISE
    if _OTHER_RE.search(text):
        return EvaluationCategoryKey.OTHER_ROLE_SPECIFIC
    if _EXP_RE.search(text) and not re.search(r"\b(?:python|java|sql|aws|react|docker|kubernetes)\b", text, re.I):
        return EvaluationCategoryKey.RELEVANT_EXPERIENCE
    return EvaluationCategoryKey.TECHNICAL_SKILLS


def _collect_spec_criteria(spec_json: Dict[str, Any]) -> List[CriterionPolicyItem]:
    """Build CriterionPolicyItem list from canonical_json while preserving requirement_ids."""
    must_haves, preferred, _ = _extract_requirements_from_spec(spec_json)
    evidence_reqs = [
        item for item in (spec_json.get("evidence_requirements") or [])
        if isinstance(item, dict) and item.get("requirement")
    ]
    by_text = {item["requirement"].strip(): item for item in evidence_reqs}

    items: List[CriterionPolicyItem] = []
    seen_texts = set()

    def _add(text: str, default_imp: ImportanceLevel, idx: int) -> None:
        clean = text.strip()
        if not clean or clean in seen_texts:
            return
        seen_texts.add(clean)
        ev = by_text.get(clean, {})
        req_id = str(ev.get("requirement_id") or f"req_{idx}_{abs(hash(clean)) % 100000}")
        is_crit = ev.get("critical") is True
        imp = ImportanceLevel.CRITICAL if is_crit else default_imp
        cat = classify_criterion_category(clean)
        items.append(CriterionPolicyItem(
            requirement_id=req_id,
            text=clean,
            category=cat,
            importance=imp,
            weight_multiplier=IMPORTANCE_MULTIPLIERS[imp],
            critical=is_crit,
        ))

    idx = 1
    for req in must_haves:
        _add(req, ImportanceLevel.MUST_HAVE, idx)
        idx += 1
    for req in preferred:
        _add(req, ImportanceLevel.PREFERRED, idx)
        idx += 1

    # Also include communication/domain items from conventional_requirements.other if not yet captured
    other_reqs = (spec_json.get("conventional_requirements") or {}).get("other") or []
    for row in other_reqs:
        if not isinstance(row, dict) or not row.get("description"):
            continue
        desc = str(row["description"]).strip()
        if desc in seen_texts:
            continue
        prio = str(row.get("priority") or "").upper()
        imp = ImportanceLevel.MUST_HAVE if prio in ("MUST_HAVE", "MANDATORY") else ImportanceLevel.PREFERRED
        cat = classify_criterion_category(desc, category_hint=row.get("category"))
        if cat in (EvaluationCategoryKey.COMMUNICATION, EvaluationCategoryKey.DOMAIN_EXPERTISE,
                   EvaluationCategoryKey.ANALYTICAL_ABILITY, EvaluationCategoryKey.LEADERSHIP):
            seen_texts.add(desc)
            items.append(CriterionPolicyItem(
                requirement_id=f"other_{idx}_{abs(hash(desc)) % 100000}",
                text=desc,
                category=cat,
                importance=imp,
                weight_multiplier=IMPORTANCE_MULTIPLIERS[imp],
                critical=False,
            ))
            idx += 1

    return items


def compute_effective_weights(
    policy: JDEvaluationPolicy,
    *,
    min_years: Optional[float] = None,
) -> Tuple[JDEvaluationPolicy, List[str]]:
    """
    Validate and compute normalized effective_weight_percent for every criterion so
    recruiters can inspect the exact combined effect of category weight x importance multiplier.
    Returns (updated_policy, validation_warnings).
    Raises ValueError on invalid negative/over-100 weights or zero enabled weights.
    """
    updated = policy.model_copy(deep=True)
    warnings: List[str] = []

    enabled_cats = [c for c in updated.categories if c.enabled and c.weight_percent > 0]
    if not enabled_cats:
        raise ValueError("At least one evaluation category must be enabled with weight > 0%.")

    for c in updated.categories:
        if c.weight_percent < 0 or c.weight_percent > 100:
            raise ValueError(f"Weight for '{c.label}' must be between 0 and 100.")

    total_configured = sum(c.weight_percent for c in enabled_cats)
    if total_configured <= 0:
        raise ValueError("Total weight of enabled categories must be greater than 0%.")
    if abs(total_configured - 100.0) > 0.5:
        warnings.append(
            f"Enabled category weights currently sum to {total_configured:.1f}%; normalized proportionally to 100% during scoring."
        )

    # Sync weight_multiplier and critical flag from ImportanceLevel
    for item in updated.criteria:
        item.weight_multiplier = IMPORTANCE_MULTIPLIERS[item.importance]
        item.critical = (item.importance == ImportanceLevel.CRITICAL)

    # Determine which categories actually have scorable criteria (or tenure/optional module)
    cat_multiplier_sums: Dict[EvaluationCategoryKey, float] = {}
    for item in updated.criteria:
        if item.importance != ImportanceLevel.NOT_IMPORTANT and item.weight_multiplier > 0:
            cat_multiplier_sums[item.category] = cat_multiplier_sums.get(item.category, 0.0) + item.weight_multiplier

    has_tenure_target = True if min_years is None else (min_years > 0)

    # Active category weights: a category is active if it has criteria, OR is relevant_experience
    # with a tenure target, OR is communication/ai_proficiency with optional module enabled.
    active_weights: Dict[EvaluationCategoryKey, float] = {}
    for c in enabled_cats:
        has_criteria = cat_multiplier_sums.get(c.category, 0.0) > 0
        is_tenure_cat = (c.category == EvaluationCategoryKey.RELEVANT_EXPERIENCE and has_tenure_target)
        is_opt_module = (
            (c.category == EvaluationCategoryKey.COMMUNICATION and updated.optional_modules.communication_assessment)
            or (c.category == EvaluationCategoryKey.AI_PROFICIENCY and updated.optional_modules.ai_proficiency_assessment)
        )
        if has_criteria or is_tenure_cat or is_opt_module:
            active_weights[c.category] = c.weight_percent
        else:
            warnings.append(f"Category '{c.label}' has weight {c.weight_percent:.0f}% but 0 active criteria; redistributed during scoring.")

    active_total = sum(active_weights.values())
    if active_total <= 0:
        # Fallback to all enabled weights if no criteria were mapped yet
        active_weights = {c.category: c.weight_percent for c in enabled_cats}
        active_total = total_configured

    for item in updated.criteria:
        if item.importance == ImportanceLevel.NOT_IMPORTANT or item.weight_multiplier <= 0:
            item.effective_weight_percent = 0.0
            continue
        cat_w = active_weights.get(item.category, 0.0)
        denom = cat_multiplier_sums.get(item.category, 0.0)
        if cat_w > 0 and denom > 0 and active_total > 0:
            if item.category == EvaluationCategoryKey.RELEVANT_EXPERIENCE and has_tenure_target and min_years and min_years > 0:
                denom = denom + 1.5
            share = (cat_w / active_total) * (item.weight_multiplier / denom) * 100.0
            item.effective_weight_percent = round(share, 2)
        else:
            item.effective_weight_percent = 0.0

    return updated, warnings


def suggest_jd_policy(
    spec_json: Dict[str, Any],
    master_context_json: Optional[Dict[str, Any]] = None,
) -> JDEvaluationPolicy:
    """
    Generate an agent-suggested JD-specific evaluation policy (status='SUGGESTED').
    Recruiter MUST approve before screening runs against this suggested policy.
    """
    criteria = _collect_spec_criteria(spec_json)
    _, _, min_years = _extract_requirements_from_spec(spec_json)

    # Inspect raw responsibilities & JD signals to propose optional modules & weights
    resp_text = " ".join(
        str(r.get("description") or r.get("raw_statement") or "")
        for r in (spec_json.get("responsibilities") or [])
        if isinstance(r, dict)
    )
    all_text = " ".join([resp_text] + [c.text for c in criteria])

    enable_comm = bool(_COMM_RE.search(all_text)) or any(
        c.category == EvaluationCategoryKey.COMMUNICATION for c in criteria
    )
    enable_ai = bool(_AI_RE.search(all_text)) or any(
        c.category == EvaluationCategoryKey.AI_PROFICIENCY for c in criteria
    )

    # Count criteria weight per category to allocate sensible initial weights summing to 100%
    raw_alloc: Dict[EvaluationCategoryKey, float] = {k: 0.0 for k in EvaluationCategoryKey}
    for item in criteria:
        raw_alloc[item.category] += item.weight_multiplier

    # Baseline allocations for non-empty categories + experience
    base_scores: Dict[EvaluationCategoryKey, float] = {}
    for cat in EvaluationCategoryKey:
        score = raw_alloc[cat]
        if cat == EvaluationCategoryKey.RELEVANT_EXPERIENCE:
            if min_years and min_years > 0:
                score += 1.5
            elif score == 0:
                score = 0.5  # minor relevance default
        elif cat == EvaluationCategoryKey.COMMUNICATION and enable_comm and score == 0:
            score = 0.8
        elif cat == EvaluationCategoryKey.AI_PROFICIENCY and enable_ai and score == 0:
            score = 0.8
        base_scores[cat] = score

    total_base = sum(base_scores.values())
    if total_base <= 0:
        base_scores[EvaluationCategoryKey.TECHNICAL_SKILLS] = 7.0
        base_scores[EvaluationCategoryKey.RELEVANT_EXPERIENCE] = 3.0
        total_base = 10.0

    # Round weights cleanly to integer percentages summing to exactly 100
    raw_pcts = {cat: (val / total_base) * 100.0 for cat, val in base_scores.items()}
    rounded = {cat: round(pct) for cat, pct in raw_pcts.items()}
    diff = 100 - sum(rounded.values())
    if diff != 0:
        top_cat = max(rounded, key=lambda c: raw_pcts[c])
        rounded[top_cat] = max(0, rounded[top_cat] + diff)

    categories: List[CategoryWeightConfig] = []
    for cat in EvaluationCategoryKey:
        w = float(rounded[cat])
        rationale_parts = []
        cat_count = sum(1 for c in criteria if c.category == cat)
        if cat_count:
            rationale_parts.append(f"{cat_count} JD requirement(s) mapped here")
        if cat == EvaluationCategoryKey.RELEVANT_EXPERIENCE and min_years:
            rationale_parts.append(f"Minimum {min_years:g}+ years tenure target")
        if cat == EvaluationCategoryKey.COMMUNICATION and enable_comm:
            rationale_parts.append("JD mentions stakeholder/communication duties")
        if cat == EvaluationCategoryKey.AI_PROFICIENCY and enable_ai:
            rationale_parts.append("JD references AI/LLM tooling or skills")

        categories.append(CategoryWeightConfig(
            category=cat,
            label=CATEGORY_LABELS[cat],
            weight_percent=w,
            enabled=w > 0,
            suggested_weight_percent=w,
            rationale="; ".join(rationale_parts) or None,
        ))

    draft = JDEvaluationPolicy(
        policy_version=1,
        status="SUGGESTED",
        categories=categories,
        criteria=criteria,
        optional_modules=OptionalModulesConfig(
            communication_assessment=enable_comm,
            ai_proficiency_assessment=enable_ai,
            similarity_detection=True,
            anomaly_detection=True,
            nlp_semantic_matching=True,
            blind_screening_mode="STANDARD",
        ),
    )
    computed, _ = compute_effective_weights(draft)
    return computed


def load_policy_from_spec(spec_json: Dict[str, Any]) -> Optional[JDEvaluationPolicy]:
    """Read evaluation_policy from canonical_json if explicitly stored; returns None for legacy specs."""
    raw = (spec_json or {}).get("evaluation_policy")
    if not isinstance(raw, dict):
        return None
    return JDEvaluationPolicy.model_validate(raw)


def sync_legacy_critical_ids(spec_json: Dict[str, Any], selected_critical_ids: set[str]) -> Dict[str, Any]:
    """
    Keep canonical_json['evidence_requirements'] and canonical_json['evaluation_policy']
    synchronized when critical requirement IDs are toggled.
    """
    payload = copy.deepcopy(spec_json)
    for criterion in payload.get("evidence_requirements", []):
        if isinstance(criterion, dict) and criterion.get("requirement_id"):
            criterion["critical"] = criterion["requirement_id"] in selected_critical_ids

    existing = load_policy_from_spec(payload)
    if existing:
        for item in existing.criteria:
            if item.requirement_id in selected_critical_ids:
                item.importance = ImportanceLevel.CRITICAL
            elif item.importance == ImportanceLevel.CRITICAL:
                item.importance = ImportanceLevel.MUST_HAVE
        existing.status = "APPROVED"
        updated, _ = compute_effective_weights(existing)
        payload["evaluation_policy"] = updated.model_dump(mode="json")
    return payload
