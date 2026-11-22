# AI Job Application Copilot

An educational, human-in-the-loop job application assistant.

## Project roadmap

We will build this in small vertical slices:

1. **Profile foundation (current step):** validate the personal details and
   screening answers used by every later component.
2. **Job storage:** save normalized jobs and pipeline statuses in SQLite.
3. **Job ingestion:** collect jobs from an explicit, respectful source.
4. **Fit scoring:** compare a job description with the profile using a
   structured result.
5. **Browser prefill:** open a visible browser and stop before submission.
6. **Dashboard workflow:** review jobs and trigger the safe prefill flow.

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