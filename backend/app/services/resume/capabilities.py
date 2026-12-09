"""
Optional Evidence-Based Assessment Capabilities (v2.2)
======================================================
Implements optional JD-specific evaluation modules:
  - Communication assessment (verifiable artifacts only; NO personality inference)
  - AI proficiency assessment (AI coding tools + AI engineering systems)

Every positive claim MUST cite verbatim quotes verified present in the source resume.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from app.services.resume.evidence import ResumeEvidence, _APPLIED, _NEGATED

# Communication evidence patterns (artifacts & collaborative actions, NOT subjective prose style)
_COMM_APPLIED_RE = re.compile(
    r"\b(?:authored|wrote|published|presented|communicated|facilitated|coordinated|"
    r"negotiated|aligned|mentored|trained|led|documented|reported|pitched|briefed)\b"
    r".{0,80}\b(?:documentation|docs|rfc|rfcs|design doc|spec|specs|whitepaper|"
    r"stakeholder\w*|clients?|executives?|leadership|cross[\s\-]functional|teams?|"
    r"presentations?|demos?|workshops?|talks?|conferences?|tutorials?|reports?|reviews?)\b",
    re.I,
)
_COMM_MENTION_RE = re.compile(
    r"\b(?:communication|stakeholder management|technical writing|documentation|public speaking|"
    r"client[\s\-]facing|cross[\s\-]functional|presentations?|mentorship|mentoring)\b",
    re.I,
)

# AI Proficiency patterns
_AI_ENG_RE = re.compile(
    r"\b(?:llm|llms|large language model\w*|rag|retrieval[\s\-]augmented|langchain|llamaindex|"
    r"fine[\s\-]tun\w*|prompt engineering|vector db|vector database|pinecone|chroma|qdrant|faiss|"
    r"hugging\s*face|transformers?|openai api|anthropic|ollama|pytorch|tensorflow|scikit[\s\-]learn|"
    r"agentic|mcp|model evaluation|evals|embeddings?)\b",
    re.I,
)
_AI_TOOLING_RE = re.compile(
    r"\b(?:github copilot|copilot|cursor|claude code|windsurf|aider|codex|cline|gemini cli|"
    r"chatgpt|ai coding assistant|ai[\s\-]assisted)\b",
    re.I,
)


def _assess_module_passages(
    resume_text: str,
    original_text: str,
    *,
    applied_re: re.Pattern,
    mention_re: re.Pattern,
    requirement_label: str,
    category_key: str,
    full_reason: str,
    partial_reason: str,
    mention_reason: str,
    none_reason: str,
    importance: str = "PREFERRED",
    effective_weight_percent: float = 0.0,
) -> Dict[str, Any]:
    passages = ResumeEvidence._passages(resume_text)
    norm_original = " ".join(original_text.split())

    applied_quotes: List[str] = []
    partial_quotes: List[str] = []
    mention_quotes: List[str] = []

    for section, passage in passages:
        if _NEGATED.search(passage):
            continue
        if " ".join(passage.split()) not in norm_original:
            continue
        has_verb = bool(_APPLIED.search(passage)) and section != "skills"
        if applied_re.search(passage):
            if has_verb:
                applied_quotes.append(passage)
            else:
                partial_quotes.append(passage)
        elif mention_re.search(passage):
            if has_verb:
                partial_quotes.append(passage)
            else:
                mention_quotes.append(passage)

    applied_quotes = list(dict.fromkeys(applied_quotes))[:3]
    partial_quotes = list(dict.fromkeys(partial_quotes))[:3]
    mention_quotes = list(dict.fromkeys(mention_quotes))[:2]

    if applied_quotes:
        return {
            "requirement": requirement_label,
            "category": "preferred",
            "eval_category": category_key,
            "importance": importance,
            "effective_weight_percent": effective_weight_percent,
            "status": "MET",
            "evidence_grade": "FULL",
            "score_weight": 1.0,
            "evidence_quote": applied_quotes[0],
            "evidence_quotes": applied_quotes,
            "quote_verified": True,
            "critical": importance == "CRITICAL",
            "reasoning": full_reason,
        }
    if partial_quotes:
        return {
            "requirement": requirement_label,
            "category": "preferred",
            "eval_category": category_key,
            "importance": importance,
            "effective_weight_percent": effective_weight_percent,
            "status": "PARTIALLY_MET",
            "evidence_grade": "PARTIAL",
            "score_weight": 0.5,
            "evidence_quote": partial_quotes[0],
            "evidence_quotes": partial_quotes,
            "quote_verified": True,
            "critical": importance == "CRITICAL",
            "reasoning": partial_reason,
        }
    if mention_quotes:
        return {
            "requirement": requirement_label,
            "category": "preferred",
            "eval_category": category_key,
            "importance": importance,
            "effective_weight_percent": effective_weight_percent,
            "status": "PARTIALLY_MET",
            "evidence_grade": "MENTION",
            "score_weight": 0.25,
            "evidence_quote": mention_quotes[0],
            "evidence_quotes": mention_quotes,
            "quote_verified": True,
            "critical": importance == "CRITICAL",
            "reasoning": mention_reason,
        }
    return {
        "requirement": requirement_label,
        "category": "preferred",
        "eval_category": category_key,
        "importance": importance,
        "effective_weight_percent": effective_weight_percent,
        "status": "NOT_EVIDENCED",
        "evidence_grade": "NO_EVIDENCE",
        "score_weight": 0.0,
        "evidence_quote": None,
        "evidence_quotes": [],
        "quote_verified": None,
        "critical": importance == "CRITICAL",
        "reasoning": none_reason,
    }


def assess_communication(
    resume_text: str,
    original_text: str,
    *,
    importance: str = "PREFERRED",
    effective_weight_percent: float = 0.0,
) -> Dict[str, Any]:
    """
    Assess evidence-based communication artifacts (RFCs, stakeholder collaboration,
    presentations, documentation, mentoring). Never predicts personality traits.
    """
    return _assess_module_passages(
        resume_text,
        original_text,
        applied_re=_COMM_APPLIED_RE,
        mention_re=_COMM_MENTION_RE,
        requirement_label="Communication & Stakeholder Collaboration (Optional Module)",
        category_key="communication",
        full_reason="Cited resume passages document applied technical communication (documentation, stakeholder collaboration, or presentations).",
        partial_reason="Resume indicates collaborative or documentation activity; verify scope during interview.",
        mention_reason="Communication-related skill is listed without applied work examples.",
        none_reason="No explicit communication artifacts (RFCs, stakeholder updates, presentations, or technical writing) found in resume.",
        importance=importance,
        effective_weight_percent=effective_weight_percent,
    )


def assess_ai_proficiency(
    resume_text: str,
    original_text: str,
    *,
    importance: str = "PREFERRED",
    effective_weight_percent: float = 0.0,
) -> Dict[str, Any]:
    """
    Assess evidence-based AI proficiency (AI coding workflows and/or LLM/ML engineering).
    """
    combined = re.compile(f"(?:{_AI_ENG_RE.pattern})|(?:{_AI_TOOLING_RE.pattern})", re.I)
    return _assess_module_passages(
        resume_text,
        original_text,
        applied_re=combined,
        mention_re=combined,
        requirement_label="AI Proficiency & Tooling (Optional Module)",
        category_key="ai_proficiency",
        full_reason="Cited resume passages demonstrate applied work with AI engineering frameworks or AI-assisted workflows.",
        partial_reason="Resume references AI tooling or coursework; verify hands-on depth in interview.",
        mention_reason="AI/LLM keyword listed in skills section without project/work application details.",
        none_reason="No verifiable evidence of AI tools or LLM/ML engineering found in resume.",
        importance=importance,
        effective_weight_percent=effective_weight_percent,
    )
