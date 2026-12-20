import React, { useEffect, useState } from "react";
import { apiRequest } from "../api.js";

const INDIA_CITIES = [
  "Bengaluru",
  "Hyderabad",
  "Pune",
  "Mumbai",
  "Delhi NCR",
  "Chennai",
  "Remote - India",
];

function splitList(value) {
  return String(value || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export default function PreferencesPage({
  profileData,
  ollamaStatus,
  onSaved,
  onSettingsSaved,
  onMessage,
}) {
  const [form, setForm] = useState({
    preferred_locations: "",
    target_roles: "",
    work_modes: "",
    minimum_lpa: "",
    notice_period: "30 days",
    work_authorization: "Authorized to work in India",
    skills: "",
    core_stack: "",
    full_name: "",
    email: "",
    phone: "",
    location: "Bengaluru, India",
    github_url: "",
    linkedin_url: "",
    current_ctc: "",
    expected_ctc: "",
    resume_pdf_path: "",
    custom_answers: "",
    experience_summary: "",
  });
  const [resumePreview, setResumePreview] = useState("");
  const [aiModel, setAiModel] = useState("qwen3");
  const [minScore, setMinScore] = useState(75);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!profileData) return;
    const p = profileData;
    const customPairs = Object.entries(p.screening_answers?.custom_answers || {}).map(
      ([k, v]) => `${k} = ${v}`
    );
    setForm({
      preferred_locations: (p.preferred_locations || []).join(", "),
      target_roles: (p.target_roles || []).join(", "),
      work_modes: (p.work_modes || []).join(", "),
      minimum_lpa: p.minimum_salary ? String(p.minimum_salary / 100000) : "",
      notice_period: p.screening_answers?.notice_period || "30 days",
      work_authorization:
        p.screening_answers?.work_authorization || "Authorized to work in India",
      skills: (p.skills || []).join(", "),
      core_stack: (p.screening_answers?.core_stack || []).join(", "),
      full_name: p.full_name || "",
      email: p.email || "",
      phone: p.phone || "",
      location: p.location || "Bengaluru, India",
      github_url: p.github_url || "",
      linkedin_url: p.linkedin_url || "",
      current_ctc: p.screening_answers?.current_ctc || "",
      expected_ctc: p.screening_answers?.expected_ctc || "",
      resume_pdf_path: p.resume_pdf_path || "",
      custom_answers: customPairs.join("\n"),
      experience_summary: p.experience_summary || "",
    });
  }, [profileData]);

  useEffect(() => {
    if (ollamaStatus?.model) setAiModel(ollamaStatus.model);
    if (ollamaStatus?.minimum_fit_score !== undefined) {
      setMinScore(ollamaStatus.minimum_fit_score);
    }
  }, [ollamaStatus]);

  const selectedCities = splitList(form.preferred_locations).map((c) => c.toLowerCase());

  const toggleCity = (city) => {
    const list = splitList(form.preferred_locations);
    const idx = list.findIndex((c) => c.toLowerCase() === city.toLowerCase());
    if (idx >= 0) list.splice(idx, 1);
    else list.push(city);
    setForm((prev) => ({ ...prev, preferred_locations: list.join(", ") }));
  };

  const buildPayload = () => {
    const lpa = Number(form.minimum_lpa);
    const customAnswers = Object.fromEntries(
      form.custom_answers
        .split("\n")
        .map((line) => line.split("="))
        .filter((parts) => parts.length >= 2 && parts[0].trim() && parts.slice(1).join("=").trim())
        .map((parts) => [parts[0].trim(), parts.slice(1).join("=").trim()])
    );
    return {
      full_name: form.full_name.trim(),
      email: form.email.trim(),
      phone: form.phone.trim(),
      location: form.location.trim(),
      github_url: form.github_url.trim(),
      linkedin_url: form.linkedin_url.trim(),
      portfolio_url: profileData?.portfolio_url || null,
      target_roles: splitList(form.target_roles),
      minimum_salary:
        form.minimum_lpa && !Number.isNaN(lpa) ? Math.round(lpa * 100000) : null,
      work_modes: splitList(form.work_modes),
      preferred_locations: splitList(form.preferred_locations),
      skills: splitList(form.skills),
      experience_summary: form.experience_summary.trim() || null,
      resume_pdf_path: form.resume_pdf_path.trim() || null,
      screening_answers: {
        work_authorization: form.work_authorization.trim(),
        notice_period: form.notice_period,
        years_experience: profileData?.screening_answers?.years_experience || null,
        requires_sponsorship:
          profileData?.screening_answers?.requires_sponsorship ?? false,
        current_ctc: form.current_ctc.trim() || null,
        expected_ctc: form.expected_ctc.trim() || null,
        core_stack: splitList(form.core_stack),
        custom_answers: customAnswers,
      },
    };
  };

  const handleSave = async (andFetch) => {
    setBusy(true);
    try {
      const saved = await apiRequest("/api/profile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildPayload()),
      });
      await onSaved(saved.profile, andFetch);
    } catch (error) {
      onMessage(error.message);
    } finally {
      setBusy(false);
    }
  };

  const handleUploadResume = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error("Could not read selected file."));
        reader.readAsDataURL(file);
      });
      const res = await apiRequest("/api/profile/resume-upload", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename: file.name, content_base64: dataUrl }),
      });
      setForm((prev) => ({ ...prev, resume_pdf_path: res.resume_pdf_path }));
      setResumePreview(
        `Uploaded ${res.resume_pdf_path} (${res.char_count} chars extracted): "${res.preview.slice(0, 180)}..."`
      );
      onMessage(`Resume uploaded locally as ${res.resume_pdf_path}.`);
    } catch (error) {
      onMessage(error.message);
    } finally {
      setBusy(false);
    }
  };

  const handleTestResume = async () => {
    setBusy(true);
    try {
      const res = await apiRequest("/api/profile/resume-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ resume_pdf_path: form.resume_pdf_path.trim() }),
      });
      setResumePreview(
        `Extracted ${res.char_count} chars: "${res.preview.slice(0, 180)}..."`
      );
    } catch (error) {
      onMessage(error.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSaveAiSettings = async () => {
    setBusy(true);
    try {
      const res = await apiRequest("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ollama_model: aiModel.trim(),
          minimum_fit_score: Number(minScore),
        }),
      });
      onMessage(
        `AI settings updated: model '${res.ollama_model}', minimum score ${res.minimum_fit_score}/100.`
      );
      await onSettingsSaved();
    } catch (error) {
      onMessage(error.message);
    } finally {
      setBusy(false);
    }
  };

  const inputClass =
    "theme-input w-full rounded-lg border px-3 py-2 text-sm";
  const labelClass = "grid gap-1 text-sm font-medium";

  return (
    <section
      id="page-preferences"
      className="theme-surface animate-fade-up rounded-2xl border p-6"
    >
      <h2 className="text-2xl font-bold">
        India Job Preferences &amp; Candidate Profile
      </h2>
      <p className="theme-muted mt-1 text-sm">
        Tell the copilot what roles, Indian cities, CTC (in LPA), and notice period
        you want before fetching and scoring jobs.
      </p>

      <form
        id="preferences-form"
        onSubmit={(e) => {
          e.preventDefault();
          handleSave(true);
        }}
        className="mt-6 grid grid-cols-1 gap-5 md:grid-cols-2"
      >
        <div className="md:col-span-2">
          <span className="mb-1.5 block text-sm font-medium">
            Preferred Indian Cities (click to toggle, or edit below)
          </span>
          <div id="india-city-chips" className="mb-2 flex flex-wrap gap-2">
            {INDIA_CITIES.map((city) => {
              const active = selectedCities.includes(city.toLowerCase());
              return (
                <button
                  key={city}
                  type="button"
                  onClick={() => toggleCity(city)}
                  className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                    active
                      ? "theme-accent-soft font-semibold"
                      : "theme-surface-2 theme-muted hover:opacity-80"
                  }`}
                >
                  {city}
                </button>
              );
            })}
          </div>
          <input
            name="preferred_locations"
            aria-label="Preferred Indian Cities"
            value={form.preferred_locations}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, preferred_locations: e.target.value }))
            }
            placeholder="Bengaluru, Hyderabad, Pune, Remote - India"
            className={inputClass}
          />
        </div>

        <label className={`${labelClass} md:col-span-2`}>
          Target Roles (comma-separated)
          <input
            name="target_roles"
            required
            value={form.target_roles}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, target_roles: e.target.value }))
            }
            placeholder="Software Engineer, Backend Engineer, Full Stack Developer"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          Work Modes (comma-separated: Remote, Hybrid, On-site)
          <input
            name="work_modes"
            required
            value={form.work_modes}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, work_modes: e.target.value }))
            }
            placeholder="Hybrid, Remote"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          Minimum Annual CTC (in LPA, e.g. 12 = ₹12,00,000/yr)
          <input
            name="minimum_lpa"
            type="number"
            min="0"
            step="0.5"
            value={form.minimum_lpa}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, minimum_lpa: e.target.value }))
            }
            placeholder="12"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          Notice Period
          <select
            name="notice_period"
            value={form.notice_period}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, notice_period: e.target.value }))
            }
            className={inputClass}
          >
            <option value="Immediate">Immediate</option>
            <option value="15 days">15 days</option>
            <option value="30 days">30 days</option>
            <option value="60 days">60 days</option>
            <option value="90 days">90 days</option>
          </select>
        </label>

        <label className={labelClass}>
          Work Authorization
          <input
            name="work_authorization"
            required
            value={form.work_authorization}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, work_authorization: e.target.value }))
            }
            className={inputClass}
          />
        </label>

        <label className={`${labelClass} md:col-span-2`}>
          Technical Skills (comma-separated)
          <input
            name="skills"
            required
            value={form.skills}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, skills: e.target.value }))
            }
            placeholder="Python, FastAPI, SQL, React, Docker"
            className={inputClass}
          />
        </label>

        <label className={`${labelClass} md:col-span-2`}>
          Core Stack (comma-separated)
          <input
            name="core_stack"
            value={form.core_stack}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, core_stack: e.target.value }))
            }
            placeholder="Python, SQL"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          Full Name
          <input
            name="full_name"
            required
            value={form.full_name}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, full_name: e.target.value }))
            }
            placeholder="Your Name"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          Email
          <input
            name="email"
            type="email"
            required
            value={form.email}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, email: e.target.value }))
            }
            placeholder="you@example.com"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          Phone (India +91)
          <input
            name="phone"
            required
            value={form.phone}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, phone: e.target.value }))
            }
            placeholder="+91 98765 43210"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          Current City
          <input
            name="location"
            required
            value={form.location}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, location: e.target.value }))
            }
            placeholder="Bengaluru, India"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          GitHub URL
          <input
            name="github_url"
            type="url"
            required
            value={form.github_url}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, github_url: e.target.value }))
            }
            placeholder="https://github.com/your-username"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          LinkedIn URL
          <input
            name="linkedin_url"
            type="url"
            required
            value={form.linkedin_url}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, linkedin_url: e.target.value }))
            }
            placeholder="https://www.linkedin.com/in/your-username"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          Current CTC (optional)
          <input
            name="current_ctc"
            value={form.current_ctc}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, current_ctc: e.target.value }))
            }
            placeholder="e.g. 12 LPA"
            className={inputClass}
          />
        </label>

        <label className={labelClass}>
          Expected CTC (optional)
          <input
            name="expected_ctc"
            value={form.expected_ctc}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, expected_ctc: e.target.value }))
            }
            placeholder="e.g. 18 LPA"
            className={inputClass}
          />
        </label>

        <div className="md:col-span-2">
          <label className={labelClass}>
            Resume PDF (Upload locally or enter path)
            <div className="flex flex-wrap items-center gap-2">
              <input
                id="resume-file-input"
                type="file"
                accept=".pdf,application/pdf"
                disabled={busy}
                onChange={handleUploadResume}
                className="theme-input rounded-lg border px-2.5 py-1.5 text-xs"
              />
              <input
                name="resume_pdf_path"
                value={form.resume_pdf_path}
                onChange={(e) =>
                  setForm((prev) => ({ ...prev, resume_pdf_path: e.target.value }))
                }
                placeholder="resume.pdf"
                className={`${inputClass} min-w-[180px] flex-1`}
              />
              <button
                id="test-resume-btn"
                type="button"
                disabled={busy}
                onClick={handleTestResume}
                className="theme-surface-2 rounded-lg border px-3.5 py-2 text-sm font-medium hover:opacity-80"
              >
                Test Resume Extraction
              </button>
            </div>
          </label>
          {resumePreview && (
            <p id="resume-preview" className="theme-muted mt-1.5 text-xs">
              {resumePreview}
            </p>
          )}
        </div>

        <label className={`${labelClass} md:col-span-2`}>
          Custom Screening Q&amp;A (one per line: Question = Answer)
          <textarea
            name="custom_answers"
            rows={3}
            value={form.custom_answers}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, custom_answers: e.target.value }))
            }
            placeholder={"Highest qualification = B.Tech Computer Science\nWilling to relocate? = Yes"}
            className={inputClass}
          />
        </label>

        <label className={`${labelClass} md:col-span-2`}>
          Experience Summary (factual, from your resume)
          <textarea
            name="experience_summary"
            rows={3}
            value={form.experience_summary}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, experience_summary: e.target.value }))
            }
            placeholder="3+ years building Python backend services and REST APIs."
            className={inputClass}
          />
        </label>

        <div className="flex flex-wrap gap-2 pt-2 md:col-span-2">
          <button
            type="submit"
            disabled={busy}
            className="theme-accent-btn rounded-lg px-4 py-2 text-sm font-semibold shadow-sm disabled:opacity-50"
          >
            Save Preferences &amp; Fetch India Jobs
          </button>
          <button
            id="save-prefs-only-btn"
            type="button"
            disabled={busy}
            onClick={() => handleSave(false)}
            className="theme-surface-2 rounded-lg border px-4 py-2 text-sm font-medium hover:opacity-80 disabled:opacity-50"
          >
            Save Preferences Only
          </button>
        </div>
      </form>

      <hr className="my-8 border-inherit" />

      <h3 className="text-lg font-bold">Local AI Scoring Settings</h3>
      <div className="mt-4 grid grid-cols-1 gap-5 md:grid-cols-2">
        <label className={labelClass}>
          Local Ollama Model
          <input
            id="settings-ollama-model"
            value={aiModel}
            onChange={(e) => setAiModel(e.target.value)}
            placeholder="qwen3"
            className={inputClass}
          />
        </label>
        <label className={labelClass}>
          Minimum Fit Score (0–100)
          <input
            id="settings-min-score"
            type="number"
            min="0"
            max="100"
            value={minScore}
            onChange={(e) => setMinScore(e.target.value)}
            className={inputClass}
          />
        </label>
        <div className="md:col-span-2">
          <button
            id="save-ai-settings-btn"
            type="button"
            disabled={busy}
            onClick={handleSaveAiSettings}
            className="theme-surface-2 rounded-lg border px-4 py-2 text-sm font-medium hover:opacity-80 disabled:opacity-50"
          >
            Save AI Settings
          </button>
        </div>
      </div>
    </section>
  );
}
