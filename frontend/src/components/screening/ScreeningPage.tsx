import styles from "./ScreeningPage.module.css";
import { useEffect, useState } from "react";
import ResumeUploadZone from "./ResumeUploadZone";
import CandidateLeaderboard from "./CandidateLeaderboard";
import CandidateDetailDrawer from "./CandidateDetailDrawer";
import BatchScreening from "./BatchScreening";
import EvaluationPolicyEditor from "./EvaluationPolicyEditor";
import { useCandidateScreening, type SortKey, type TierFilter } from "@/hooks/useCandidateScreening";
import { listJDs, type SavedJD } from "@/lib/api";
import type { BlindMode } from "@/lib/screening_api";

interface ScreeningPageProps {
  preferredJdId: string | null;
  onSelectJd: (id: string) => void;
  initialBatchIds: string[];
}

export default function ScreeningPage({ preferredJdId, onSelectJd, initialBatchIds }: ScreeningPageProps) {
  const [jobs, setJobs] = useState<SavedJD[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jobsRevision, setJobsRevision] = useState(0);
  const [leaderboardRevision, setLeaderboardRevision] = useState(0);
  const [blind, setBlind] = useState<BlindMode>("off");

  useEffect(() => {
    const saved = localStorage.getItem("screening-blind-mode");
    if (saved === "standard" || saved === "strict") setBlind(saved);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void listJDs(controller.signal).then((savedJobs) => {
      if (!controller.signal.aborted) {
        setJobs(savedJobs);
        setError(null);
      }
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "Could not load jobs.");
      }
    });
    return () => controller.abort();
  }, [jobsRevision]);

  const finalizedJobs = (jobs ?? []).filter((job) => job.lifecycle_status === "FINALIZED" && job.spec_version_id);
  const selectedJob = preferredJdId ? finalizedJobs.find((job) => job.jd_id === preferredJdId) : finalizedJobs[0];
  const screenableJobs = finalizedJobs.filter(job => job.policy_status !== "SUGGESTED");

  return (
    <div className={styles.screeningPage}>
      <h1 className={styles.pageTitle}>Candidate Screening</h1>
      {error && (
        <div className={styles.errorBanner} role="alert">
          {error}
          <button type="button" className={styles.policyButton} onClick={() => setJobsRevision((n) => n + 1)}>Retry</button>
        </div>
      )}
      {!jobs && !error && <p role="status">Loading saved jobs…</p>}
      {jobs && finalizedJobs.length === 0 && (
        <div className={styles.emptyState}>
          <h2 className={styles.emptyTitle}>No finalized jobs</h2>
          <p className={styles.emptyDesc}>Finalize a job specification in Workflow to make it available for screening.</p>
        </div>
      )}
      {finalizedJobs.length > 0 && (
        <>
          <label className={styles.jobSelector}>
            Blind screening
            <select value={blind} onChange={event => {
              const value = event.target.value as BlindMode;
              setBlind(value);
              localStorage.setItem("screening-blind-mode", value);
            }}>
              <option value="off">Off</option>
              <option value="standard">Standard · mask direct identifiers</option>
              <option value="strict">Strict · hide identifying details and source excerpts</option>
            </select>
          </label>
          <label className={styles.jobSelector}>
            Job description
            <select value={selectedJob?.jd_id ?? ""} onChange={(event) => onSelectJd(event.currentTarget.value)}>
              {!selectedJob && <option value="" disabled>Choose a finalized job</option>}
              {finalizedJobs.map((job) => (
                <option key={job.jd_id} value={job.jd_id}>{job.title} · {job.project_id}{job.policy_status === "SUGGESTED" ? " · Approval required" : ""}</option>
              ))}
            </select>
          </label>
          {!selectedJob && <p role="status">The requested job has no current finalized specification.</p>}
          {screenableJobs.length > 1 && (
            <BatchScreening
              jobs={screenableJobs}
              initialJobIds={initialBatchIds}
              onViewJob={onSelectJd}
              onRequestsFinished={() => {
                setLeaderboardRevision((n) => n + 1);
                setJobsRevision((n) => n + 1);
              }}
            />
          )}
          {selectedJob && (
            <JobScreening
              key={`${selectedJob.jd_id}:${blind}`}
              job={selectedJob}
              blind={blind}
              leaderboardRevision={leaderboardRevision}
              onPolicySaved={() => setJobsRevision((n) => n + 1)}
            />
          )}
        </>
      )}
    </div>
  );
}

function JobScreening({ job, blind, leaderboardRevision, onPolicySaved }: {
  job: SavedJD;
  blind: BlindMode;
  leaderboardRevision: number;
  onPolicySaved: () => void;
}) {
  const screening = useCandidateScreening(blind);
  const { setJdId, refreshLeaderboard, screeningSpec } = screening;

  useEffect(() => {
    setJdId(job.jd_id);
    void refreshLeaderboard();
  }, [job.jd_id, job.spec_version_id, leaderboardRevision, refreshLeaderboard, setJdId]);

  return (
    <section className={styles.jobScreening} aria-labelledby="screening-job-title">
      {/* Page header */}
      <div className={styles.pageHeader}>
        <div className={styles.pageHeaderLeft}>
          <h2 id="screening-job-title" className={styles.jobTitle}>{job.title}</h2>
          <span className={styles.pageSubtitle}>
            {screeningSpec?.specification_version != null ? `Specification v${screeningSpec.specification_version}` : "Loading specification…"}
          </span>
        </div>
        <div className={styles.pageHeaderRight}>
          {screening.isPolling && (
            <span className={styles.pollingBadge}>⟳ Evaluating…</span>
          )}
          <span className={styles.countBadge}>
            {screening.totalCandidates} candidate{screening.totalCandidates !== 1 ? "s" : ""}
          </span>
        </div>
      </div>

      {/* Error banner */}
      {screening.error && (
        <div className={styles.errorBanner}>
          ⚠️ {screening.error}
          <button onClick={() => screening.setError(null)} className={styles.errorClose}>✕</button>
        </div>
      )}

      {screeningSpec?.spec_finalized && screeningSpec.spec_version_id && (
        <EvaluationPolicyEditor jdId={job.jd_id} specId={screeningSpec.spec_version_id} onSaved={() => {
          void refreshLeaderboard();
          onPolicySaved();
        }} />
      )}

      {/* Upload zone */}
      <ResumeUploadZone
        isUploading={screening.isUploading}
        isScreening={screening.isScreening}
        uploadResult={blind === "off" ? screening.uploadResult : null}
        hasResumes={screening.totalCandidates > 0}
        specFinalized={screeningSpec?.spec_finalized === true}
        policyPending={screeningSpec?.policy_status === "SUGGESTED"}
        specificationVersion={screeningSpec?.specification_version ?? null}
        onUpload={screening.handleUpload}
        onScreenAll={screening.handleScreenAll}
      />

      {/* Leaderboard */}
      {screening.totalCandidates > 0 && (
        <CandidateLeaderboard
          candidates={screening.filteredAndSorted}
          totalCandidates={screening.totalCandidates}
          sortKey={screening.sortKey}
          tierFilter={screening.tierFilter}
          onSortChange={(k) => screening.setSortKey(k as SortKey)}
          onTierFilterChange={(f) => screening.setTierFilter(f as TierFilter)}
          onSelectCandidate={screening.openCandidateDetail}
          onDeleteCandidate={screening.handleDeleteCandidate}
        />
      )}

      {/* Detail drawer */}
      <CandidateDetailDrawer
        isOpen={screening.isDrawerOpen}
        isLoading={screening.isLoadingDetail}
        candidate={screening.selectedCandidate}
        onClose={screening.closeDrawer}
        onOpenRun={screening.openCandidateDetail}
        onOverride={screening.handleOverride}
        onRerun={screeningSpec?.spec_finalized && screeningSpec.policy_status !== "SUGGESTED" ? screening.handleScreenCandidate : undefined}
      />
    </section>
  );
}
