"""Same-job comparison of substantive work and project descriptions."""
import re

from app.services.resume.evidence import ResumeEvidence, _APPLIED

BOILERPLATE = re.compile(r"references available|job responsibilities included|duties included|"
                         r"responsible for various tasks|duties as assigned|all rights reserved", re.I)


def work_bullets(text: str) -> set[tuple[str, ...]]:
    bullets = set()
    for section, passage in ResumeEvidence._passages(text):
        if section not in {"experience", "projects"} or BOILERPLATE.search(passage) or not _APPLIED.search(passage):
            continue
        words = tuple(re.findall(r"[\w+#]+", passage.casefold()))
        if len(words) >= 9:
            bullets.add(words)
    return bullets


def _shingles(bullets: set[tuple[str, ...]]) -> set[tuple[str, ...]]:
    return {words[index:index + 5] for words in bullets for index in range(len(words) - 4)}


def similarity_signals(text: str, peers: list[tuple[str, str]]) -> list[dict]:
    bullets = work_bullets(text)
    shingles = _shingles(bullets)
    if not shingles:
        return []
    results = []
    for candidate_id, peer_text in peers:
        peer_bullets = work_bullets(peer_text)
        other = _shingles(peer_bullets)
        shared = len(shingles & other)
        if len(bullets & peer_bullets) >= 3 or (shared >= 10 and shared / len(shingles | other) >= .65):
            results.append({"code": "work_text_overlap",
                            "message": "Substantive work or project text overlaps with another resume for this JD. Verify the context.",
                            "related_candidate_id": candidate_id})
    return results
