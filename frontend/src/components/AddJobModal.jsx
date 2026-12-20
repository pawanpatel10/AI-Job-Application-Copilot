import React, { useState } from "react";

export default function AddJobModal({ open, onClose, onSubmit, busy }) {
  const [form, setForm] = useState({
    job_url: "",
    company_name: "",
    job_title: "",
    location: "",
    work_mode: "",
    salary_info: "",
    job_description: "",
  });

  if (!open) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    const ok = await onSubmit(form);
    if (ok) {
      setForm({
        job_url: "",
        company_name: "",
        job_title: "",
        location: "",
        work_mode: "",
        salary_info: "",
        job_description: "",
      });
    }
  };

  const inputClass = "theme-input w-full rounded-lg border px-3 py-2 text-sm";

  return (
    <div
      id="add-job-modal"
      role="dialog"
      aria-modal="true"
      aria-label="Add job manually"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm"
    >
      <div className="theme-surface animate-modal-pop max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border p-6">
        <div className="flex items-center justify-between border-b border-inherit pb-3">
          <div>
            <h2 className="text-xl font-bold">Add a job posting</h2>
            <p className="theme-muted text-xs">
              Paste a public posting URL and job description for immediate local Ollama scoring.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="theme-surface-2 rounded-lg border px-2.5 py-1 text-xs font-medium hover:opacity-80"
          >
            Close
          </button>
        </div>

        <form
          id="job-form"
          onSubmit={handleSubmit}
          className="mt-5 grid grid-cols-1 gap-4 md:grid-cols-2"
        >
          <label className="grid gap-1 text-xs font-semibold">
            Job URL
            <input
              name="job_url"
              type="url"
              required
              value={form.job_url}
              onChange={(e) => setForm((p) => ({ ...p, job_url: e.target.value }))}
              placeholder="https://jobs.example.com/role"
              className={inputClass}
            />
          </label>
          <label className="grid gap-1 text-xs font-semibold">
            Company
            <input
              name="company_name"
              required
              value={form.company_name}
              onChange={(e) => setForm((p) => ({ ...p, company_name: e.target.value }))}
              className={inputClass}
            />
          </label>
          <label className="grid gap-1 text-xs font-semibold">
            Job title
            <input
              name="job_title"
              required
              value={form.job_title}
              onChange={(e) => setForm((p) => ({ ...p, job_title: e.target.value }))}
              className={inputClass}
            />
          </label>
          <label className="grid gap-1 text-xs font-semibold">
            Location
            <input
              name="location"
              value={form.location}
              onChange={(e) => setForm((p) => ({ ...p, location: e.target.value }))}
              placeholder="Bengaluru, India"
              className={inputClass}
            />
          </label>
          <label className="grid gap-1 text-xs font-semibold">
            Work mode
            <select
              name="work_mode"
              value={form.work_mode}
              onChange={(e) => setForm((p) => ({ ...p, work_mode: e.target.value }))}
              className={inputClass}
            >
              <option value="">Not specified</option>
              <option>Remote</option>
              <option>Hybrid</option>
              <option>On-site</option>
            </select>
          </label>
          <label className="grid gap-1 text-xs font-semibold">
            Salary information
            <input
              name="salary_info"
              value={form.salary_info}
              onChange={(e) => setForm((p) => ({ ...p, salary_info: e.target.value }))}
              placeholder="e.g. 18-24 LPA"
              className={inputClass}
            />
          </label>
          <label className="grid gap-1 text-xs font-semibold md:col-span-2">
            Job description
            <textarea
              name="job_description"
              required
              rows={5}
              value={form.job_description}
              onChange={(e) =>
                setForm((p) => ({ ...p, job_description: e.target.value }))
              }
              className={inputClass}
            />
          </label>
          <div className="flex justify-end gap-2 pt-2 md:col-span-2">
            <button
              type="button"
              onClick={onClose}
              className="theme-surface-2 rounded-lg border px-4 py-2 text-sm font-medium hover:opacity-80"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className="theme-accent-btn rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
            >
              {busy ? "Scoring with Ollama..." : "Save, score and queue if it matches"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
