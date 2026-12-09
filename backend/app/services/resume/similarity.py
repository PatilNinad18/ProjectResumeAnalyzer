"""
Same-JD Content Similarity & Overlap Detection (v2.2)
=====================================================
Detects substantial textual overlap across distinct candidate resumes uploaded to
the SAME job_description_id (cross-JD comparisons are explicitly out of scope).

Design safeguards:
  - Similarity alone is NEVER treated as proof of plagiarism.
  - NEVER deducts points or modifies match_tier.
  - Filters out standard resume headers, contact lines, degree/cert titles, and boilerplate.
  - Only compares work-experience and project bullets/sentences across distinct file hashes.
  - In Blind Mode, references only anonymized candidate IDs (Candidate <id[:8]>).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.resume.profiler import _SECTION_HEADERS

_BOILERPLATE_BULLETS = {
    "curriculum vitae",
    "professional summary",
    "work experience",
    "professional experience",
    "technical skills",
    "education background",
    "references available upon request",
}


def _normalize_bullet(line: str) -> str:
    clean = re.sub(r"^\s*[-•*▪\d.)]+\s*", "", line).strip().lower()
    clean = re.sub(r"[^\w\s]", " ", clean)
    return re.sub(r"\s+", " ", clean).strip()


def _extract_work_bullets(text: str) -> List[str]:
    """
    Extract substantive multi-word bullets/sentences (> 6 words) primarily from
    experience and project sections, excluding boilerplate headers & skill lists.
    """
    if not text:
        return []
    bullets: List[str] = []
    in_ignored_section = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _SECTION_HEADERS["education"].match(line) or _SECTION_HEADERS["skills"].match(line):
            in_ignored_section = True
            continue
        if _SECTION_HEADERS["experience"].match(line) or _SECTION_HEADERS["projects"].match(line):
            in_ignored_section = False
            continue
        if in_ignored_section:
            continue

        norm = _normalize_bullet(line)
        if not norm or norm in _BOILERPLATE_BULLETS:
            continue
        if norm.startswith(("skills ", "technologies ", "languages ", "email ", "phone ")):
            continue
        if len(norm.split()) >= 7:
            bullets.append(norm)
    return list(dict.fromkeys(bullets))


def _shingles(bullets: List[str], n: int = 5) -> Set[Tuple[str, ...]]:
    shingles: Set[Tuple[str, ...]] = set()
    for b in bullets:
        toks = b.split()
        if len(toks) < n:
            continue
        for i in range(len(toks) - n + 1):
            shingles.add(tuple(toks[i : i + n]))
    return shingles


def detect_same_jd_similarity(
    target_resume_id: str,
    target_text: str,
    target_file_hash: Optional[str],
    peer_resumes: List[Dict[str, Any]],
    *,
    jaccard_threshold: float = 0.65,
    min_exact_bullets: int = 3,
    blind_mode: bool = False,
) -> List[Dict[str, Any]]:
    """
    Compare target candidate's work/project bullets against peer resumes in the SAME JD.
    Each entry in peer_resumes should provide:
      { "id": str, "file_hash": str | None, "candidate_name": str | None, "parsed_text": str | None }
    Returns non-scoring ReviewSignal dicts.
    """
    target_bullets = _extract_work_bullets(target_text)
    if len(target_bullets) < 2:
        return []

    target_set = set(target_bullets)
    target_shingles = _shingles(target_bullets)
    signals: List[Dict[str, Any]] = []

    for peer in peer_resumes:
        peer_id = str(peer.get("id") or "")
        if not peer_id or peer_id == target_resume_id:
            continue
        peer_hash = peer.get("file_hash")
        if target_file_hash and peer_hash and peer_hash == target_file_hash:
            continue  # Same file is a duplicate upload, handled by deduplication
        peer_text = peer.get("parsed_text") or ""
        if not peer_text:
            continue

        peer_bullets = _extract_work_bullets(peer_text)
        if len(peer_bullets) < 2:
            continue

        exact_overlap = len(target_set & set(peer_bullets))
        peer_shingles = _shingles(peer_bullets)
        jaccard = 0.0
        if target_shingles and peer_shingles:
            union_len = len(target_shingles | peer_shingles)
            if union_len > 0:
                jaccard = len(target_shingles & peer_shingles) / union_len

        if jaccard >= jaccard_threshold or exact_overlap >= min_exact_bullets:
            pct = round(max(jaccard, exact_overlap / max(len(target_set), 1)) * 100)
            peer_label = (
                f"Candidate {peer_id[:8]}"
                if blind_mode or not peer.get("candidate_name")
                else f"{peer['candidate_name']} ({peer_id[:8]})"
            )
            signals.append({
                "type": "content_similarity",
                "severity": "warning",
                "message": (
                    f"Notable work/project text overlap (~{pct}%, {exact_overlap} matching bullet(s)) "
                    f"with {peer_label} in this JD. Similarity is not proof of plagiarism — may reflect "
                    "shared team/capstone projects or template reuse. Verify individual contribution in interview."
                ),
                "details": {
                    "peer_resume_id": peer_id,
                    "overlap_percent": pct,
                    "exact_matching_bullets": exact_overlap,
                    "jaccard_5gram": round(jaccard, 3),
                },
            })

    return signals
