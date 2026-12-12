from fastapi.testclient import TestClient

from app.main import app
from tests.test_resume_screening import SAMPLE_RESUME_TEXT, _wait_for_screening, test_setup


def test_server_blind_mode_keeps_score_and_masks_both_candidate_views(test_setup, fake_resume_model):
    base = f"/api/jds/{test_setup['jd_id']}/resumes"
    client = TestClient(app)
    upload = client.post(base, files=[("files", ("sarah_connor.txt", SAMPLE_RESUME_TEXT, "text/plain"))])
    resume_id = upload.json()["uploaded"][0]["candidate_resume_id"]
    assert client.post(f"{base}/screen").status_code == 202
    original, = _wait_for_screening(client, base, 1)
    for blind in ("true", "strict"):
        params = {"blind": blind}
        masked, = client.get(base, params=params).json()["candidates"]
        detail = client.get(f"{base}/{resume_id}", params=params).json()
        assert masked["candidate_name"] is masked["email"] is masked["filename"] is None
        assert detail["candidate_label"] == masked["candidate_label"]
        assert detail["filename"] is None and detail["candidate_profile"]["phone"] is None
        assert detail["candidate_profile"]["candidate_name"] is detail["candidate_profile"]["email"] is None
        assert detail["overall_score"] == masked["overall_score"] == original["overall_score"]
        assert not detail["has_resume_profile"]
        assert client.get(f"{base}/{resume_id}/profile/md", params=params).status_code == 403
        if blind == "strict":
            assert detail["candidate_profile"]["companies"] == []
            assert all(not row["evidence_quotes"] for row in detail["detailed_evaluations"])
