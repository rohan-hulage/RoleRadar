"""The job lists of Keka, Zoho Recruit and Teamtailor, with made-up companies. No network."""

from datetime import date

import httpx2
import pytest

from roleradar.models import SourcesConfig
from roleradar.sources import collect_jobs
from roleradar.sources.boards import (
    HIRING_SYSTEMS,
    keka_board,
    read_feed,
    read_keka,
    read_teamtailor,
    read_zoho,
)
from roleradar.sources.finder import Board, Companies, look_up
from roleradar.sources.http import JobClient, SourceError
from roleradar.storage import connect

NUMBER = "0a1b2c3d-1111-2222-3333-444455556666"
KEKA_PAGE = f'<html><img src="/careers/ats/documents/{NUMBER}/careerportal/logo.png"></html>'
KEKA_JOB = {
    "id": 7, "title": "Cloud Engineer", "description": "<p>We run AWS.</p>", "experience": "3 - 5", "publishedOn": "2026-12-21T06:12:42.92Z",
    "jobLocations": [{"name": "Head office", "city": "Chennai", "countryName": "India"}, {"name": "Work from Home", "city": None}],
    "salaryRange": {"minimum": 1800000.0, "maximum": 2200000.0, "currency": "INR", "salaryPeriod": 4},
}  # fmt: skip


def feed(title, *items, spaces=""):
    return f"<?xml version='1.0' encoding='utf-8'?><rss version='2.0' {spaces}><channel><title>{title}</title>{''.join(items)}</channel></rss>"


def zoho_item(body="Category: IT<br><br>Location: Chennai, India <br><br><span>We build.</span>", day="Thu, 24 Dec 2026 12:00:00 IST"):
    return f"<item><title><![CDATA[Engineer]]></title><link>https://tarn.zohorecruit.in/jobs/Careers/9/Engineer?source=RSS</link><description><![CDATA[{body}]]></description><pubDate>{day}</pubDate></item>"


def teamtailor_feed(title="Tarn", city="Chennai", country="India"):
    place = f"<tt:locations><tt:location><tt:name>Office</tt:name><tt:city>{city}</tt:city><tt:country>{country}</tt:country></tt:location></tt:locations>"
    item = f"<item><title>Engineer</title><description>&lt;p&gt;We build.&lt;/p&gt;</description><pubDate>Mon, 21 Dec 2026 10:00:00 +0100</pubDate><link>https://tarn.teamtailor.com/jobs/5-engineer</link><remoteStatus>hybrid</remoteStatus>{place}</item>"
    return feed(title, item, spaces="xmlns:tt='https://teamtailor.com/locations'")


def test_a_keka_job_has_its_places_pay_and_experience():
    job = read_keka([KEKA_JOB], "Tarn", f"tarn/{NUMBER}")[0]
    assert job.url == "https://tarn.keka.com/careers/jobdetails/7" and job.source == "Keka"
    assert job.place == "Chennai, India; Work from Home" and job.posted_on == date(2026, 12, 21)
    assert "Experience: 3 - 5 years" in job.text and "Salary: INR 1800000 - 2200000 per year" in job.text


@pytest.mark.parametrize("pay", [None, {"minimum": 4.0, "maximum": 8.0, "currency": "INR", "salaryPeriod": 0}])
def test_pay_without_a_clear_unit_is_left_out(pay):
    assert "Salary" not in read_keka([KEKA_JOB | {"salaryRange": pay}], "Tarn", f"tarn/{NUMBER}")[0].text


def test_the_number_of_a_keka_page_is_needed():
    assert keka_board("tarn", KEKA_PAGE) == f"tarn/{NUMBER}"
    assert keka_board("tarn", "<html>Another layout</html>") is None


@pytest.mark.parametrize(
    ("body", "place"),
    [
        ("Category: IT<br><br>Location: Chennai, India <br><br><span>We build.</span>", "Chennai, India"),
        ("Category: IT<br><br>Location:  <br><br><p>Engineer</p><p>Location: Remote, India</p>", "Remote, India"),
        ("Category: IT<br><br>Location:  <br><br><p>We build.</p>", None),
    ],
)
def test_the_place_of_a_zoho_job_is_in_its_field_or_its_text(body, place):
    job = read_zoho(feed("Tarn - Careers", zoho_item(body)), "Tarn")[0]
    assert job.place == place and "Category" not in job.text


@pytest.mark.parametrize(
    ("written", "day"),
    [
        ("Thu, 24 Dec 2026 12:00:00 IST", date(2026, 12, 24)),
        ("Mon, 28 Dec 2027 12:00:00 IST", date(2026, 12, 28)),  # A Tuesday in 2027, so 2026 is meant.
        ("Tue, 28 Dec 2027 12:00:00 IST", date(2027, 12, 28)),
        ("soon", None),
    ],
)
def test_the_wrong_year_of_zoho_in_late_december_is_corrected(written, day):
    assert read_zoho(feed("Tarn - Careers", zoho_item(day=written)), "Tarn")[0].posted_on == day


def test_a_teamtailor_job_has_its_place_and_date():
    job = read_teamtailor(teamtailor_feed(), "Tarn")[0]
    assert (job.place, job.posted_on, job.source) == ("Chennai, India (Hybrid)", date(2026, 12, 21), "Teamtailor")
    assert "We build." in job.text


@pytest.mark.parametrize("text", ["<html>No such site</html>", "<rss><channel><item>", '<!DOCTYPE x [<!ENTITY a "aaaa">]><rss><channel/></rss>', ""])
def test_what_is_not_a_plain_feed_is_refused(text):
    with pytest.raises(ValueError):
        read_feed(text)


# ---------- Finding and collecting ----------


@pytest.fixture
def internet():
    """Only these addresses exist. Keka sends you elsewhere for a name it does not know, and Zoho shows a page."""

    def make(pages, asked=None):
        def handle(request):
            host, path = request.url.host, request.url.path
            if asked is not None:
                asked.append((host, path))
            if (data := pages.get(f"{host}{path}")) is not None:
                return httpx2.Response(200, text=data) if isinstance(data, str) else httpx2.Response(200, json=data)
            if host.endswith("keka.com"):
                return httpx2.Response(302, headers={"location": "/careers/Content/TenantNotFound.html"})
            return httpx2.Response(200, text="<html>No such site</html>") if "zohorecruit" in host else httpx2.Response(404)

        return lambda: JobClient(httpx2.MockTransport(handle), lambda _: None)

    return make


def keka(owner="Tarn Technologies", job=KEKA_JOB):
    careers = "tarn.keka.com/careers/"
    return {careers: KEKA_PAGE, f"{careers}api/organization/default/careerportalinfo": {"name": owner}, f"{careers}api/embedjobs/default/active/{NUMBER}": [job]}


ZOHO = "tarn.zohorecruit.{}/jobs/Careers/rss"
TEAMTAILOR = "tarn.teamtailor.com/jobs.rss"


@pytest.mark.parametrize(
    ("pages", "board"),
    [
        (keka(), Board(kind="keka", name=f"tarn/{NUMBER}", jobs=1)),
        (keka(owner="Tarn Hotels"), None),
        (keka(owner="Moss Wellness"), None),
        (keka(owner="Moss Wellness", job=KEKA_JOB | {"description": "At Tarn we run AWS."}), Board(kind="keka", name=f"tarn/{NUMBER}", jobs=1)),
        (keka(owner="Tarn Hotels", job=KEKA_JOB | {"description": "At Tarn we run AWS."}), None),
        ({ZOHO.format("in"): feed("Tarn - Careers", zoho_item())}, Board(kind="zoho", name="tarn.zohorecruit.in", jobs=1)),
        ({ZOHO.format("com"): feed("Tarn - Careers", zoho_item())}, Board(kind="zoho", name="tarn.zohorecruit.com", jobs=1)),
        ({ZOHO.format("in"): feed("Tarn Hotels - Careers", zoho_item())}, None),
        ({TEAMTAILOR: teamtailor_feed()}, Board(kind="teamtailor", name="tarn", jobs=1)),
        ({TEAMTAILOR: teamtailor_feed(title="Tarn Hotels")}, None),
        ({TEAMTAILOR: teamtailor_feed(city="Oslo", country="Norway")}, None),
        ({}, None),
    ],
)
def test_the_list_of_a_company_is_used_only_if_it_is_theirs_and_has_jobs_near_you(internet, pages, board):
    assert look_up(["Tarn"], ["Mumbai"], make_client=internet(pages)) == {"Tarn": board}


def test_all_three_are_collected_like_other_sources(internet, tmp_path):
    pages = keka() | {ZOHO.format("in"): feed("Tarn - Careers", zoho_item()), TEAMTAILOR: teamtailor_feed()}
    config = SourcesConfig(keka={"Tarn": f"tarn/{NUMBER}"}, zoho={"Tarn": "tarn.zohorecruit.in"}, teamtailor={"Tarn": "tarn", "Reed": "reed"})
    result = collect_jobs(config, tmp_path / "cache", client=internet(pages)())
    assert [job.source for job in result.jobs] == ["Keka", "Zoho Recruit", "Teamtailor"]
    assert len(result.problems) == 1 and "Teamtailor (Reed)" in result.problems[0]


def test_companies_of_one_system_share_the_gap_between_requests():
    waits = []
    client = JobClient(httpx2.MockTransport(lambda _: httpx2.Response(200, text="ok")), waits.append)
    for address in ("https://tarn.keka.com/", "https://moss.keka.com/", "https://tarn.teamtailor.com/"):
        client.get_text(address)
    assert len(waits) == 1


def test_a_redirect_is_never_followed():
    client = JobClient(httpx2.MockTransport(lambda _: httpx2.Response(302, headers={"location": "https://evil.example"})), lambda _: None)
    with pytest.raises(SourceError, match="302"):
        client.get_text("https://tarn.keka.com/careers/")


def test_companies_are_looked_up_again_when_the_agent_learns_of_more_systems(tmp_path, monkeypatch):
    connection, today = connect(tmp_path / "jobs.db"), date(2026, 12, 28)
    connection.execute("CREATE TABLE companies (key TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT, board TEXT, looked_on TEXT)")  # As before.
    connection.execute("INSERT INTO companies VALUES ('tarn', 'Tarn', NULL, NULL, '2026-12-27')")
    connection.execute("INSERT INTO companies VALUES ('moss', 'Moss', 'lever', 'moss', '2026-12-27')")
    connection.commit()
    companies = Companies(connection)
    assert "Tarn" in companies.to_look_up(today, 9) and companies.found()["lever"] == {"Moss": "moss"}
    companies.save("Tarn", None, today)
    assert "Tarn" not in companies.to_look_up(today, 9)


def test_every_system_has_its_place_in_the_settings():
    assert set(HIRING_SYSTEMS) <= set(SourcesConfig.model_fields)
