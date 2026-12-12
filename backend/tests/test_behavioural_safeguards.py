from app.services.resume.evidence import ground_technology
from app.services.resume.ollama_screening import _in_evidence_order


def test_named_technology_requires_its_own_evidence_and_applied_work():
    evidence = {
        1: {"section": "experience", "source": "Built production payment services in Java at a major bank."},
        2: {"section": "experience", "source": "Expert in Kubernetes."},
        3: {"section": "experience", "source": "Operated Amazon EKS clusters and implemented health checks."},
    }
    criterion = {"text": "Managing Kubernetes clusters", "competency": "technical_skills"}
    without_equivalent = {key: evidence[key] for key in (1, 2)}
    assert ground_technology(criterion, "FULL", [1], without_equivalent, "", False)[0] == "NO_EVIDENCE"
    assert ground_technology(criterion, "FULL", [2], without_equivalent, "", False)[0] == "MENTION"
    inferred = ground_technology(criterion, "FULL", [3], evidence, "", False)
    assert inferred[0] == "PARTIAL" and inferred[-1] == "Amazon EKS → Kubernetes"
    assert ground_technology(criterion, "FULL", [3], evidence, "", True)[0] == "FULL"


def test_document_order_is_canonicalized_without_changing_citation_targets():
    def profile(rows):
        return {
            "passages": [{"id": i, "section": "experience", "source": value, "text": value}
                         for i, value in enumerate(rows, 1)],
            "facts": [{"section": "work_history", "evidence_ids": [i], "date_id": None}
                      for i in range(1, len(rows) + 1)],
        }
    roles = ["Wrote Python reports", "Developed Terraform modules"]
    assert _in_evidence_order(profile(roles)) == _in_evidence_order(profile(roles[::-1]))
