"""Neutral chronology and experience signals for recruiter verification."""
from datetime import date
import re

from app.services.resume.evidence import ResumeEvidence
from app.services.resume.profiler import _DATE_RANGE_RE, _parse_month_year

# Earliest public availability by year, rounded conservatively for year-only resumes.
PUBLIC_YEARS = {
    "Kubernetes": 2014,  # https://kubernetes.io/blog/2024/06/06/10-years-of-kubernetes/
    "GitHub Copilot": 2021,  # https://github.blog/news-insights/product-news/introducing-github-copilot-ai-pair-programmer/
    "ChatGPT": 2022,  # https://openai.com/index/chatgpt/
}
CLAIM = re.compile(r"(?:\bover\s+)?(\d+(?:\.\d+)?)\s*\+?\s+years?\s+(?:of\s+)?(?:professional\s+|work\s+|overall\s+)?experience\b", re.I)


def anomaly_signals(text: str, profile: dict) -> list[dict]:
    signals: dict[str, dict] = {}

    def flag(code: str, message: str) -> None:
        signals[code] = {"code": code, "message": message}

    roles = profile.get("work_history") or []
    years = profile.get("total_experience_years") or 0
    claims = [float(match.group(1)) for section, line in ResumeEvidence._passages(text)
              if section in ("", "non_work_headers") for match in CLAIM.finditer(line)]
    if roles and claims and max(claims) - years >= 1:
        flag("tenure_claim", "The stated overall experience exceeds the time documented by dated roles. Verify the dates or omitted work.")

    for section, line in ResumeEvidence._passages(text):
        if section != "experience":
            continue
        for match in _DATE_RANGE_RE.finditer(line):
            try:
                start, end = (_parse_month_year(value) for value in match.groups())
            except ValueError:
                continue
            if start and end and start > end:
                flag("reversed_dates", "An employment date range ends before its start. Verify the date range.")

    full_time = []
    for role in roles:
        try:
            start = date.fromisoformat(role.get("start_date") or "")
            end = date.fromisoformat(role.get("end_date") or "")
        except ValueError:
            continue
        description = role.get("description") or ""
        # Look for an explicit employment type in the role header or at the start of the body.
        if re.search(r"\bfull[ -]time\b", (role.get("title") or "") + " " + description[:90], re.I):
            full_time.append((start, end))
        for technology, year in PUBLIC_YEARS.items():
            if end.year < year and re.search(rf"(?<!\w){re.escape(technology)}(?!\w)", description, re.I):
                flag("technology_dates", "A dated role mentions a technology before its recorded public release year. Verify the role and technology dates.")
    full_time.sort()
    if any(next_start < end for index, (_, end) in enumerate(full_time) for next_start, _ in full_time[index + 1:]):
        flag("overlapping_full_time", "Two roles marked full-time have overlapping dates. Verify the employment arrangements.")
    return list(signals.values())
