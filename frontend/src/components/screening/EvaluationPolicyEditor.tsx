import { useEffect, useState } from "react";
import { approveEvaluationPolicy, fetchEvaluationPolicy, type EvaluationPolicy, type Importance, type PolicyResponse } from "@/lib/screening_api";
import styles from "./EvaluationPolicyEditor.module.css";

const importanceWeights: Record<Importance, number> = {
  CRITICAL: 2, MUST_HAVE: 1.5, IMPORTANT: 1.2, PREFERRED: 0.8, OPTIONAL: 0.4, NOT_IMPORTANT: 0,
};
const moduleLabels = {
  communication: "Communication evidence",
  ai_proficiency: "AI proficiency evidence",
  similarity: "Same-JD content overlap alerts",
  anomalies: "Timeline and claim alerts",
  accept_ekg_equivalents: "Accept documented technology equivalents",
};
const number = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });

export default function EvaluationPolicyEditor({ jdId, specId, onSaved }: {
  jdId: string; specId: string; onSaved: () => void;
}) {
  const [response, setResponse] = useState<PolicyResponse | null>(null);
  const [reviewer, setReviewer] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void fetchEvaluationPolicy(jdId, controller.signal).then(data => {
      if (!controller.signal.aborted) setResponse(data);
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "Could not load policy.");
    });
    return () => controller.abort();
  }, [jdId, specId]);
  const policy = response?.policy;
  if (!policy || !response) return <p role={error ? "alert" : "status"}>{error ?? "Loading evaluation policy…"}</p>;

  const setPolicy = (value: EvaluationPolicy) => setResponse({ ...response, policy: value });
  const enabled = policy.categories.filter(row => row.enabled);
  const total = enabled.reduce((sum, row) => sum + row.weight_percent, 0);
  const active = enabled.filter(row => row.weight_percent > 0 && policy.criteria.some(item =>
    item.category === row.category && importanceWeights[item.importance] > 0
    && (item.category !== "communication" || policy.optional_modules.communication)
    && (item.category !== "ai_proficiency" || policy.optional_modules.ai_proficiency)));
  const activeWeight = active.reduce((sum, row) => sum + row.weight_percent, 0);

  function normalize() {
    if (!policy || !total) return;
    const categories = policy.categories.map(row => ({ ...row, weight_percent: row.enabled ? Math.round(row.weight_percent / total * 10000) / 100 : row.weight_percent }));
    const largest = categories.filter(row => row.enabled).sort((a, b) => b.weight_percent - a.weight_percent)[0];
    largest.weight_percent = Math.round((largest.weight_percent + 100 - categories.filter(row => row.enabled)
      .reduce((sum, row) => sum + row.weight_percent, 0)) * 100) / 100;
    setPolicy({ ...policy, categories });
  }

  return (
    <details className={styles.editor} open={!response.legacy && policy.status === "SUGGESTED" ? true : undefined}>
      <summary>Evaluation policy · {response.legacy ? "Legacy weights" : policy.status === "APPROVED" ? "Approved" : "Approval required"}</summary>
      <form className={styles.form} onSubmit={async event => {
        event.preventDefault();
        setSaving(true);
        setError(null);
        try {
          const saved = await approveEvaluationPolicy(jdId, response.spec_version_id, policy, reviewer);
          setResponse(saved);
          onSaved();
        } catch (cause) {
          setError(cause instanceof Error ? cause.message : "Could not approve policy.");
        } finally {
          setSaving(false);
        }
      }}>
        <fieldset disabled={saving} className={styles.fieldset}>
          <legend>Category weights</legend>
          <p className={styles.note}>{response.legacy
            ? "This job uses legacy weights until a recruiter activates a policy."
            : "Approval publishes a new version. Earlier evaluations remain available in run history."}</p>
          <div className={styles.categories}>
            {policy.categories.map((row, index) => (
              <div className={styles.category} key={row.category}>
                <label>
                  <input type="checkbox" checked={row.enabled} onChange={event => setPolicy({ ...policy,
                    categories: policy.categories.map((item, i) => i === index ? { ...item, enabled: event.target.checked } : item) })} />
                  {row.label}
                </label>
                <input type="number" min={0} max={100} step="any" aria-label={`${row.label} weight percent`} disabled={!row.enabled}
                  value={row.weight_percent} onChange={event => setPolicy({ ...policy, categories: policy.categories.map((item, i) =>
                    i === index ? { ...item, weight_percent: Number(event.target.value) } : item) })} />
                <small>Suggested {number.format(row.suggested_weight_percent)}%</small>
                <input className={styles.slider} type="range" min={0} max={100} step={0.01} aria-label={`Adjust ${row.label.toLowerCase()} weight`}
                  disabled={!row.enabled} value={row.weight_percent} onChange={event => setPolicy({ ...policy, categories: policy.categories.map((item, i) =>
                    i === index ? { ...item, weight_percent: Number(event.target.value) } : item) })} />
              </div>
            ))}
          </div>
          <div className={styles.actions}>
            <span>Enabled total {number.format(total)}%</span>
            <button type="button" className="btn-secondary" disabled={total <= 0} onClick={normalize}>Normalize to 100%</button>
          </div>
        </fieldset>
        <fieldset disabled={saving} className={styles.fieldset}>
          <legend>Optional modules</legend>
          <div className={styles.modules}>
            {(Object.keys(moduleLabels) as Array<keyof typeof moduleLabels>).map(key => (
              <label key={key}><input type="checkbox" checked={policy.optional_modules[key]} onChange={event =>
                setPolicy({ ...policy, optional_modules: { ...policy.optional_modules, [key]: event.target.checked } })} />{moduleLabels[key]}</label>
            ))}
          </div>
        </fieldset>
        <fieldset disabled={saving} className={styles.fieldset}>
          <legend>Requirement importance</legend>
          <ul className={styles.criteria}>
            {policy.criteria.map((item, index) => {
              const category = active.find(row => row.category === item.category);
              const denominator = policy.criteria.filter(row => row.category === item.category)
                .reduce((sum, row) => sum + importanceWeights[row.importance], 0);
              const available = category && denominator ? 100 * category.weight_percent / activeWeight * importanceWeights[item.importance] / denominator : 0;
              const change = (values: Partial<typeof item>) => setPolicy({ ...policy,
                criteria: policy.criteria.map((row, i) => i === index ? { ...row, ...values } : row) });
              return <li key={item.requirement_id} className={styles.criterion}>
                <strong>{item.text}</strong>
                <label>Category <select value={item.category} onChange={event => change({ category: event.target.value })}>
                  {policy.categories.map(row => <option key={row.category} value={row.category}>{row.label}</option>)}
                </select></label>
                <label>Importance <select value={item.importance} onChange={event => change({ importance: event.target.value as Importance })}>
                  {(Object.keys(importanceWeights) as Importance[]).map(value =>
                    <option key={value} value={value}>{value.toLowerCase().replaceAll("_", " ")}</option>)}
                </select></label>
                <span>{number.format(available)} points available</span>
              </li>;
            })}
          </ul>
          {!activeWeight && <p role="status">This policy has no active scoring criteria.</p>}
        </fieldset>
        {error && <p role="alert">{error}</p>}
        <div className={styles.actions}>
          <label>Approving recruiter <input value={reviewer} onChange={event => setReviewer(event.target.value)} required maxLength={255} /></label>
          <button type="submit" className="btn-primary" disabled={saving || !reviewer.trim() || Math.abs(total - 100) > 1e-6}>
            {saving ? "Approving…" : "Approve and activate"}
          </button>
        </div>
      </form>
    </details>
  );
}
