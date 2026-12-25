"""Scores a job out of 100 with plain Python rules. The LLM is never involved."""

import re
from dataclasses import dataclass
from typing import Literal

from roleradar.models import (
    JobDetails,
    Preferences,
    Recommendation,
    RequirementMatch,
    ResumeEvidence,
    ScoreCard,
    ScorePart,
    ScoringConfig,
    WorkMode,
)
from roleradar.places import is_in
from roleradar.roles import role_fit

ENOUGH_MUST_HAVES = 3  # With fewer, the job says too little about its skills to earn all the points.
_PERIODS_PER_YEAR = {"year": 1, "month": 12, "hour": 2080}


@dataclass
class _Part:
    """How well one part matches, from 0 to 1. None unless status is 'scored'."""

    status: Literal["scored", "unknown", "not_applicable"]
    note: str
    match: float = 0.0


def score_job(
    details: JobDetails, evidence: ResumeEvidence, preferences: Preferences, config: ScoringConfig
) -> ScoreCard:
    parts = {
        "must_have_skills": _must_haves(evidence.matches, config.rules.unknown_credit),
        "experience": _experience(details, evidence),
        "nice_to_have_skills": _skills(evidence.matches, must_have=False),
        "title": _title(details, preferences),
        "location": _location(details, preferences),
        "salary": _salary(details, preferences),
    }
    weights = config.weights.model_dump()
    # Parts that do not apply are removed and the others scale up to 100.
    applicable = sum(weights[name] for name, part in parts.items() if part.status != "not_applicable")
    scale = 100 / applicable if applicable else 0

    rows = []
    for name, part in parts.items():
        max_points = 0.0 if part.status == "not_applicable" else weights[name] * scale
        share = config.rules.unknown_credit if part.status == "unknown" else part.match
        rows.append(
            ScorePart(
                name=name,
                status=part.status,
                points=round(max_points * share, 1),
                max_points=round(max_points, 1),
                note=part.note,
            )
        )
    score = min(100.0, round(sum(row.points for row in rows), 1))
    known = sum(weights[name] for name, part in parts.items() if part.status == "scored")
    coverage = known / applicable if applicable else 0.0
    return ScoreCard(
        resume_name=evidence.resume_name,
        score=score,
        coverage=round(coverage, 2),
        verdict=_verdict(score, coverage, config),
        parts=rows,
    )


def _verdict(score: float, coverage: float, config: ScoringConfig) -> str:
    if coverage < config.rules.min_coverage:
        return "not enough information"
    if score >= config.rules.strong_match:
        return "strong match"
    return "possible match" if score >= config.rules.possible_match else "weak match"


def _skills(matches: list[RequirementMatch], *, must_have: bool) -> _Part:
    wanted = [m for m in matches if m.requirement.must_have == must_have]
    if not wanted:
        # A job with must-haves but no nice-to-haves is normal. No requirements at all is vague.
        if matches and not must_have:
            return _Part("not_applicable", "The job lists no nice-to-haves.")
        return _Part("unknown", "The job does not list any.")
    met = sum(1 for m in wanted if m.evidence)
    return _Part("scored", f"{met} of {len(wanted)} have resume evidence.", met / len(wanted))


def _must_haves(matches: list[RequirementMatch], unknown_credit: float) -> _Part:
    part = _skills(matches, must_have=True)
    listed = sum(1 for m in matches if m.requirement.must_have)
    if part.status == "scored" and listed < ENOUGH_MUST_HAVES:
        usual = (part.match * listed + unknown_credit * (ENOUGH_MUST_HAVES - listed)) / ENOUGH_MUST_HAVES
        part.match = min(part.match, usual)
        part.note += " It names few skills, so this counts for less."
    return part


def _experience(details: JobDetails, evidence: ResumeEvidence) -> _Part:
    required, years = details.min_years, evidence.years.years
    if required is None:
        return _Part("unknown", "The job does not state years of experience.")
    if years is None:
        return _Part("scored", f"The job asks for {required:g} years. The resume shows no dates to prove it.")
    match = min(1.0, years / required) if required > 0 else 1.0
    return _Part("scored", f"The job asks for {required:g} years. The resume shows {years:g}.", match)


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9+#]+", text.lower()))


def title_match(job_title: str, preferences: Preferences) -> float:
    return max((role_fit(job_title, title) for title in preferences.titles), default=0.0)


def _title(details: JobDetails, preferences: Preferences) -> _Part:
    if not preferences.titles:
        return _Part("not_applicable", "You set no preferred titles.")
    if not details.title:
        return _Part("unknown", "The job does not state a title.")
    best = max(preferences.titles, key=lambda title: role_fit(details.title, title))
    return _Part("scored", f"'{details.title}' compared with your '{best}'.", role_fit(details.title, best))


def _location(details: JobDetails, preferences: Preferences) -> _Part:
    """Work mode and place are worth half each. Remote jobs with no stated place use mode only."""
    checks: list[float] = []
    notes: list[str] = []
    missing = False
    if preferences.work_modes:
        if details.work_mode:
            checks.append(float(details.work_mode in preferences.work_modes))
            notes.append(f"{details.work_mode.value} {'fits' if checks[-1] else 'is not in your work modes'}")
        else:
            missing = True
            notes.append("work mode not stated")
    if preferences.locations:
        if details.location:
            wanted = [place for place in preferences.locations if is_in(details.location, place)]
            checks.append(float(bool(wanted)))
            notes.append(f"{details.location} {'fits' if wanted else 'is not in your locations'}")
        elif details.work_mode != WorkMode.REMOTE:
            missing = True
            notes.append("place not stated")
    note = "; ".join(notes) + "."
    note = note[0].upper() + note[1:]
    if checks:
        return _Part("scored", note, sum(checks) / len(checks))
    if missing:
        return _Part("unknown", note)
    return _Part("not_applicable", "You set no location preference that applies.")


def _salary(details: JobDetails, preferences: Preferences) -> _Part:
    if preferences.min_salary is None:
        return _Part("not_applicable", "You set no minimum salary.")
    offered = details.salary_max or details.salary_min
    if not offered or not details.salary_period or not details.salary_currency:
        return _Part("unknown", "The job does not state a full salary (amount, currency and period).")
    if details.salary_currency.upper() != preferences.currency.upper():
        return _Part("unknown", f"Paid in {details.salary_currency}, so not compared with {preferences.currency}.")
    yearly = offered * _PERIODS_PER_YEAR[details.salary_period]
    # Full points at your minimum, falling to zero at 20% below it.
    match = min(1.0, max(0.0, (yearly / preferences.min_salary - 0.8) / 0.2))
    note = f"Up to {yearly:,.0f} {preferences.currency} a year. Your minimum is {preferences.min_salary:,.0f}."
    return _Part("scored", note, match)


def skill_gaps(evidence: ResumeEvidence) -> list[str]:
    """Requirements with no resume evidence, must-haves first."""
    missing = sorted((m for m in evidence.matches if not m.evidence), key=lambda m: not m.requirement.must_have)
    return [" or ".join(m.requirement.any_of) for m in missing]


def gaps(details: JobDetails, evidence: ResumeEvidence) -> list[str]:
    """What the job asks for and the resume does not show, must-haves first."""
    found = skill_gaps(evidence)
    required, years = details.min_years, evidence.years.years
    if required and (years is None or years < required):
        shown = "no dated experience" if years is None else f"{years:g}"
        found.append(f"{required:g} years of experience (resume shows {shown})")
    return found


def recommend(scores: list[ScoreCard], evidence: list[ResumeEvidence]) -> Recommendation:
    """Pick the best-scoring resume and say what sets it apart."""

    def met(name: str) -> dict[str, bool]:
        entry = next(e for e in evidence if e.resume_name == name)
        return {" or ".join(m.requirement.any_of): m.requirement.must_have for m in entry.matches if m.evidence}

    ranked = sorted(scores, key=lambda s: (-s.score, -sum(met(s.resume_name).values())))
    best = ranked[0]
    if len(ranked) == 1:
        return Recommendation(resume_name=best.resume_name, reason="It is the only resume you provided.")
    second = ranked[1]
    reason = f"It scores {best.score:g}, against {second.score:g} for {second.resume_name}."
    if best.score == second.score:
        reason = f"It ties with {second.resume_name} at {best.score:g}."
    if only_here := [name for name in met(best.resume_name) if name not in met(second.resume_name)]:
        reason += f" Only this one shows evidence for {', '.join(only_here)}."
    return Recommendation(resume_name=best.resume_name, reason=reason)
