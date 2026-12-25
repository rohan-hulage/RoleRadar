"""Application updates read from fictional emails."""

from datetime import date

import pytest

from roleradar.applications import Application, Applications, EmailUpdate, same_company
from roleradar.mail import read_update
from roleradar.storage import connect


def mail(subject, body, sender="Tidewhistle Hiring Team <no-reply@example.com>", kind="plain"):
    head = f"From: {sender}\nSubject: {subject}\nDate: Thu, 24 Dec 2026 09:00:00 +0530\n"
    return f"{head}Content-Type: text/{kind}; charset=utf-8\n\n{body}".encode()


@pytest.mark.parametrize(
    ("subject", "body", "state", "company", "title"),
    [
        ("Thank you for applying to Tidewhistle", "We have received your application for the Backend Engineer role.",
         "applied", "Tidewhistle", "Backend Engineer"),
        ("Your application was sent to Mossbridge Software", "Good luck!", "applied", "Mossbridge Software", None),
        ("Your application to Python Developer at Oakrill Tech",
         "Unfortunately, we will not be moving forward with your application.", "rejected", "Oakrill Tech",
         "Python Developer"),
        ("Update on your application", "Thank you for your interest in Fernlight.\n\nWe have decided to move\nforward"
         " with other candidates.", "rejected", "Fernlight", None),
        ("Your application", "We would like to invite you to a technical interview next week.", "interview",
         "Tidewhistle", None),
        ("Your application", "We are pleased to offer you the position.", "offer", "Tidewhistle", None),
    ],
)  # fmt: skip
def test_clear_emails_are_read(subject, body, state, company, title):
    update = read_update(mail(subject, body))
    assert (update.state, update.company, update.title) == (state, company, title)
    assert update.received == date(2026, 12, 24) and update.quote


def test_a_maybe_is_not_a_status():
    body = "Thank you for applying to Acme.\n\nIf you are selected, we will invite you to an interview. " \
        "If we do not move forward, you may not hear from us."  # fmt: skip
    assert read_update(mail("Application received", body)).state == "applied"


@pytest.mark.parametrize(
    "message",
    [
        mail("10 new jobs for you", "Backend Engineer at Acme. Apply now."),
        mail("Your application", "Thank you for applying.", sender="no-reply <no-reply@example.com>"),  # Which company?
        mail("Your application", "Thanks!\n\nOn Mon, 21 Dec 2026 HR wrote:\nWe are pleased to offer you the position."),
        b"\xff\x00 not an email",
    ],
)
def test_unclear_emails_are_ignored(message):
    assert read_update(message) is None


def test_html_emails_are_read():
    body = "<style>p{}</style><p>Thank you for applying to <b>Acme</b> for the <i>Data Engineer</i> role.</p>"
    update = read_update(mail("Hello", body, kind="html"))
    assert (update.company, update.title) == ("Acme", "Data Engineer")


def test_a_company_that_forgets_details_is_still_read_right():
    """Layouts of real emails, with other names."""
    cases = [
        # subject, body, sender, state, company, title
        ("Feedback on your career interest in Fernlight", "Thank you for your interest in the Cloud Engineer position here at"
         " Fernlight. We wanted to inform you that we are moving forward with other candidates for this role.",
         "no-reply@example.com", "rejected", "Fernlight", "Cloud Engineer"),
        ("Hi Maya, thanks for completing your application!", "Thank you for taking the time to start your application for the"
         " role of Developer II - Power Apps at Oakrill India! We've received your details.",
         "Jobs500 Careers <a@example.com>", "applied", "Oakrill India", "Developer II - Power Apps"),
        ("Thank you from Mossbridge", "Thank you so much for your application to the Platform Engineer I role at Mossbridge"
         " Network.", "Mossbridge @ ats <a@example.com>", "applied", "Mossbridge Network", "Platform Engineer I"),
        ("Fernlight Update", "Thank you for your recent application to Fernlight Digital recruit for the position of"
         " \ufeffSenior Engineer. We are currently reviewing your application.", "Fernlight Careers <a@example.com>",
         "applied", "Fernlight Digital", "Senior Engineer"),
        ("We've received your application!", "Thank you for applying to Acme and for the time you've put into it.",
         "AcmeHCM <a@example.com>", "applied", "Acme", None),
        ("Application Received", "Dear Maya,Thank you for applying for the SDE I - Full Stack position at Crumbly.We have"
         " received your application.", "Crumbly <a@example.com>", "applied", "Crumbly", "SDE I - Full Stack"),
        ("Thank you for applying to Acme Group; Dynamics 365 Developer\u200b\u200b", "We will review it.",
         "Talent Team <a@example.com>", "applied", "Acme Group", "Dynamics 365 Developer"),
        ("Acme & Maya / Thanks for your application / AI Engineer", "We are proud.&nbsp;Thanks again.",
         "Acme <a@example.com>", "applied", "Acme", "AI Engineer"),
        ("ACME | Thank you for your application", "Thank you for applying to join us as a Power Platforms Engineer -"
         " 202607184.", "ACME Talent Acquisition <a@example.com>", "applied", "ACME", "Power Platforms Engineer"),
        ("Thank you for applying to Acme, Inc.", "Your application for the position of \u200bPower Platform & AI Developer has"
         " been received.", "Talent Team <a@example.com>", "applied", "Acme", "Power Platform & AI Developer"),
        ("Application Received for Support Engineer", "We have received your application for the post of Support Engineer.",
         "Careers <a@example.com>", None, None, None),  # Which company?
        ("Thank You For Applying!", "Thank you so much for applying!", "mossbridge@myworkday.com", "applied", "Mossbridge", None),
        ("Your application", "Your application for Acme has been received.", "Acme <a@example.com>", "applied", "Acme", None),
        ("Thank You For Your Application", "We'll review your application for the Software Engineer II, Servers (2026-7503)"
         " position and write to you.", '"Acme, Inc. @ icims" <a@example.com>', "applied", "Acme Inc.",
         "Software Engineer II, Servers"),
        ("Next step", "Thank you for applying to the Platform Administrator position. See you at OakRill!",
         "no-reply@careers.oakrill.com", "applied", "OakRill", "Platform Administrator"),
        ("We've received your application!", "You completed the first step by applying to the position: 445566 - AI Engineer.",
         '"Jobs @ Oakrill" <a@icims.example>', "applied", "Oakrill", "AI Engineer"),
        ("Next step", "Thank you for applying.", "no-reply@mail.hiring-service.example", None, None, None),
    ]  # fmt: skip
    for subject, body, sender, *expected in cases:
        update = read_update(mail(subject, body, sender))
        assert [update and update.state, update and update.company, update and update.title] == expected, subject


def test_an_application_through_indeed_names_the_employer():
    plain = "Your application has been submitted. Good luck!"
    markup = "<h1>Application submitted</h1><p>Full Stack Engineer</p><p>The following items were sent to Oakrill Tech Pvt" \
        " Ltd. Good luck!</p>"  # fmt: skip
    message = (
        "From: Indeed Apply <indeedapply@indeed.com>\nSubject: Indeed Application: Full Stack Engineer\n"
        "Date: Thu, 24 Dec 2026 09:00:00 +0530\nMIME-Version: 1.0\nContent-Type: multipart/alternative; boundary=b\n\n"
        f"--b\nContent-Type: text/plain\n\n{plain}\n--b\nContent-Type: text/html\n\n{markup}\n--b--\n"
    )
    update = read_update(message.encode())
    assert (update.state, update.company, update.title) == ("applied", "Oakrill Tech Pvt Ltd", "Full Stack Engineer")
    # Without the employer's name, Indeed itself is not the company.
    assert read_update(message.replace("items were sent to Oakrill Tech Pvt Ltd", "items were sent").encode()) is None


def invitation(subject, sender="Ravi <ravi@oakrill.co.in>", method="REQUEST"):
    return (
        f"From: {sender}\nSubject: {subject}\nDate: Thu, 24 Dec 2026 09:00:00 +0530\nMIME-Version: 1.0\n"
        "Content-Type: multipart/mixed; boundary=b\n\n--b\nContent-Type: text/plain\n\nPosition Title\r\nSolution Developer\r\n"
        f"--b\nContent-Type: text/calendar; method={method}\n\nBEGIN:VCALENDAR\n--b--\n"
    ).encode()


def test_a_calendar_invitation_is_an_interview():
    update = read_update(invitation("Appointment booked: Interview with Ravi (Oakrill) @ Wed 9 Dec 8:45am (maya@example.com)"))
    assert (update.state, update.company, update.title) == ("interview", "Oakrill", "Solution Developer")
    assert update.quote.endswith("8:45am")
    assert read_update(invitation("Interview - Maya Rao")).company == "Oakrill"


@pytest.mark.parametrize(
    "message",
    [
        invitation("Canceled event: Interview with Ravi (Oakrill)", method="CANCEL"),
        invitation("Accepted: Interview with Ravi (Oakrill)", method="REPLY"),
        invitation("Team lunch"),
        invitation("Interview with Ravi", sender="Ravi <ravi@gmail.com>"),  # Which company?
    ],
)
def test_other_calendar_emails_are_not_interviews(message):
    assert read_update(message) is None


# ---------- Matching an update to an application ----------


@pytest.fixture
def store(tmp_path):
    connection = connect(tmp_path / "a.db")
    yield Applications(connection)
    connection.close()


def application(ident, company="Acme Pvt Ltd", title="Backend Engineer", state="applied"):
    return Application(id=ident, title=title, company=company, state=state, applied_by="you",
                       applied_on=date(2026, 12, 1), updated_on=date(2026, 12, 1))  # fmt: skip


def update(state, title=None, day=20, company="Acme"):
    return EmailUpdate(state=state, company=company, title=title, quote="q", received=date(2026, 12, day))


def test_an_update_changes_the_right_application(store):
    store.save(application("1"))
    store.save(application("2", title="Data Engineer"))
    store.save(application("3", company="Acme Bank"))
    changed, _ = store.apply_update(update("interview", "Senior Data Engineer"))
    assert (changed.id, changed.state, changed.note, changed.from_email) == ("2", "interview", "q", True)
    assert {a.id: a.state for a in store.all()} == {"1": "applied", "2": "interview", "3": "applied"}


def test_an_unclear_match_changes_nothing_and_says_so(store):
    store.save(application("1"))
    store.save(application("2", title="Data Engineer"))
    changed, message = store.apply_update(update("rejected"))
    assert changed is None and "2 applications there. Check it" in message
    assert {a.state for a in store.all()} == {"applied"}


def test_a_status_never_goes_backwards_or_follows_old_news(store):
    store.save(application("1", state="interview"))
    assert store.apply_update(update("applied"))[0] is None
    store.save(application("1").model_copy(update={"applied_on": date(2026, 12, 22)}))
    assert store.apply_update(update("rejected", day=20))[0] is None  # About an earlier application.


def test_applications_made_elsewhere_are_added_once(store):
    first, _ = store.apply_update(update("applied", "Backend Engineer"))
    assert (first.applied_by, first.applied_on) == ("email", date(2026, 12, 20))
    assert store.apply_update(update("applied", "Backend Engineer"))[0] is None
    assert len(store.all()) == 1


def test_a_moved_interview_shows_the_latest_date(store):
    store.apply_update(update("interview", "Backend Engineer", day=2))
    moved = update("interview", "Backend Engineer", day=9).model_copy(update={"quote": "Moved to Friday"})
    changed, message = store.apply_update(moved)
    assert (changed.note, changed.updated_on, len(store.all())) == ("Moved to Friday", date(2026, 12, 9), 1)
    assert message == "New interview email for Backend Engineer at Acme."
    assert store.apply_update(update("interview", "Backend Engineer", day=5))[0] is None


def test_the_same_company_written_as_one_word_is_known():
    assert same_company("Blue Finch Pvt Ltd", "Bluefinch") and not same_company("Blue Finch", "Blue Finch Labs")
