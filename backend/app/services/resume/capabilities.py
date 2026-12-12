"""Verify optional capabilities using factual, cited resume activities."""
import re

from app.services.resume.evidence import _APPLIED, _NEGATED
from app.services.resume.evaluator import scan_for_injection

COMMUNICATION = re.compile(r"\b(?:documentation|documented|reports?|rfcs?|present\w*|stakeholders?|client\W+facing|"
                           r"mentored|mentoring|published|publications?|talks?|technical writing)\b", re.I)
AI_TOOL = re.compile(r"\b(?:github\s+copilot|cursor|windsurf|claude\s+code|codex|chatgpt|ai\W+assisted|"
                     r"ai\W+coding\s+(?:tools?|assistant))\b", re.I)
AI_ENGINEERING = re.compile(r"\b(?:rag|retrieval.augmented generation|llms?|fine.tun\w*|"
                            r"(?:model|agent) (?:evaluation|orchestration)|training pipelines?)\b", re.I)
ACTIVITY = re.compile(r"\b(?:authored|documented|presented|published|reported|mentored|briefed|trained|validated)\b", re.I)


def assess_capability(criterion: dict, grade: str, ids: list[int], sources: dict, reason: str):
    category = criterion.get("competency")
    if category not in {"communication", "ai_proficiency"} or grade == "NO_EVIDENCE":
        return grade, ids, reason
    text = criterion["text"]
    if category == "communication":
        pattern = COMMUNICATION
    else:
        tool, engineering = AI_TOOL.search(text), AI_ENGINEERING.search(text)
        pattern = AI_TOOL if tool and not engineering else AI_ENGINEERING if engineering and not tool else re.compile(
            f"(?:{AI_TOOL.pattern})|(?:{AI_ENGINEERING.pattern})", re.I)
    matches = [key for key in ids if pattern.search(sources[key]["source"]) and not
               (_NEGATED.search(sources[key]["source"]) or scan_for_injection(sources[key]["source"]))]
    if not matches:
        return "NO_EVIDENCE", [], "The cited passages do not document the requested capability."
    applied = [key for key in matches if sources[key]["section"] != "skills" and
               (_APPLIED.search(sources[key]["source"]) or ACTIVITY.search(sources[key]["source"]))]
    if not applied or grade == "MENTION":
        return "MENTION", matches, "The resume names the capability. Verify an applied example and the candidate’s contribution."
    return grade, applied, reason if set(applied) == set(ids) else "Verified passages document applied work in this capability."
