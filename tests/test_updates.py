"""Application updates read from fictional emails."""

from datetime import date

import pytest

from roleradar.applications import Application, Applications, EmailUpdate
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
