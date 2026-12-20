import React, { useState } from "react";
import { apiRequest } from "../api.js";

export default function ExtensionPage({
  profileExists,
  profileData,
  onProfileSaved,
  onNavigatePreferences,
  onMessage,
}) {
  const [quickForm, setQuickForm] = useState({
    full_name: profileData?.full_name || "",
    email: profileData?.email || "",
    phone: profileData?.phone || "",
    location: profileData?.location || "Bengaluru, India",
    github_url: profileData?.github_url || "https://github.com/your-username",
    linkedin_url: profileData?.linkedin_url || "https://www.linkedin.com/in/your-username",
    skills: (profileData?.skills || ["Python", "SQL"]).join(", "),
  });
  const [busy, setBusy] = useState(false);
  const [diagStatus, setDiagStatus] = useState(null);

  const runDiagnostics = async () => {
    setBusy(true);
    try {
      const res = await fetch("/api/health", {
        headers: { Origin: "chrome-extension://diagnostic-check" },
      });
      const data = await res.json();
      setDiagStatus(
        res.ok && data.status === "ok"
          ? "Diagnostic OK: /api/health responded 200 and CORS is ready for chrome-extension:// origins."
          : "Diagnostic warning: /api/health did not return ok."
      );
    } catch (error) {
      setDiagStatus(`Diagnostic failed: ${error.message}`);
    } finally {
      setBusy(false);
    }
  };

  const handleQuickSave = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const skills = quickForm.skills
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const payload = {
        full_name: quickForm.full_name.trim(),
        email: quickForm.email.trim(),
        phone: quickForm.phone.trim(),
        location: quickForm.location.trim(),
        github_url: quickForm.github_url.trim(),
        linkedin_url: quickForm.linkedin_url.trim(),
        portfolio_url: profileData?.portfolio_url || null,
        target_roles: profileData?.target_roles?.length
          ? profileData.target_roles
          : ["Software Engineer", "Backend Engineer"],
        minimum_salary: profileData?.minimum_salary ?? 1200000,
        work_modes: profileData?.work_modes?.length
          ? profileData.work_modes
          : ["Hybrid", "Remote"],
        preferred_locations: profileData?.preferred_locations?.length
          ? profileData.preferred_locations
          : ["Bengaluru", "Hyderabad", "Pune", "Remote - India"],
        skills: skills.length ? skills : ["Python", "SQL"],
        experience_summary: profileData?.experience_summary || null,
        resume_pdf_path: profileData?.resume_pdf_path || null,
        screening_answers: {
          work_authorization:
            profileData?.screening_answers?.work_authorization ||
            "Authorized to work in India",
          notice_period: profileData?.screening_answers?.notice_period || "30 days",
          years_experience: profileData?.screening_answers?.years_experience || null,
          requires_sponsorship:
            profileData?.screening_answers?.requires_sponsorship ?? false,
          current_ctc: profileData?.screening_answers?.current_ctc || null,
          expected_ctc: profileData?.screening_answers?.expected_ctc || null,
          core_stack: profileData?.screening_answers?.core_stack?.length
            ? profileData.screening_answers.core_stack
            : skills.slice(0, 4),
          custom_answers: profileData?.screening_answers?.custom_answers || {},
        },
      };
      const saved = await apiRequest("/api/profile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      onProfileSaved(saved.profile);
      onMessage("Profile saved! You can now download and use the browser extension.");
    } catch (error) {
      onMessage(error.message);
    } finally {
      setBusy(false);
    }
  };

  const inputClass =
    "theme-input w-full rounded-lg border px-3 py-2 text-sm";

  return (
    <section id="page-extension" className="animate-fade-up space-y-6">
      <div className="theme-surface rounded-2xl border p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-2xl font-bold">
              Browser Extension Setup &amp; Download (Chrome / Edge)
            </h2>
            <p className="theme-muted mt-1 text-sm">
              Use the local-first Manifest V3 extension to prefill job application
              forms directly in your browser while staying in full control.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              id="extension-diag-btn"
              type="button"
              disabled={busy}
              onClick={runDiagnostics}
              className="theme-surface-2 rounded-lg border px-4 py-2.5 text-sm font-semibold hover:opacity-85"
            >
              Run API &amp; CORS Check
            </button>
            <a
              id="extension-zip-download-btn"
              href="/api/extension/download"
              download="job-copilot-extension.zip"
              className="theme-accent-btn rounded-lg px-4 py-2.5 text-sm font-semibold shadow-sm"
            >
              Download Extension (.zip)
            </a>
          </div>
        </div>
        {diagStatus && (
          <p className="theme-surface-2 mt-3 rounded-lg border border-emerald-500/30 px-3 py-2 text-xs font-medium">
            {diagStatus}
          </p>
        )}
      </div>

      {/* Step 1: User Info Check */}
      <div className="theme-surface rounded-2xl border p-6">
        <h3 className="text-lg font-bold">
          1. Your Local Profile Information
        </h3>
        {profileExists ? (
          <div className="theme-surface-2 mt-2 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-emerald-500/30 px-4 py-3 text-sm">
            <span>
              <strong>Profile ready:</strong> {profileData?.full_name} ({profileData?.email}) ·{" "}
              {profileData?.location}
            </span>
            <button
              type="button"
              onClick={onNavigatePreferences}
              className="theme-surface rounded-lg border border-emerald-500/30 px-3 py-1.5 text-xs font-semibold hover:opacity-80"
            >
              Edit Full Preferences
            </button>
          </div>
        ) : (
          <div className="mt-2">
            <p className="mb-4 border-l-4 border-amber-500 pl-3 text-sm">
              Your local <code>profile.json</code> is not configured yet. Fill in
              your basic details below so the extension has your information ready to
              prefill forms:
            </p>
            <form
              id="extension-quick-profile-form"
              onSubmit={handleQuickSave}
              className="grid grid-cols-1 gap-3 md:grid-cols-2"
            >
              <label className="grid gap-1 text-xs font-semibold">
                Full Name
                <input
                  required
                  value={quickForm.full_name}
                  onChange={(e) =>
                    setQuickForm((p) => ({ ...p, full_name: e.target.value }))
                  }
                  placeholder="Aarav Sharma"
                  className={inputClass}
                />
              </label>
              <label className="grid gap-1 text-xs font-semibold">
                Email
                <input
                  type="email"
                  required
                  value={quickForm.email}
                  onChange={(e) =>
                    setQuickForm((p) => ({ ...p, email: e.target.value }))
                  }
                  placeholder="aarav@example.in"
                  className={inputClass}
                />
              </label>
              <label className="grid gap-1 text-xs font-semibold">
                Phone
                <input
                  required
                  value={quickForm.phone}
                  onChange={(e) =>
                    setQuickForm((p) => ({ ...p, phone: e.target.value }))
                  }
                  placeholder="+91 98765 43210"
                  className={inputClass}
                />
              </label>
              <label className="grid gap-1 text-xs font-semibold">
                Location
                <input
                  required
                  value={quickForm.location}
                  onChange={(e) =>
                    setQuickForm((p) => ({ ...p, location: e.target.value }))
                  }
                  placeholder="Bengaluru, India"
                  className={inputClass}
                />
              </label>
              <label className="grid gap-1 text-xs font-semibold">
                LinkedIn URL
                <input
                  type="url"
                  required
                  value={quickForm.linkedin_url}
                  onChange={(e) =>
                    setQuickForm((p) => ({ ...p, linkedin_url: e.target.value }))
                  }
                  className={inputClass}
                />
              </label>
              <label className="grid gap-1 text-xs font-semibold">
                GitHub URL
                <input
                  type="url"
                  required
                  value={quickForm.github_url}
                  onChange={(e) =>
                    setQuickForm((p) => ({ ...p, github_url: e.target.value }))
                  }
                  className={inputClass}
                />
              </label>
              <label className="grid gap-1 text-xs font-semibold md:col-span-2">
                Key Skills (comma-separated)
                <input
                  required
                  value={quickForm.skills}
                  onChange={(e) =>
                    setQuickForm((p) => ({ ...p, skills: e.target.value }))
                  }
                  className={inputClass}
                />
              </label>
              <div className="flex flex-wrap gap-2 pt-1 md:col-span-2">
                <button
                  type="submit"
                  disabled={busy}
                  className="theme-accent-btn rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
                >
                  {busy ? "Saving..." : "Save Profile Info"}
                </button>
                <button
                  type="button"
                  onClick={onNavigatePreferences}
                  className="theme-surface-2 rounded-lg border px-3.5 py-2 text-sm font-medium hover:opacity-80"
                >
                  Open Full Preferences &amp; Resume Upload
                </button>
              </div>
            </form>
          </div>
        )}
      </div>

      {/* Step 2 & 3: Setup & How It Works */}
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <div className="theme-surface rounded-xl border p-6">
          <h3 className="text-base font-bold">
            2. How to Install (Chrome / Edge)
          </h3>
          <ol className="theme-muted mt-4 list-decimal space-y-3 pl-5 text-sm leading-relaxed">
            <li>
              Click <strong>Download Extension (.zip)</strong> above and extract the
              zip file to a folder on your computer.
            </li>
            <li>
              Open <code>chrome://extensions</code> in Chrome (or{" "}
              <code>edge://extensions</code> in Edge).
            </li>
            <li>
              Enable <strong>Developer mode</strong> (toggle in the top-right corner).
            </li>
            <li>
              Click <strong>Load unpacked</strong> and select the extracted{" "}
              <code>job-copilot-extension</code> folder.
            </li>
          </ol>
        </div>

        <div className="theme-surface rounded-xl border p-6">
          <h3 className="text-base font-bold">
            3. How It Works (Human-in-the-Loop)
          </h3>
          <ul className="theme-muted mt-4 list-disc space-y-3 pl-5 text-sm leading-relaxed">
            <li>
              Keep this local server running at <code>http://127.0.0.1:8765/</code>.
            </li>
            <li>
              Open any job application page (complete any login or CAPTCHA yourself).
            </li>
            <li>
              Click the <strong>Job Copilot</strong> extension icon to see your match
              score and click <strong>Prefill Current Form</strong> →{" "}
              <strong>Confirm Prefill</strong>.
            </li>
            <li>
              The extension fills matching fields (including iframes and Shadow DOM),
              highlights sensitive fields, and <strong>never clicks Submit</strong>.
            </li>
            <li>
              Review all fields, submit manually, then click{" "}
              <strong>Mark Applied</strong> in the popup to update your SQLite tracker.
            </li>
          </ul>
        </div>
      </div>
    </section>
  );
}
