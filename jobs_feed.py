"""`sponsorscan feed`: the day's new US postings as JSON, for a jobs page.

`fetch-jobs` stores every open posting; this keeps the ones posted since
yesterday (most boards give a date, not a time), in the US, and writes for each
the fields a page lists. Three badges come from the description, read with the
report's own work-authorization rules, but the description itself is never
written out: the page links to the posting instead.

Each employer's filing history uses the report's matching, so a board named
"OpenAI" finds the filings of "OpenAI OpCo, LLC".

The website builds its list in two halves, each written by its own run:
GitHub's servers fetch every board but Workday (`fetch-jobs --skip-providers
workday`) and a home computer fetches Workday alone (`--providers workday`).
`--writer` names which half a file is.

`--all` writes every open US posting instead, dated or not, for a list of all
the jobs rather than the new ones.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

import sponsor_daily_report as sdr
import sponsorscan as ss

# The page's filter chips. First match wins, so the order matters: Data & ML
# means data and ML roles, not any title that mentions the topic ("Physical
# Design Engineer, Machine Learning" is engineering), and an unmistakable
# business title wins over an engineering word in it ("General Counsel,
# Security" is legal).
ROLE_TYPES = [
    ("data", r"\bdata (?:scien|engineer|analyst|analytics|architect|platform)"
             r"|machine learning (?:engineer|scientist)|\bml (?:engineer|scientist|ops)"
             r"|\bmlops\b|\bai (?:engineer|scientist|researcher)|applied scientist"
             r"|analytics (?:engineer|manager|lead)|statistician|business intelligence"),
    ("research", r"\bresearch|\bscientist\b|post[ -]?doc|bioinformatic|computational"),
    ("product", r"\bproduct (?:manager|owner|lead|director|marketing)|\bdesigner\b"
                r"|\bux\b|\bui\b|program manager"),
    ("business", r"counsel|attorney|legal|paralegal|\bsales\b|account (?:executive|manager)"
                 r"|recruit|marketing"),
    ("engineering", r"engineer|developer|software|devops|\bsre\b|reliability|security"
                    r"|infrastructure|firmware|architect|\bqa\b|\btest\b|\bit\b"),
    ("business", r"sales|account|marketing|finance|financial|accountant|legal|counsel"
                 r"|attorney|recruit|talent|people|\bhr\b|operations|customer|success"
                 r"|support|partner|business|strategy|analyst|manager|director"
                 r"|coordinator|specialist|associate|administrative"),
]
_ROLE_RE = [(name, re.compile(pattern, re.I)) for name, pattern in ROLE_TYPES]

# Each badge is one rule of the report's work-authorization check, run alone.
BADGES = {"citizens_only": "reject_citizenship_required",
          "clearance": "reject_clearance_roles",
          "no_sponsorship": "reject_no_future_sponsorship"}

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def role_type(title) -> str:
    return next((name for name, pattern in _ROLE_RE if pattern.search(title or "")), "other")


def badges(text) -> list[str]:
    """The badges a posting earns, in BADGES order."""
    found = []
    for badge, rule in BADGES.items():
        # Every rule off but this one; an OPT profile, so the refusal to sponsor counts.
        profile = {"work_authorization": "opt",
                   **{flag: flag == rule for flag in sdr.AUTHORIZATION_CHECKS}}
        if sdr.authorization_conflict(text, profile):
            found.append(badge)
    return found


def years_required(description):
    """The most experience the posting requires, in years, or None when it states none.

    The report's reading of the description: preferred figures and the employer's
    own history are not requirements, and of several the highest is the bar.
    """
    return max((minimum for minimum, _ in sdr.iter_experience_requirements(description)),
               default=None)


def _filing_history(con):
    """A lookup from a company's normalized name to (H-1B certified, green card certified)."""
    index = ss.load_employer_index(con)
    keys = list(index)
    perm = dict(con.execute("SELECT employer_norm, perm_certified FROM employers"))
    cutoff = 90
    cache = {}

    def lookup(name):
        if name not in cache:
            key, _ = ss.match_employer(name, index, keys, cutoff) if name else (None, 0)
            cache[name] = ((index.get(key) or {}).get("certified") or 0, perm.get(key) or 0)
        return cache[name]
    return lookup


def _valid_iso_day(text: str) -> str:
    day = (text or "")[:10]
    if not _DATE.fullmatch(day):
        return ""
    try:
        date.fromisoformat(day)
    except ValueError:
        return ""
    return day


def build(con, today, domains=None, since_days=1, writer="boards") -> dict:
    """The feed for postings dated `since_days` before `today` or later, or for
    every open posting, dated or not, when `since_days` is None."""
    since = None if since_days is None else (today - timedelta(days=since_days)).isoformat()
    history = _filing_history(con)
    domains = domains or {}
    has_lca_name = "lca_name" in {r[1] for r in con.execute("PRAGMA table_info(jobs)")}
    rows = con.execute(
        "SELECT job_key, source, company, company_norm, title, location, url, posted, "
        "description, " + ("lca_name" if has_lca_name else "NULL") + " FROM jobs")
    today_iso = today.isoformat()
    jobs, seen = [], set()
    for key, source, company, company_norm, title, location, url, posted, description, lca_name in rows:
        day = _valid_iso_day(posted)
        dated = bool(day)
        if key in seen or (since is not None and (not dated or day < since)):
            continue
        if sdr.location_verdict(location) == "non_us":
            continue
        seen.add(key)
        match_name = (ss.norm_employer(lca_name) if lca_name else "") or company_norm
        h1b, green_card = history(match_name)
        jobs.append({
            "title": title or "", "company": company or "", "domain": domains.get(company),
            "location": location or "", "posted": day, "url": ss.safe_http_url(url), "source": source,
            "role": role_type(title), "senior": ss.is_senior_title(title),
            "flags": badges(f"{title}\n{description or ''}"),
            "years": years_required(description),
            "h1b": h1b, "green_card": green_card,
        })
    # Newest first (future-dated typos capped at today; undated last), then heaviest filers.
    jobs.sort(key=lambda job: (min(job["posted"], today_iso) if job["posted"] else "", job["h1b"]),
              reverse=True)
    built = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {"version": 1, "built": built, "writer": writer, "since": since, "jobs": jobs}


def domains_from(companies_path) -> dict:
    """Each board's display name to the `domain:` its entry gives, for logos."""
    cfg = yaml.safe_load(Path(companies_path).read_text(encoding="utf-8")) or {}
    return {entry["name"]: entry["domain"]
            for entries in (cfg.get("companies") or {}).values() for entry in entries or []
            if isinstance(entry, dict) and entry.get("name") and entry.get("domain")}


def write(feed, out) -> Path:
    """Write the feed whole, so a page never reads a half-written file.

    One job per line: the website commits its lists several times a day, and a
    line per job keeps each commit to the jobs that changed.
    """
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    compact = {"ensure_ascii": False, "separators": (",", ":")}
    head = json.dumps({key: value for key, value in feed.items() if key != "jobs"}, **compact)
    lines = ",\n".join(json.dumps(job, **compact) for job in feed["jobs"])
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(f'{head[:-1]},"jobs":[\n{lines}\n]}}\n', encoding="utf-8")
    os.replace(temporary, path)
    return path
