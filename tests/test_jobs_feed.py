"""`sponsorscan feed`: the day's new US postings as JSON, for the website's list.

Each job carries a role type for the page's filter chips, a senior flag, the
badges that decide whether someone on a visa can apply, and the employer's
filing history. Descriptions are read for the badges but never written out.
Nothing here touches the network.
"""
import argparse
import json
from datetime import date

import pytest

import jobs_feed
import sponsorscan as ss

TODAY = date(2026, 11, 30)


@pytest.mark.parametrize("title, role", [
    ("Software Engineer, New Grad", "engineering"),
    ("Site Reliability Engineer", "engineering"),
    # A field mentioned in the title does not make it a Data & ML role.
    ("Sr. Physical Design Engineer - Static Timing Analysis, Cloud Scale Machine Learning", "engineering"),
    ("Data Scientist", "data"),
    ("Applied Scientist, Amazon Customer Service", "data"),
    ("Machine Learning Engineer", "data"),
    ("Research Scientist, Robotics", "research"),
    ("Bioinformatics Scientist", "research"),
    ("Product Manager, Payments", "product"),
    ("Product Designer", "product"),
    # Unmistakable business titles win over an engineering word in them.
    ("Associate General Counsel, Security & National Security", "business"),
    ("Technical Account Manager, Strategic Industries", "business"),
    ("Account Executive, Mid-Market", "business"),
    ("Master Level Auto Painter", "other"),
])
def test_each_title_gets_a_role_type(title, role):
    assert jobs_feed.role_type(title) == role


def _db(monkeypatch, tmp_path):
    monkeypatch.setattr(ss, "DB_PATH", str(tmp_path / "t.db"))
    con = ss.connect()
    con.executemany(
        "INSERT INTO employers (employer_norm, employer_display, certified, denied, withdrawn, "
        "titles, states, perm_certified) VALUES (?,?,?,0,0,'[]','[]',?)",
        [("openai opco", "OpenAI OpCo, LLC", 308, 5),
         ("acme", "Acme Inc", 40, 12)])
    con.commit()
    return con


def _job(con, key, title, company="Acme", location="Austin, TX", posted="2026-11-30",
         description="Build things in Python."):
    con.execute(
        "INSERT INTO jobs (job_key, source, company, company_norm, title, location, url, "
        "posted, description, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (key, "greenhouse", company, ss.norm_employer(company), title, location,
         f"https://example.com/{key}", posted, description, "2026-11-30"))
    con.commit()


def _keys(feed):
    return sorted(j["url"].rsplit("/", 1)[1] for j in feed["jobs"])


def test_only_postings_from_today_and_yesterday_are_listed(monkeypatch, tmp_path):
    con = _db(monkeypatch, tmp_path)
    _job(con, "today", "Software Engineer", posted="2026-11-30")
    _job(con, "yesterday", "Software Engineer", posted="2026-11-29T18:20:00Z")
    _job(con, "older", "Software Engineer", posted="2026-11-28")
    _job(con, "undated", "Software Engineer", posted="")
    # Words sort after digits, so a date written as text must not pass as a new one.
    _job(con, "worded", "Software Engineer", posted="Posted Today")
    assert _keys(jobs_feed.build(con, TODAY)) == ["today", "yesterday"]


def test_postings_outside_the_us_are_left_out(monkeypatch, tmp_path):
    con = _db(monkeypatch, tmp_path)
    _job(con, "austin", "Software Engineer", location="Austin, TX")
    _job(con, "london", "Software Engineer", location="London, United Kingdom")
    _job(con, "europe", "Software Engineer", location="Remote in Europe")
    assert _keys(jobs_feed.build(con, TODAY)) == ["austin"]


def test_badges_come_from_the_description_which_is_not_published(monkeypatch, tmp_path):
    con = _db(monkeypatch, tmp_path)
    _job(con, "citizens", "Software Engineer", description="This role is open to only U.S. citizens.")
    _job(con, "clearance", "Software Engineer", description="An active security clearance is required.")
    _job(con, "nosponsor", "Software Engineer", description="We are unable to sponsor now or in the future.")
    _job(con, "open", "Software Engineer", description="Visa sponsorship is available.")
    jobs = {j["url"].rsplit("/", 1)[1]: j for j in jobs_feed.build(con, TODAY)["jobs"]}
    assert jobs["citizens"]["flags"] == ["citizens_only"]
    assert jobs["clearance"]["flags"] == ["clearance"]
    assert jobs["nosponsor"]["flags"] == ["no_sponsorship"]
    assert jobs["open"]["flags"] == []
    assert all("description" not in j for j in jobs.values())


def test_filing_history_uses_the_reports_matching(monkeypatch, tmp_path):
    # "OpenAI" files as "OpenAI OpCo, LLC"; an exact lookup would say it has none.
    con = _db(monkeypatch, tmp_path)
    _job(con, "openai", "Software Engineer", company="OpenAI")
    _job(con, "unknown", "Software Engineer", company="Zzyzx Labs")
    jobs = {j["company"]: j for j in jobs_feed.build(con, TODAY)["jobs"]}
    assert (jobs["OpenAI"]["h1b"], jobs["OpenAI"]["green_card"]) == (308, 5)
    assert (jobs["Zzyzx Labs"]["h1b"], jobs["Zzyzx Labs"]["green_card"]) == (0, 0)


def test_each_job_carries_what_the_page_shows(monkeypatch, tmp_path):
    con = _db(monkeypatch, tmp_path)
    _job(con, "lead", "Senior Software Engineer, Payments")
    feed = jobs_feed.build(con, TODAY, domains={"Acme": "acme.com"}, writer="boards")
    assert feed["version"] == 1 and feed["writer"] == "boards" and feed["since"] == "2026-11-29"
    (job,) = feed["jobs"]
    assert job == {"title": "Senior Software Engineer, Payments", "company": "Acme",
                   "domain": "acme.com", "location": "Austin, TX", "posted": "2026-11-30",
                   "url": "https://example.com/lead", "source": "greenhouse",
                   "role": "engineering", "senior": True, "flags": [], "years": None,
                   "h1b": 40, "green_card": 12}


def test_years_is_the_strictest_experience_the_description_requires(monkeypatch, tmp_path):
    # The report's own reading: a preferred figure is no requirement, and of several
    # requirements the highest is the bar. None when the posting states no years.
    con = _db(monkeypatch, tmp_path)
    _job(con, "range", "Software Engineer", description="1-2 years of relevant professional experience.")
    _job(con, "zero", "Software Engineer", description="0 years of experience required.")
    _job(con, "strictest", "Software Engineer",
         description="2+ years of experience with Python.\nMinimum 5 years of industry experience required.")
    _job(con, "preferred", "Software Engineer", description="3+ years of experience preferred.")
    _job(con, "unstated", "Software Engineer", description="Build things in Python.")
    years = {j["url"].rsplit("/", 1)[1]: j["years"] for j in jobs_feed.build(con, TODAY)["jobs"]}
    assert years == {"range": 1, "zero": 0, "strictest": 5, "preferred": None, "unstated": None}


def test_all_lists_every_open_us_posting(monkeypatch, tmp_path):
    # The website's all-jobs list: old and undated postings too, still US only.
    con = _db(monkeypatch, tmp_path)
    _job(con, "today", "Software Engineer", posted="2026-11-30")
    _job(con, "older", "Software Engineer", posted="2026-10-02")
    _job(con, "undated", "Software Engineer", posted="")
    _job(con, "worded", "Software Engineer", posted="Posted Today")
    _job(con, "london", "Software Engineer", location="London, United Kingdom")
    feed = jobs_feed.build(con, TODAY, since_days=None)
    assert _keys(feed) == ["older", "today", "undated", "worded"]
    assert feed["since"] is None
    # Newest first, undated last; a date in words is no date.
    assert [j["posted"] for j in feed["jobs"]] == ["2026-11-30", "2026-10-02", "", ""]


def test_the_file_has_one_job_per_line(monkeypatch, tmp_path):
    # The website commits the list several times a day; a job per line keeps
    # each commit to the jobs that changed.
    con = _db(monkeypatch, tmp_path)
    _job(con, "one", "Software Engineer")
    _job(con, "two", "Data Engineer")
    path = jobs_feed.write(jobs_feed.build(con, TODAY), tmp_path / "feed.json")
    text = path.read_text(encoding="utf-8")
    assert len(json.loads(text)["jobs"]) == 2
    assert sum('"url":' in line for line in text.splitlines()) == 2
    assert all(line.count('"url":') <= 1 for line in text.splitlines())


def test_the_command_writes_every_job_with_all(monkeypatch, tmp_path):
    con = _db(monkeypatch, tmp_path)
    _job(con, "old", "Data Engineer", posted="2026-01-05")
    con.close()
    out = tmp_path / "all-boards.json"
    companies = tmp_path / "companies.yaml"
    companies.write_text("companies: {}\n", encoding="utf-8")
    ss.cmd_feed(argparse.Namespace(out=str(out), writer="boards", days=1, all=True,
                                   companies=str(companies)))
    assert [j["posted"] for j in json.loads(out.read_text(encoding="utf-8"))["jobs"]] == ["2026-01-05"]


def test_the_command_writes_the_file(monkeypatch, tmp_path):
    con = _db(monkeypatch, tmp_path)
    _job(con, "one", "Data Engineer", posted=date.today().isoformat())
    con.close()
    out = tmp_path / "data" / "jobs-boards.json"
    companies = tmp_path / "companies.yaml"
    companies.write_text("companies:\n  greenhouse:\n    - {slug: acme, name: Acme, domain: acme.com}\n",
                         encoding="utf-8")
    ss.cmd_feed(argparse.Namespace(out=str(out), writer="boards", days=1,
                                   companies=str(companies)))
    feed = json.loads(out.read_text(encoding="utf-8"))
    assert [j["domain"] for j in feed["jobs"]] == ["acme.com"]
    assert feed["built"].endswith("Z")


def test_feed_sanitizes_unsafe_urls_and_caps_future_dates(monkeypatch, tmp_path):
    con = _db(monkeypatch, tmp_path)
    con.execute(
        "INSERT INTO jobs (job_key, source, company, company_norm, title, location, url, "
        "posted, description, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("evil", "greenhouse", "Acme", "acme", "Software Engineer", "Austin, TX",
         "javascript:alert(1)", "2026-11-30", "Python", "2026-11-30"),
    )
    _job(con, "future", "Software Engineer", posted="2027-06-01")
    _job(con, "invalid", "Software Engineer", posted="2026-99-99")
    con.commit()
    feed = jobs_feed.build(con, TODAY, since_days=None)
    by_key = {j["title"] + ":" + j["posted"]: j for j in feed["jobs"]}
    assert by_key["Software Engineer:2026-11-30"]["url"] == ""
    assert any(j["posted"] == "" for j in feed["jobs"])  # 2026-99-99 rejected as invalid date
