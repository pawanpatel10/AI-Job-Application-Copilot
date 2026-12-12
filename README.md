# AI Job Application Copilot

An educational, human-in-the-loop job application assistant.

## Project roadmap

We will build this in small vertical slices:

1. **Profile foundation:** validate the personal details and screening answers
   used by every later component.
2. **Job storage:** save normalized jobs and pipeline statuses in SQLite.
3. **Job ingestion:** collect jobs from an explicit, respectful source.
4. **Fit scoring:** compare a job description with the profile
   using an explainable, structured baseline result.
5. **Browser prefill:** open a visible local demo form and stop
   before submission.
6. **Dashboard workflow:** review saved jobs and trigger the
   safe local prefill demo.
7. **Screening-answer prefill:** reuse validated work authorization and notice
   period answers in the local demo.
8. **Application history export (current step):** export locally stored job
   history to CSV or JSON.
9. **Dashboard downloads:** download the currently filtered job history as
   CSV or JSON.
10. **Dashboard summary (current step):** show local pipeline counts and average
    scored fit at a glance.

The application will never submit a job application automatically. A person
must review the completed form and click the final submit button.

## Step 1: profile foundation

### Setup

This project uses Python 3.11+ and a virtual environment:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

### Validate a profile

Copy the example and replace its placeholder values:

```powershell
Copy-Item profile.example.json profile.json
python -m job_copilot.profile profile.json
```

`profile.json` is intentionally ignored by Git because it contains personal
information. Keep `profile.example.json` free of real contact details.

### What to learn from this step

- `pyproject.toml` describes the package and its dependencies.
- `profile.py` defines a typed contract with Pydantic.
- JSON is the editable data format; Python code loads and validates it.
- Tests document the expected behavior and protect the contract as we grow.

## Step 2: SQLite job storage

The storage layer uses Python's standard-library `sqlite3` module, so it does
not add a database dependency.

### Run the storage tests

```powershell
python -m pytest
```

The tests cover inserting jobs, preventing duplicate job URLs, listing by
pipeline status, and changing a job to `FILLED` or `APPLIED`.

### Pipeline status

Jobs move through these states:

- `PENDING_REVIEW`: discovered and waiting for human review.
- `FILLED`: the browser agent has filled the form, but the user has not submitted it.
- `APPLIED`: the user reviewed and submitted the application.

The storage layer does not submit applications or open a browser.

## Step 3: public job ingestion

The ingestion command fetches current public listings from one explicitly
selected Greenhouse board or Lever site and stores them as `PENDING_REVIEW`.
It does not crawl other sites, send your profile anywhere, score jobs, or
submit applications. Re-running a scan skips job URLs already in the database.

```powershell
python -m job_copilot.ingestion greenhouse --board-token acme --company "Acme" --database jobs.sqlite3
python -m job_copilot.ingestion lever --site acme --company "Acme" --database jobs.sqlite3
```

Replace `acme` with the board token/site identifier shown in the employer's
public Greenhouse or Lever job-board URL. Use `--timeout` to override the
15-second per-request timeout. Import tests use mocked responses and do not
make live network requests.

## Step 4: explainable baseline fit scoring

The first scorer is deterministic; it does not call an LLM or send your profile
to a provider. It awards 80% of the score for profile skills explicitly found
in the job title/description and 20% for overlap between the job title and your
desired titles. Its Pydantic result includes the score, matched skills, profile
skills not mentioned, title/skill evidence, and whether the score meets the
threshold.

Create and personalize `profile.json` first, then run:

```powershell
python -m job_copilot.scoring --profile profile.json --database jobs.sqlite3 --minimum-score 80
```

The command scores jobs still in `PENDING_REVIEW` and saves the score and
unmentioned profile skills to SQLite. Jobs below the threshold remain stored
and visible; the threshold is a review signal, not a deletion filter. This
baseline is a learning aid, not a guarantee of job suitability.

## Step 5: local browser prefill demo

This step uses Playwright to fill a local HTML demo with the contact fields
and screening answers from `profile.json`, including work authorization and
notice period. It does not navigate to a job board, and it never clicks the
submit button. The browser opens visibly so you can inspect the values.

Install the Playwright browser once:

```powershell
python -m pip install -e ".[dev]"
python -m playwright install chromium
```

Run the demo:

```powershell
python -m job_copilot.browser_prefill --profile profile.json
```

The command pauses while you review the local page, then closes after you press
Enter. Tests run headlessly against the same local form and verify that it
remains unsubmitted.

## Step 6: local dashboard workflow

Start the dashboard after importing jobs and preparing `profile.json`:

```powershell
python -m job_copilot.dashboard --profile profile.json --database jobs.sqlite3
```

Open the printed `http://127.0.0.1:8765/` address in your browser. The dashboard
shows saved jobs, fit scores, missing skills, descriptions, and pipeline
statuses. Filter jobs by status, use **Save status** to update a job, or **Open local prefill demo** to
open the local sample form in a separate visible browser window. The selected
job's listing URL is never opened by the prefill action. After you close the
demo window, that job is marked `FILLED`; mark a job `APPLIED` only after you
personally review and submit it on the employer's website. The dashboard asks
for explicit confirmation before saving `APPLIED`, and its local API rejects
that status unless confirmation is included.

The server binds to `127.0.0.1` by default and stores no profile data in the
dashboard page. Keep it on localhost; do not expose it to a network.

## Step 8: application history export

Export all stored jobs or filter them by pipeline status:

```powershell
python -m job_copilot.export --database jobs.sqlite3 --output history.csv
python -m job_copilot.export --database jobs.sqlite3 --output applied.json --status APPLIED --format json
```

The output is read-only data derived from the local database. It includes the
job title, company, URL, location, fit score, missing skills, and pipeline
status. It excludes profile contact and screening answers. JSON is selected
automatically for a `.json` filename; CSV is used otherwise or when
`--format csv` is explicitly selected.

## Step 9: dashboard exports

The dashboard also provides **Download CSV** and **Download JSON** links. The
links include the selected status filter, so they export the same view shown on
the page. Downloads contain only job history fields and never include profile
contact or screening answers.

## Step 10: dashboard summary

The dashboard overview summarizes the entire local database: total jobs,
average fit score across jobs that have been scored, and counts for pending,
filled, and applied pipeline statuses. It changes after status updates and
never sends profile or job data outside localhost.