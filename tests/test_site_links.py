from urllib.parse import parse_qs, urlsplit

import pytest

from roleradar.site_links import site_links


def links(title="Data Engineer", place="Chennai", years=4.6):
    return {link.site: link for link in site_links(title, place, years)}


def query(link):
    return {key: values[0] for key, values in parse_qs(urlsplit(link.url).query).items()}


def test_each_site_gets_the_filters_it_takes():
    found = links(place="Mumbai")
    assert list(found) == ["Naukri", "LinkedIn", "Indeed", "Instahyre"]
    assert urlsplit(found["Naukri"].url).path == "/data-engineer-jobs-in-mumbai"
    assert query(found["Naukri"]) == {"k": "data engineer", "l": "mumbai", "experience": "5", "jobAge": "30", "sort": "f"}
    assert query(found["LinkedIn"]) == {"keywords": "Data Engineer in Mumbai", "f_TPR": "r604800", "sortBy": "DD"}
    assert query(found["Indeed"]) == {"q": "Data Engineer", "l": "Mumbai, Maharashtra", "sort": "date", "fromage": "14"}
    assert query(found["Instahyre"]) == {"skills": "Data Engineer", "location": "Mumbai", "years": "5"}
    assert found["Naukri"].filters == ["title", "city", "5 years of experience", "last 30 days", "newest first"]
    assert not any("experience" in text for site in ("LinkedIn", "Indeed") for text in found[site].filters)


def test_unknown_experience_is_left_out_and_none_is_not_unknown():
    assert not any("years" in link.url or "experience" in link.url for link in links(years=None).values())
    assert query(links(years=0)["Naukri"])["experience"] == "0"


def test_instahyre_gets_the_name_it_lists_for_bengaluru():
    assert query(links(place="Bengaluru")["Instahyre"])["location"] == "Bangalore"


def test_a_city_abroad_gives_only_the_site_that_has_jobs_there():
    assert list(links(place="Berlin")) == ["LinkedIn"]


@pytest.mark.parametrize("title", ["C++ / C# Engineer", "AI & ML Engineer?x=1#top", "../../login", "https://bad.example/"])
def test_a_title_cannot_change_where_a_link_goes(title):
    found = links(title=title)
    hosts = {urlsplit(link.url).netloc for link in found.values()}
    assert hosts == {"www.naukri.com", "www.linkedin.com", "in.indeed.com", "www.instahyre.com"}
    assert query(found["Instahyre"])["skills"] == title and not urlsplit(found["Naukri"].url).fragment
