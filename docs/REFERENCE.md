# sponsorscan reference

Full command options, scoring details, optional integrations, and caveats.
For the short path to a first result, see the [README](../README.md).

Setup guides for specific situations:

- [OPT and STEM OPT](OPT_SETUP.md)
- [U.S. citizens](CITIZEN_SETUP.md)
- [Google Sheets](GOOGLE_SHEETS_SETUP.md)
- [Email notifications](EMAIL_SETUP.md)
- [Telegram alerts](TELEGRAM_SETUP.md)

---

## 1. Get the LCA data

Go to <https://www.dol.gov/agencies/eta/foreign-labor/performance> and download
the most recent **LCA Programs (H-1B, H-1B1, E-3)** disclosure files. Each is an
`.xlsx` file of 60-120 MB holding one quarter of filings, so a year of history
takes the four newest.

The page is long: press `Ctrl+F` (`Cmd+F` on macOS) and search for
**LCA Programs**. Under that heading, the files are named by fiscal year and
quarter, like `LCA_Disclosure_Data_FY2026_Q4.xlsx`. Take the four with the
highest fiscal year and quarter, and skip the record-layout PDFs next to them.
The browser saves them to your Downloads folder. DOL refuses downloads that do
not come from a browser, so a script or `curl` gets an error page.

`load-lca` takes all four in one command. `FY2026_Q*` below matches them; change
the year when the newest files have another. `--replace` clears any LCA data
loaded before.

### Windows PowerShell

```powershell
python sponsorscan.py load-lca (Get-ChildItem "$HOME\Downloads\LCA_Disclosure_Data_FY2026_Q*.xlsx").FullName --replace
```

PowerShell does not expand `*` for programs such as Python, so `Get-ChildItem`
lists the files and `.FullName` passes their full paths.

### macOS and Linux

```bash
python sponsorscan.py load-lca ~/Downloads/LCA_Disclosure_Data_FY2026_Q*.xlsx --replace
```

Naming the files one by one works too, in any order:
`load-lca Q1.xlsx Q2.xlsx Q3.xlsx Q4.xlsx --replace`.

Each file takes a minute or so. `load-lca` downloads and reads every file before
it changes the database, so a file that fails leaves the database as it was.
Together they build a local SQLite database of
employers with certified, denied, and withdrawn counts, the roles they filed
for, and the states in which they filed. The row count `load-lca` prints
includes blank rows that DOL leaves at the end of some files, so it can be
several times the number of filings.

When DOL publishes a new quarter, load just that file, without `--replace`, to
add it.

### Combining several years

More history means more files. After the four above, load older ones the same
way, without `--replace`. For FY2025 as well:

```powershell
python sponsorscan.py load-lca (Get-ChildItem "$HOME\Downloads\LCA_Disclosure_Data_FY2025_Q*.xlsx").FullName
```

DOL has not always published quarters the same way. The files hold one quarter
each now, but the FY2026 Q3 file once held the whole year so far, October 2025
to June 2026, before DOL replaced it with a file for that quarter alone. So each
filing is stored under the fiscal quarter of its own decision date, and a file
replaces exactly the quarters it contains. Files that overlap never count a
filing twice, and loading the same file again changes nothing. The quarters come
from the decision dates, so a renamed file still lands in the right place.

After storing each file, `load-lca` prints the quarters the database now covers,
ending with FY2025 Q1-Q4, FY2026 Q1-Q4 after the eight files above.

### The prebuilt table

The quarters loaded from DOL's files come to a table of a few MB. sponsorscan
publishes that table each quarter as the `lca-latest` release of this
repository, so anyone can load it in seconds:

```powershell
python sponsorscan.py load-lca --prebuilt --replace
```

It is the same public DOL data, loaded by the same code. Its `lca.json` names
the quarters it covers and the SHA-256 of the data file, and `load-lca` refuses a
download whose checksum does not match, leaving the database as it was. A
prebuilt table combines with DOL files like any other: load it, then load a newer
DOL file without `--replace` to add the quarters it has. `--prebuilt <path or URL
to an lca.json>` reads a table published somewhere else.

To refresh the published table when DOL releases a quarter, load the files it
should cover into an empty database: the four newest quarters of LCA filings,
and the green card files of the current and previous fiscal year. Then export,
upload both files over the old ones, and update the release's title and notes to
name the new quarters and files:

```powershell
$env:SPONSORSCAN_DB = "refresh.db"
python sponsorscan.py load-lca (Get-ChildItem "$HOME\Downloads\LCA_Disclosure_Data_FY2026_Q*.xlsx", "$HOME\Downloads\PERM_Disclosure_Data_FY202[56]_Q4.xlsx").FullName --replace
python sponsorscan.py export-lca lca.ndjson.gz
gh release upload lca-latest lca.ndjson.gz lca.json --clobber
```

`SPONSORSCAN_DB` keeps the build apart from your own `sponsorscan.db`, and
`--replace` clears each kind of filing before its first file. Read the quarters
`load-lca` prints for each file before uploading: a file that holds fewer
quarters than expected shows up there, and DOL has changed what its files hold
before. `export-lca` always writes the same bytes for the same
data, so the checksum changes only when the data does.

### Green card (PERM) filings

An H-1B lasts up to six years. An employer that also files PERM applications,
the first step of an employment-based green card, has kept people past that.
DOL publishes these filings on the same page, under **PERM Program**, as
`PERM_Disclosure_Data_FY2026_Q4.xlsx` and so on. Unlike the LCA files, each
holds its whole fiscal year so far, so the newest file of a year is the only
one needed for it. Load one like an LCA file:

```powershell
python sponsorscan.py load-lca "$HOME\Downloads\PERM_Disclosure_Data_FY2026_Q4.xlsx"
```

`load-lca` recognises a PERM file by its columns and stores it per quarter
beside the LCA filings, with the same rules: files that overlap never count a
filing twice, and reloading changes nothing. `--replace` clears the green card
filings before the first PERM file, and the LCA filings before the first LCA
file, so one command can load both kinds. "Certified
- Expired" counts as certified: DOL approved it, and the employer did not take
the next step in time. The prebuilt table includes the green card filings, so
`load-lca --prebuilt` loads them too.

### Resolving the files automatically

```powershell
python sponsorscan.py load-lca --latest --replace
```

`--latest` reads the DOL performance page, picks the four newest quarters among
the linked LCA disclosure files, prints their URLs, and asks before downloading.
It cannot be combined with explicit paths. DOL refuses requests that do not come
from a browser on most networks, so expect it to fail, and the database is left
as it was either way. When only the downloads are refused, `load-lca` prints the
four links to open in a browser and the one command that loads them from your
Downloads folder. When the page itself is refused, it says to download the files
by hand, as in [Get the LCA data](#1-get-the-lca-data).

The DOL restructuring that page is the expected failure, so a lookup that finds
nothing exits with the manual instructions rather than a traceback, and passing
a path by hand keeps working exactly as before.

## 2. Build the company list

```powershell
python sponsorscan.py discover
```

This is what keeps the tool from being a hand-typed watchlist. It reads the
employers you just loaded, keeps the ones nationwide that filed for tech and
data roles, guesses job-board slugs from their legal names, probes Greenhouse,
Lever, and Ashby (plus Workday when `--workday` is set), and writes every
confirmed board into `companies.yaml`.

The first run can take a while because it may perform thousands of HTTP probes.
Results are cached in the database as they land, so `Ctrl+C` is safe and a later
run resumes from the cache.

| Flag | Effect |
|---|---|
| `--states CA,NY,WA` | Restrict discovery to selected states; blank is nationwide |
| `--roles "machine learning,data scien"` | Use custom title keywords; blank uses the default tech/data set |
| `--min-certified 15` | Require heavier sponsorship history; default is 5 |
| `--max-certified 2000` | Skip employers above the specified number of certified LCAs; 0 removes the cap |
| `--no-merge` | Overwrite `companies.yaml` instead of adding to it |
| `--workday` | Also search Workday boards, where most large employers post |
| `--workday-min-certified 50` | Search Workday only for employers with at least this many certified LCAs; default 100 |

`discover` probes Greenhouse, Lever and Ashby by default. `--workday` adds a
slower search. For each guessed tenant it tries each of Workday's data centers,
then common site names such as `external` and `careers`. That is up to about 35
requests per employer, so it only covers heavier filers. In testing it found 9 of
12 known boards on its own.

When it finds an employer on Workday but cannot guess the site name, it prints
the partial slug, such as `adobe/wd5`. Open that employer's careers page, copy
the part of the URL after `myworkdayjobs.com/`, and add the full
`tenant/wdN/site` to `companies.yaml` by hand. Some employers use a tenant name
unrelated to their own (Morgan Stanley's is `ms`), and those can only be added by
hand. `discover` keeps hand-added entries when it rewrites the file.

Taleo, iCIMS and SmartRecruiters are not covered, which is why some universities
and hospitals will be missing.

## 3. Pull live postings

```powershell
python sponsorscan.py fetch-jobs --replace
```

This reads the boards listed in `companies.yaml`, fetches current postings, and
stores them in `sponsorscan.db`.

Use `--replace` when you want the jobs table to represent the latest fetch. Each
employer's stored postings are replaced once its boards answer. A board that
fails keeps its earlier postings, and stopping a fetch part way loses nothing
already stored. Employers you removed from `companies.yaml` are dropped. With
`--providers` or `--skip-providers`, only the fetched providers' postings change.
Run the same command again whenever you want refreshed postings.

| Flag | Effect |
|---|---|
| `--companies path.yaml` | Read boards from a file other than `companies.yaml` |
| `--delay 0.4` | Seconds to wait between boards (default 0.4) |
| `--providers workday` | Fetch only the named providers, comma-separated |
| `--skip-providers workday` | Fetch every provider but these. GitHub's servers are refused by Workday, so a scheduled run there skips it and a home computer fetches it |

### Workday boards

A Workday slug is `tenant/wdN/site`, read from the careers page URL:
`adobe.wd5.myworkdayjobs.com/external_experienced` becomes
`adobe/wd5/external_experienced`.

```yaml
companies:
  workday:
    - {slug: adobe/wd5/external_experienced, name: Adobe}
```

Workday's job list has no descriptions, and the report needs them to check for
citizenship, degree and experience requirements. So `fetch-jobs` reads the whole
list but opens only postings from the last two days, one request each. Large
employers list thousands of jobs, and Workday often asks for slower requests, so
the default list's Workday boards can take from half an hour to a few hours. A
board that takes over 10 minutes is recorded as failed, and the fetch moves on.
To get everything else first, run `fetch-jobs --replace --skip-providers workday`
and then `fetch-jobs --replace --providers workday`; the dashboard does this for
you.

| Flag | Effect |
|---|---|
| `--workday-days 5` | Open Workday postings up to 5 days old. Raise it when running the report with `--hours` above 48, or older postings will be missing |

## 4. Generate the standard report

```powershell
python sponsorscan.py report --out matches.csv
```

The report defaults to locations anywhere in the United States. Pass
`--locations` to narrow it.

| Flag | Effect |
|---|---|
| `--locations "san francisco,santa clara,remote"` | Match comma-separated location substrings |
| `--any-location` | Keep postings that miss the location filter instead of dropping them |
| `--sponsors-only` | Drop employers with no certified LCAs on record |
| `--include-senior` | Stop filtering Senior, Staff, Principal, and Director titles. Titles that also say intern, new grad, early career, entry level or apprentice are kept either way |
| `--fuzzy-cutoff 90` | Employer name matching threshold; `0` requires an exact match (default 90) |
| `--top 40` | Control how many rows print in the terminal; the CSV still contains every match |

The generated CSV is written in the current folder. It can be opened directly in
Excel or imported into Google Sheets.

### The new-jobs feed

```powershell
python sponsorscan.py feed --out data/jobs-boards.json
```

`feed` writes the postings dated today or yesterday, in the United States, as
JSON for a jobs page; the website's daily list is built with it. It is not
filtered by a profile. Each job carries its title, company, location, date and
link, a role type for filter chips (`engineering`, `data`, `research`,
`product`, `business` or `other`), whether the title is senior, the employer's
H-1B and green card filing counts, up to three flags read from the
description (`citizens_only`, `clearance` and `no_sponsorship`), and `years`:
the most experience the description requires, read as the report reads it, or
`null` when it states none. The description itself is not written out. Most boards give a date without a time, so "new" is
a day, not 24 hours. The file has one job per line, so a list committed to a
repository several times a day changes only by the jobs that changed.

| Flag | Effect |
|---|---|
| `--days 3` | Postings from today and up to 3 days back (default 1) |
| `--all` | Every open US posting, dated or not, for a list of all the jobs. Workday postings are opened only when recent (see `--workday-days`), so older ones are not in the database to list |
| `--writer workday` | Names the file in its header, when two runs each write half of a list |
| `--companies path.yaml` | The board list whose `domain:` values become each job's logo domain |

## Building a profile

```powershell
python sponsorscan.py setup
```

Asks for a name, an id, work authorization, target roles, skills, preferred
locations, an experience ceiling and a report window, then writes a complete
profile to `profiles/<id>.json`. Blank answers take the shown default, `Ctrl+C`
exits without writing, and an existing file is never replaced without asking.

| Flag | Effect |
|---|---|
| `--profiles-dir DIR` | Write somewhere other than `./profiles` |

Everything the wizard does not ask about keeps its default, so the written file
is a full profile in the existing format and stays editable by hand.

Skills are rated with three labels rather than a number:

| Label | Stored weight |
|---|---|
| Strong - a core skill | 7 |
| Comfortable | 5 |
| Familiar | 3 |

The wizard also shows which skill names the scorer recognises. It has patterns
for roughly 80 skills, each with its common spellings, so `Kubernetes` also
matches `K8s` and `PostgreSQL` also matches `Postgres`.

A name outside that set is not rejected. It falls back to a literal match on
exactly what you typed, which works when a posting spells it the same way and
scores nothing when it does not: `Postgres` never matches a posting that says
`PostgreSQL`. The wizard flags those as you type and suggests the recognised
name, and `doctor` reports them for profiles edited by hand.

Those are the weights the shipped examples already use. `score_skills` sums the
weights of every matched skill against a 42-point cap, so against a default
`minimum_score` of 95 the difference between a 6 and a 7 is noise. The reason
for labels is the opposite problem: rating every listed skill 8 or higher
reaches the cap after five matches, and every posting then scores alike. Three
labels force the relative spread that ranking depends on. The file still stores
plain integers, so any value can be tuned afterwards.

## Checking a setup

```powershell
python sponsorscan.py doctor
```

Every stage of the pipeline is long-running and cached, so a misconfiguration
usually surfaces as an empty CSV rather than an error. `doctor` inspects each
stage in order and reports the first one that needs attention, while still
running the rest so a single invocation shows the whole picture.

| Flag | Effect |
|---|---|
| `--profile profiles/yours.json` | Also validate a profile and warn about contradictory settings; omitted skips the profile checks |
| `--db path/to/sponsorscan.db` | Inspect a database other than `./sponsorscan.db`; `SPONSORSCAN_DB` also works |
| `--companies path/to/companies.yaml` | Inspect a company list other than `./companies.yaml` |

It reports `FAIL` for a stage that blocks a run, and `WARN` for something that
degrades results without stopping them: stale postings, a `minimum_score` set
high enough to empty the report, a profile with no roles or skills, a
`work_authorization` that contradicts the `reject_*` flags, or notifications
enabled in the profile without the matching environment variables.

The exit code is 1 when any check fails and 0 otherwise, so it also works as a
preflight step in CI.

## What the score means

| Signal | Points |
|---|---|
| Employer has certified LCAs | +40 |
| 25 or more certified | +10 |
| Half or more filings at prevailing wage Level III/IV | +10 |
| Has filed for a similar job title | +15 |
| Entry-level title | +20 |
| Location match | +15 |
| Posting explicitly states sponsorship | +10 |

Anything hitting a disqualifier is dropped before scoring, not penalized.
Disqualifiers in the standard report include citizenship requirements, security
clearance, ITAR/export-control restrictions, and sponsorship-negation language.
A restriction stated in the negative ("this role does not require a security
clearance") does not count, and neither does export-control boilerplate ("may be
subject to U.S. export control laws"); a requirement to work with
export-controlled material does.

### How requirements are read

Both reports read requirements from the posting body, and only a stated
requirement drops a job:

- **Years of experience.** A figure counts only when it is required. It is
  skipped when its clause says preferred, a plus or nice to have, or when it
  sits under a "Preferred qualifications" heading; when it describes the
  employer ("our team brings 20 years of experience"); and when it stands in for
  a degree ("a bachelor's degree or 4 years of equivalent experience"). Several
  bars joined by "or" ("BS with 2+ years, or MS with 0 years") count as the
  lowest. Written-out numbers ("five (5) years") are read too.
- **Degrees.** A master's or PhD is required only when no lower option is
  offered beside it, so "Bachelor's or Master's degree required", "BS/MS" and
  "Master's degree or equivalent experience" do not drop a job. "MS" followed by
  a Microsoft product ("MS Excel", "MS SQL Server") is not a degree.

## Personalized reporting

The standard `report` command ranks jobs primarily from employer sponsorship
history, title, and location. A personalized report can add stricter candidate
eligibility checks and resume-weighted ranking.

A personalized setup may account for:

- target role families, including research roles and, for someone with a
  PhD, postdocs (see [OPT_SETUP.md](OPT_SETUP.md#research-roles));
- skills demonstrated on the candidate's resume, entered by hand rather than
  parsed from a file;
- maximum acceptable experience requirements;
- degree requirements;
- seniority indicators;
- work authorization;
- company preferences;
- posting age;
- previously seen jobs.

The personalized report script is run after `fetch-jobs` and reads from the same
`sponsorscan.db` database:

```powershell
python sponsor_daily_report.py `
  --hours 48 `
  --out matches_48h.csv `
  --new-out new_jobs_48h.csv
```

PowerShell uses the backtick character for line continuation. The same command
can be entered on one line:

```powershell
python sponsor_daily_report.py --hours 48 --out matches_48h.csv --new-out new_jobs_48h.csv
```

On macOS or Linux:

```bash
python sponsor_daily_report.py \
  --hours 48 \
  --out matches_48h.csv \
  --new-out new_jobs_48h.csv
```

The report keeps a local state file so `new_jobs_48h.csv` contains only jobs it
has never reported before. Keep each user's state file separate when running
reports for more than one person.

- **Every reported job is remembered for 60 days**, not only the ones present this
  run. If a board fails to fetch, its jobs come back on the next good run without
  being reported a second time.
- **A newly tracked company starts silently.** The first time a company appears,
  for example after `discover` adds it, its current postings go into the full
  report but not the new-jobs file. That keeps a months-old backlog out of your
  email. Its next opening is reported as new. A board that answered with no
  postings already counts as tracked.
- **The first run reports everything**, because there is nothing to compare
  against yet. A state file from an older version is upgraded in place, and no
  company is silenced during the upgrade run.

| Flag | Effect |
|---|---|
| `--profile profiles/mine.json` | Load candidate configuration from a profile |
| `--db path/to/sponsorscan.db` | Read a database other than `./sponsorscan.db`; `SPONSORSCAN_DB` also works |
| `--hours 72` | Widen or narrow the posting window |
| `--min-score 110` | Raise the combined-score floor |
| `--fuzzy-cutoff 95` | Tighten employer name matching; `0` requires an exact match |
| `--out matches.csv` | Path for the all-matches CSV (overrides the profile's `output_files.all_matches`) |
| `--new-out new_jobs.csv` | Path for the new-jobs CSV (overrides the profile's `output_files.new_matches`) |
| `--state .sponsorscan_state.json` | Path for the seen-jobs state file (overrides the profile's `output_files.state`) |
| `--top 25` | Number of rows to print in the terminal (default 25) |
| `--include-non-us` | Keep postings outside the United States |
| `--include-unknown-posted` | Keep postings whose ATS supplies no usable date |
| `--reset-state` | Treat every current match as new |
| `--dropped-out dropped.csv` | Where to write the dropped jobs; by default the `--out` name with `_dropped` added |

Every job a rule drops is written to a third CSV beside the matches, such as
`yourid_matches_48h_dropped.csv`, with a `reason` column. A work-authorization
drop names the rule and quotes the words that triggered it, for example
`U.S. citizenship required: "must be a US citizen"`. If a job you would want
shows up there, the reason says which rule to look at. Postings outside the
time window, and titles outside your target roles, are not listed: they are not
judgments about the job, and there are far more of them.

A posting is dropped as outside the US only when its location names somewhere
else and nowhere in the US. One listing several places counts as US if any of
them is, so "New York or London" is kept. A location that names no state or
country, such as "San Francisco", "Remote" or "2 Locations", is kept and marked
"location unclear" in `why_ranked`; open the posting to check it is in the US.

Employer matching uses the same lookup as `report`. Among the DOL names that
match a company equally well, the one with the most certified LCAs wins, so
"Amazon" joins to Amazon.com Services LLC rather than to a small filer named
just "AMAZON". The `lca_employer` column of the CSV names the DOL employer each
job was matched to.

Four more columns describe that employer's filings. They are shown, not
scored, so you can judge for yourself:

| Column | Meaning |
|---|---|
| `lca_years` | The fiscal years with filings among those loaded, such as `FY2025-FY2026` |
| `lca_client_site_share` | Share of filings that place the worker at another company's site, the mark of a staffing or consulting firm. At 50% or more, `why_ranked` says so |
| `lca_new_hire_share` | Share of filings for new hires rather than extensions. A new grad needs an employer that files for new hires, not only renewals |
| `perm_certified` | Green card (PERM) applications certified for the employer in the quarters loaded. When above zero, `why_ranked` says "sponsors green cards" |

`why_ranked` also says "no filings since FY…" when an employer's last filing is
two or more fiscal years before the newest loaded. These need a database loaded
by this version of `load-lca`; an older one shows them empty until it is loaded
again.

## Work-authorization configurations

Work-authorization filtering should be configured separately from resume
scoring.

### OPT and STEM OPT

By default (`"reject_no_future_sponsorship": true`), an OPT or STEM OPT profile
rejects postings that refuse visa sponsorship "now or in the future", because
OPT is temporary and those roles cannot transition to H-1B. Set
`"reject_no_future_sponsorship": false` if you want to keep roles that are only
available for the length of your OPT. Generic "no visa sponsorship" wording is
still distinguished from explicit OPT exclusions; in all cases, an OPT profile
rejects jobs that explicitly:

- exclude OPT, STEM OPT, or CPT candidates;
- require permanent or unrestricted work authorization;
- require U.S. citizenship or permanent residence;
- require an active security clearance;
- impose an incompatible ITAR or export-control restriction.

Whether a role is suitable for a STEM OPT extension also depends on the employer
and the candidate's individual circumstances. Always verify the posting and the
employer before applying.

### U.S. citizens

A citizen-oriented configuration can keep postings that require U.S.
citizenship or U.S.-person status. Citizenship does not automatically mean that
the candidate holds an active security clearance, so clearance-required roles
should remain separately configurable.

Resume skills, target roles, seniority, experience limits, and degree filters
should still be personalized for the individual candidate.

## Optional Google Sheets synchronization

A Google Sheets integration can replace the contents of two worksheet tabs after
each report:

- `All Matches 48h`
- `New Jobs 48h`

`scripts/update_google_sheet.py` reads:

```text
GOOGLE_SERVICE_ACCOUNT_JSON
GOOGLE_SPREADSHEET_ID
```

from environment variables or GitHub Actions secrets, plus `ALL_MATCHES_CSV` and
`NEW_JOBS_CSV` to find the report files.

The Google service account must be given Editor access to the destination
spreadsheet. Do not commit the service-account JSON file or its contents to the
repository.

`--check` confirms the key, the spreadsheet ID and the sharing without writing
anything. The example workflow runs the uploader after report generation, and
[GOOGLE_SHEETS_SETUP.md](GOOGLE_SHEETS_SETUP.md) walks through the setup. Its
client libraries are kept out of the main requirements file so that a plain
install stays small:

```powershell
pip install -r requirements-sheets.txt
```

## Optional email notifications

Email notifications can be sent only when `new_jobs_48h.csv` contains at least
one job. A Gmail-based sender typically reads:

```text
GMAIL_ADDRESS
GMAIL_APP_PASSWORD
NOTIFICATION_EMAIL
```

from environment variables, GitHub Actions secrets, or the file that
[`secrets`](#saving-the-alert-settings) saves.

`GMAIL_ADDRESS` must be a real Gmail account used to send the message. It is not
the Google Sheets service-account address. `GMAIL_APP_PASSWORD` must belong to
the same Gmail account.

When the last `fetch-jobs` run could not read a board, the email ends with a
list of those boards and their errors, with a line on what each kind of error
usually means. A 404 that repeats run after run means the board moved or its
slug in `companies.yaml` is wrong; a 429 means the site asked to slow down, and
Workday turns away many cloud servers, GitHub's included; other errors, such as
timeouts, usually clear on the next run. The list only rides along on an email that
is already going out, so a broken board never sends mail on its own. The script
reads failures from `sponsorscan.db`, or from `SPONSORSCAN_DB` when that is set.

`python scripts/send_job_email.py --check` logs in to Gmail without sending,
which confirms the credentials. The example workflow runs the sender after the
Google Sheets update, and [EMAIL_SETUP.md](EMAIL_SETUP.md) walks through the
setup.

Do not commit email passwords, app passwords, recipient addresses, or other
private configuration to the repository.

## Running everything with one command

`run` does a whole day's work for one profile: it refreshes the employer data,
fetches the job boards, writes the report, and sends each alert you have set up.
Save the alert settings once with `secrets`, then `run` needs nothing typed:

```powershell
python sponsorscan.py secrets
python sponsorscan.py run
```

On the installed copy these are `sponsorscan secrets` and `sponsorscan run`. In
order, `run`:

1. Picks the profile: `--profile` if given, otherwise the dashboard's
   (`.sponsorscan-dashboard/profile.json`), otherwise the only profile in
   `profiles/` that is not an example. It prints the one it uses.
2. For a profile that needs sponsorship, loads the published employer table when
   none is loaded or a newer one has been published. Data loaded from DOL's own
   files is left alone, and if the check fails the loaded data is kept.
3. Runs `fetch-jobs --replace`, then the report, which writes the profile's
   `output_files`.
4. Sends each alert whose settings are all there, from the terminal or the saved
   file: email, Telegram, then Google Sheets. Each is given the report's file
   names, so `NEW_JOBS_CSV` and `ALL_MATCHES_CSV` never need setting by hand.
   An alert with only some of its settings is skipped, and the summary says
   which are missing.

A failed fetch or report stops the run before any alert, since alerts from a
stale or missing report would mislead. A failed alert does not stop the others.
`run` ends with a line for each step, done, skipped or failed, and exits 1 when
anything failed. It does not schedule itself: to run every day, point your
system's scheduler at it, or use [GitHub Actions](#github-actions-automation).

### Saving the alert settings

`secrets` asks for the Gmail address, App Password and recipient, the Telegram
bot token and chat ID, and the Google key file's path and spreadsheet ID. The
App Password and the token do not show as you type, and a blank answer keeps the
saved value, so you can add one alert at a time. It then runs the `--check` of
each alert that has all its settings.

The settings go in `secrets.env` beside your database: in `~/.sponsorscan` on
the installed copy, or the repository folder for a clone, where `.gitignore`
keeps it out of commits (`SPONSORSCAN_SECRETS` names another path). The file is
readable by your account only (mode 600; on Windows, no access inherited from
the folder). A variable set in the terminal wins over the file, so GitHub
Actions secrets and one-off overrides behave as before. `doctor` reads the file
too. `secrets --clear` deletes it, and `sponsorscan uninstall` deletes it even
when it keeps the rest of your data.

## GitHub Actions automation

The complete process can run on a schedule through GitHub Actions:

1. Check out the repository.
2. Install Python dependencies.
3. Restore or build `sponsorscan.db`.
4. Fetch current postings (skipping Workday, which blocks GitHub's runners).
5. Generate the personalized report.
6. Update Google Sheets (when configured).
7. Send email and/or Telegram alerts when new matches exist (when configured).
8. Upload the CSV files as workflow artifacts.
9. Commit the updated state file when it changes.

A scheduled workflow can also include `workflow_dispatch` so it can be tested
manually: on your repository's GitHub page, open the **Actions** tab, click
**sponsorscan** in the list on the left, then **Run workflow** on the right.

`workflows/sponsorscan.example.yml` is a starting point rather than a working
configuration. Copy it to `.github/workflows/`, then fill in the profile path,
the output filenames, and the steps you actually want:

```powershell
New-Item -ItemType Directory -Force .github\workflows | Out-Null
Copy-Item workflows\sponsorscan.example.yml .github\workflows\sponsorscan.yml
```

`.gitignore` excludes `profiles/*.json` so personal profiles are not pushed by
accident. Because the GitHub Actions runner needs your profile file, use a
**private** repository (a fork of a public repository cannot be made private;
create a new private repository and push to it instead) and force-add your
profile with `git add -f profiles/<id>.json`. Do not force-add a personal
profile to a public repository.

Store credentials under:

```text
Repository Settings
  -> Secrets and variables
  -> Actions
```

This is your own copy of the repository on GitHub, the one the workflow runs
in, not `sponsorscan/sponsorscan`. **Settings** is the last tab along the top of the
repository page; on a narrow window it is under the `...` menu at the end of
the tabs. Only the repository's owner sees it.

Never place secret values directly in the workflow YAML.

### When the DOL site blocks the runner

The workflow loads the prebuilt table first (see
[The prebuilt table](#the-prebuilt-table)), which the runner can always reach,
so most users never need what follows.

The DOL site sits behind bot protection that rejects GitHub's runners, so
`load-lca --latest` usually fails there. The workflow handles that. It caches
the database, tries a refresh on the first run of each month, and keeps using
the cached copy if the refresh fails. A run fails only when there is no cached
copy at all, which is the very first run, or when the cache has expired after 7
days without a run.

To give it a way in, download the four newest **LCA Programs (H-1B, H-1B1,
E-3)** files in a browser (one per quarter, see
[Get the LCA data](#1-get-the-lca-data)), put them somewhere the runner can
fetch without logging in, and point a repository variable at them, with the
URLs separated by spaces:

```text
Repository Settings
  -> Secrets and variables
  -> Actions
  -> Variables
  -> LCA_FILE_URL = https://.../LCA_Disclosure_Data_FY2026_Q1.xlsx https://.../LCA_Disclosure_Data_FY2026_Q2.xlsx https://.../LCA_Disclosure_Data_FY2026_Q3.xlsx https://.../LCA_Disclosure_Data_FY2026_Q4.xlsx
```

The runner downloads the URLs without logging in, so they must be public. A
GitHub release in a **public** repository works. The DOL files are public
government data, so it is fine to host them in a public repository even when
your sponsorscan copy is private. In the browser:

1. Open a public repository you own and click **Releases** in the right-hand
   sidebar, then **Draft a new release**.
2. Under **Choose a tag**, type a name such as `lca-fy2026` and click
   **Create new tag**.
3. Drag the four downloaded `.xlsx` files onto the **Attach binaries** box, wait
   for the uploads to finish, and click **Publish release**.
4. Under **Assets** on the published release, right-click each `.xlsx` and copy
   its link. Each looks like
   `https://github.com/<you>/<repo>/releases/download/lca-fy2026/LCA_Disclosure_Data_FY2026_Q4.xlsx`.
   The four links, separated by spaces, are the value for `LCA_FILE_URL`.

With the GitHub CLI, the same release is one command:

```powershell
gh release create lca-fy2026 (Get-ChildItem "$HOME\Downloads\LCA_Disclosure_Data_FY2026_Q*.xlsx").FullName --repo <you>/<public-repo> --title "LCA data FY2026"
```

The variable is only used when the prebuilt table and `--latest` both fail.
Update it when you want newer quarters; until then the cached copy keeps the
workflow running. An older copy of the workflow quotes the variable, which works
only with a single URL; copy the `Load LCA data` step again from
`workflows/sponsorscan.example.yml` to use several.

## Running the offline checks

Neither of these touches the network.

`selftest.py` drives the whole pipeline end to end against a synthetic DOL file
and synthetic postings:

```powershell
python selftest.py
```

The unit tests cover the filtering, scoring, and parsing rules directly:

```powershell
pip install -r requirements-dev.txt
python -m pytest tests -q
```

Both commands work on Windows, macOS, and Linux while the virtual environment
is active.

## Installed copy

The one-line installers in the README (`install.sh`, `install.ps1`) put
everything in one folder, `~/.sponsorscan` (`%USERPROFILE%\.sponsorscan` on
Windows):

| Path | Holds |
|---|---|
| `bin/` | the `sponsorscan` command, on PATH; a private copy of uv; the updater's own copy |
| `python/`, `.venv/`, `cache/` | Python 3.12 and the dependencies |
| `app/` | the code of one commit of `main`, named in `app/.sponsorscan-commit` |
| `app.previous/` | the code before the last update |
| everything else | your data: `sponsorscan.db`, `profiles/`, the dashboard workspace, reports and state files |

`sponsorscan` runs every command from that folder, so the database and reports
land there whichever folder you start it from; commands print the full path of
each file they write. A `companies.yaml` in the folder (yours, or written by
`discover`) replaces the shipped list; without one, each update's list applies.

**Updates.** Once a day, before a command runs, `sponsorscan` asks GitHub for
`main`'s latest commit (5-second limit; offline, it runs the copy you have). A
newer commit is downloaded into `app.next/`, its new dependencies installed, and
then swapped in for `app/`. Any failure leaves the installed copy as it was. The
updater runs from its own copy in `bin/`, refreshed after each update, so a
version without a working updater cannot stop the next one.

| Command or variable | Effect |
|---|---|
| `sponsorscan update` | check now |
| `sponsorscan update --undo` | go back to `app.previous/` and skip the undone commit until a newer one lands |
| `sponsorscan uninstall` | remove the folder and the PATH entry; your data moves to `~/sponsorscan-data` unless you choose to delete it, and the alert settings saved by `secrets` are deleted either way |
| `SPONSORSCAN_NO_UPDATE=1` | never check |
| `SPONSORSCAN_HOME` | install somewhere else (read by the installers) |
| `SPONSORSCAN_SOURCE` | install a local checkout instead of downloading `main` (used by CI) |
| `SPONSORSCAN_NO_START=1` | finish installing without opening the dashboard |

Running the installer again on an installed copy updates it. Scheduled runs
from GitHub Actions do not use any of this; they keep working as described in
[GitHub Actions automation](#github-actions-automation).

## Caveats, read these

**ATS providers can change their APIs.** `selftest.py` and `pytest` verify the
parsing, matching, filtering, and ranking logic offline. If a live board stops
returning jobs or changes its JSON structure, the corresponding `fetch_*`
function in `sponsorscan.py` is the first place to inspect.

**An LCA filing is not a job offer or a guarantee.** It means the employer filed
for someone at some point in the disclosure period. It is evidence of prior
willingness to sponsor, nothing more.

**Employer name matching is imperfect.** DOL sees legal entity names, while job
boards show brand names. Instacart, for example, files as Maplebear Inc. Fuzzy
matching at cutoff 90 handles many differences, and ties go to the employer with
the most filings. Check the `lca_employer` column of the CSV: when it names the
wrong company (an abbreviation such as "AWS" can land on an unrelated filer),
add `lca_name:` with the filing name to that company's entry in
`companies.yaml`, for example `{slug: instacart, name: Instacart, lca_name: Maplebear}`.

**`discover` guesses slugs, and a guess can land on the wrong company.** A probe
only proves that the board exists, not that it belongs to the employer whose
name produced the guess. Single-token guesses on multi-word names are
deliberately avoided, but collisions can still occur. If a company's postings
look unrelated to the company, remove its line from `companies.yaml`.

**No employer is excluded by name.** An earlier version filtered out anything
whose name matched "consulting" or "staffing." That dropped Palantir Technologies
Inc. as a false positive while keeping firms such as Tata Consultancy, Infosys,
Accenture, and Cognizant. The available filing data is a better signal than a
company-name heuristic.

Two CSV columns are especially useful:

- `lca_senior_wage_share`: the share of filings at prevailing wage Level III/IV.
- `lca_denied_withdrawn_rate`: the share of filings that were denied or
  withdrawn. It is shown for information and does not lower the score. A
  withdrawal usually means the candidate took another offer or the role closed,
  and large sponsors withdraw certified filings routinely, so a high rate does
  not mean an employer avoids sponsoring.

Judge employers using those signals rather than company name alone.

**Expect a low discovery hit rate.** Most employers will not match any slug guess
because they use a different provider or because their board URL does not
resemble their legal name. A few hundred confirmed boards out of a few thousand
candidates is still substantially broader than a hand-maintained list.

**OPT candidates do not necessarily need immediate sponsorship.** A candidate's
current employment authorization and a company's willingness to sponsor later
are separate questions. The eligibility filter matters for present
applications; LCA history is evidence that may matter for a later transition.

**Cap-exempt employers are underrepresented.** Universities,
university-affiliated nonprofits, and national laboratories often use ATS
providers that sponsorscan does not yet support. Those employers may require a
separate fetcher.

## Security and privacy

The following files and values should never be committed:

- `sponsorscan.db`;
- service-account JSON files;
- Gmail app passwords;
- personal resume data;
- private profile files;
- generated state files containing personal tracking history;
- local CSV reports, unless intentionally published.

Add local and personalized files to `.gitignore` before enabling automation.
