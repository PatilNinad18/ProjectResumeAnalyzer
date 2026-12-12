from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models.db_models import JobSpecificationVersion
from app.services.resume.policy import JDEvaluationPolicy, apply_weighted_scores, suggest_policy
from tests.test_resume_screening import _wait_for_screening, test_setup


def test_approved_policy_contributions_and_zero_weight_exclusion():
    draft = suggest_policy({"must_haves": ["Python", "Kubernetes"], "preferred": ["Bachelor's degree"]})
    data = draft.model_dump()
    for row in data["categories"]:
        row["weight_percent"] = {"technical_skills": 80, "other_role_specific": 20}.get(row["category"], 0)
    ids = {row["text"]: row["requirement_id"] for row in data["criteria"]}
    for row in data["criteria"]:
        if row["text"] == "Python":
            row["importance"] = "CRITICAL"
        if row["text"] == "Kubernetes":
            row["importance"] = "OPTIONAL"
    policy = JDEvaluationPolicy.model_validate(data)
    grades = [{"requirement_id": ids[text], "score_weight": credit} for text, credit in
              (("Python", 1), ("Kubernetes", 0), ("Bachelor's degree", .5))]
    scores = apply_weighted_scores(policy, grades)
    assert round(sum(row["points_earned"] for row in scores), 2) == 76.67
    assert round(sum(row["points_available"] for row in grades), 5) == 100


def test_policy_approval_and_historical_snapshot(test_setup, fake_resume_model):
    with SessionLocal() as db:
        db.get(JobSpecificationVersion, test_setup["spec_id"]).canonical_json = {
            "must_haves": ["Python"], "preferred": ["Kubernetes"],
        }
        db.commit()
    jd_id = test_setup["jd_id"]
    base = f"/api/jds/{jd_id}/resumes"
    client = TestClient(app)
    assert client.get(f"{base}/policy").json()["legacy"]
    resume = ("Projects\nBuilt a production reporting service with Python and tested deployment scripts.\n"
              "Wrote automated tests for reporting exports and documented the operational handover for analysts.\n")
    uploaded = client.post(base, files=[("files", ("resume.txt", resume, "text/plain"))])
    resume_id = uploaded.json()["uploaded"][0]["candidate_resume_id"]
    draft = client.post(f"{base}/policy/suggest").json()
    assert draft["policy"]["status"] == "SUGGESTED"
    assert client.post(f"{base}/screen").status_code == 409
    approval = {"spec_version_id": draft["spec_version_id"], "policy": draft["policy"], "approved_by": "Reviewer"}
    for row in approval["policy"]["categories"]:
        row["weight_percent"] = 0
    assert client.put(f"{base}/policy", json=approval).status_code == 422
    for row in approval["policy"]["categories"]:
        row["weight_percent"] = 100 if row["category"] == "technical_skills" else 0
    approved = client.put(f"{base}/policy", json=approval)
    assert approved.status_code == 200, approved.text
    saved = approved.json()
    assert saved["policy"]["status"] == "APPROVED"
    run_id, = client.post(f"{base}/screen").json()["candidate_resume_ids"]
    candidate, = _wait_for_screening(client, base, 1)
    assert candidate["overall_score"] == 65, candidate
    detail = client.get(f"{base}/{resume_id}").json()
    assert detail["policy_snapshot"]["approved_by"] == "Reviewer"
    assert detail["category_scores"][0]["points_available"] == 100
    resuggested = client.post(f"{base}/policy/suggest").json()
    assert resuggested["spec_version_id"] != saved["spec_version_id"]
    old = client.get(f"{base}/{resume_id}", params={"evaluation_id": run_id}).json()
    assert old["overall_score"] == 65 and old["spec_outdated"]
    assert old["policy_snapshot"] == detail["policy_snapshot"]
    changed = resuggested["policy"]
    next(row for row in changed["criteria"] if row["text"] == "Kubernetes")["importance"] = "CRITICAL"
    new = client.put(f"{base}/policy", json={"spec_version_id": resuggested["spec_version_id"],
                                           "policy": changed, "approved_by": "Second reviewer"})
    assert new.status_code == 200, new.text
    assert client.post(f"{base}/screen").status_code == 202
    rerun, = _wait_for_screening(client, base, 1)
    assert rerun["overall_score"] == 43
    assert fake_resume_model["profiles"] == 1
