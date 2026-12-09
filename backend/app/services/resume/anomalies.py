"""
Anomaly Detection for Resume Claims & Timelines (v2.2)
======================================================
Produces strictly non-scoring ReviewSignal dicts to alert recruiters about factual
inconsistencies worth verifying in an interview:
  - Claimed summary tenure vs. computed interval-unioned job/internship tenure
  - Chronological anomalies (future end dates, inverted dates)
  - Technology release-age plausibility (e.g., claiming 10 years of FastAPI released in 2018)

IMPORTANT:
  - Career gaps are NEVER flagged as negative anomalies.
  - Review signals NEVER deduct points from overall_score or alter match_tier.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Optional

_CLAIMED_YEARS_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[a-zA-Z\s,/&-]{0,40})?\bexperience\b",
    re.I,
)

# Public initial release years for major modern technologies (conservative buffer applied)
_TECH_RELEASE_YEARS: Dict[str, int] = {
    "fastapi": 2018,
    "kubernetes": 2014,
    "k8s": 2014,
    "docker": 2013,
    "react": 2013,
    "next.js": 2016,
    "nextjs": 2016,
    "pytorch": 2016,
    "tensorflow": 2015,
    "langchain": 2022,
    "llamaindex": 2022,
    "rust": 2015,
    "typescript": 2012,
    "snowflake": 2014,
    "terraform": 2014,
    "graphql": 2015,
    "svelte": 2016,
    "tailwind": 2017,
}

_TECH_YEARS_CLAIM_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:experience\s+(?:with|in)\s+)?"
    r"(" + "|".join(re.escape(k) for k in sorted(_TECH_RELEASE_YEARS, key=len, reverse=True)) + r")\b",
    re.I,
)


def detect_resume_anomalies(
    resume_text: str,
    parsed_profile: Optional[Dict[str, Any]],
    *,
    current_year: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Scan parsed resume text and profile for objective date/claim discrepancies.
    Returns a list of ReviewSignal dicts (severity="info"|"warning", message, details).
    """
    if not resume_text:
        return []

    today = date.today()
    ref_year = current_year or today.year
    signals: List[Dict[str, Any]] = []
    profile = parsed_profile or {}
    computed_years = float(profile.get("total_experience_years") or 0.0)
    work_history = profile.get("work_history") or []

    # 1. Claimed overall experience vs. dated job+internship tenure
    claimed_matches = []
    for m in _CLAIMED_YEARS_RE.finditer(resume_text):
        try:
            yrs = float(m.group(1))
            if 0 < yrs <= 50:
                claimed_matches.append((yrs, m.group(0)))
        except ValueError:
            pass

    if claimed_matches:
        max_claimed, claim_phrase = max(claimed_matches, key=lambda x: x[0])
        if max_claimed - computed_years >= 2.0 and (computed_years > 0 or len(work_history) == 0):
            signals.append({
                "type": "tenure_claim_mismatch",
                "severity": "warning",
                "message": (
                    f"Resume states '{claim_phrase}' ({max_claimed:g}y), while verified job/internship "
                    f"date ranges sum to {computed_years:.1f}y. Confirm full career timeline in interview."
                ),
                "details": {
                    "claimed_years": max_claimed,
                    "computed_years": computed_years,
                },
            })

    # 2. Future dates in work history
    for entry in work_history:
        end_iso = entry.get("end_date")
        start_iso = entry.get("start_date")
        role_label = entry.get("title") or entry.get("company") or "Listed role"
        if end_iso:
            try:
                end_d = date.fromisoformat(end_iso)
                if end_d > today and (end_d - today).days > 45:
                    signals.append({
                        "type": "future_work_date",
                        "severity": "warning",
                        "message": f"Role '{role_label}' lists a future end date ({end_iso}). Verify employment dates.",
                        "details": {"end_date": end_iso, "role": role_label},
                    })
                if start_iso:
                    start_d = date.fromisoformat(start_iso)
                    if start_d > end_d:
                        signals.append({
                            "type": "inverted_work_date",
                            "severity": "warning",
                            "message": f"Role '{role_label}' has start date ({start_iso}) after end date ({end_iso}).",
                            "details": {"start_date": start_iso, "end_date": end_iso},
                        })
            except ValueError:
                pass

    # 3. Technology release-age plausibility check (allow +1y beta/early-adopter buffer)
    seen_techs = set()
    for m in _TECH_YEARS_CLAIM_RE.finditer(resume_text):
        try:
            yrs = float(m.group(1))
            tech_raw = m.group(2)
            tech_key = tech_raw.lower()
            release_year = _TECH_RELEASE_YEARS.get(tech_key)
            if release_year and tech_key not in seen_techs:
                max_possible = (ref_year - release_year) + 1
                if yrs > max_possible:
                    seen_techs.add(tech_key)
                    signals.append({
                        "type": "technology_timeline_check",
                        "severity": "warning",
                        "message": (
                            f"Resume claims {yrs:g}+ years with '{tech_raw}' "
                            f"(released ~{release_year}, ~{ref_year - release_year} years ago). "
                            "Clarify scope and exact tooling history."
                        ),
                        "details": {"technology": tech_raw, "claimed_years": yrs, "release_year": release_year},
                    })
        except ValueError:
            pass

    return signals
