"""The LangGraph workflow. See docs/DESIGN.md for the diagram."""

import hashlib
import json
import sqlite3
from collections.abc import Callable
from datetime import date

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from roleradar import models
from roleradar.evidence import match_resume
from roleradar.experience import years_asked, years_needed
from roleradar.grounding import check_job_details
from roleradar.intake import (
    MAX_TEXT,
    clean_url,
    expired_reason,
    is_too_old,
    job_id,
    role_key,
    shortlist,
    wrong_level,
)
from roleradar.llm import LLM
from roleradar.models import (
    MATCH_VERSION,
    RULES_VERSION,
    IntakeState,
    JobState,
    Match,
    Preferences,
    RawJob,
)
from roleradar.pay import stated_pay
from roleradar.safety import withhold_instructions
from roleradar.scoring import recommend, score_job, skill_gaps
from roleradar.sources import Collected

# Only these types may be restored from a saved thread.
_SAVED_TYPES = [
    ("roleradar.models", name)
    for name, item in vars(models).items()
    if isinstance(item, type) and item.__module__ == "roleradar.models"
]


def make_checkpointer(connection: sqlite3.Connection) -> SqliteSaver:
    return SqliteSaver(connection, serde=JsonPlusSerializer(allowed_msgpack_modules=_SAVED_TYPES))


def forget_resume(checkpointer: SqliteSaver, name: str) -> set[str]:
    """Delete the saved scorings that contain this resume's text. Returns the `inputs_id` of each."""
    with checkpointer.cursor() as cursor:
        found = cursor.execute(
            "SELECT thread_id FROM checkpoints WHERE instr(checkpoint, ?1) > 0"
            " UNION SELECT thread_id FROM writes WHERE instr(value, ?1) > 0",
            (name.encode(),),
        ).fetchall()
    for (thread,) in found:
        checkpointer.delete_thread(thread)
    with checkpointer.lock:
        checkpointer.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()  # SQLite's log has a copy too.
    return {thread.rsplit("-", 1)[1] for (thread,) in found}


def inputs_id(state: JobState, llm_name: str) -> str:
    """Identifies the resumes and settings behind a score. Any change means scoring again."""
    # Your years of experience grow every month. That alone is no reason to read every job again.
    preferences = state["preferences"].model_dump(mode="json", exclude={"years"})
    inputs = [preferences, *(item.model_dump(mode="json", exclude={"links"}) for item in (state["scoring"], *state["resumes"]))]
    text = json.dumps([MATCH_VERSION, RULES_VERSION, llm_name, *inputs])
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def build_intake_graph(
    fetch: Callable[[], Collected],
    preferences: Preferences,
    limit: int,
    today: date,
    known: Callable[[RawJob], str | None] = lambda _job: None,
) -> CompiledStateGraph:
    """`known` says why a job does not need looking at again, for example because you applied."""

    def collect(state: IntakeState) -> IntakeState:
        found = fetch()
        jobs = [job.model_copy(update={"url": clean_url(job.url)}) for job in found.jobs]
        return {"collected": [job for job in jobs if job.text.strip()], "problems": found.problems}

    def remove_duplicates_and_expired(state: IntakeState) -> IntakeState:
        new_jobs, skipped, seen, too_old = [], [], set(), 0
        role_sources: dict[tuple[str, str], str] = {}
        for job in state["collected"]:
            first_line = next(line.strip() for line in job.text.splitlines() if line.strip())
            label = first_line.removeprefix("Title:").strip()[:60]
            keys = {job_id(job), job.url} - {None}
            if reason := known(job):
                skipped.append(f"{label}: {reason}.")
            elif keys & seen or role_sources.get(role_key(job), job.source) != job.source:
                skipped.append(f"{label}: listed more than once.")
            elif reason := expired_reason(job.text, today):
                skipped.append(f"{label}: expired, {reason}.")
            elif is_too_old(job.posted_on, today):
                too_old += 1
            elif len(job.text) > MAX_TEXT:
                skipped.append(f"{label}: too long to be one job description.")
            else:
                new_jobs.append(job)
            seen |= keys
            if role := role_key(job):
                role_sources.setdefault(role, job.source)
        return {"new_jobs": new_jobs, "skipped": skipped, "too_old": too_old}

    def shortlist_by_preferences(state: IntakeState) -> IntakeState:
        found = state["new_jobs"]
        fitting = shortlist(found, preferences)
        suitable = [job for job in fitting if not wrong_level(job, preferences)]
        chosen_now = suitable[:limit]
        return {
            "new_jobs": chosen_now,
            "unsuitable": len(found) - len(fitting),
            "too_senior": len(fitting) - len(suitable),
            "left_for_later": len(suitable) - len(chosen_now),
        }

    graph = StateGraph(IntakeState)
    graph.add_node("collect", collect)
    graph.add_node("remove_duplicates_and_expired", remove_duplicates_and_expired)
    graph.add_edge(START, "collect")
    graph.add_edge("collect", "remove_duplicates_and_expired")
    graph.add_node("shortlist", shortlist_by_preferences)
    graph.add_edge("remove_duplicates_and_expired", "shortlist")
    graph.add_edge("shortlist", END)
    return graph.compile()


def build_job_graph(llm: LLM, checkpointer: SqliteSaver, today: date) -> CompiledStateGraph:
    def extract(state: JobState) -> JobState:
        lines, removed = withhold_instructions(state["job"].text.splitlines())
        text = "\n".join(lines)
        warnings = [f"Ignored an instruction hidden in the job: '{sentence}'" for sentence in removed]
        for resume in state["resumes"]:
            _, removed = withhold_instructions(resume.lines)
            warnings += [f"Ignored an instruction hidden in {resume.name}: '{sentence}'" for sentence in removed]
        details, dropped = check_job_details(llm.extract_job(text), text)
        warnings += dropped
        return {"details": details, "warnings": warnings}

    def find_evidence(state: JobState) -> JobState:
        return {"evidence": [match_resume(state["details"], resume, today) for resume in state["resumes"]]}

    def score(state: JobState) -> JobState:
        return {
            "scores": [
                score_job(state["details"], evidence, state["preferences"], state["scoring"])
                for evidence in state["evidence"]
            ]
        }

    def recommend_resume(state: JobState) -> JobState:
        return {"recommendation": recommend(state["scores"], state["evidence"])}

    steps = {
        "extract": extract,
        "find_evidence": find_evidence,
        "score": score,
        "recommend": recommend_resume,
    }
    graph = StateGraph(JobState)
    previous = START
    for name, step in steps.items():
        graph.add_node(name, step)
        graph.add_edge(previous, name)
        previous = name
    graph.add_edge(previous, END)
    return graph.compile(checkpointer=checkpointer)


def match_from(state: JobState, scored_with: str, today: date) -> Match:
    resume, evidence, card = chosen(state)
    job, details = state["job"], state["details"]
    title = job.title or details.title or "Untitled role"
    asked = years_asked(job.text, details.min_years)
    return Match(
        job_id=state["job_id"],
        inputs_id=scored_with,
        title=title,
        company=job.company or details.company or "Unknown company",
        url=job.url,
        source=job.source,
        score=card.score,
        verdict=card.verdict,
        resume_name=resume.name,
        gaps=skill_gaps(evidence),
        matched=[" or ".join(m.requirement.any_of) for m in evidence.matches if m.evidence],
        place=details.location or job.place,
        found_on=today,
        partial=job.partial,
        work_mode=details.work_mode,
        experience=asked.text if asked else None,
        years_needed=years_needed(title, asked),
        salary=stated_pay(details),
        posted_on=job.posted_on,
        emailed_on=job.emailed_on,
        closes_on=job.closes_on,
    )


def chosen(state: JobState) -> tuple[models.Resume, models.ResumeEvidence, models.ScoreCard]:
    """The recommended resume with its evidence and score."""
    name = state["recommendation"].resume_name
    return (
        next(r for r in state["resumes"] if r.name == name),
        next(e for e in state["evidence"] if e.resume_name == name),
        next(s for s in state["scores"] if s.resume_name == name),
    )
