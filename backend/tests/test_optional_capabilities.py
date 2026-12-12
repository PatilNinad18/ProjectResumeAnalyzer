from app.services.resume.capabilities import assess_capability
from app.services.resume.policy import active_criteria, suggest_policy


def test_optional_evidence_requires_enablement_and_relevant_factual_work():
    draft = suggest_policy({"must_haves": ["Stakeholder communication", "AI engineering with RAG"]})
    assert len(active_criteria(draft)) == 2
    draft.optional_modules.communication = False
    draft.optional_modules.ai_proficiency = False
    assert active_criteria(draft) == []
    sources = {
        1: {"section": "experience", "source": "Presented a quarterly revenue report to client stakeholders."},
        2: {"section": "skills", "source": "Excellent communicator"},
        3: {"section": "experience", "source": "Used GitHub Copilot to generate test scaffolding."},
        4: {"section": "projects", "source": "Developed a RAG pipeline and measured retrieval accuracy."},
    }
    communication = {"text": "Stakeholder communication", "competency": "communication"}
    engineering = {"text": "AI engineering with RAG", "competency": "ai_proficiency"}
    assert assess_capability(communication, "FULL", [1], sources, "")[0] == "FULL"
    assert assess_capability(communication, "FULL", [2], sources, "")[0] == "NO_EVIDENCE"
    assert assess_capability(engineering, "FULL", [3], sources, "")[0] == "NO_EVIDENCE"
    assert assess_capability(engineering, "FULL", [4], sources, "")[0] == "FULL"
