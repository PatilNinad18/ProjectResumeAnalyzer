"""
Tests for JD-Specific Configurable Evaluation Weights, Policy Approval Workflow,
Effective Weight Arithmetic, Normalization, and Historical Policy Preservation.
"""
import io
import uuid
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.db import SessionLocal
from app.models.db_models import (
    JDLifecycleStatusEnum,
    JobDescription,
    JobDescriptionVersion,
    JobSpecificationVersion,
    Project,
    User,
)
from app.models.screening_models import CandidateEvaluation
from app.schemas.screening import (
    CategoryWeightConfig,
    CriterionPolicyItem,
    EvaluationCategoryKey,
    ImportanceLevel,
    JDEvaluationPolicy,
    OptionalModulesConfig,
)
from app.services.resume.evaluator import evaluate_candidate
from app.services.resume.policy import compute_effective_weights, suggest_jd_policy
from app.services.resume.profiler import profile_resume

CANDIDATE_RESUME = """
Alex Rivera
alex.rivera@example.com | +1 415-555-0192

Summary
Backend Engineer and Technical Lead experienced in Python microservices and cross-functional RFC documentation.

Professional Experience
Senior Backend Engineer
CloudScale Inc
Jan 2021 - Present
- Built distributed Python microservices using FastAPI and PostgreSQL handling high throughput.
- Authored technical RFC documentation and delivered stakeholder presentations to leadership.

Software Engineer
AppForge LLC
Jan 2019 - Dec 2020
- Developed Python data services and deployed containerized workloads.

Education
B.S. in Computer Science, 2018

Skills
Python, FastAPI, PostgreSQL, Docker, Linux
"""


def _make_policy(tech_w: float, comm_w: float, exp_w: float, *, status: str = "APPROVED") -> JDEvaluationPolicy:
    return JDEvaluationPolicy(
        policy_version=1,
        status=status,  # type: ignore[arg-type]
        categories=[
            CategoryWeightConfig(category=EvaluationCategoryKey.TECHNICAL_SKILLS, label="Technical Skills", weight_percent=tech_w, enabled=tech_w > 0),
            CategoryWeightConfig(category=EvaluationCategoryKey.COMMUNICATION, label="Communication", weight_percent=comm_w, enabled=comm_w > 0),
            CategoryWeightConfig(category=EvaluationCategoryKey.RELEVANT_EXPERIENCE, label="Relevant Experience", weight_percent=exp_w, enabled=exp_w > 0),
        ],
        criteria=[
            CriterionPolicyItem(
                requirement_id="req_python",
                text="Python microservices development",
                category=EvaluationCategoryKey.TECHNICAL_SKILLS,
                importance=ImportanceLevel.CRITICAL,  # 2.0x
            ),
            CriterionPolicyItem(
                requirement_id="req_k8s",
                text="Kubernetes cluster administration",
                category=EvaluationCategoryKey.TECHNICAL_SKILLS,
                importance=ImportanceLevel.PREFERRED,  # 0.8x
            ),
            CriterionPolicyItem(
                requirement_id="req_comm",
                text="Technical RFC documentation and stakeholder presentations",
                category=EvaluationCategoryKey.COMMUNICATION,
                importance=ImportanceLevel.MUST_HAVE,  # 1.5x
            ),
        ],
        optional_modules=OptionalModulesConfig(
            communication_assessment=comm_w > 0,
            blind_screening_mode="STANDARD",
        ),
    )


def test_effective_weight_arithmetic_and_category_scores():
    """Verify combined category weight x importance multiplier sums cleanly to 100% and drives overall score."""
    policy = _make_policy(tech_w=60.0, comm_w=20.0, exp_w=20.0)
    computed, warnings = compute_effective_weights(policy)
    assert warnings == []

    # Sum of effective weights across mapped criteria + tenure (which accounts for remaining 20%)
    eff_by_id = {c.requirement_id: c.effective_weight_percent for c in computed.criteria}
    # Tech = 60%, multipliers = 2.0 (Python) + 0.8 (K8s) = 2.8
    assert eff_by_id["req_python"] == pytest.approx(60.0 * (2.0 / 2.8), abs=0.05)
    assert eff_by_id["req_k8s"] == pytest.approx(60.0 * (0.8 / 2.8), abs=0.05)
    assert eff_by_id["req_comm"] == pytest.approx(20.0, abs=0.05)

    spec = {
        "must_have_requirements": ["Python microservices development", "Technical RFC documentation and stakeholder presentations"],
        "preferred_requirements": ["Kubernetes cluster administration"],
        "minimum_years": 4,
        "evaluation_policy": computed.model_dump(mode="json"),
    }
    profile = profile_resume(CANDIDATE_RESUME)
    result = evaluate_candidate(CANDIDATE_RESUME, profile, spec)

    # Python=MET (1.0), K8s=NOT_EVIDENCED (0.0), Comm=MET (1.0), Tenure >= 4y (1.0)
    # Expected points: Tech = 60 * (2.0/2.8) = 42.857, Comm = 20.0, Exp = 20.0 -> 82.857 -> 83
    assert result["overall_score"] == 83
    assert result["match_tier"] == "STRONG_MATCH"
    cat_scores = result["category_scores"]
    assert cat_scores["technical_skills"]["points_earned"] == pytest.approx(42.8571, abs=0.05)
    assert cat_scores["communication"]["points_earned"] == pytest.approx(20.0, abs=0.01)
    assert cat_scores["relevant_experience"]["points_earned"] == pytest.approx(20.0, abs=0.01)
    assert sum(cs["points_earned"] for cs in cat_scores.values()) == pytest.approx(82.8571, abs=0.1)


def test_different_jd_weights_change_candidate_score_predictably():
    """Same candidate against two JDs with opposite category weights produces distinct, predictable scores."""
    profile = profile_resume(CANDIDATE_RESUME)

    # Resume lacks Kubernetes -> lower Tech subscore, high Communication subscore
    policy_tech_heavy = _make_policy(tech_w=80.0, comm_w=10.0, exp_w=10.0)
    policy_comm_heavy = _make_policy(tech_w=20.0, comm_w=70.0, exp_w=10.0)

    spec_tech = {
        "must_have_requirements": ["Python microservices development", "Technical RFC documentation and stakeholder presentations"],
        "preferred_requirements": ["Kubernetes cluster administration"],
        "minimum_years": 4,
        "evaluation_policy": policy_tech_heavy.model_dump(mode="json"),
    }
    spec_comm = {
        **spec_tech,
        "evaluation_policy": policy_comm_heavy.model_dump(mode="json"),
    }

    res_tech = evaluate_candidate(CANDIDATE_RESUME, profile, spec_tech)
    res_comm = evaluate_candidate(CANDIDATE_RESUME, profile, spec_comm)
    assert res_comm["overall_score"] > res_tech["overall_score"]

    # Score reproducibility (identical inputs -> identical score)
    res_comm_repeat = evaluate_candidate(CANDIDATE_RESUME, profile, spec_comm)
    assert res_comm == res_comm_repeat


def test_weight_validation_and_not_important_exclusion():
    """Invalid weights raise ValueError; NOT_IMPORTANT and empty categories normalize safely."""
    bad = _make_policy(tech_w=0.0, comm_w=0.0, exp_w=0.0)
    with pytest.raises(ValueError):
        compute_effective_weights(bad)

    partial_policy = _make_policy(tech_w=70.0, comm_w=30.0, exp_w=0.0)
    # Mark K8s as NOT_IMPORTANT -> tech becomes 100% Python
    partial_policy.criteria[1].importance = ImportanceLevel.NOT_IMPORTANT
    computed, _ = compute_effective_weights(partial_policy)
    eff = {c.requirement_id: c.effective_weight_percent for c in computed.criteria}
    assert eff["req_k8s"] == 0.0
    assert eff["req_python"] == 70.0
    assert eff["req_comm"] == 30.0


def test_suggested_policy_never_runs_until_approved_and_preserves_history(fake_resume_model):
    """API enforces SUGGESTED -> 409 block until PUT /policy sets APPROVED, and preserves historical evaluations."""
    with SessionLocal() as db:
        user = User(email=f"pol_{uuid.uuid4().hex[:8]}@test.com", role="ta_reviewer")
        db.add(user)
        db.flush()
        proj = Project(name="Policy Test", owner_id=user.id)
        db.add(proj)
        db.flush()
        jd = JobDescription(project_id=proj.id, title="Staff Engineer")
        db.add(jd)
        db.flush()
        jd_ver = JobDescriptionVersion(job_description_id=jd.id, version=1, s3_raw_key="jd/raw.txt", raw_text_checksum="x")
        db.add(jd_ver)
        db.flush()
        base_spec_json = {
            "must_have_requirements": ["Python", "PostgreSQL"],
            "preferred_requirements": ["Kubernetes"],
            "evidence_requirements": [
                {"requirement_id": "req_py", "requirement": "Python", "priority": "MUST_HAVE"},
                {"requirement_id": "req_pg", "requirement": "PostgreSQL", "priority": "MUST_HAVE"},
            ],
            "minimum_years": 3,
        }
        suggested = suggest_jd_policy(base_spec_json)
        assert suggested.status == "SUGGESTED"
        spec = JobSpecificationVersion(
            job_description_version_id=jd_ver.id,
            specification_version=1,
            s3_json_key="jd/s1.json",
            s3_markdown_key="jd/s1.md",
            canonical_json={**base_spec_json, "evaluation_policy": suggested.model_dump(mode="json")},
            prompt_version="1.0",
            model_version="test",
            lifecycle_status=JDLifecycleStatusEnum.FINALIZED,
        )
        db.add(spec)
        db.commit()
        jd_id, spec_id = jd.id, spec.id

    client = TestClient(app)
    base = f"/api/jds/{jd_id}/resumes"

    # Upload candidate resume
    up = client.post(base, files=[("files", ("alex.txt", io.BytesIO(CANDIDATE_RESUME.encode("utf-8")), "text/plain"))])
    assert up.status_code == 202
    resume_id = up.json()["uploaded"][0]["candidate_resume_id"]

    # Screening MUST be rejected (409) while policy status is SUGGESTED
    blocked = client.post(f"{base}/screen", json={"spec_version_id": spec_id})
    assert blocked.status_code == 409
    assert "approve" in blocked.json()["detail"].lower()

    # Fetch suggested policy & approve it
    pol_res = client.get(f"{base}/policy")
    assert pol_res.status_code == 200
    draft_pol = pol_res.json()["policy"]
    assert draft_pol["status"] == "SUGGESTED"

    # Invalid negative/zero weight check returns 422
    zero_pol = {**draft_pol, "categories": [{**c, "enabled": False, "weight_percent": 0} for c in draft_pol["categories"]]}
    assert client.put(f"{base}/policy", json={"spec_version_id": spec_id, "policy": zero_pol}).status_code == 422

    # Approve valid policy -> creates spec v2
    approved_res = client.put(f"{base}/policy", json={"spec_version_id": spec_id, "policy": draft_pol})
    assert approved_res.status_code == 200
    spec_v2_id = approved_res.json()["spec_version_id"]
    assert approved_res.json()["policy"]["status"] == "APPROVED"

    # Screening succeeds now
    scr = client.post(f"{base}/screen", json={"spec_version_id": spec_v2_id})
    assert scr.status_code == 202
    eval_v2_id = scr.json()["candidate_resume_ids"][0]

    # Wait for completion
    for _ in range(80):
        lb = client.get(base).json()
        if lb["candidates"] and lb["candidates"][0]["status"] == "COMPLETED":
            break
    detail_v2 = client.get(f"{base}/{resume_id}").json()
    assert detail_v2["policy_snapshot"]["status"] == "APPROVED"
    assert len(detail_v2["category_scores"]) >= 1

    # Update policy to v3 (change weights) -> old evaluation retains exact v2 policy_snapshot
    updated_pol = approved_res.json()["policy"]
    for cat in updated_pol["categories"]:
        if cat["category"] == "technical_skills":
            cat["weight_percent"] = 90
            cat["enabled"] = True
        elif cat["enabled"]:
            cat["weight_percent"] = 10 if cat["category"] == "relevant_experience" else 0
            cat["enabled"] = cat["category"] == "relevant_experience"
    pol_v3 = client.put(f"{base}/policy", json={"spec_version_id": spec_v2_id, "policy": updated_pol})
    assert pol_v3.status_code == 200

    # Historical evaluation still holds original v2 policy_snapshot (v3 is now latest)
    assert pol_v3.json()["policy"]["policy_version"] == 3
    with SessionLocal() as db:
        old_eval = db.get(CandidateEvaluation, eval_v2_id)
        assert old_eval is not None
        assert old_eval.policy_snapshot_json["policy_version"] == 2

    # Blind API filtering masks PII across leaderboard, detail, and profile download
    blind_lb = client.get(f"{base}?blind=true").json()
    assert blind_lb["candidates"][0]["candidate_name"].startswith("Candidate ")
    assert blind_lb["candidates"][0]["email"] is None
    assert blind_lb["candidates"][0]["filename"] == "[Masked]"
    blind_detail = client.get(f"{base}/{resume_id}?blind=true").json()
    assert blind_detail["candidate_profile"]["email"] is None
    assert blind_detail["candidate_profile"]["companies"] == []
    blind_prof = client.get(f"{base}/{resume_id}/profile/json?blind=true").json()
    assert "alex.rivera@example.com" not in str(blind_prof["contact"])


def test_downgraded_not_important_criterion_excluded_from_must_haves_and_checkpoints():
    """Downgrading an original must-have to NOT_IMPORTANT removes it from must_haves_summary & checkpoints."""
    policy = _make_policy(tech_w=100.0, comm_w=0.0, exp_w=0.0)
    policy.criteria = policy.criteria[:2]
    policy.criteria[1].importance = ImportanceLevel.NOT_IMPORTANT
    spec = {
        "must_have_requirements": ["Python microservices development", "Kubernetes cluster administration"],
        "evaluation_policy": policy.model_dump(mode="json"),
    }
    res = evaluate_candidate(CANDIDATE_RESUME, profile_resume(CANDIDATE_RESUME), spec)
    assert res["must_haves_summary"]["total"] == 1
    assert res["validation_checkpoints"] == []
    assert res["overall_score"] == 100
