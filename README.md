# AI Job Application Copilot

A Python-based, local-first job search and application assistant with a
human-in-the-loop (HITL) boundary. It discovers postings from selected public
feeds, evaluates fit using structured output from a local Ollama model, queues
strong matches in SQLite, and opens an application in a visible browser for
careful prefill. It never submits an application or bypasses CAPTCHA/security
checks.

## Project layout

```text
src/job_copilot/
  app.py                 Local operations UI entry point
  models.py              SQLAlchemy schema, DTOs, lifecycle, SQLite repository
  profile.py             Candidate validation and local resume PDF extraction
  matcher.py             Structured Pydantic-AI/Ollama fit evaluation
  ingestion.py           Greenhouse, Lever, Ashby, and Remotive feed imports
  autofill_agent.py      Human-confirmed browser autofill entry point
  browser_prefill.py     Playwright form handling and no-submit guardrail
  dashboard.py           Local HTTP API and dashboard server
  assets/                Packaged dashboard and local test form
```

## Setup

Requires Python 3.11+, Ollama, and a local Ollama model. Create an environment
and install the project:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m playwright install chromium
```

Copy and personalize the profile template and local settings:

```powershell
Copy-Item profile.example.json profile.json
Copy-Item .env.example .env
```

Edit `profile.json` with accurate candidate details and screening answers.
`resume_pdf_path` may be absolute or relative to `profile.json`; the resume is
read locally as selectable PDF text (scanned PDFs are not OCR'd). Replace every
example value before evaluating or autofilling real applications.

The matcher defaults to `http://127.0.0.1:11434/v1` and `qwen3`. Configure and
start Ollama locally, for example:

```powershell
ollama pull qwen3
```

Only loopback Ollama URLs are accepted. Candidate profile and resume text are
not sent to a remote model provider.

## Discover and evaluate jobs

The ingestion command imports jobs from a company-specific public ATS board,
or from Remotive's public remote-jobs feed. It does not crawl arbitrary sites:

```powershell
python -m job_copilot.ingestion greenhouse --board-token acme --company "Acme" --database jobs.sqlite3
python -m job_copilot.ingestion lever --site acme --company "Acme" --database jobs.sqlite3
python -m job_copilot.ingestion ashby --board-name acme --company "Acme" --database jobs.sqlite3
python -m job_copilot.ingestion remotive --database jobs.sqlite3
```

The dashboard's **Job Sources** page can manage Greenhouse, Lever, and Ashby
boards and optionally enable Remotive. Remotive asks users to link to its
listing and identify Remotive as the source; the dashboard labels those jobs
and its API advises no more than four fetches per day. Remotive listings are
remote-focused, may be delayed by 24 hours, and the optional India-only filter
also applies to them.

LinkedIn's documented job API is partner-oriented and does not provide this
app with a public candidate job-search feed. No authorized direct listing API
has been configured here for Naukri.com or Unstop. The app does not scrape
restricted pages; add individual postings through the manual URL/description
form, or use a separately authorized provider.

Evaluate all `DISCOVERED` jobs with structured fit results:

```powershell
python -m job_copilot.matcher --profile profile.json --database jobs.sqlite3
```

The evaluator records a 0–100 fit score, matching and missing skills,
preference mismatches, and a factual cover note derived only from profile and
resume facts. Jobs meeting `MINIMUM_FIT_SCORE` and candidate preferences enter
`QUEUED`; other evaluated jobs become `REJECTED`. Individual model failures
are recorded as `FAILED` without stopping the remaining queue.

## Run the local operations UI

```powershell
python -m job_copilot.app --profile profile.json --database jobs.sqlite3
```

Open the localhost URL printed in the terminal. The UI can accept a posting URL
with its company, title, and pasted description, score discovered jobs, show
ranked queued matches and skill gaps, and launch autofill for a queued job.
It intentionally does not fetch arbitrary URLs from the server; configure
supported feeds on the Job Sources page or use the explicit ingestion commands
above.

## Human-reviewed autofill

Choose **Open application and prefill** for a queued job. A visible browser
opens the listing; navigate to the employer's application form and handle
sign-in/security checks yourself. In the terminal, select the correct tab and
type `FILL` to authorize prefill. Supported labeled text/select fields and a
configured resume PDF may be filled; ambiguous, unsupported, or non-matching
select options are left for you to handle.

The browser agent does not click any submit button. Review every field, solve
any CAPTCHA/security challenge yourself, and submit manually. After submission,
mark the record `APPLIED` in the UI; the UI asks for confirmation.

## Lifecycle and storage

The SQLAlchemy repository stores jobs in a local SQLite database. Its lifecycle
is:

```text
DISCOVERED -> SCORED -> QUEUED or REJECTED
QUEUED -> FILLED -> APPLIED
```

`FAILED` and `SKIPPED` are also available where appropriate. Existing
standard-library SQLite `jobs` tables are copied into the new `job_records`
table on initialization. Personal profiles, local databases, PDFs, and `.env`
files are excluded from Git.

Export local job history when needed:

```powershell
python -m job_copilot.export --database jobs.sqlite3 --output history.csv
python -m job_copilot.export --database jobs.sqlite3 --output applied.json --status APPLIED --format json
```

The UI binds to `127.0.0.1` by default. Keep it local; do not expose it to a
network.

## Tests

```powershell
python -m pytest
```

The tests use mocked model outputs and local Playwright pages; they do not
contact a model provider or submit applications.
