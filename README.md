# AI Job Application Copilot (India Edition)

A privacy-first, local-first, **Human-in-the-Loop (HITL)** job discovery, AI fit-scoring, application tracking, and form-prefill assistant built for India tech job seekers (full-time roles and internships).

The entire system runs locally on your machine (`http://127.0.0.1:8765/`), enforces local-only LLM inference via **Ollama**, stores all candidate and job data in local JSON and SQLite files, and includes both a **7-page React + Tailwind dashboard** and a **Manifest V3 Chrome/Edge browser extension**—while never clicking Submit or bypassing logins/CAPTCHAs.

---

## 1. Core Design Philosophy & Guardrails

- **Local-First & Privacy-Aware:** Personal data (`profile.json`, uploaded PDF resumes, `sources.json`, `.env`, and `jobs.sqlite3`) stays on your machine and is excluded from version control via `.gitignore`.
- **Strict Local-Only AI Inference:** Before every evaluation, the backend validates the Ollama URL and rejects any non-loopback host or URL containing credentials. Only unauthenticated HTTP on `localhost`, `127.0.0.1`, or `::1` is allowed.
- **Scoped Job Ingestion (No Arbitrary Web Crawling):** Listings are fetched only from explicitly configured public ATS JSON feeds (Greenhouse, Lever, Ashby, Remotive, Arbeitnow, and optional Adzuna India API) or manually pasted URLs and descriptions.
- **Human-in-the-Loop (HITL) Safety Boundary:**
  - Browser prefill requires explicit user confirmation after the user navigates to the application form and solves any login or CAPTCHA.
  - Neither the Playwright helper nor the browser extension ever clicks a final **Submit** button.
  - Marking an application as `APPLIED` requires explicit user confirmation that submission was completed manually.

---

## 2. High-Level System Architecture

The application consists of four cooperating layers:

1. **Local Storage & Configuration Layer**
   - `profile.json`: Candidate contact details, links, India preferences (cities, target roles, minimum CTC in LPA, work modes), resume PDF path, and reusable screening/custom Q&A answers.
   - `sources.json`: Configured company boards, India `location_keywords`, and `job_type` (`all`, `full_time`, `internship`) filters.
   - `jobs.sqlite3`: SQLite database managed via SQLAlchemy (`JobRepository`) storing normalized job listings, fit scores, skill gaps, preference notes, and lifecycle statuses.
2. **Python Backend & Local HTTP API (`dashboard.py` & `app.py`)**
   - Runs a multi-threaded HTTP server bound strictly to `127.0.0.1:8765`.
   - `dashboard.py` can launch even before `profile.json` exists (so you can configure your profile in the web UI), whereas `app.py` validates settings and `profile.json` upfront at startup.
   - Serves the bundled React dashboard, exposes JSON endpoints for the UI and browser extension, enforces `chrome-extension://`-only CORS headers, and manages Playwright prefill sessions.
3. **7-Page Web Application (`frontend/`)**
   - Built with React and Tailwind CSS and compiled into a single self-contained HTML asset (`src/job_copilot/assets/dashboard.html`) with zero external tracking scripts.
   - Features a persistent left sidebar, top action bar, 4 switchable color themes (`Midnight Slate`, `Crisp Daylight`, `India Saffron`, `Emerald Terminal`), bundled custom illustrations, and smooth CSS transitions.
4. **Manifest V3 Browser Extension (`extension/`)**
   - Loadable unpacked in Chrome or Edge.
   - Communicates exclusively with `http://127.0.0.1:8765`, inspects the active tab against SQLite, prefills forms (including iframes and Shadow DOM), highlights sensitive fields, and learns unseen questions back into `profile.json`.

---

## 3. Features & How Each Is Achieved (No-Code Explanation)

### A. Candidate Profile & Local Resume Extraction (`profile.py`, `dashboard.py`)
- **What it does:** Stores personal contact info, GitHub/LinkedIn/portfolio links, target roles, preferred Indian cities, work modes, minimum annual salary, notice period, CTC details (`current_ctc`, `expected_ctc`), custom Q&A pairs (`custom_answers`), and an optional PDF resume.
- **How it is achieved:**
  - All fields are validated against strict Pydantic schemas (`Profile` and `ScreeningAnswers`, forbidding unknown fields) and support legacy field aliases (`target_roles` / `desired_job_titles`).
  - Relative `resume_pdf_path` values are resolved relative to the `profile.json` directory.
  - Users can upload a PDF directly in the **Profile & Resume** page. The backend decodes the base64 upload, enforces a 10 MB limit, verifies the `%PDF-` file header, sanitizes the filename, writes it locally, and immediately extracts selectable text using `pypdf` (capped at 30,000 characters, with no OCR or network calls). Scanned image-only PDFs are rejected with an explicit message.
  - A **Test Resume Extraction** action lets the user preview the exact extracted text that the AI scorer will see.

### B. India-Focused Multi-Source Job Fetcher (`ingestion.py`)
- **What it does:** Pulls live job and internship listings from multiple public sources, filters for India/remote roles or opportunity types, deduplicates entries, and isolates failing boards.
- **How it is achieved:**
  - **Supported Sources:** Connects to official JSON endpoints for **Greenhouse**, **Lever**, **Ashby**, **Remotive**, **Arbeitnow**, and an optional **Adzuna India API** (activated only when `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` are present in `.env`, and skipped cleanly otherwise).
  - **Concurrency & Error Isolation:** Uses a thread pool (`ThreadPoolExecutor`, up to 6 workers) to fetch multiple configured boards in parallel. Each board runs inside its own error handler so one broken or unreachable endpoint is recorded in `board_errors` without aborting the rest of the batch.
  - **Normalization & Graceful Metadata:** Converts HTML descriptions to plain text and extracts salary ranges when present (Greenhouse `pay_input_ranges`, Lever `salaryRange`, Adzuna `salary_min`/`salary_max`). Missing salary or location metadata is preserved as unspecified rather than causing auto-rejection.
  - **India & Role-Type Filtering:** Supports `location_keywords` (e.g., `India`, `Bengaluru`, `Hyderabad`, `Pune`, `Mumbai`, `Gurugram`, `Noida`, `Chennai`, `Delhi`, `Remote`), `india_only` location matching, and `job_type` (`all`, `full_time`, `internship`) title filtering.
  - **Canonical URL Deduplication:** Before inserting into SQLite, tracking parameters (`utm_*`, `gh_src`, `ref`, `source`) are stripped from URLs so the same posting is never duplicated across scans.

### C. Local-Only AI Scoring, Deterministic Baseline & Smoke Testing (`config.py`, `matcher.py`, `scoring.py`, `smoke_test.py`)
- **What it does:** Evaluates each `DISCOVERED` job against the candidate's profile and resume, producing a `0–100` fit score, matching skills, missing skills, preference notes, and a grounded cover note.
- **How it is achieved:**
  - **Loopback Enforcement:** `validate_ollama_url` parses `OLLAMA_BASE_URL` and rejects anything other than unauthenticated HTTP on `localhost`, `127.0.0.1`, or `::1`.
  - **Structured Output & Hallucination Prevention:** Uses Pydantic-AI (`NativeOutput`) to request only a bounded score and skill lists from the local Ollama model, wrapping job descriptions (capped at 20,000 characters) as untrusted data. Post-processing cross-checks `matching_skills` against the candidate's actual `skills`/`core_stack` and verifies both matching and missing skills appear in the job text, discarding any hallucinated skills.
  - **Grounded Cover Note:** Instead of letting the LLM write a free-form cover letter, `matcher.py` deterministically constructs `tailored_cover_note` (capped at 800 characters) from the candidate's factual `experience_summary` and verified `matching_skills`.
  - **Deterministic India Preference Checks:** Independently checks target role overlap, preferred work mode, Indian city aliases (e.g., `Bengaluru` ↔ `Bangalore`, `Delhi NCR` ↔ `Gurugram`/`Gurgaon`/`Noida`/`New Delhi`), and annual salary floors—including Indian **LPA / Lakhs / CTC** formats—converting `LPA` values to annual INR before comparing against `minimum_salary`.
  - **Deterministic Baseline Scorer (`scoring.py`):** Provides an explainable non-LLM baseline formula (**80% skill coverage + 20% title relevance**) using word-boundary phrase matching.
  - **Safe Local Smoke Test (`smoke_test.py`):** Verifies Ollama reachability and model installation via `/api/tags`, then scores a synthetic job in an isolated temporary SQLite database without touching `jobs.sqlite3`.
  - **Resilient State Handling:** A job only moves to `QUEUED` if its score meets `MINIMUM_FIT_SCORE` and there are zero preference mismatches; otherwise it becomes `REJECTED`. If Ollama is offline or returns malformed output, `format_ollama_error` surfaces a clear diagnostic message and marks only that job `FAILED` without corrupting the database.

### D. SQLite Job Lifecycle, Migrations & Export (`models.py`, `export.py`)
- **What it does:** Tracks every job through a deterministic lifecycle with enforced transition rules, automatic legacy schema migration, and privacy-conscious exports.
- **How it is achieved:**
  - Jobs are persisted in the `job_records` SQLite table via SQLAlchemy, indexed on `(status, fit_score)` for fast queue sorting.
  - On startup, `JobRepository` automatically checks for missing columns (such as `preference_mismatches`) and migrates rows from any legacy `jobs` table into `job_records`.
  - `ALLOWED_STATUS_TRANSITIONS` enforces valid state changes: `DISCOVERED` → `SCORED` → `QUEUED` or `REJECTED` → `FILLED` → `APPLIED` (with `FAILED` → `DISCOVERED` retry support and `SKIPPED` for manual dismissals). Only `mark_filled` (completed prefill) can transition a job to `FILLED`.
  - `export.py` generates flat CSV or JSON reports (`id`, `title`, `company`, `url`, `location`, `work_mode`, `fit_score`, `missing_skills`, `status`) filtered by status, omitting private resume text and cover notes.

### E. 7-Page Local Web Application (`frontend/`, `dashboard.py`)
- **What it does:** Provides a modern, multi-page productivity shell with persistent left sidebar navigation, top quick-action header, theme switcher, and dedicated views.
- **How it is achieved:**
  - Client-side routing synchronized with browser history (`/`, `/jobs`, `/applications`, `/sources`, `/profile`, `/extension`, `/settings`) backed by matching routes on the Python HTTP server.
  - **Dashboard (`/`):** Displays 4 KPI cards, top 5 highest-scoring `QUEUED` roles in **Action Needed**, and **Recent Fetch Activity**.
  - **Job Queue (`/jobs`):** Split master-detail workspace with search, `All Roles / Full-time / Internships` filter, status tabs, sort selector, and a sticky right-hand inspector with fit-score progress bar, skill pills, preference notes, and action buttons.
  - **Applications (`/applications`):** Sortable tracker table for `FILLED`, `APPLIED`, and `REJECTED` roles with CSV/JSON exports.
  - **Sources (`/sources`):** Manage Greenhouse/Lever/Ashby boards, Remotive/Arbeitnow toggles, India filter, and opportunity type.
  - **Profile & Resume (`/profile`):** Edit `profile.json`, custom screening Q&A, and upload/preview PDF resumes.
  - **Extension (`/extension`):** Quick profile check, live `/api/health` + CORS diagnostic button, installation guide, and one-click `.zip` download (`/api/extension/download`).
  - **Settings (`/settings`):** Configure local Ollama model, minimum fit score threshold, inspect SQLite stats, and switch themes.

### F. Visible-Browser Playwright Prefill (`browser_prefill.py`, `autofill_agent.py`)
- **What it does:** Opens a queued job in a visible Chromium window, waits for the user to navigate to the form and confirm in the UI, fills supported fields, and logs an audit report.
- **How it is achieved:**
  - `PrefillSessionManager` runs each Playwright browser instance on its own dedicated background thread with a command queue, allowing the HTTP server to remain responsive while the user navigates tabs and completes logins/CAPTCHAs.
  - After the user selects the target tab and clicks **Fill Selected Tab**, the filler searches both the main page and child `<iframe>` elements using strict single-match label, placeholder, and radio-group heuristics.
  - It fills text inputs, textareas, `<select>` dropdowns, ARIA comboboxes, radio groups, grounded cover notes, custom Q&A answers, and `<input type="file">` resume PDFs, then returns a `PrefillReport` detailing **filled** vs. **skipped/unmatched** fields. A local `application_form.html` demo is also included for safe verification.

### G. Manifest V3 Browser Extension & Answer Learning Loop (`extension/`)
- **What it does:** Lets the user check if the active Chrome/Edge tab matches a tracked job, prefill forms directly in their everyday browser session, sync `FILLED`/`APPLIED` status to SQLite, and **learn unseen questions** from manually filled forms.
- **How it is achieved:**
  - **Security & MV3 Compliance:** Requests only `activeTab` and `storage` permissions with `host_permissions` restricted to `http://127.0.0.1:*/*`. The service worker (`background.js`) stays stateless using `chrome.storage.local` and top-level listeners, and `popup.html` contains zero inline scripts. The Python backend enables CORS strictly for `chrome-extension://` origins.
  - **SPA & Shadow DOM Form Filling (`content.js`):** Injects across frames (`all_frames: true`) and recursively traverses open Shadow DOM roots. It normalizes field labels (`label`, `aria-label`, `aria-labelledby`, `placeholder`, `name`, `autocomplete`), sets values via native HTML prototype setters, and dispatches bubbling `input` and `change` events so React/Angular/Vue forms register every change. Filled fields get a green outline and sensitive fields (CTC, notice period, legal/EEO declarations) get an amber outline.
  - **Two-Step Popup Confirmation (`popup.js`):** Uses in-popup two-step confirmation buttons (**Prefill Current Form** → **Confirm Prefill**) instead of `window.confirm` so the extension popup never closes prematurely.
  - **Learning Unseen Questions (`CAPTURE_FORM_ANSWERS` → `POST /api/profile/learn`):** When the user manually fills extra questions on a form and clicks **Learn Answers from Page**, `content.js` compares current visible form values against `profile.json`, presents new Q&A pairs and modified fields in a checklist (with sensitive fields unchecked by default), and saves only user-approved items into `profile.json` (`screening_answers.custom_answers` or updated profile fields) for future applications.

---

## 4. Complete Data Flow

1. **Setup Flow:**
   User enters personal details, India preferences, and uploads a PDF resume in `/profile` → Backend validates via Pydantic, extracts selectable PDF text locally with `pypdf`, and writes `profile.json`.
2. **Ingestion Flow:**
   User clicks **Fetch & Score New Jobs** → `dashboard.py` calls `ingestion.py` → `ThreadPoolExecutor` queries configured Greenhouse/Lever/Ashby/Remotive/Arbeitnow/Adzuna endpoints → Results are normalized, filtered by `location_keywords` and `job_type`, deduplicated by canonical URL, and inserted into SQLite (`jobs.sqlite3`) as `DISCOVERED`.
3. **AI Scoring Flow:**
   `matcher.py` loads `profile.json` + extracted resume text → Verifies `OLLAMA_BASE_URL` is loopback-only → Sends candidate facts + untrusted job listing to local Ollama → Post-processes and grounds skills against `profile.json`, computes India preference & LPA CTC mismatches → Persists evaluation and updates status to `QUEUED` (if `fit_score >= minimum_fit_score` and no mismatches) or `REJECTED` (or `FAILED` on Ollama error).
4. **Review & Prefill Flow (Two Paths):**
   - *Path A (Playwright from Web UI):* User clicks **Open application and prefill** on `/jobs` → `PrefillSessionManager` opens visible Chromium → User navigates to form & solves checks → User clicks **Fill Selected Tab** → `browser_prefill.py` fills fields & attaches PDF → Returns `PrefillReport` → Job marked `FILLED`.
   - *Path B (Chrome/Edge Extension):* User browses to job in Chrome/Edge → Opens extension popup → `background.js` calls `GET /api/health`, `/api/profile`, and `/api/jobs/lookup?url=...` → User clicks **Prefill Current Form** → **Confirm Prefill** → `content.js` fills main DOM, iframes, and Shadow DOM → User clicks **Mark Filled** → `POST /api/jobs/status` updates SQLite.
5. **Learning Loop Flow:**
   User manually answers unseen questions on the form → Clicks **Learn Answers from Page** in extension popup → `content.js` captures new/changed Q&A pairs → User selects items to keep → `POST /api/profile/learn` validates and saves them to `profile.json` for future prefills.
6. **Submission & Tracking Flow:**
   User manually reviews the entire application and clicks the employer's **Submit** button → User clicks **Confirm & Mark Applied** (in Web UI or Extension) → `submission_confirmed` is verified → SQLite updates status to `APPLIED` → User tracks or exports CSV/JSON on `/applications`.

---

## 5. End-to-End User Workflow

1. **Configure Local Environment:** Ensure Python 3.11+, local Ollama (with a pulled model such as `qwen3`), and Chromium (for Playwright) are installed.
2. **Launch the App:** Start the local server on `127.0.0.1:8765` and open `http://127.0.0.1:8765/`.
3. **Set Profile & Resume (`/profile`):** Enter your India cities, target roles, minimum CTC (LPA), notice period, and upload your PDF resume.
4. **Configure Sources (`/sources`):** Enable your target company boards, Remotive/Arbeitnow feeds, and India/opportunity-type filters, then click **Save Sources & Fetch Now**.
5. **Review Matches (`/jobs`):** Browse `QUEUED` roles sorted by `fit_score`, inspect matching/missing skills, and launch prefill via either the dashboard button or the Chrome/Edge extension (`/extension`).
6. **Learn & Submit:** Use **Learn Answers from Page** in the extension to remember new screening questions, submit the form manually on the employer's site, and mark the job `APPLIED`.

---

## 6. Key Interview Talking Points

- **Why not fully autonomous submission?**
  Fully automated submission risks submitting hallucinated or inaccurate answers, violates terms on many job portals, and fails on CAPTCHAs/auth gates. Keeping a strict HITL boundary ensures 100% accuracy while still eliminating 80–90% of repetitive typing.
- **How do you prevent LLM hallucinations in job matching?**
  The local model only outputs a draft score and skill lists. Application code deterministically filters `matching_skills` to items that actually exist in `profile.json` *and* appear in the job description, generates the cover note deterministically from profile facts, and computes all preference/CTC mismatches in Python rather than trusting the LLM.
- **How does the extension reliably fill modern React/SPA forms?**
  Standard value assignments are ignored by React's virtual DOM state tracking. `content.js` invokes the native prototype's value setter and dispatches bubbling `input` and `change` events, and recursively scans open Shadow DOMs and `all_frames` iframes.
- **How is privacy preserved?**
  Zero external AI APIs (strict loopback validation for Ollama), zero arbitrary web scraping, `127.0.0.1`-only server binding, `chrome-extension://`-only CORS, and `.gitignore` rules protecting all personal files.
