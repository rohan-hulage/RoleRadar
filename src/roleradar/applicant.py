"""Answers for application forms: your contact details from your resume, and answers you saved.

An answer is never guessed. A question without one is left for you.
"""

import re
from datetime import date

from roleradar.applications import answer_for
from roleradar.evidence import find_years
from roleradar.models import Resume
from roleradar.places import in_india
from roleradar.profile import home_places

# Our name for a detail -> the labels that ask for it.
_FIELDS = {
    "Full name": r"(?:your |full |legal |candidate )*name",
    "First name": r"(?:legal |your |preferred )?(?:first|given) name",
    "Last name": r"(?:legal |your |preferred )?(?:last|family) name|surname",
    "Email": r"(?:your )?e ?mail(?: address| id)?",
    "Phone": r"(?:your )?(?:mobile|phone|contact|telephone)(?: phone)?(?: number| no)?",
    "City": r"(?:current |your )?(?:location|city)(?: city)?|where are you (?:currently )?(?:based|located)",
    "Country": r"(?:what is your )?(?:current )?country(?: of residence)?",
    "LinkedIn": r"(?:your )?linkedin(?: profile)?(?: url| link)?",
    "GitHub": r"(?:your )?github(?: profile)?(?: url| link)?",
    "Website": r"(?:your )?(?:personal )?(?:website|portfolio)(?: url| link)?",
    "Total years of experience": r"(?:what is )?(?:your )?total (?:years of )?(?:work |professional )*experience(?: in years)?"
    r"|(?:what is your )?total years of (?:work |professional )*experience"
    r"|how many years of (?:work |professional )*experience (?:do )?you have",
    "Current company": r"(?:name of )?(?:your )?current (?:company|employer|organi[sz]ation)(?: name)?"
    r"|what is the name of your current employer",
    "Notice period": r"(?:what is )?(?:your )?(?:current |official )*notice period|how long is the official notice period",
    # A form that asks for lakhs or a monthly amount is left for you, so the unit is never wrong.
    "Current salary": r"(?:what is )?(?:your )?current (?:ctc|salary|compensation)(?: yearly| per year| per annum)?",
    "Expected salary": r"(?:what is )?(?:your )?expected (?:ctc|salary|compensation)(?: yearly| per year| per annum)?"
    r"|what are your salary expectations",
}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"\+?(?:\d[\s().-]{0,3}){9,13}\d")
_PROFILES = {
    "LinkedIn": re.compile(r"(?:https?://)?(?:www\.)?(linkedin\.com/in/[\w%-]+)", re.IGNORECASE),
    "GitHub": re.compile(r"(?:https?://)?(?:www\.)?(github\.com/[\w-]+)", re.IGNORECASE),
}


def details_from(resume: Resume) -> dict[str, str]:
    """Contact details the resume clearly states."""
    text, found = "\n".join(resume.lines), {}
    name = re.sub(r"\(.*?\)", "", resume.lines[0]).split("|")[0].strip()
    if 2 <= len(name.split()) <= 4 and re.fullmatch(r"[^\W\d_]+(?:[ .'’-]+[^\W\d_]+)*\.?", name):
        name = name.title() if name.isupper() else name
        first, _, last = name.partition(" ")
        found |= {"Full name": name, "First name": first, "Last name": last}
    if email := _EMAIL.search(text):
        found["Email"] = email[0]
    if phone := _PHONE.search(text):
        found["Phone"] = phone[0]
    if places := home_places(resume):
        found["City"] = places[0]
        if in_india(places):
            found["Country"] = "India"
    if (years := find_years(resume, date.today()).years) is not None:
        found["Total years of experience"] = str(int(years))  # Whole years, never rounded up.
    for site, pattern in _PROFILES.items():
        if link := pattern.search(text):
            found[site] = f"https://www.{link[1]}" if site == "LinkedIn" else f"https://{link[1]}"
    return found


def answer(question: str, saved: dict[str, str], details: dict[str, str]) -> str | None:
    """Your own answer to this question, or a contact detail if that is all it asks for."""
    if own := answer_for(question, saved):
        return own
    plain = " ".join(re.findall(r"\w+", question.lower().replace("required", "")))
    for name, labels in _FIELDS.items():
        if re.fullmatch(labels, plain):
            return saved.get(name) or details.get(name)
    return None


DETAIL_NAMES = list(_FIELDS)
