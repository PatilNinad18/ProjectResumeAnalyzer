// Screening API types and client functions
// Appended to the existing api.ts pattern — import these from "@/lib/api"

export const API_BASE_SCREENING = (process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type ScreeningStatus = "QUEUED" | "ANALYZING" | "COMPLETED" | "FAILED" | "PARSE_FAILED" | "NEEDS_REVIEW";
export type EvaluationStatus = "MET" | "PARTIALLY_MET" | "NOT_EVIDENCED";
export type MatchTier = "STRONG_MATCH" | "POTENTIAL_MATCH" | "NOT_A_FIT";
export type ImportanceLevel = "CRITICAL" | "MUST_HAVE" | "IMPORTANT" | "PREFERRED" | "OPTIONAL" | "NOT_IMPORTANT";
export type EvaluationCategoryKey =
  | "technical_skills"
  | "relevant_experience"
  | "domain_expertise"
  | "analytical_ability"
  | "communication"
  | "leadership"
  | "ai_proficiency"
  | "other_role_specific";

export interface CategoryWeightConfig {
  category: EvaluationCategoryKey;
  label: string;
  weight_percent: number;
  enabled: boolean;
  suggested_weight_percent?: number | null;
  rationale?: string | null;
}

export interface CriterionPolicyItem {
  requirement_id: string;
  text: string;
  category: EvaluationCategoryKey;
  importance: ImportanceLevel;
  weight_multiplier: number;
  effective_weight_percent?: number | null;
  critical: boolean;
}

export interface OptionalModulesConfig {
  communication_assessment: boolean;
  ai_proficiency_assessment: boolean;
  similarity_detection: boolean;
  anomaly_detection: boolean;
  nlp_semantic_matching: boolean;
  blind_screening_mode: "OFF" | "STANDARD" | "STRICT";
}

export interface JDEvaluationPolicy {
  policy_version: number;
  status: "SUGGESTED" | "APPROVED";
  categories: CategoryWeightConfig[];
  criteria: CriterionPolicyItem[];
  optional_modules: OptionalModulesConfig;
  approved_by?: string | null;
  approved_at?: string | null;
}

export interface ScreeningPolicyResponse {
  spec_version_id: string;
  specification_version: number;
  spec_finalized: boolean;
  policy_is_explicit?: boolean;
  has_tenure_target?: boolean;
  policy: JDEvaluationPolicy;
  validation_warnings: string[];
}

export interface CategoryScoreBreakdown {
  category: EvaluationCategoryKey;
  label: string;
  configured_weight_percent: number;
  normalized_weight_percent: number;
  subscore: number;
  points_available: number;
  points_earned: number;
  met_count: number;
  partial_count: number;
  not_evidenced_count: number;
}

export interface ReviewSignal {
  type: string;
  severity: "info" | "warning";
  message: string;
  details?: Record<string, unknown>;
}

export interface ResumeUploadItem {
  candidate_resume_id: string;
  filename: string;
  file_size_bytes: number | null;
  status: ScreeningStatus;
  message: string;
}

export interface BatchResumeUploadResponse {
  uploaded: ResumeUploadItem[];
  failed: Array<{ filename: string; error: string; existing_candidate_resume_id?: string }>;
  total_queued: number;
}

export interface RequirementEvaluation {
  requirement: string;
  category: "must_have" | "preferred";
  status: EvaluationStatus;
  score_weight: number;
  evidence_grade?: "FULL" | "PARTIAL" | "MENTION" | "NO_EVIDENCE" | null;
  points_earned?: number | null;
  points_available?: number | null;
  evidence_quote: string | null;
  evidence_quotes?: string[];
  critical?: boolean;
  eval_category?: EvaluationCategoryKey | null;
  importance?: ImportanceLevel | null;
  effective_weight_percent?: number | null;
  reasoning: string;
}

export interface ValidationCheckpoint {
  requirement: string;
  status: EvaluationStatus;
  interview_question: string;
}

export interface RequirementSummary {
  total: number;
  met: number;
  partially_met: number;
  not_evidenced: number;
}

export interface ScoreBreakdown {
  must_have_subscore: number;
  preferred_subscore: number;
  tenure_subscore: number;
  active_weight_total: number;
  must_have_base_weight: number;
  preferred_base_weight: number;
  tenure_base_weight: number;
  tenure_evidence?: string[];
  experience_points?: number | null;
  experience_years_required?: number | null;
  critical_to_verify?: string[];
  category_scores?: Record<string, CategoryScoreBreakdown>;
}

export interface CandidateProfile {
  candidate_name: string | null;
  email: string | null;
  phone: string | null;
  total_experience_years: number | null;
  skills: string[];
  companies: string[];
  current_or_last_title: string | null;
}

export interface EvaluatorProvenance {
  evaluator_engine: string;
  model_name: string | null;
  model_version: string | null;
  prompt_version: string;
  temperature: number;
  seed: number;
}

export interface CandidateEvaluationDetail {
  candidate_resume_id: string;
  evaluation_id: string | null;
  job_description_id: string;
  spec_version_id: string | null;
  specification_version: number;
  spec_outdated?: boolean;
  spec_checksum?: string | null;
  can_override: boolean;
  has_resume_profile?: boolean;
  runs: ScreeningRun[];
  override_history: ScreeningOverrideEvent[];
  status: ScreeningStatus;
  review_reason: string | null;
  overall_score: number | null;
  match_tier: MatchTier | null;
  effective_tier?: MatchTier | null;
  provenance?: EvaluatorProvenance | null;
  quote_verification_pass?: boolean | null;
  candidate_profile: CandidateProfile | null;
  must_haves_summary: RequirementSummary | null;
  preferred_summary: RequirementSummary | null;
  score_breakdown: ScoreBreakdown | null;
  detailed_evaluations: RequirementEvaluation[];
  validation_checkpoints: ValidationCheckpoint[];
  timeline_observations?: string[];
  review_signals?: ReviewSignal[];
  tailored_interview_questions: string[];
  policy_snapshot?: JDEvaluationPolicy | null;
  category_scores?: Record<string, CategoryScoreBreakdown>;
  blind_evaluated?: boolean;
  recruiter_override_tier?: MatchTier | null;
  recruiter_override_score?: number | null;
  override_reason?: string | null;
  overridden_by?: string | null;
  overridden_at?: string | null;
  created_at: string | null;
  completed_at: string | null;
}

export interface ScreeningLeaderboardItem {
  rank: number | null;
  evaluation_id: string | null;
  has_override: boolean;
  candidate_resume_id: string;
  filename: string;
  candidate_name: string | null;
  email: string | null;
  total_experience_years: number | null;
  overall_score: number | null;
  match_tier: MatchTier | null;
  effective_tier?: MatchTier | null;
  must_haves_met: number;
  must_haves_partially_met: number;
  must_haves_total: number;
  not_evidenced_count: number;
  validation_checkpoints_count: number;
  status: ScreeningStatus;
  review_reason: string | null;
  spec_outdated: boolean;
  category_scores_summary?: Record<string, number>;
  review_signals_count?: number;
  created_at: string | null;
}

export interface ScreeningLeaderboardResponse {
  job_description_id: string;
  total_candidates: number;
  candidates: ScreeningLeaderboardItem[];
  spec_version_id: string | null;
  specification_version: number | null;
  spec_finalized: boolean;
  criteria: ScreeningCriterion[];
  policy?: JDEvaluationPolicy | null;
  policy_status?: "SUGGESTED" | "APPROVED" | null;
}

export interface ScreeningCriterion {
  requirement_id: string;
  text: string;
  critical: boolean;
}

export interface ScreeningRun {
  evaluation_id: string;
  specification_version: number;
  status: ScreeningStatus;
  overall_score: number | null;
  match_tier: MatchTier | null;
  evaluator_version: string | null;
  spec_outdated: boolean;
  created_at: string | null;
}

export interface ScreeningOverrideEvent {
  tier: MatchTier;
  score: number | null;
  reason: string;
  reviewer: string | null;
  created_at: string;
}

export interface ScreeningOverrideRequest {
  evaluation_id: string;
  override_tier: MatchTier;
  override_score: number | null;
  reason: string;
  overridden_by: string;
}

export const MATCH_TIER_LABELS: Record<MatchTier, string> = {
  STRONG_MATCH: "Strong match",
  POTENTIAL_MATCH: "Potential match",
  NOT_A_FIT: "Limited evidence",
};

export interface ScreeningTriggerResponse {
  queued_count: number;
  candidate_resume_ids: string[];
  message: string;
}

// ---------------------------------------------------------------------------
// API client functions
// ---------------------------------------------------------------------------

export async function uploadCandidateResumes(
  jdId: string,
  files: File[]
): Promise<BatchResumeUploadResponse> {
  const form = new FormData();
  for (const f of files) form.append("files", f);
  const res = await fetch(`${API_BASE_SCREENING}/api/jds/${jdId}/resumes`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Upload failed (${res.status})`);
  }
  return res.json();
}

export async function triggerScreening(
  jdId: string,
  specVersionId?: string,
  candidateResumeIds?: string[],
  profileBatchId?: string,
): Promise<ScreeningTriggerResponse> {
  const res = await fetch(`${API_BASE_SCREENING}/api/jds/${jdId}/resumes/screen`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      spec_version_id: specVersionId ?? null,
      candidate_resume_ids: candidateResumeIds ?? null,
      profile_batch_id: profileBatchId ?? null,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Screen trigger failed (${res.status})`);
  }
  return res.json();
}

export function resumeProfileDownloadUrl(jdId: string, resumeId: string, format: "json" | "md", blind = false): string {
  const qs = blind ? "?blind=true" : "";
  return `${API_BASE_SCREENING}/api/jds/${encodeURIComponent(jdId)}/resumes/${encodeURIComponent(resumeId)}/profile/${format}${qs}`;
}

export async function fetchScreeningLeaderboard(
  jdId: string,
  blind = false,
): Promise<ScreeningLeaderboardResponse> {
  const qs = blind ? "?blind=true" : "";
  const res = await fetch(`${API_BASE_SCREENING}/api/jds/${jdId}/resumes${qs}`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Fetch leaderboard failed (${res.status})`);
  }
  return res.json();
}

export async function fetchCandidateDetail(
  jdId: string,
  resumeId: string,
  evaluationId?: string,
  blind = false,
): Promise<CandidateEvaluationDetail> {
  const params = new URLSearchParams();
  if (evaluationId) params.set("evaluation_id", evaluationId);
  if (blind) params.set("blind", "true");
  const query = params.toString();
  const res = await fetch(`${API_BASE_SCREENING}/api/jds/${jdId}/resumes/${resumeId}${query ? `?${query}` : ""}`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Fetch candidate detail failed (${res.status})`);
  }
  return res.json();
}

export async function fetchScreeningPolicy(jdId: string): Promise<ScreeningPolicyResponse> {
  const res = await fetch(`${API_BASE_SCREENING}/api/jds/${jdId}/resumes/policy`);
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "Could not load evaluation policy.");
  }
  return res.json();
}

export async function suggestScreeningPolicy(jdId: string, activateDraft = false): Promise<ScreeningPolicyResponse> {
  const qs = activateDraft ? "?activate_draft=true" : "";
  const res = await fetch(`${API_BASE_SCREENING}/api/jds/${jdId}/resumes/policy/suggest${qs}`, {
    method: "POST",
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "Could not suggest evaluation policy.");
  }
  return res.json();
}

export async function saveScreeningOverride(jdId: string, resumeId: string, body: ScreeningOverrideRequest): Promise<void> {
  const res = await fetch(`${API_BASE_SCREENING}/api/jds/${jdId}/resumes/${resumeId}/override`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "Check the reviewer name, score, and reason.");
  }
}

export async function updateScreeningPolicy(
  jdId: string,
  specId: string,
  criticalIds: string[],
  policy?: JDEvaluationPolicy,
): Promise<void> {
  const res = await fetch(`${API_BASE_SCREENING}/api/jds/${jdId}/resumes/policy`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      spec_version_id: specId,
      critical_requirement_ids: criticalIds,
      ...(policy ? { policy } : {}),
    }),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "Could not save the screening policy.");
  }
}

export async function deleteCandidateResume(
  jdId: string,
  resumeId: string
): Promise<void> {
  const res = await fetch(`${API_BASE_SCREENING}/api/jds/${jdId}/resumes/${resumeId}`, {
    method: "DELETE",
  });
  if (!res.ok && res.status !== 204) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Delete failed (${res.status})`);
  }
}
