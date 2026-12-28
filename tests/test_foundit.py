"""Reading Foundit's index of open jobs, against a fake server. No network."""

import gzip
from datetime import date

import httpx2
import pytest

from roleradar.models import Preferences, SourcesConfig
from roleradar.sources import collect_jobs
from roleradar.sources.foundit import choose, read_index, split
from roleradar.sources.http import JobClient

TODAY = date(2026, 12, 28)
WANTED = Preferences(titles=["Cloud Engineer"], locations=["Mumbai", "Bangalore"], only_places=True, years=2.8)
COMPANIES = {"tarn", "moss-technologies-limited", "technologies-limited", "reed"}
PLACES = {"mumbai", "bengaluru-bangalore", "chennai", "nagar", "india", "remote"}


def index(*jobs):
    rows = "".join(f"<url>\n<loc>https://www.foundit.in/job/{name}</loc>\n<lastmod>{day}T02:43:25+02:00</lastmod></url>" for name, day in jobs)
    return f"<urlset>{rows}</urlset>"


def chosen(*jobs, wanted=WANTED):
    return choose(read_index(index(*jobs)), COMPANIES, PLACES, wanted, TODAY)


def test_an_address_holds_the_title_company_and_city():
    assert split("cloud-engineer-moss-technologies-limited-mumbai", COMPANIES, PLACES) == (
        "cloud-engineer", "moss-technologies-limited", "mumbai",
    )  # fmt: skip
    assert split("cloud-engineer-tarn-bengaluru-bangalore", COMPANIES, PLACES)[2] == "bengaluru-bangalore"
    assert split("cloud-engineer-unknown-mumbai", COMPANIES, PLACES) is None  # Never guessed.
    assert split("cloud-engineer-tarn-atlantis", COMPANIES, PLACES) is None


def test_a_job_has_only_what_the_index_says():
    [job] = chosen(("aws-cloud-engineer-ii-ndash-amp-devops-tarn-bengaluru-bangalore-905", "2026-12-27"))
    assert (job.title, job.company, job.place) == ("AWS Cloud Engineer II & DevOps", "Tarn", "Bengaluru, India")
    assert job.url == "https://www.foundit.in/job/aws-cloud-engineer-ii-ndash-amp-devops-tarn-bengaluru-bangalore-905"
    assert job.partial and job.source == "Foundit"


def test_only_your_kind_of_work_in_your_cities_is_kept():
    names = [
        "cloud-engineer-tarn-mumbai", "devops-engineer-tarn-india", "cloud-engineer-tarn-remote",
        "cloud-engineer-tarn-chennai", "cloud-engineer-tarn-nagar", "java-cloud-developer-tarn-mumbai",
        "cloud-sales-manager-tarn-mumbai", "principal-cloud-engineer-tarn-mumbai", "cloud-engineer-intern-tarn-mumbai",
    ]  # fmt: skip
    jobs = chosen(*((f"{name}-{900 + i}", "2026-12-27") for i, name in enumerate(names)))
    assert {(job.title, job.place) for job in jobs} == {
        ("Cloud Engineer", "Mumbai, India"), ("DevOps Engineer", "India"), ("Cloud Engineer", "India (Remote)"),
    }  # fmt: skip
    assert chosen(("cloud-engineer-tarn-mumbai-1", "2026-12-27"), wanted=Preferences()) == []


def test_the_posting_date_comes_from_the_job_number():
    jobs = chosen(
        ("cloud-engineer-reed-mumbai-300", "2026-12-26"),
        ("cloud-engineer-tarn-mumbai-200", "2026-12-27"),  # Changed later, but job 201 was there on the 20th.
        ("accountant-tarn-mumbai-201", "2026-12-20"),
        ("devops-engineer-tarn-mumbai-100", "2026-12-27"),  # Older than job 101, so over 3 weeks.
        ("accountant-tarn-mumbai-101", "2026-11-30"),
    )
    assert [(job.company, str(job.posted_on)) for job in jobs] == [("Reed", "2026-12-26"), ("Tarn", "2026-12-20")]


def test_a_job_posted_again_and_again_is_listed_once():
    [job] = chosen(*((f"cloud-engineer-tarn-mumbai-{number}", "2026-12-27") for number in (901, 903, 902)))
    assert job.url.endswith("-901")


@pytest.fixture
def search(tmp_path):
    asked = []
    files = {
        "sitemap-index.xml": "<loc>https://www.foundit.in/xmlsitemap/active-jobs-sitemap0.xml.gz</loc>",
        "jobs-by-company-sitemap.xml.gz": "<loc>https://www.foundit.in/search/tarn-123-jobs-career</loc>",
        "jobs-by-locations-sitemap.xml.gz": "<loc>https://www.foundit.in/search/jobs-in-mumbai</loc>",
        "active-jobs-sitemap0.xml.gz": index(("cloud-engineer-tarn-mumbai-1", date.today().isoformat())),
    }

    def handle(request):
        name = request.url.path.rsplit("/", 1)[1]
        asked.append(name)
        if name not in files:
            return httpx2.Response(403)
        text = files[name].encode()
        return httpx2.Response(200, content=gzip.compress(text) if name.endswith(".gz") else text)

    def search(wanted=WANTED):
        client = JobClient(httpx2.MockTransport(handle), lambda _: None)
        return collect_jobs(SourcesConfig(foundit=True), tmp_path, wanted, client)

    search.asked, search.files = asked, files
    return search


def test_the_index_is_read_twice_a_day_at_most_and_job_pages_never(search):
    assert [job.company for job in search().jobs] == ["Tarn"]
    assert set(search.asked) == set(search.files)
    assert len(search().jobs) == 1 and len(search.asked) == 4
    search(WANTED.model_copy(update={"titles": ["DevOps Engineer"]}))  # Other jobs need another look.
    assert len(search.asked) == 8


def test_a_changed_or_closed_index_is_a_problem_and_not_an_empty_list(search):
    search.files["sitemap-index.xml"] = "<html>Hello</html>"
    assert "not in the expected format" in search().problems[0]
    del search.files["sitemap-index.xml"]
    assert "refused the request" in search().problems[0]
