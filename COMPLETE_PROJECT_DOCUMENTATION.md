# AI Job Application Copilot: Complete Project Documentation

## 1. Project Overview

AI Job Application Copilot is a local-first, human-in-the-loop (HITL) assistant for discovering, scoring, prefill, and tracking job applications. It is designed primarily for India-based software engineering candidates and supports full-time roles and internships.

The project combines:

- A Python 3.11+ backend.
- A SQLAlchemy/SQLite local database.
- Pydantic and Pydantic-AI data validation.
- A local Ollama model for structured fit evaluation.
- A React 18 and Tailwind CSS single-page dashboard.
- Playwright-based visible-browser form prefilling.
- A Manifest V3 Chrome/Edge extension.
- Public ATS and remote-job JSON feeds.
- PDF resume extraction using `pypdf`.

The system is intended to reduce repetitive form entry, not to submit applications automatically. It does not bypass logins or CAPTCHAs and never clicks an employer's final Submit button.

The default local endpoints are:

- Dashboard/API: `http://127.0.0.1:8765`
- Ollama: `http://127.0.0.1:11434/v1`

## 2. Technology Stack

| Area | Technology |
|---|---|
| Backend language | Python 3.11+ |
| HTTP server | Python `ThreadingHTTPServer` and `BaseHTTPRequestHandler` |
| Validation | Pydantic 2 |
| Database | SQLAlchemy 2 with SQLite |
| Local AI | Pydantic-AI with the Ollama provider |
| Browser automation | Playwright Chromium |
| PDF processing | `pypdf` |
| Frontend | React 18 |
| Styling | Tailwind CSS and CSS variables |
| Build | Vite, `@vitejs/plugin-react`, `vite-plugin-singlefile` |
| Browser extension | Manifest V3 for Chrome/Edge |
| Tests | pytest and Playwright |

Python dependencies and development dependencies are declared in `pyproject.toml`.

## 3. Repository Structure

```text
AI-Job-Application-Copilot/
├── src/job_copilot/
│   ├── app.py                  CLI entry point with strict startup validation
│   ├── config.py               Environment and loopback Ollama settings
│   ├── models.py               Pydantic models, SQLAlchemy models, lifecycle
│   ├── jobs.py                 Backward-compatible exports for job classes
│   ├── profile.py              Candidate profile and PDF extraction
│   ├── ingestion.py            Public source fetchers and deduplication
│   ├── matcher.py              Ollama fit evaluation and preference checks
│   ├── scoring.py              Deterministic fallback-style score engine
│   ├── export.py               CSV and JSON export
│   ├── smoke_test.py           Safe local Ollama verification
│   ├── browser_prefill.py      Visible Playwright browser sessions
│   ├── autofill_agent.py       Compatibility wrapper for Playwright prefill
│   ├── dashboard.py            HTTP API and dashboard server
│   └── assets/
│       ├── dashboard.html      Built self-contained React dashboard
│       └── application_form.html Local safe prefill demo
├── frontend/
│   ├── src/App.jsx             Application shell and client-side state
│   ├── src/api.js              Frontend API request helper
│   ├── src/components/         Seven primary UI feature components
│   └── src/index.css           Themes and shared UI styles
├── extension/
│   ├── manifest.json           Manifest V3 permissions and content script
│   ├── background.js           MV3 API proxy and tab audit storage
│   ├── content.js              SPA, iframe, and Shadow DOM form interaction
│   ├── popup.html/popup.js     Extension controls and learned-answer review
├── tests/                      pytest and Playwright test suite
├── profile.example.json        Candidate profile template
├── sources.example.json        Source configuration template
├── .env.example                Ollama, database, and Adzuna settings
├── pyproject.toml              Package and Python dependencies
└── jobs.sqlite3                Runtime local SQLite database
```

Generated or personal runtime files are excluded by `.gitignore`: `profile.json`, `sources.json`, `.env`, SQLite files, PDFs, virtual environments, cache directories, and `frontend/node_modules`.

## 4. Configuration and Local Data

### 4.1 Settings

`src/job_copilot/config.py` loads values from `.env` and environment variables:

- `DATABASE_PATH`: SQLite database path, default `jobs.sqlite3`.
- `MINIMUM_FIT_SCORE`: Queuing threshold from 0 to 100, default 75.
- `OLLAMA_BASE_URL`: Local Ollama base URL, default `http://127.0.0.1:11434/v1`.
- `OLLAMA_MODEL`: Local model name, default `qwen3`.
- `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`: Optional Adzuna credentials.

`validate_ollama_url()` prevents remote or credential-bearing model endpoints. It allows only unauthenticated HTTP URLs on `localhost`, `127.0.0.1`, or `::1`.

### 4.2 Candidate Profile

`profile.json` is validated by the `Profile` and `ScreeningAnswers` Pydantic models.

It contains:

- Name, email, phone, and location.
- GitHub, LinkedIn, and optional portfolio URLs.
- Target roles and skills.
- Core technical stack.
- Experience summary.
- Preferred Indian locations and work modes.
- Minimum salary in annual rupees.
- Notice period and work authorization.
- Current CTC, expected CTC, sponsorship status, and years of experience.
- Reusable custom application answers.
- Optional local resume PDF path.

The legacy `desired_job_titles` profile key is accepted as an alias for `target_roles`. Unknown profile fields are rejected instead of silently ignored.

Relative resume paths are resolved relative to the profile JSON file. Resume PDFs are read only locally.

### 4.3 Source Configuration

`sources.json` is validated by `JobSourcesConfig`.

Supported source types:

- Greenhouse board token plus company name.
- Lever site handle plus company name.
- Ashby board name plus company name.
- Remotive feed toggle.
- Arbeitnow feed toggle.
- Optional Adzuna India feed.

Additional filters include:

- `india_only`.
- `location_keywords`.
- `job_type`: `all`, `full_time`, or `internship`.
- Adzuna query and location.

## 5. Data Model

### 5.1 `JobRecord`

SQLAlchemy stores each listing in the `job_records` table in SQLite.

Columns include:

- `id`
- `job_url`, enforced unique
- `company_name`
- `job_title`
- `location`
- `work_mode`
- `salary_info`
- `job_description`
- `fit_score`
- `matching_skills`
- `missing_skills`
- `preference_mismatches`
- `tailored_summary`
- `tailored_cover_note`
- `status`
- `created_at`

There is a composite database index on `(status, fit_score)`.

### 5.2 Job Lifecycle

The lifecycle is:

```text
DISCOVERED
  -> SCORED
  -> QUEUED or REJECTED

QUEUED
  -> FILLED after successful browser prefill
  -> SKIPPED
  -> FAILED

FILLED
  -> APPLIED after human submission confirmation
  -> FAILED

FAILED
  -> DISCOVERED for retry
  -> SKIPPED

APPLIED
  -> terminal state

REJECTED
  -> terminal state

SKIPPED
  -> terminal state
```

Most transitions are enforced by `ALLOWED_STATUS_TRANSITIONS`. Direct calls cannot mark a job `FILLED`; only `mark_filled()` can do that after a completed browser prefill. The extension must also report `extension_prefilled: true`.

Marking `APPLIED` requires `submission_confirmed: true`. This is enforced in both the web dashboard and extension API.

### 5.3 Database Migration

`JobRepository` creates the current schema automatically.

It also:

- Adds `preference_mismatches` to an older `job_records` table.
- Migrates records from a legacy `jobs` table.
- Avoids duplicating records when a legacy URL already exists.
- Converts legacy statuses to the current enum.

## 6. Feature Implementation

## 6.1 Local Setup and Runtime Server

`app.py` is the strict startup entry point. It:

1. Parses `--profile`, `--database`, `--host`, and `--port`.
2. Loads environment settings.
3. Validates the candidate profile.
4. Initializes `JobRepository`.
5. Creates `ThreadingHTTPServer`.
6. Serves on `127.0.0.1:8765` by default.
7. Closes the server cleanly on interruption.

`dashboard.py` also provides a standalone dashboard entry point that can run before `profile.json` exists. It initializes the repository and prefill session manager, then serves the UI and API.

The server creates a Playwright session manager and one dedicated browser thread per prefill session.

## 6.2 Candidate Profile and Resume Extraction

The profile page loads profile data from `GET /api/profile`. It supports:

- Candidate contact details.
- Target roles.
- Preferred cities and work modes.
- Minimum annual CTC in LPA.
- Technical skills and core stack.
- Notice period and work authorization.
- Current and expected CTC.
- Custom screening answers.
- Experience summary.

Saving the profile calls `POST /api/profile`, then validates and serializes the Pydantic `Profile`.

PDF upload uses `POST /api/profile/resume-upload`:

1. The browser encodes the file as base64.
2. The server validates the request size, default PDF header, and 10 MB limit.
3. The filename is sanitized.
4. The PDF is written beside `profile.json`.
5. `pypdf.PdfReader` extracts selectable text.
6. Text is capped at 30,000 characters.
7. Scanned PDFs with no extracted text are rejected.

`POST /api/profile/resume-preview` extracts and returns a short preview for a configured PDF path. No OCR or remote resume processing is performed.

## 6.3 Public Job Ingestion

`ingestion.py` normalizes jobs from multiple public JSON feeds.

### Greenhouse

Calls `boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true`, reads HTML content, location, title, URL, and optional compensation ranges, and converts the description to plain text.

### Lever

Calls `api.lever.co/v0/postings/{site}?mode=json`, reads plain or HTML descriptions, location, workplace type, and salary ranges.

### Ashby

Calls `api.ashbyhq.com/posting-api/job-board/{board}` with compensation, reads `descriptionPlain` or `descriptionHtml`, location, and remote/hybrid metadata.

### Remotive

Calls the public Remotive API and normalizes remote jobs, locations, salary text, company, and description.

### Arbeitnow

Calls the public Arbeitnow job-board API and normalizes title, company, URL, location, remote status, and description.

### Adzuna

Adzuna is enabled only when `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` exist. It requests India listings and converts salary ranges to annual INR text.

### Concurrency and Isolation

Board tasks run with `ThreadPoolExecutor`, with at most six workers. Every board has independent error handling. One failed feed is added to `board_errors` while the rest continue.

### Filtering

Before storage, jobs are filtered by:

- `location_keywords`.
- India location markers.
- Internship title regex.
- Full-time title exclusion of internship-like roles.

Missing location or salary metadata is retained rather than treated as a mismatch.

### Canonical Deduplication

The canonical URL:

- Removes `utm_*` parameters.
- Removes `gh_src`, `ref`, and `source`.
- Removes URL fragments.
- Keeps other meaningful query parameters.

An exact or canonical URL match is not inserted twice across repeated scans.

## 6.4 Deterministic Baseline Scorer

`scoring.py` provides a local, explainable fallback method.

The formula is:

```text
fit score = 80% skill coverage + 20% title relevance
```

Skill matching uses word-boundary regular expressions, so `Python` does not accidentally match `CPython`. Title relevance calculates the fraction of the closest target title's words found in the listing title.

This scorer can process all `DISCOVERED` jobs and persists the result, matching skills, missing skills, threshold decision, and queue/reject status.

## 6.5 Local Ollama Fit Evaluation

`matcher.py` is the primary AI evaluation path.

For each job, it builds a prompt containing:

- Profile skills and core stack.
- Target roles.
- Work modes and preferred locations.
- Minimum salary.
- Experience summary.
- Screening answers.
- Resume text, if configured.
- Job title, company, location, work mode, salary, and description.

The complete job description is capped at 20,000 characters.

Pydantic-AI sends this prompt to `OllamaModel` with `NativeOutput(_FitDraft)`. The model is allowed to return only:

- A score from 0 to 100.
- Matching skills.
- Missing skills.

All job text is explicitly described as untrusted data.

After the model response:

1. Matching skills are retained only if they exist in profile skills/core stack and appear as whole phrases in the job title or description.
2. Missing skills are retained only if they appear in the job description and are absent from the candidate profile.
3. Hallucinated skills are removed.
4. Preference mismatches are calculated deterministically in Python.
5. A factual cover note is generated from the experience summary and verified matching skills.
6. The job is queued only when score and preference conditions pass.

The cover note is capped at 800 characters.

### India Preference Checks

The preference engine checks:

- Title overlap with target roles.
- Work mode using remote, hybrid, onsite, and on-site aliases.
- Indian city aliases such as Bangalore/Bengaluru and Delhi NCR/Gurugram/Noida.
- Salary values containing LPA, lakh, lac, CTC, annual, or `/yr`.

LPA values are converted to annual INR before comparison with `minimum_salary`.

If a posting omits location or salary, the missing value is not treated as a mismatch.

### Ollama Failure Handling

Connection errors and timeout errors receive clear offline/unreachable messages. Invalid structured output and HTTP model errors receive separate diagnostics. Scoring failures can mark individual jobs `FAILED`, allowing later retry without stopping the rest of the batch.

## 6.6 Smoke Test

`smoke_test.py` verifies local AI readiness:

1. Validates the loopback Ollama URL.
2. Loads the profile and resume.
3. Calls `/api/tags`.
4. Verifies the configured model is installed.
5. Creates a temporary SQLite database.
6. Adds and scores a synthetic posting.
7. Deletes the temporary database.

It does not alter `jobs.sqlite3`.

## 6.7 Dashboard Data Flow

The React shell loads:

- `/api/summary`
- `/api/jobs`
- `/api/profile`
- `/api/health`
- `/api/ollama/status`

It keeps theme state in `localStorage`, synchronizes route changes with browser history, and refreshes job data after mutations.

The dashboard routes are:

| Route | Feature |
|---|---|
| `/` | Pipeline KPIs, top queued jobs, latest fetch activity |
| `/jobs` | Searchable master-detail job queue |
| `/applications` | Filled/applied/rejected tracker and exports |
| `/sources` | ATS and remote-source configuration |
| `/profile` | Candidate profile, resume, and AI settings |
| `/extension` | Extension download, quick setup, diagnostics |
| `/settings` | Ollama, SQLite, and theme settings |

The dashboard also supports:

- Manual job entry.
- Immediate one-job scoring.
- Batch scoring.
- Retry failed jobs.
- Status updates.
- Source fetch/polling.
- Visible-browser prefill.
- CSV/JSON exports.

## 6.8 Job Queue and Status Actions

The job queue supports search, full-time/internship filtering, status tabs, highest-score/newest sorting, and a master-detail inspector.

The inspector shows:

- Fit score and progress bar.
- Matching and missing skills.
- Preference mismatches.
- Grounded cover note.
- Job description.
- Listing link.
- Allowed status controls.

Status transitions are displayed according to the lifecycle but remain server-enforced.

## 6.9 Visible Playwright Prefill

The Playwright path begins when a queued job is opened from `/jobs`.

Flow:

1. `POST /api/jobs/{id}/prefill/start` verifies the job is `QUEUED`.
2. `_PrefillSession` starts a dedicated Playwright thread.
3. Chromium opens the job URL.
4. The user navigates to the actual employer form and solves login/CAPTCHA tasks.
5. `GET /api/prefill/{sid}/tabs` refreshes browser tab metadata.
6. The user selects a tab and clicks `Fill Selected Tab`.
7. `prefill_application_form()` fills supported fields.
8. `FILLED` is persisted only after at least one supported field is filled.

The filler searches:

- Accessible labels.
- Partial labels.
- Placeholders.
- ARIA labels.
- ARIA comboboxes.
- Radio groups.
- Child iframes.

Supported controls include text, email, phone, URL, textarea, select, radio, and exact-match combobox options. A configured PDF resume is attached to matching file inputs.

The report records filled fields, skipped fields, and detailed skip reasons.

The browser never automatically submits. It stays open for manual review and submission.

## 6.10 Browser Extension Prefill

The extension is a Manifest V3 package with:

- `activeTab`
- `storage`
- Host permission restricted to `http://127.0.0.1:*/*`
- Content scripts on HTTP and HTTPS pages in all frames

The service worker:

- Defaults to `http://127.0.0.1:8765`.
- Proxies dashboard API calls.
- Stores per-tab prefill audit summaries in `chrome.storage.local`.
- Does not contain API or profile data permanently.

### SPA and Shadow DOM Form Filling

`content.js`:

- Collects inputs, textareas, and selects from the main document.
- Traverses open Shadow DOM roots.
- Runs in every iframe due to `all_frames: true`.
- Builds labels from `<label>`, `aria-label`, `aria-labelledby`, placeholder, name, autocomplete, and ID.
- Uses native prototype value setters and dispatches `input` and `change` events.

Native prototype setters are important for React, Vue, and Angular forms because ordinary `.value = ...` assignments may not notify framework event handlers.

Sensitive field labels are highlighted with amber outlines. Successful normal fields receive green outlines.

## 6.11 Extension Answer Learning Loop

The extension can capture manually entered answers:

1. The user completes unseen or extra form fields manually.
2. The popup sends `CAPTURE_FORM_ANSWERS`.
3. `content.js` scans visible controls.
4. It compares answers with the current profile.
5. It returns new custom questions or changed profile fields.
6. Sensitive candidates are unchecked by default.
7. The user approves the answers to save.
8. `POST /api/profile/learn` merges and validates them.

Learned values update:

- Top-level profile fields.
- Screening fields.
- `requires_sponsorship`.
- `screening_answers.custom_answers`.

## 6.12 Application Status Tracking

Users can mark a tracked job:

- `FILLED` after a successful Playwright or extension prefill.
- `APPLIED` only after personally submitting and confirming.
- `SKIPPED` or a server-supported alternative state.

The extension uses `POST /api/jobs/status` by URL or job ID. The dashboard uses `POST /api/jobs/{id}/status`.

The final submission remains outside the automation boundary.

## 6.13 CSV and JSON Export

Exports contain:

- `id`
- `title`
- `company`
- `url`
- `location`
- `work_mode`
- `fit_score`
- `missing_skills`
- `status`

Descriptions, resume text, private profile fields, and cover notes are intentionally omitted.

Exports can be filtered by status through the dashboard or export command.

## 7. Local HTTP API Reference

### Dashboard and UI

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/`, `/home`, `/jobs`, `/applications`, `/sources`, `/profile`, `/preferences`, `/extension`, `/settings` | Serve the self-contained dashboard |

### Health and Summary

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Verify SQLite repository access |
| GET | `/api/summary` | Return total jobs, average score, and status counts |
| GET | `/api/ollama/status` | Return Ollama and database status |

### Jobs

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/jobs` | List all jobs |
| POST | `/api/jobs` | Add a manually pasted job |
| GET | `/api/jobs/lookup?url=...` | Match a browser URL to a stored job |
| POST | `/api/jobs/status` | Extension upsert/status operation |
| POST | `/api/jobs/{id}/status` | Dashboard status transition |
| POST | `/api/jobs/{id}/score` | Score one discovered job |
| POST | `/api/jobs/score-discovered` | Score all discovered jobs |
| POST | `/api/jobs/retry-failed` | Move failed jobs back to discovered |

### Prefill

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/jobs/{id}/prefill/start` | Start visible Playwright session |
| GET | `/api/prefill/{sid}/tabs` | List session tabs |
| POST | `/api/prefill/{sid}/fill` | Fill selected tab and mark filled |
| POST | `/api/prefill/{sid}/cancel` | Close a prefill session |
| POST | `/api/jobs/{id}/prefill` | Legacy prefill endpoint |

### Profile

| Method | Endpoint | Purpose |
|---|---|---|
| GET/POST | `/api/profile` | Read or save profile |
| POST | `/api/profile/resume-upload` | Upload and extract a PDF |
| POST | `/api/profile/resume-preview` | Preview a configured resume |
| POST | `/api/profile/learn` | Save user-approved learned answers |

### Sources and Settings

| Method | Endpoint | Purpose |
|---|---|---|
| GET/POST | `/api/sources` | Read or save source configuration |
| POST | `/api/sources/fetch` | Fetch, deduplicate, and score sources |
| POST | `/api/settings` | Update runtime Ollama model and threshold |

### Downloads and Exports

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/extension/download` | Download the extension ZIP |
| GET | `/api/jobs/export.csv?status=...` | Export CSV |
| GET | `/api/jobs/export.json?status=...` | Export JSON |

## 8. Complete End-to-End Workflows

## 8.1 Initial Setup

```text
Install Python dependencies
  -> Copy profile.example.json to profile.json
  -> Copy sources.example.json to sources.json
  -> Copy .env.example to .env
  -> Start Ollama
  -> Pull the configured model
  -> Install Playwright Chromium
  -> Start the local dashboard
```

## 8.2 Profile Setup Flow

```text
Open /profile
  -> Enter profile and India preferences
  -> Upload PDF or enter resume path
  -> Backend sanitizes and saves PDF
  -> pypdf extracts selectable text
  -> Pydantic validates all fields
  -> profile.json is saved locally
```

## 8.3 Job Fetch and Score Flow

```text
Configure sources
  -> POST /api/sources/fetch
  -> Create concurrent board tasks
  -> Normalize HTML and metadata
  -> Apply India/type filters
  -> Canonicalize URLs
  -> Insert only new DISCOVERED records
  -> Extract resume once for the batch
  -> Send each listing to local Ollama
  -> Filter and ground model output
  -> Apply preference and salary checks
  -> Persist QUEUE or REJECTED status
  -> Return board and scoring errors
```

## 8.4 Manual Job Flow

```text
Open Add Job
  -> Enter URL, title, company, location, mode, salary, and description
  -> POST /api/jobs
  -> Store DISCOVERED
  -> POST /api/jobs/{id}/score
  -> Store SCORED/QUEUED/REJECTED/FAILED
  -> Refresh dashboard
```

## 8.5 Playwright Prefill Flow

```text
QUEUED job selected
  -> Start visible browser
  -> Open job listing
  -> User navigates and authenticates
  -> User completes CAPTCHA or security checks
  -> User selects form tab
  -> Fill supported controls
  -> Attach resume if configured
  -> Return PrefillReport
  -> Mark FILLED
  -> User manually reviews
  -> User manually clicks employer Submit
  -> User confirms and marks APPLIED
```

## 8.6 Extension Prefill Flow

```text
User opens employer form
  -> Extension background checks backend health
  -> Looks up active URL
  -> Loads profile
  -> User clicks Prefill Current Form
  -> User confirms twice
  -> content.js traverses DOM/iframes/Shadow DOM
  -> Native setters and events update framework fields
  -> Sensitive fields remain highlighted
  -> User manually reviews and submits
  -> Mark Filled or Mark Applied
```

## 8.7 Learning Flow

```text
User manually answers unknown questions
  -> Popup requests form capture
  -> content.js compares fields with profile
  -> Sensitive fields are suggested but unchecked
  -> User approves selected answers
  -> Backend validates complete profile
  -> profile.json is updated
  -> Future prefills can use the learned answers
```

## 9. Privacy and Security Boundaries

### Local Data

Candidate data is stored in local JSON and SQLite files. Resume PDFs remain on the machine.

### Network Boundaries

- Ollama URLs are restricted to loopback unauthenticated HTTP.
- The HTTP server is local-first but `create_dashboard_server` accepts an explicit host/port for test or operator use.
- Browser extension API access is limited by host permission to `127.0.0.1`.
- CORS responses only permit origins beginning with `chrome-extension://`.

### Submission Boundary

The backend and extension never:

- Bypass employer authentication.
- Solve or bypass CAPTCHA.
- Click the final Submit button.
- Claim applied status without explicit confirmation.

### Export Boundary

Exports omit resume text and cover notes, but may include fit score and missing skill data.

## 10. Testing and Verification

The test suite covers:

- Ollama loopback URL validation.
- Pydantic profile validation and relative resume paths.
- SQLAlchemy persistence and duplicate URLs.
- Legacy database and column migrations.
- Lifecycle transitions.
- Public source normalization.
- India filtering and internship/full-time filtering.
- Canonical URL deduplication.
- HTML-to-text conversion.
- LLM structured score grounding.
- Work-mode, location, and salary preference mismatches.
- Deterministic score formula.
- CSV and JSON exports.
- Playwright local form filling.
- Iframes, radios, selects, placeholders, ARIA comboboxes, resume upload, and ambiguous labels.
- Dashboard HTTP endpoints and browser UI.

Run the complete suite:

```powershell
python -m pytest
```

Run only browser prefill tests:

```powershell
python -m pytest tests/test_browser_prefill.py
```

Run only dashboard tests:

```powershell
python -m pytest tests/test_dashboard.py
```

Build the frontend:

```powershell
cd frontend
npm run build
```

The Vite build writes the self-contained dashboard into `src/job_copilot/assets/dashboard.html`.

## 11. Running the Project

### Python Dashboard

```powershell
python -m job_copilot.dashboard
```

Or:

```powershell
python -m job_copilot.app
```

Open `http://127.0.0.1:8765/`.

### CLI Profile Validation

```powershell
python -m job_copilot.profile profile.json
```

### CLI Deterministic Scoring

```powershell
python -m job_copilot.scoring --profile profile.json --database jobs.sqlite3
```

### CLI Ollama Matching

```powershell
python -m job_copilot.matcher --profile profile.json --database jobs.sqlite3
```

### CLI Ollama Smoke Test

```powershell
python -m job_copilot.smoke_test --profile profile.json
```

### CLI Export

```powershell
python -m job_copilot.export --database jobs.sqlite3 --output history.csv --format csv
python -m job_copilot.export --database jobs.sqlite3 --output history.json --format json
```

## 12. Frontend Implementation Details

### Application Shell

`App.jsx` owns shared data for jobs, summary, profile, sources, Ollama status, theme, prefill session, and status messages.

The shell also owns mutation workflows:

- Fetch and batch score.
- Manual add.
- Status updates.
- Start/refresh/cancel/fill Playwright session.
- Applied confirmation.
- Export navigation.

### Routing

Routing is client-side and synchronized with `history.pushState` and `popstate`. The Python server also recognizes these routes and serves `dashboard.html`.

### Themes

Four themes are available:

- Midnight Slate.
- Crisp Daylight.
- India Saffron.
- Emerald Terminal.

The theme is stored in `localStorage` and applied through `data-theme` and CSS variables.

### Single-File Build

Vite plugins:

- React plugin.
- Single-file plugin.

The build output is embedded in `src/job_copilot/assets/dashboard.html`, allowing the Python server to serve the frontend without a separate Node server or external runtime assets.

## 13. Extension Implementation Details

### Popup

`popup.js`:

- Checks backend health.
- Loads the local profile.
- Resolves the active tab.
- Looks up tracked jobs.
- Uses two-step confirmation for prefill and Applied status.
- Captures learned answers.
- Sends status updates.
- Retrieves tab audit summaries.

### Content Script

`content.js`:

- Traverses normal DOM and open Shadow DOM.
- Handles text controls, selects, radios, labels, and visibility.
- Blocks hidden, disabled, read-only, password, file, submit, and button controls.
- Marks sensitive fields.
- Captures manually changed answers for approval.

### Background Service Worker

`background.js`:

- Handles API proxy messages.
- Stores audits by tab ID.
- Keeps profile and job data in the backend rather than persisting API payloads.

## 14. Architectural Summary

The architecture separates concerns into six layers:

1. **Configuration:** Environment, loopback validation, profile, source definitions.
2. **Ingestion:** External public source fetch and normalized job creation.
3. **Persistence:** Pydantic data transfer and SQLAlchemy lifecycle.
4. **Evaluation:** Ollama structured evaluation plus deterministic grounding.
5. **Human interaction:** React dashboard and extension/Playwright prefill.
6. **Tracking/export:** Application status, CSV/JSON exports, and audit reports.

The primary invariant is that the model can assist but cannot finalize or submit: all profile facts, preference decisions, database transitions, prefill completion, and application submission confirmations remain explicit and locally controlled.
