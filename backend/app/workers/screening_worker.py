"""
Screening Worker (v2.1)
========================
Asynchronous background worker that processes candidate resume evaluations.

Runs in a background thread (same in-process model as the existing JD worker).
Picks up CandidateEvaluation rows in QUEUED status and runs the full pipeline:
  QUEUED -> ANALYZING -> COMPLETED, NEEDS_REVIEW, PARSE_FAILED, or FAILED

Runs in a background thread (same in-process model as the existing JD worker).
State machine:
  QUEUED -> ANALYZING -> COMPLETED
  QUEUED -> ANALYZING -> PARSE_FAILED  (unreadable resume)
  QUEUED -> ANALYZING -> FAILED        (unexpected error)
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models.db_models import JobSpecificationVersion
from app.models.screening_models import (
    CandidateEvaluation,
    CandidateResume,
    ScreeningStatusEnum,
)
from app.services.document_parser import DocumentParseError, parse_document
from app.services.resume.profiler import profile_resume, resume_parse_issue
from app.services.resume.ollama_screening import (
    EVALUATOR_ENGINE, PROFILE_VERSION, PROMPT_VERSION, ScreeningModelError,
    evaluate_with_ollama, resume_markdown, structure_resume, work_date_evidence,
)
from app.services.resume.storage import resume_file_path
from app.services.specification_versions import specification_checksum
from app.services.storage import checksum

logger = logging.getLogger("jd_agent.screening_worker")
NO_CRITERIA_REVIEW = "The job specification has no usable screening criteria. Review the finalized JD and rerun screening."


# ---------------------------------------------------------------------------
# Single evaluation pipeline
# ---------------------------------------------------------------------------

def _finish_without_score(db: Session, evaluation: CandidateEvaluation, status: ScreeningStatusEnum, reason: str) -> None:
    evaluation.status = status
    evaluation.error_message = reason
    evaluation.completed_at = datetime.now(timezone.utc)
    evaluation.active_run_key = None
    db.commit()


def _cached_profile(
    db: Session, resume: CandidateResume, run: CandidateEvaluation, source_hash: str,
) -> dict | None:
    def matches(profile: dict | None) -> bool:
        return bool(profile and profile.get("source_hash") == source_hash
                    and profile.get("model") == run.model_name and profile.get("profile_version") == PROFILE_VERSION)

    if matches(resume.screening_profile_json):
        return resume.screening_profile_json
    if not run.profile_batch_id or not resume.file_hash:
        return None

    siblings = db.query(CandidateResume.screening_profile_json).join(CandidateEvaluation).filter(
        CandidateEvaluation.profile_batch_id == run.profile_batch_id,
        CandidateEvaluation.model_name == run.model_name,
        CandidateResume.id != resume.id,
        CandidateResume.file_hash == resume.file_hash,
        CandidateResume.screening_profile_json.is_not(None),
    ).all()
    return next((profile for (profile,) in siblings if matches(profile)), None)


def process_candidate_evaluation(db: Session, evaluation_id: str) -> None:
    """Persist the Ollama resume profile, then grade it against the pinned JD."""
    claimed = db.query(CandidateEvaluation).filter(
        CandidateEvaluation.id == evaluation_id,
        CandidateEvaluation.status == ScreeningStatusEnum.QUEUED,
    ).update({
        "status": ScreeningStatusEnum.ANALYZING,
        "started_at": datetime.now(timezone.utc),
    }, synchronize_session=False)
    db.commit()
    if not claimed:
        return
    evaluation = db.get(CandidateEvaluation, evaluation_id)
    if evaluation is None:
        return

    try:
        spec = db.get(JobSpecificationVersion, evaluation.spec_version_id) if evaluation.spec_version_id else None
        if (
            not spec or spec.jd_version.job_description_id != evaluation.job_description_id
            or specification_checksum(spec) != evaluation.spec_checksum
            or evaluation.evaluator_engine != EVALUATOR_ENGINE
            or evaluation.prompt_version != PROMPT_VERSION
            or not evaluation.model_name
        ):
            _finish_without_score(
                db, evaluation, ScreeningStatusEnum.NEEDS_REVIEW,
                "The pinned specification or evaluator is unavailable. Rerun screening for a current result.",
            )
            return
        spec_json = spec.canonical_json
        model = evaluation.model_name

        resume: Optional[CandidateResume] = db.get(CandidateResume, evaluation.candidate_resume_id)
        if not resume:
            raise ValueError(f"CandidateResume {evaluation.candidate_resume_id} not found")

        # --- Step 1: Parse resume text ---
        if not resume.parsed_text:
            if not resume.file_key:
                raise ValueError("No file_key set on CandidateResume — cannot parse document")
            file_path = resume_file_path(resume.file_key)
            raw_bytes = file_path.read_bytes()
            resume.parsed_text = parse_document(resume.filename, raw_bytes)
            db.flush()

        resume_text = resume.parsed_text
        if issue := resume_parse_issue(resume_text):
            _finish_without_score(db, evaluation, ScreeningStatusEnum.NEEDS_REVIEW, issue)
            return

        parsed_profile = profile_resume(resume_text)
        source_hash = checksum(resume_text)
        structured = _cached_profile(db, resume, evaluation, source_hash)
        db.commit()  # Do not hold a database transaction open during inference.
        if structured is None:
            structured = structure_resume(resume_text, parsed_profile, model, source_hash)

        tenure, _ = work_date_evidence(structured, documented_work=parsed_profile.get("work_history"))
        parsed_profile["total_experience_years"] = round(tenure, 1)
        resume.screening_profile_json = structured
        resume.screening_profile_markdown = resume_markdown(structured)
        resume.parsed_profile_json      = parsed_profile
        resume.candidate_name           = resume.candidate_name or parsed_profile.get("candidate_name")
        resume.email                    = resume.email or parsed_profile.get("email")
        resume.phone                    = resume.phone or parsed_profile.get("phone")
        resume.total_experience_years   = parsed_profile.get("total_experience_years") or 0.0
        db.commit()

        from app.services.resume.policy import load_policy_from_spec
        from app.services.resume.similarity import detect_same_jd_similarity

        policy = load_policy_from_spec(spec_json)
        hidden_signals = list((resume.parse_quality_check or {}).get("hidden_text_signals") or [])
        sim_signals: list[dict] = []
        sim_enabled = True if policy is None else policy.optional_modules.similarity_detection
        blind_on = True if policy is None else (policy.optional_modules.blind_screening_mode != "OFF")
        if sim_enabled:
            peers = (
                db.query(CandidateResume)
                .filter(
                    CandidateResume.job_description_id == evaluation.job_description_id,
                    CandidateResume.id != resume.id,
                )
                .all()
            )
            peer_dicts = [
                {
                    "id": p.id,
                    "file_hash": p.file_hash,
                    "candidate_name": p.candidate_name,
                    "parsed_text": p.parsed_text,
                }
                for p in peers
                if p.parsed_text
            ]
            sim_signals = detect_same_jd_similarity(
                resume.id, resume_text, resume.file_hash, peer_dicts, blind_mode=blind_on,
            )

        result = evaluate_with_ollama(
            resume_text, parsed_profile, structured, spec_json, model,
            extra_review_signals=hidden_signals + sim_signals,
        )
        if result["overall_score"] is None:
            _finish_without_score(db, evaluation, ScreeningStatusEnum.NEEDS_REVIEW, NO_CRITERIA_REVIEW)
            return

        # --- Step 6: Persist results ---
        evaluation.overall_score            = result["overall_score"]
        evaluation.match_tier               = result["match_tier"]
        evaluation.must_haves_summary       = result["must_haves_summary"]
        evaluation.preferred_summary        = result["preferred_summary"]
        evaluation.detailed_evaluations     = result["detailed_evaluations"]
        evaluation.validation_checkpoints   = result["validation_checkpoints"]
        evaluation.timeline_observations    = result["timeline_observations"]   # renamed from red_flags
        evaluation.review_signals_json      = result.get("review_signals") or []
        evaluation.category_scores_json     = result.get("category_scores") or {}
        evaluation.policy_snapshot_json     = result.get("policy_snapshot")
        evaluation.blind_evaluated          = bool(result.get("blind_evaluated", False))
        evaluation.tailored_interview_questions = result["tailored_interview_questions"]
        evaluation.score_breakdown          = result["score_breakdown"]
        evaluation.quote_verification_pass  = result.get("quote_verification_pass", True)
        evaluation.status                   = ScreeningStatusEnum.COMPLETED
        evaluation.completed_at             = datetime.now(timezone.utc)
        evaluation.active_run_key           = None

        db.commit()
        logger.info(
            "Evaluation %s COMPLETED: score=%s tier=%s quotes_verified=%s",
            evaluation_id, result["overall_score"], result["match_tier"],
            result.get("quote_verification_pass"),
        )

    except ScreeningModelError as exc:
        db.rollback()
        _finish_without_score(db, evaluation, ScreeningStatusEnum.NEEDS_REVIEW, str(exc))
    except DocumentParseError:
        db.rollback()
        _finish_without_score(
            db, evaluation, ScreeningStatusEnum.PARSE_FAILED,
            "No readable resume text could be extracted. Upload a text-searchable PDF, DOCX, or TXT file.",
        )
    except Exception as exc:
        logger.exception("Evaluation %s failed: %s", evaluation_id, exc)
        db.rollback()
        try:
            _finish_without_score(db, evaluation, ScreeningStatusEnum.FAILED, str(exc)[:1000])
        except Exception:
            db.rollback()


# ---------------------------------------------------------------------------
# Background screening queue
# ---------------------------------------------------------------------------

class ScreeningQueue:
    """
    Simple in-process FIFO queue for candidate evaluation tasks.
    Uses a daemon thread (same pattern as JD batch_queue) so it shuts down
    cleanly with the FastAPI process.

    One screening thread processes evaluation runs per process. SQLite
    serializes database writes from the worker and API requests.
    """

    def __init__(self):
        self._queue: list[str] = []
        self._lock  = threading.Lock()
        self._event = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def enqueue(self, evaluation_id: str) -> None:
        self.start()
        with self._lock:
            if evaluation_id not in self._queue:
                self._queue.append(evaluation_id)
        self._event.set()

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="screening-worker")
            self._thread.start()
        logger.info("Screening worker thread started")

    def stop(self) -> None:
        with self._lock:
            thread = self._thread
            self._stop.set()
            self._event.set()
        if thread:
            thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._event.wait(timeout=2)
                self._event.clear()
                if self._stop.is_set():
                    break

                # Active database recovery: pick up any QUEUED evaluations missed in-memory
                try:
                    with SessionLocal() as db_recover:
                        pending = db_recover.query(CandidateEvaluation.id).filter_by(status=ScreeningStatusEnum.QUEUED).all()
                    with self._lock:
                        for (evaluation_id,) in pending:
                            if evaluation_id not in self._queue:
                                self._queue.append(evaluation_id)
                except Exception as e:
                    logger.warning("Error recovering queued evaluations: %s", e)

                while not self._stop.is_set():
                    with self._lock:
                        if not self._queue:
                            break
                        evaluation_id = self._queue.pop(0)

                    db: Session = SessionLocal()
                    try:
                        process_candidate_evaluation(db, evaluation_id)
                    except Exception as err:
                        logger.exception("Screening worker uncaught error on eval %s: %s", evaluation_id, err)
                    finally:
                        try:
                            db.close()
                        except Exception:
                            pass
            except Exception as loop_err:
                logger.exception("ScreeningQueue worker loop exception: %s", loop_err)
                time.sleep(1)


# Singleton queue — imported by main.py and screening_routes.py
screening_queue = ScreeningQueue()
