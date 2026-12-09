"""
Pydantic schemas for the Resume Screening Agent API — v2.1

All enum values are consistent with EvaluationStatusEnum, MatchTierEnum,
and ScreeningStatusEnum defined in screening_models.py.

Changes from v2.0:
  - ScreeningStatus: Added PARSE_FAILED
  - RequirementEvaluation: Added quote_verified, searched_keywords fields
  - CandidateEvaluationResponse: Added evaluator provenance fields,
    quote_verification_pass, timeline_observations, spec_outdated,
    recruiter_override fields
  - ScreeningLeaderboardItem: Added parse_failed flag, spec_outdated
  - New: RecruiterOverrideRequest schema
  - New: ParseQualityCheck schema
"""
from __future__ import annotations

import enum
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, UUID4
from typing import Annotated


# ---------------------------------------------------------------------------
# Shared enum mirrors (string values match DB enums)
# ---------------------------------------------------------------------------

class EvaluationStatus(str, enum.Enum):
    MET           = "MET"
    PARTIALLY_MET = "PARTIALLY_MET"
    NOT_EVIDENCED = "NOT_EVIDENCED"


class MatchTier(str, enum.Enum):
    STRONG_MATCH    = "STRONG_MATCH"
    POTENTIAL_MATCH = "POTENTIAL_MATCH"
    NOT_A_FIT       = "NOT_A_FIT"


class ScreeningStatus(str, enum.Enum):
    QUEUED    = "QUEUED"
    ANALYZING = "ANALYZING"
    COMPLETED = "COMPLETED"
    FAILED    = "FAILED"
    PARSE_FAILED = "PARSE_FAILED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


# ---------------------------------------------------------------------------
# Parse quality gate result
# ---------------------------------------------------------------------------

class ParseQualityCheck(BaseModel):
    """Result of the parse quality gate applied to the extracted resume text."""
    passed:         bool
    text_length:    int
    word_count:     int
    alpha_ratio:    float
    failure_reason: Optional[str] = None
    hidden_text_signals: List[Dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# JD-Specific Weighted Policy Models
# ---------------------------------------------------------------------------

class ImportanceLevel(str, enum.Enum):
    CRITICAL      = "CRITICAL"       # 2.0x + caps STRONG_MATCH unless MET
    MUST_HAVE     = "MUST_HAVE"      # 1.5x + caps STRONG_MATCH if NOT_EVIDENCED
    IMPORTANT     = "IMPORTANT"      # 1.2x
    PREFERRED     = "PREFERRED"      # 0.8x
    OPTIONAL      = "OPTIONAL"       # 0.4x
    NOT_IMPORTANT = "NOT_IMPORTANT"  # 0.0x (excluded)


class EvaluationCategoryKey(str, enum.Enum):
    TECHNICAL_SKILLS    = "technical_skills"
    RELEVANT_EXPERIENCE = "relevant_experience"
    DOMAIN_EXPERTISE    = "domain_expertise"
    ANALYTICAL_ABILITY  = "analytical_ability"
    COMMUNICATION       = "communication"
    LEADERSHIP          = "leadership"
    AI_PROFICIENCY      = "ai_proficiency"
    OTHER_ROLE_SPECIFIC = "other_role_specific"


class CategoryWeightConfig(BaseModel):
    category: EvaluationCategoryKey
    label: str
    weight_percent: float = Field(ge=0.0, le=100.0)
    enabled: bool = True
    suggested_weight_percent: Optional[float] = None
    rationale: Optional[str] = None


class CriterionPolicyItem(BaseModel):
    requirement_id: str
    text: str
    category: EvaluationCategoryKey = EvaluationCategoryKey.TECHNICAL_SKILLS
    importance: ImportanceLevel = ImportanceLevel.MUST_HAVE
    weight_multiplier: float = Field(ge=0.0, le=5.0, default=1.5)
    effective_weight_percent: Optional[float] = Field(
        None, ge=0.0, le=100.0,
        description="Combined share of total 100% score = category_weight * (multiplier / sum_category_multipliers).",
    )
    critical: bool = False


class OptionalModulesConfig(BaseModel):
    communication_assessment: bool = False
    ai_proficiency_assessment: bool = False
    similarity_detection: bool = True         # same-JD review signal only
    anomaly_detection: bool = True            # review signal only
    nlp_semantic_matching: bool = True        # EKG synonym/hierarchy matching
    blind_screening_mode: Literal["OFF", "STANDARD", "STRICT"] = "STANDARD"


class JDEvaluationPolicy(BaseModel):
    policy_version: int = 1
    status: Literal["SUGGESTED", "APPROVED"] = "SUGGESTED"
    categories: List[CategoryWeightConfig] = Field(default_factory=list)
    criteria: List[CriterionPolicyItem] = Field(default_factory=list)
    optional_modules: OptionalModulesConfig = Field(default_factory=OptionalModulesConfig)
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None


class CategoryScoreBreakdown(BaseModel):
    category: EvaluationCategoryKey
    label: str
    configured_weight_percent: float
    normalized_weight_percent: float
    subscore: float
    points_available: float
    points_earned: float
    met_count: int = 0
    partial_count: int = 0
    not_evidenced_count: int = 0


class ReviewSignal(BaseModel):
    """Non-scoring diagnostic signal surfaced for recruiter verification."""
    type: str
    severity: Literal["info", "warning"] = "info"
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Resume upload
# ---------------------------------------------------------------------------

class ResumeUploadResponse(BaseModel):
    """Returned immediately after a resume file is uploaded and queued."""
    candidate_resume_id: str
    filename:            str
    file_size_bytes:     Optional[int]
    status:              ScreeningStatus
    parse_quality:       Optional[ParseQualityCheck] = None
    message:             str


class BatchResumeUploadResponse(BaseModel):
    uploaded:     List[ResumeUploadResponse]
    failed:       List[Dict[str, str]]   # filename, error, and existing_candidate_resume_id for duplicates
    total_queued: int


# ---------------------------------------------------------------------------
# Per-requirement evaluation result
# ---------------------------------------------------------------------------

class RequirementEvaluation(BaseModel):
    """
    Evaluation of a single requirement from the Job Evaluation Specification v2.

    Invariants:
    - Every MET or PARTIALLY_MET claim MUST carry an evidence_quote that was
      verified to exist in the original parsed_text (quote_verified=True).
    - If quote_verified=False, the status was downgraded to NOT_EVIDENCED.
    - NOT_EVIDENCED entries carry searched_keywords for full audit transparency.
    """
    requirement: str
    category:    str = Field(description="'must_have' or 'preferred'")
    status:      EvaluationStatus
    score_weight: float = Field(
        ge=0.0,
        le=1.0,
        description="1.0=full, 0.5=partial, 0.25=mention, 0.0=no evidence",
    )
    evidence_grade: Optional[Literal["FULL", "PARTIAL", "MENTION", "NO_EVIDENCE"]] = None
    points_earned: Optional[float] = None
    points_available: Optional[float] = None
    evidence_quote:    Optional[str] = Field(
        None,
        description="Verbatim excerpt from resume text, verified present in parsed_text.",
    )
    evidence_quotes: List[str] = Field(default_factory=list)
    reasoning: str = Field(description="Brief explanation of why this status was assigned.")
    quote_verified: Optional[bool] = None
    searched_keywords: List[str] = Field(default_factory=list)
    critical: bool = False
    eval_category: Optional[EvaluationCategoryKey] = None
    importance: Optional[ImportanceLevel] = None
    effective_weight_percent: Optional[float] = None


# ---------------------------------------------------------------------------
# Validation checkpoint (unevidenced/partial must-have -> interview question)
# ---------------------------------------------------------------------------

class ValidationCheckpoint(BaseModel):
    """An unevidenced or partially-met must-have that the recruiter must verify via interview."""
    requirement:        str
    status:             EvaluationStatus
    interview_question: str


# ---------------------------------------------------------------------------
# Score breakdown
# ---------------------------------------------------------------------------

class ScoreBreakdown(BaseModel):
    must_have_subscore:    float
    preferred_subscore:    float
    tenure_subscore:       float
    active_weight_total:   float
    must_have_base_weight: float
    preferred_base_weight: float
    tenure_base_weight:   float
    tenure_evidence:      List[str] = Field(default_factory=list)
    experience_points:    Optional[float] = None
    experience_years_required: Optional[float] = None
    critical_to_verify:   List[str] = Field(default_factory=list)
    category_scores:      Dict[str, CategoryScoreBreakdown] = Field(default_factory=dict)
    warning:               Optional[str] = None   # e.g. "NO_EVALUATION_CRITERIA_DEFINED"


# ---------------------------------------------------------------------------
# Must-haves / preferred summary counts
# ---------------------------------------------------------------------------

class RequirementSummary(BaseModel):
    total:         int
    met:           int
    partially_met: int
    not_evidenced: int


# ---------------------------------------------------------------------------
# Candidate profile (extracted from resume)
# ---------------------------------------------------------------------------

class CandidateProfile(BaseModel):
    candidate_name:         Optional[str]
    email:                  Optional[str]
    phone:                  Optional[str]
    total_experience_years: Optional[float]
    skills:                 List[str] = []
    companies:              List[str] = []
    current_or_last_title:  Optional[str]


# ---------------------------------------------------------------------------
# Evaluator provenance (audit & reproducibility)
# ---------------------------------------------------------------------------

class EvaluatorProvenance(BaseModel):
    """Audit record of which engine, model, and parameters produced this evaluation."""
    evaluator_engine: str   # "deterministic_v1" | "ollama_qwen3_4b"
    model_name:       Optional[str]
    model_version:    Optional[str]
    prompt_version:   str
    temperature:      float
    seed:             int


# ---------------------------------------------------------------------------
# Recruiter override
# ---------------------------------------------------------------------------

class RecruiterOverrideRequest(BaseModel):
    """Body for POST /api/jds/{jd_id}/resumes/{resume_id}/override."""
    override_tier:  MatchTier = Field(description="Recruiter's corrected match tier.")
    override_score: Optional[int] = Field(
        None, ge=0, le=100,
        description="Recruiter's corrected score (0-100). Optional.",
    )
    evaluation_id: str
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]
    overridden_by: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class RecruiterOverrideResponse(BaseModel):
    evaluation_id:           str
    candidate_resume_id:    str
    job_description_id:     str
    recruiter_override_tier: MatchTier
    recruiter_override_score: Optional[int]
    override_reason:         str
    overridden_by:           Optional[str]
    overridden_at:           datetime
    message:                 str


class ScreeningOverrideEvent(BaseModel):
    tier: MatchTier
    score: Optional[int] = None
    reason: str
    reviewer: Optional[str]
    created_at: datetime


class ScreeningRun(BaseModel):
    evaluation_id: str
    specification_version: int
    status: ScreeningStatus
    overall_score: Optional[int]
    match_tier: Optional[MatchTier]
    evaluator_version: Optional[str]
    spec_outdated: bool
    created_at: Optional[datetime]


class ScreeningCriterion(BaseModel):
    requirement_id: str
    text: str
    critical: bool = False


class ScreeningPolicyUpdate(BaseModel):
    spec_version_id: str
    critical_requirement_ids: List[str] = Field(default_factory=list)
    policy: Optional[JDEvaluationPolicy] = None


class ScreeningPolicyResponse(BaseModel):
    spec_version_id: str
    specification_version: int
    spec_finalized: bool = False
    policy_is_explicit: bool = False
    has_tenure_target: bool = False
    policy: JDEvaluationPolicy
    validation_warnings: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Full evaluation response
# ---------------------------------------------------------------------------

class CandidateEvaluationResponse(BaseModel):
    """Full deep-dive evaluation for a single candidate."""
    candidate_resume_id:   str
    job_description_id:    str
    spec_version_id:       Optional[str]
    specification_version: int
    spec_outdated:         bool = False
    evaluation_id:         Optional[str] = None
    spec_checksum:         Optional[str] = None
    runs:                  List[ScreeningRun] = Field(default_factory=list)
    override_history:      List[ScreeningOverrideEvent] = Field(default_factory=list)
    can_override:          bool = False
    has_resume_profile:    bool = False

    status:        ScreeningStatus
    review_reason: Optional[str] = None
    overall_score: Optional[int]
    match_tier:    Optional[MatchTier]

    # Evaluator provenance
    provenance: Optional[EvaluatorProvenance] = None

    # Quote integrity
    quote_verification_pass: Optional[bool] = None

    candidate_profile: Optional[CandidateProfile]

    must_haves_summary: Optional[RequirementSummary]
    preferred_summary:  Optional[RequirementSummary]
    score_breakdown:    Optional[ScoreBreakdown]

    detailed_evaluations:         List[RequirementEvaluation] = []
    validation_checkpoints:       List[ValidationCheckpoint]  = []
    timeline_observations:        List[str] = []   # Neutral notes (NOT penalties)
    review_signals:               List[ReviewSignal] = Field(default_factory=list)
    tailored_interview_questions: List[str] = []
    policy_snapshot:              Optional[JDEvaluationPolicy] = None
    category_scores:              Dict[str, CategoryScoreBreakdown] = Field(default_factory=dict)
    blind_evaluated:              bool = False

    # Recruiter override fields (None if no override applied)
    recruiter_override_tier:  Optional[MatchTier] = None
    recruiter_override_score: Optional[int]       = None
    override_reason:          Optional[str]       = None
    overridden_by:            Optional[str]       = None
    overridden_at:            Optional[datetime]  = None

    created_at:   Optional[datetime]
    completed_at: Optional[datetime]

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Leaderboard (compact list item for the ranking table)
# ---------------------------------------------------------------------------

class ScreeningLeaderboardItem(BaseModel):
    """Compact candidate entry for the recruiter leaderboard table."""
    rank:                   Optional[int]
    candidate_resume_id:    str
    evaluation_id:         Optional[str] = None
    has_override:          bool = False
    filename:               str
    candidate_name:         Optional[str]
    email:                  Optional[str]
    total_experience_years: Optional[float]
    overall_score:          Optional[int]
    match_tier:             Optional[MatchTier]
    must_haves_met:         int
    must_haves_partially_met: int
    must_haves_total:       int
    not_evidenced_count:    int
    validation_checkpoints_count: int
    status:                 ScreeningStatus
    review_reason:          Optional[str] = None
    parse_failed:           bool = False    # True if PARSE_FAILED status
    spec_outdated:          bool = False    # True if evaluated against an older spec
    # Show effective tier (recruiter override wins if present)
    effective_tier:         Optional[MatchTier] = None
    category_scores_summary: Dict[str, float] = Field(default_factory=dict)
    review_signals_count:   int = 0
    created_at:             Optional[datetime]

    model_config = ConfigDict(from_attributes=True)


class ScreeningLeaderboardResponse(BaseModel):
    job_description_id: str
    total_candidates:   int
    candidates:         List[ScreeningLeaderboardItem]
    spec_version_id:    Optional[str] = None
    specification_version: Optional[int] = None
    spec_finalized:     bool = False
    criteria:           List[ScreeningCriterion] = Field(default_factory=list)
    policy:             Optional[JDEvaluationPolicy] = None
    policy_status:      Optional[Literal["SUGGESTED", "APPROVED"]] = None


# ---------------------------------------------------------------------------
# Trigger screening request
# ---------------------------------------------------------------------------

class ScreeningTriggerRequest(BaseModel):
    """Body for POST /api/jds/{jd_id}/screen."""
    spec_version_id: Optional[str] = Field(
        None,
        description="Specific JobSpecificationVersion UUID. Defaults to latest finalized v2.",
    )
    candidate_resume_ids: Optional[List[str]] = Field(
        None,
        description="Subset of resume IDs to screen. If omitted, screens all uploaded candidates.",
    )
    profile_batch_id: Optional[UUID4] = Field(
        None, description="Reuse profiles for identical resume files submitted together across selected jobs.",
    )


class ScreeningTriggerResponse(BaseModel):
    queued_count:         int
    candidate_resume_ids: List[str]
    message:              str
