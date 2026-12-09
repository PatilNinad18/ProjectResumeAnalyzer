import { useState } from "react";
import styles from "./CandidateLeaderboard.module.css";
import type { ScreeningLeaderboardItem, MatchTier, ScreeningStatus } from "@/lib/screening_api";
import type { SortKey, TierFilter } from "@/hooks/useCandidateScreening";

interface CandidateLeaderboardProps {
  candidates: ScreeningLeaderboardItem[];
  totalCandidates: number;
  sortKey: SortKey;
  tierFilter: TierFilter;
  blindMode?: boolean;
  onToggleBlindMode?: (blind: boolean) => void;
  onSortChange: (key: string) => void;
  onTierFilterChange: (filter: string) => void;
  onSelectCandidate: (resumeId: string) => void;
  onDeleteCandidate: (resumeId: string) => void;
}

const TIER_META: Record<MatchTier, { label: string; color: string; icon: string }> = {
  STRONG_MATCH:    { label: "Strong Match",    color: styles.tierStrong,    icon: "🟢" },
  POTENTIAL_MATCH: { label: "Potential Match", color: styles.tierPotential, icon: "🟡" },
  NOT_A_FIT:       { label: "Limited evidence", color: styles.tierNotFit,    icon: "🔴" },
};

function ScoreRing({ score }: { score: number | null }) {
  if (score === null) return <span className={styles.scoreEmpty}>—</span>;
  const color = score >= 75 ? "#16a34a" : score >= 50 ? "#d97706" : "#dc2626";
  const r = 18;
  const circ = 2 * Math.PI * r;
  const dash = (score / 100) * circ;
  return (
    <div className={styles.scoreRing} title={`${score}%`}>
      <svg width="44" height="44" viewBox="0 0 44 44">
        <circle cx="22" cy="22" r={r} fill="none" stroke="#e5e7eb" strokeWidth="4" />
        <circle
          cx="22" cy="22" r={r}
          fill="none"
          stroke={color}
          strokeWidth="4"
          strokeDasharray={`${dash} ${circ}`}
          strokeLinecap="round"
          transform="rotate(-90 22 22)"
        />
      </svg>
      <span className={styles.scoreLabel} style={{ color }}>{score}%</span>
    </div>
  );
}

function StatusPill({ status }: { status: ScreeningStatus }) {
  if (status === "COMPLETED") return null;
  const map = {
    QUEUED: { label: "Queued", cls: styles.pillQueued },
    ANALYZING: { label: "Analyzing", cls: styles.pillAnalyzing },
    FAILED: { label: "Failed", cls: styles.pillFailed },
    PARSE_FAILED: { label: "Unreadable resume", cls: styles.pillReview },
    NEEDS_REVIEW: { label: "Needs review", cls: styles.pillReview },
  };
  return (
    <span className={`${styles.statusPill} ${map[status].cls}`}>
      {map[status].label}
    </span>
  );
}

export default function CandidateLeaderboard({
  candidates, totalCandidates, sortKey, tierFilter,
  blindMode: controlledBlind, onToggleBlindMode,
  onSortChange, onTierFilterChange, onSelectCandidate, onDeleteCandidate,
}: CandidateLeaderboardProps) {
  const [localBlind, setLocalBlind] = useState(false);
  const blindMode = controlledBlind ?? localBlind;
  const toggleBlind = () => {
    const next = !blindMode;
    if (onToggleBlindMode) onToggleBlindMode(next);
    else setLocalBlind(next);
  };
  return (
    <div className={styles.leaderboardCard}>
      {/* Controls */}
      <div className={styles.controls}>
        <div className={styles.controlsLeft}>
          <span className={styles.resultCount}>{candidates.length} of {totalCandidates}</span>
          <div className={styles.filterBtns}>
            {(["ALL", "STRONG_MATCH", "POTENTIAL_MATCH", "NOT_A_FIT", "REVIEW", "OUTDATED"] as TierFilter[]).map((f) => (
              <button
                key={f}
                className={`${styles.filterBtn} ${tierFilter === f ? styles.filterActive : ""}`}
                onClick={() => onTierFilterChange(f)}
              >
                {f === "ALL" ? "All" : f === "STRONG_MATCH" ? "🟢 Strong" : f === "POTENTIAL_MATCH" ? "🟡 Potential" : f === "REVIEW" ? "Needs review" : f === "OUTDATED" ? "Needs rerun" : "🔴 Limited evidence"}
              </button>
            ))}
          </div>
          <button
            type="button"
            className={`${styles.blindToggleBtn} ${blindMode ? styles.blindToggleActive : ""}`}
            onClick={toggleBlind}
            title="Toggle Blind Screening Mode to mask candidate names, emails, and filenames"
          >
            {blindMode ? "🙈 Blind Mode ON" : "👁️ Blind Mode OFF"}
          </button>
        </div>
        <div className={styles.sortRow}>
          <span className={styles.sortLabel}>Sort:</span>
          {(["rank", "score", "tier", "name", "experience"] as SortKey[]).map((k) => (
            <button
              key={k}
              className={`${styles.sortBtn} ${sortKey === k ? styles.sortActive : ""}`}
              onClick={() => onSortChange(k)}
            >
              {k.charAt(0).toUpperCase() + k.slice(1)}
            </button>
          ))}
        </div>
      </div>

      {/* Table */}
      {candidates.length === 0 ? (
        <div className={styles.noResults}>No candidates match the current filter.</div>
      ) : (
        <div className={styles.tableWrapper}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>#</th>
                <th>Candidate</th>
                <th>Score</th>
                <th>Tier</th>
                <th>Must-Haves</th>
                <th>Experience</th>
                <th>To verify</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((c) => {
                const effectiveTier = c.effective_tier ?? c.match_tier;
                const tier = effectiveTier ? TIER_META[effectiveTier] : null;
                const canOpen = c.evaluation_id !== null || c.status === "NEEDS_REVIEW" || c.status === "PARSE_FAILED";
                const name = blindMode ? `Candidate ${c.candidate_resume_id.slice(0, 8)}` : c.candidate_name;
                return (
                  <tr
                    key={c.candidate_resume_id}
                    className={styles.tableRow}
                    onClick={() => canOpen && onSelectCandidate(c.candidate_resume_id)}
                    title={c.review_reason ?? (canOpen ? "Click to view details" : undefined)}
                  >
                    <td className={styles.rank}>{c.rank != null ? `#${c.rank}` : "—"}</td>
                    <td className={styles.candidateCell}>
                      <div className={styles.candidateName}>
                        {canOpen ? (
                          <button type="button" className={styles.candidateDetails} onClick={(e) => {
                            e.stopPropagation();
                            onSelectCandidate(c.candidate_resume_id);
                          }}>
                            {name ?? "Candidate details"}
                          </button>
                        ) : name ?? <em className={styles.unknown}>Unknown</em>}
                      </div>
                      <div className={styles.candidateMeta}>
                        {blindMode ? (
                          <span className={styles.blindSub}>[Identity Masked for Fairness]</span>
                        ) : (
                          <>
                            {c.email && <span>{c.email}</span>}
                            <span className={styles.filename}>{c.filename}</span>
                          </>
                        )}
                      </div>
                      <StatusPill status={c.status} />
                      {c.spec_outdated && <span className={`${styles.statusPill} ${styles.pillReview}`}>Needs rerun</span>}
                      {c.has_override && <span className={`${styles.statusPill} ${styles.pillReview}`}>Recruiter override</span>}
                    </td>
                    <td><ScoreRing score={c.overall_score} /></td>
                    <td>
                      {tier ? (
                        <span className={`${styles.tierBadge} ${tier.color}`}>
                          {tier.icon} {tier.label}
                        </span>
                      ) : <span className={styles.scoreEmpty}>—</span>}
                    </td>
                    <td>
                      {c.rank != null ? <div className={styles.mustHaveBar}>
                        <span className={styles.mustHaveCount}>
                          {c.must_haves_met}/{c.must_haves_total} met
                        </span>
                        <div className={styles.barTrack}>
                          <div
                            className={styles.barFill}
                            style={{
                              width: c.must_haves_total > 0
                                ? `${(c.must_haves_met / c.must_haves_total) * 100}%`
                                : "0%",
                              background: c.must_haves_met === c.must_haves_total ? "#16a34a" : "#d97706",
                            }}
                          />
                        </div>
                      </div> : "—"}
                      {c.category_scores_summary && Object.keys(c.category_scores_summary).length > 0 && (
                        <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                          {Object.entries(c.category_scores_summary).slice(0, 3).map(([cat, pct]) => (
                            <span key={cat} style={{ fontSize: "0.68rem", color: "#4b5563", background: "#f3f4f6", padding: "1px 6px", borderRadius: 4 }}>
                              {cat.split("_")[0]}: {Math.round(pct)}%
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td className={styles.expCell}>
                      {c.total_experience_years != null ? `${c.total_experience_years}y` : "—"}
                    </td>
                    <td>
                      {c.must_haves_partially_met + c.not_evidenced_count > 0 ? (
                        <span className={styles.gapBadge}>
                          {c.must_haves_partially_met} partial · {c.not_evidenced_count} not evidenced
                        </span>
                      ) : c.rank != null ? (
                        <span className={styles.noGap}>✓ None</span>
                      ) : null}
                      {(c.review_signals_count ?? 0) > 0 && (
                        <span className={styles.statusPill} title="Non-scoring review signal present">
                          ⚠️ {c.review_signals_count} review note{c.review_signals_count === 1 ? "" : "s"}
                        </span>
                      )}
                    </td>
                    <td className={styles.actionCell} onClick={(e) => e.stopPropagation()}>
                      <button
                        className={styles.deleteBtn}
                        onClick={() => onDeleteCandidate(c.candidate_resume_id)}
                        title="Remove candidate"
                      >✕</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
