"""What kind of work a job title names, so that a DevOps Engineer job fits someone who wants to be a Cloud Engineer."""

import re
from functools import lru_cache

# A title that names one of these is that job and nothing else: "Sales Engineer, Cloud" is a sales job.
_ONLY = {
    "sales": r"(?:pre-?)?sales|gtm|go-to-market|account (?:executive|manager)|business development|customer success"
    r"|solutions? (?:engineer|consultant)",
    "marketing": r"marketing|seo",
    "teaching": r"trainer|instructor|teacher|tutor|faculty|annotat\w*|reviewer|evaluat\w*|rater",
    "nursing": r"nurses?|nursing",
    "testing": r"test\w*|qa|sdet|quality",
    "mechanical": r"mechanical",
    "electrical": r"electrical|plc|scada",
    "hardware": r"hardware|firmware|embedded",
    "civil": r"civil",
    "business software": r"salesforce|sap|oracle|servicenow|workday|netsuite|dynamics|power ?bi|power apps",
}
# These count only in the job itself: "AI Engineer - Finance" builds AI, but a "Finance Analyst" does not.
_ONLY_AS_THE_JOB = {
    "management": r"manager|management|director|head of|vice president|vp|chief|scrum master|coordinator",
    "finance": r"audit\w*|finance|financial|accountant|payroll|tax",
    "legal": r"legal",
    "hiring": r"recruit\w*|talent|human resources|hr",
    "data": r"data|analytics|scientist|database|dba",
    "design": r"designer|ux|creative|editor|animator|illustrator",
}
# A title can name several of these: "AI Platform Engineer".
_ALSO = {
    "cloud": r"cloud\w*|dev ?ops|devsecops|sre|site reliability|platform engineer\w*|infrastructure|aws|azure|gcp|kubernetes"
    r"|production engineer|systems? (?:reliability|administrator)|mlops",
    "ai": r"ai|artificial intelligence|gen ?ai|generative|llms?|agentic|automation|rpa",
    "machine learning": r"machine learning|ml|mlops|deep learning",
    "security": r"security|soc|devsecops",
    "mobile": r"android|ios|mobile|flutter|react native",
    "frontend": r"front[ -]?end|ui",
    "software": r"software|developer|programmer|sde|back[ -]?end|full[ -]?stack|web",
}
# In "Software Engineer, DevOps" the last word is the job, but in "Software Engineer, AI Tools" it is the product.
_AFTER_COMMA = re.compile(r"\b(?:dev ?ops|devsecops|sre|site reliability|(?:cloud )?infrastructure)\b", re.IGNORECASE)
# Two jobs of these kinds may have nothing else in common, as a Project Manager and an Office Manager. So their words decide.
_WIDE = {"management", "business software"}
_APART = ("mobile", "frontend")  # Different work from other software jobs.

_BUILDS = {"engineer", "engineers", "developer", "developers", "administrator", "admin", "architect", "programmer",
           "builder", "sre", "devops"}  # fmt: skip
_ADVISES = {"analyst", "consultant", "specialist", "associate", "officer", "strategist", "advocate", "writer"}
# Words that do not say what the work is.
_LEVELS = {"senior", "sr", "junior", "jr", "lead", "staff", "principal", "associate", "technical", "i", "ii", "iii", "iv",
           "1", "2", "3", "4"}  # fmt: skip

# Other names for the same work, to search with.
_ALSO_CALLED = {
    "cloud": ["Cloud Engineer", "AWS Engineer", "DevOps Engineer", "Site Reliability Engineer", "Platform Engineer"],
    "ai": ["AI Engineer", "AI Automation", "Automation Engineer"],
    "software": ["Software Engineer", "Backend Engineer", "Full Stack Developer"],
}
SAME_KIND = 0.7  # The same kind of work under another name.


@lru_cache(maxsize=20_000)  # Many jobs share a title, and each is asked about often.
def kinds(title: str) -> set[str]:
    """Empty if the title does not say, as in "Consultant"."""
    job = _job_part(title)
    if only := _find(_ONLY, title) | _find(_ONLY_AS_THE_JOB, job):
        return only - _WIDE or only  # A "Marketing Manager" does marketing.
    found = _find(_ALSO, job)
    return found | {"cloud"} if _AFTER_COMMA.search(title) else found


def role_fit(job_title: str, wanted: str) -> float:
    """From 0, a different job, to 1, every word of the title you want."""
    offered, asked = _words(_job_part(job_title)), _words(wanted)
    asked = asked - {"senior", "sr", "junior", "jr"} or asked  # A "Senior Merchandiser" can also do a "Merchandiser" job.
    shared = len(asked & offered) / max(1, len(asked))
    job, yours = kinds(job_title), kinds(wanted)
    if not job or not yours:
        return shared
    other_work = any(kind in _find(_ALSO, job_title) and kind not in yours for kind in _APART)
    if other_work or not job & yours:
        return 0.0
    # An "AI Policy Analyst" does not do an engineer's work, but a "Cloud Consultant" may.
    advises = bool(asked & _BUILDS) and bool(offered & _ADVISES) and not offered & _BUILDS
    if advises and not asked - _BUILDS <= offered:
        return 0.0
    return max(shared, SAME_KIND) if job & yours - _WIDE else shared


def names_a_job(text: str) -> bool:
    return bool(_words(text) & (_BUILDS | _ADVISES | {"manager", "scientist", "designer", "intern", "lead", "director"}))


def is_other_work(job_title: str, wanted: list[str]) -> bool:
    """True for a sales or audit job, say, when none of the titles you want is one."""
    job = kinds(job_title) - set(_ALSO)
    return bool(job) and not any(job & kinds(title) for title in wanted)


def search_terms(titles: list[str], most: int = 8) -> list[str]:
    """The titles you want, then other names for the same work."""
    found = {kind for title in titles for kind in kinds(title)}
    names = [*titles, *(name for kind, also in _ALSO_CALLED.items() if kind in found for name in also)]
    return list({name.lower(): name for name in reversed(names)}.values())[::-1][:most]


def _job_part(title: str) -> str:
    """ "DevOps Engineer" from "#12 - DevOps Engineer (Jaipur)". The whole title if that part says nothing, as in "Engineer II"."""
    parts = re.split(r"\s*[,()\[\]|:]\s*|\s+[-–—]\s*", title)
    job = next((part for part in parts if _words(part) & (_BUILDS | _ADVISES)), title)
    return job if _words(job) - _BUILDS - _ADVISES - _LEVELS else title


def _find(patterns: dict[str, str], text: str) -> set[str]:
    return {kind for kind, pattern in patterns.items() if re.search(rf"\b(?:{pattern})\b", text, re.IGNORECASE)}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9+#]+", text.lower()))
