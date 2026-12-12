from app.services.resume.anomalies import anomaly_signals
from app.services.resume.similarity import similarity_signals
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models.db_models import JobDescription, JobSpecificationVersion
from tests.test_resume_screening import _wait_for_screening, test_setup


def test_standard_boilerplate_is_filtered_before_same_job_comparison():
    common = "Experience\nJob responsibilities included working with others and staying organized for daily tasks."
    assert similarity_signals(common, [("same-job-peer", common)]) == []
    work = ("Projects\nBuilt a campus transport forecasting pipeline with custom station demand data from weekday journeys.\n"
            "Implemented automatic verification of broken route segments using curated trip records from the ferry terminal.")
    signals = similarity_signals(work, [("same-job-peer", work + "\nEducation\nBSc in Engineering")])
    assert signals[0]["related_candidate_id"] == "same-job-peer"
    assert signals[0]["code"] == "work_text_overlap"
    assert work not in signals[0]["message"]


def test_anomalies_are_neutral_and_ignore_career_gaps():
    text = "Summary\n10 years of overall experience\nExperience\n2013 - 2012\n"
    profile = {"total_experience_years": 3, "work_history": [
        {"start_date": "2010-01-01", "end_date": "2012-01-01", "description": "Operated Kubernetes clusters."},
        {"start_date": "2018-01-01", "end_date": "2019-01-01", "description": "Built APIs."},
    ]}
    signals = anomaly_signals(text, profile)
    assert {row["code"] for row in signals} == {"tenure_claim", "reversed_dates", "technology_dates"}
    assert all("score" not in row for row in signals)


def test_similarity_stays_in_job_and_does_not_change_scores(test_setup, fake_resume_model):
    with SessionLocal() as db:
        jd = JobDescription(project_id="comparison-project", title="Other JD")
        db.add(jd)
        db.get(JobSpecificationVersion, test_setup["spec_id"]).canonical_json = {"must_haves": ["Python"]}
        db.flush()
        other_id = jd.id
        db.commit()
    base = f"/api/jds/{test_setup['jd_id']}/resumes"
    text = ("Projects\nBuilt a Python forecasting pipeline with custom station demand data from weekday journeys.\n"
            "Implemented automated verification of broken route segments using curated trip records from the ferry terminal.\n")
    client = TestClient(app)
    draft = client.get(f"{base}/policy").json()
    draft["policy"]["optional_modules"]["similarity"] = True
    assert client.put(f"{base}/policy", json={"spec_version_id": draft["spec_version_id"],
        "policy": draft["policy"], "approved_by": "Reviewer"}).status_code == 200
    assert client.post(f"/api/jds/{other_id}/resumes", files=[
        ("files", ("cross.txt", text + "Education\nCross-job qualification", "text/plain"))]).status_code == 202
    assert client.post(base, files=[("files", ("a.txt", text, "text/plain")),
        ("files", ("b.txt", text + "Education\nBSc Engineering", "text/plain"))]).status_code == 202
    assert client.post(f"{base}/screen").status_code == 202
    a, b = _wait_for_screening(client, base, 2)
    assert a["overall_score"] == b["overall_score"] == 100
    assert [row["related_candidate_id"] for row in a["review_signals"]] == [b["candidate_resume_id"]]
    masked = client.get(base, params={"blind": "true"}).json()["candidates"]
    assert all(len(row["review_signals"]) == 1 for row in masked)
    assert masked[0]["review_signals"][0]["related_candidate_id"] == masked[1]["candidate_label"]
