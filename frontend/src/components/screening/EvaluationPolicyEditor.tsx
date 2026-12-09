import { useMemo, useState } from "react";
import styles from "./EvaluationPolicyEditor.module.css";
import type {
  CategoryWeightConfig,
  CriterionPolicyItem,
  EvaluationCategoryKey,
  ImportanceLevel,
  JDEvaluationPolicy,
} from "@/lib/screening_api";

interface EvaluationPolicyEditorProps {
  policy: JDEvaluationPolicy;
  policyIsExplicit?: boolean;
  hasTenureTarget?: boolean;
  onApprovePolicy: (policy: JDEvaluationPolicy) => Promise<void>;
  onSuggestPolicy: () => Promise<void>;
}

const IMPORTANCE_MULTIPLIERS: Record<ImportanceLevel, number> = {
  CRITICAL: 2.0,
  MUST_HAVE: 1.5,
  IMPORTANT: 1.2,
  PREFERRED: 0.8,
  OPTIONAL: 0.4,
  NOT_IMPORTANT: 0.0,
};

const IMPORTANCE_LABELS: Record<ImportanceLevel, string> = {
  CRITICAL: "Critical (2.0x + Tier Cap)",
  MUST_HAVE: "Must-Have (1.5x)",
  IMPORTANT: "Important (1.2x)",
  PREFERRED: "Preferred (0.8x)",
  OPTIONAL: "Optional (0.4x)",
  NOT_IMPORTANT: "Not Important (0.0x)",
};

const CATEGORY_OPTIONS: Array<{ key: EvaluationCategoryKey; label: string }> = [
  { key: "technical_skills", label: "Technical Skills" },
  { key: "relevant_experience", label: "Relevant Experience" },
  { key: "domain_expertise", label: "Domain Expertise" },
  { key: "analytical_ability", label: "Analytical Ability" },
  { key: "communication", label: "Communication" },
  { key: "leadership", label: "Leadership" },
  { key: "ai_proficiency", label: "AI Proficiency" },
  { key: "other_role_specific", label: "Other Role-Specific" },
];

function computeLiveEffectiveWeights(
  categories: CategoryWeightConfig[],
  criteria: CriterionPolicyItem[],
  commOpt: boolean,
  aiOpt: boolean,
  hasTenureTarget: boolean,
): Map<string, number> {
  const catMultSum = new Map<EvaluationCategoryKey, number>();
  for (const item of criteria) {
    const mult = IMPORTANCE_MULTIPLIERS[item.importance] ?? 1.0;
    if (mult > 0) {
      catMultSum.set(item.category, (catMultSum.get(item.category) ?? 0) + mult);
    }
  }
  const activeCatWeights = new Map<EvaluationCategoryKey, number>();
  let activeTotal = 0;
  for (const c of categories) {
    if (!c.enabled || c.weight_percent <= 0) continue;
    const hasCrit = (catMultSum.get(c.category) ?? 0) > 0;
    const isExp = c.category === "relevant_experience" && hasTenureTarget;
    const isMod = (c.category === "communication" && commOpt) || (c.category === "ai_proficiency" && aiOpt);
    if (hasCrit || isExp || isMod) {
      activeCatWeights.set(c.category, c.weight_percent);
      activeTotal += c.weight_percent;
    }
  }
  const effMap = new Map<string, number>();
  for (const item of criteria) {
    const mult = IMPORTANCE_MULTIPLIERS[item.importance] ?? 0;
    const catW = activeCatWeights.get(item.category) ?? 0;
    let denom = catMultSum.get(item.category) ?? 0;
    if (item.category === "relevant_experience" && hasTenureTarget) {
      denom += 1.5;
    }
    if (mult > 0 && catW > 0 && denom > 0 && activeTotal > 0) {
      effMap.set(item.requirement_id, Math.round((catW / activeTotal) * (mult / denom) * 10000) / 100);
    } else {
      effMap.set(item.requirement_id, 0);
    }
  }
  return effMap;
}

export default function EvaluationPolicyEditor({
  policy,
  policyIsExplicit = true,
  hasTenureTarget = true,
  onApprovePolicy,
  onSuggestPolicy,
}: EvaluationPolicyEditorProps) {
  const [draft, setDraft] = useState<JDEvaluationPolicy>(() => structuredClone(policy));
  const [saving, setSaving] = useState(false);
  const [suggesting, setSuggesting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const enabledSum = useMemo(
    () => draft.categories.filter((c) => c.enabled).reduce((acc, c) => acc + c.weight_percent, 0),
    [draft.categories],
  );

  const effectiveMap = useMemo(
    () =>
      computeLiveEffectiveWeights(
        draft.categories,
        draft.criteria,
        draft.optional_modules.communication_assessment,
        draft.optional_modules.ai_proficiency_assessment,
        hasTenureTarget,
      ),
    [draft.categories, draft.criteria, draft.optional_modules, hasTenureTarget],
  );

  function normalizeTo100() {
    const active = draft.categories.filter((c) => c.enabled && c.weight_percent > 0);
    const total = active.reduce((s, c) => s + c.weight_percent, 0);
    if (total <= 0) return;
    let remaining = 100;
    const next = draft.categories.map((c, idx) => {
      if (!c.enabled || c.weight_percent <= 0) return { ...c, weight_percent: 0 };
      const isLast = idx === draft.categories.findLastIndex((x) => x.enabled && x.weight_percent > 0);
      const val = isLast ? Math.max(0, remaining) : Math.round((c.weight_percent / total) * 100);
      remaining -= val;
      return { ...c, weight_percent: val };
    });
    setDraft((prev) => ({ ...prev, categories: next }));
  }

  async function handleApprove() {
    setSaving(true);
    setError(null);
    try {
      const payload: JDEvaluationPolicy = {
        ...draft,
        criteria: draft.criteria.map((c) => ({
          ...c,
          weight_multiplier: IMPORTANCE_MULTIPLIERS[c.importance],
          critical: c.importance === "CRITICAL",
          effective_weight_percent: effectiveMap.get(c.requirement_id) ?? 0,
        })),
      };
      await onApprovePolicy(payload);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Could not save evaluation policy.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <details className={styles.policyDetails} open={policy.status === "SUGGESTED"}>
      <summary className={styles.policySummary}>
        <span>JD Evaluation Weights &amp; Behavioural Safeguards Policy (v{policy.policy_version})</span>
        <span className={`${styles.statusBadge} ${policy.status === "APPROVED" ? styles.statusApproved : styles.statusSuggested}`}>
          {policy.status === "APPROVED"
            ? "✓ Approved & Active"
            : policyIsExplicit
            ? "Suggested — Approval Required"
            : "Agent Suggestion Ready (Default 70/20/10 Active)"}
        </span>
      </summary>

      <div className={styles.policyBody}>
        <p className={styles.hint}>
          Configure competency weights and requirement importance for this JD. Saving creates a new immutable specification revision and preserves historical candidate evaluations.
        </p>

        {/* Category Weights */}
        <div>
          <div className={styles.sectionHeader}>
            <span className={styles.sectionTitle}>Category Weights</span>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <span className={`${styles.sumBadge} ${Math.abs(enabledSum - 100) < 0.5 ? styles.sumOk : styles.sumWarn}`}>
                Sum: {enabledSum.toFixed(0)}%
              </span>
              {Math.abs(enabledSum - 100) >= 0.5 && (
                <button type="button" className={styles.secondaryBtn} onClick={normalizeTo100}>
                  Normalize to 100%
                </button>
              )}
            </div>
          </div>
          <div className={styles.categoryGrid}>
            {draft.categories.map((cat, idx) => (
              <div key={cat.category} className={styles.categoryCard}>
                <div className={styles.categoryTop}>
                  <label>
                    <input
                      type="checkbox"
                      checked={cat.enabled}
                      disabled={saving}
                      onChange={(e) => {
                        const checked = e.currentTarget.checked;
                        setDraft((prev) => ({
                          ...prev,
                          categories: prev.categories.map((c, i) =>
                            i === idx ? { ...c, enabled: checked, weight_percent: checked ? (c.weight_percent || 10) : 0 } : c,
                          ),
                        }));
                      }}
                    />{" "}
                    {cat.label}
                  </label>
                  <span>{cat.enabled ? `${cat.weight_percent}%` : "Off"}</span>
                </div>
                <div className={styles.categoryControls}>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    step={1}
                    className={styles.weightSlider}
                    disabled={!cat.enabled || saving}
                    value={cat.weight_percent}
                    onChange={(e) => {
                      const val = Number(e.currentTarget.value);
                      setDraft((prev) => ({
                        ...prev,
                        categories: prev.categories.map((c, i) => (i === idx ? { ...c, weight_percent: val } : c)),
                      }));
                    }}
                  />
                  <input
                    type="number"
                    min={0}
                    max={100}
                    className={styles.weightNum}
                    disabled={!cat.enabled || saving}
                    value={cat.weight_percent}
                    onChange={(e) => {
                      const val = Math.max(0, Math.min(100, Number(e.currentTarget.value) || 0));
                      setDraft((prev) => ({
                        ...prev,
                        categories: prev.categories.map((c, i) => (i === idx ? { ...c, weight_percent: val } : c)),
                      }));
                    }}
                  />
                </div>
                {cat.rationale && <span className={styles.rationale}>{cat.rationale}</span>}
              </div>
            ))}
          </div>
        </div>

        {/* Criteria Importance & Effective Contribution */}
        {draft.criteria.length > 0 && (
          <div>
            <div className={styles.sectionHeader}>
              <span className={styles.sectionTitle}>Requirement Importance &amp; Effective Contribution</span>
            </div>
            <table className={styles.criteriaTable}>
              <thead>
                <tr>
                  <th>Requirement</th>
                  <th>Category</th>
                  <th>Importance</th>
                  <th>Effective Contribution</th>
                </tr>
              </thead>
              <tbody>
                {draft.criteria.map((item, idx) => (
                  <tr key={item.requirement_id}>
                    <td>{item.text}</td>
                    <td>
                      <select
                        className={styles.selectInput}
                        disabled={saving}
                        value={item.category}
                        onChange={(e) => {
                          const cat = e.currentTarget.value as EvaluationCategoryKey;
                          setDraft((prev) => ({
                            ...prev,
                            criteria: prev.criteria.map((c, i) => (i === idx ? { ...c, category: cat } : c)),
                          }));
                        }}
                      >
                        {CATEGORY_OPTIONS.map((opt) => (
                          <option key={opt.key} value={opt.key}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <select
                        className={styles.selectInput}
                        disabled={saving}
                        value={item.importance}
                        onChange={(e) => {
                          const imp = e.currentTarget.value as ImportanceLevel;
                          setDraft((prev) => ({
                            ...prev,
                            criteria: prev.criteria.map((c, i) =>
                              i === idx
                                ? { ...c, importance: imp, weight_multiplier: IMPORTANCE_MULTIPLIERS[imp], critical: imp === "CRITICAL" }
                                : c,
                            ),
                          }));
                        }}
                      >
                        {(Object.keys(IMPORTANCE_LABELS) as ImportanceLevel[]).map((k) => (
                          <option key={k} value={k}>
                            {IMPORTANCE_LABELS[k]}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className={styles.effectivePct}>
                      {(effectiveMap.get(item.requirement_id) ?? 0).toFixed(1)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Optional Modules & Blind Screening */}
        <div className={styles.modulesRow}>
          <label>
            <input
              type="checkbox"
              checked={draft.optional_modules.communication_assessment}
              onChange={(e) => {
                const checked = e.currentTarget.checked;
                setDraft((prev) => ({
                  ...prev,
                  optional_modules: { ...prev.optional_modules, communication_assessment: checked },
                }));
              }}
            />{" "}
            Communication Assessment
          </label>
          <label>
            <input
              type="checkbox"
              checked={draft.optional_modules.ai_proficiency_assessment}
              onChange={(e) => {
                const checked = e.currentTarget.checked;
                setDraft((prev) => ({
                  ...prev,
                  optional_modules: { ...prev.optional_modules, ai_proficiency_assessment: checked },
                }));
              }}
            />{" "}
            AI Proficiency
          </label>
          <label>
            <input
              type="checkbox"
              checked={draft.optional_modules.nlp_semantic_matching}
              onChange={(e) => {
                const checked = e.currentTarget.checked;
                setDraft((prev) => ({
                  ...prev,
                  optional_modules: { ...prev.optional_modules, nlp_semantic_matching: checked },
                }));
              }}
            />{" "}
            NLP/EKG Skill Normalization
          </label>
          <label>
            <input
              type="checkbox"
              checked={draft.optional_modules.similarity_detection}
              onChange={(e) => {
                const checked = e.currentTarget.checked;
                setDraft((prev) => ({
                  ...prev,
                  optional_modules: { ...prev.optional_modules, similarity_detection: checked },
                }));
              }}
            />{" "}
            Same-JD Similarity Check (Review Signal)
          </label>
          <label>
            <input
              type="checkbox"
              checked={draft.optional_modules.anomaly_detection}
              onChange={(e) => {
                const checked = e.currentTarget.checked;
                setDraft((prev) => ({
                  ...prev,
                  optional_modules: { ...prev.optional_modules, anomaly_detection: checked },
                }));
              }}
            />{" "}
            Date &amp; Claim Anomaly Check (Review Signal)
          </label>
          <label>
            Blind Evaluation:{" "}
            <select
              className={styles.selectInput}
              value={draft.optional_modules.blind_screening_mode}
              onChange={(e) => {
                const mode = e.currentTarget.value as "OFF" | "STANDARD" | "STRICT";
                setDraft((prev) => ({
                  ...prev,
                  optional_modules: { ...prev.optional_modules, blind_screening_mode: mode },
                }));
              }}
            >
              <option value="OFF">Off</option>
              <option value="STANDARD">Standard (Name, Email, Phone, Links)</option>
              <option value="STRICT">Strict (+ Institutions &amp; Grad Years)</option>
            </select>
          </label>
        </div>

        {error && <p className={styles.errorText} role="alert">{error}</p>}

        <div className={styles.actionsRow}>
          <button
            type="button"
            className={styles.primaryBtn}
            disabled={saving || enabledSum <= 0}
            onClick={() => void handleApprove()}
          >
            {saving ? "Approving Policy…" : policy.status === "APPROVED" ? "Save & Update Policy" : "Approve & Activate Policy"}
          </button>
          <button
            type="button"
            className={styles.secondaryBtn}
            disabled={saving || suggesting}
            onClick={async () => {
              setSuggesting(true);
              try {
                await onSuggestPolicy();
              } finally {
                setSuggesting(false);
              }
            }}
          >
            {suggesting ? "Suggesting…" : "Reset to Agent Suggestion"}
          </button>
        </div>
      </div>
    </details>
  );
}
