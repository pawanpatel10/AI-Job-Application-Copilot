import React, { useEffect, useState } from "react";
import emptyImg from "../assets/empty-queue.jpg";

const TRANSITIONS = {
  DISCOVERED: ["SCORED", "FAILED", "SKIPPED"],
  SCORED: ["QUEUED", "REJECTED", "FAILED"],
  QUEUED: ["FAILED", "SKIPPED"],
  REJECTED: [],
  FILLED: ["APPLIED", "FAILED"],
  APPLIED: [],
  FAILED: ["DISCOVERED", "SKIPPED"],
  SKIPPED: [],
};

function fitBarColor(score) {
  if (score >= 80) return "bg-emerald-500";
  if (score >= 65) return "bg-amber-500";
  return "bg-slate-400";
}

export default function JobInspector({
  job,
  onSaveStatus,
  onScore,
  onStartPrefill,
  onQuickSkip,
  onMarkApplied,
}) {
  const [selectedStatus, setSelectedStatus] = useState(job?.status || "DISCOVERED");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (job) setSelectedStatus(job.status);
  }, [job]);

  if (!job) {
    return (
      <div className="theme-surface animate-fade-up flex min-h-[400px] flex-col items-center justify-center rounded-2xl border border-dashed p-8 text-center">
        <img
          src={emptyImg}
          alt="Empty job inspector"
          className="mb-4 h-36 w-36 rounded-2xl object-cover shadow-md"
        />
        <p className="text-sm font-semibold">No job selected</p>
        <p className="theme-muted mt-1 max-w-sm text-xs">
          Select any job card on the left to inspect its fit score, matching skills,
          preference alignment, and actions.
        </p>
      </div>
    );
  }

  const run = async (fn) => {
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  };

  const options = [job.status, ...(TRANSITIONS[job.status] || [])];

  return (
    <div
      key={job.id}
      className="theme-surface animate-fade-up sticky top-24 rounded-2xl border p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-inherit pb-4">
        <div>
          <p className="text-lg font-bold">
            {job.job_title} — {job.company_name}
          </p>
          <p className="theme-muted mt-1.5 text-sm">
            {job.location || "Location not specified"}
            {job.work_mode ? ` · ${job.work_mode}` : ""}
            {job.salary_info ? ` · ${job.salary_info}` : ""}
          </p>
        </div>
        <a
          href={job.job_url}
          target="_blank"
          rel="noopener noreferrer"
          className="theme-accent-soft rounded-lg border px-3 py-1.5 text-xs font-semibold transition hover:opacity-90"
        >
          View job listing ↗
        </a>
      </div>

      {/* Fit score breakdown */}
      <div       className="theme-surface-2 mt-5 rounded-xl border p-4">
        <div className="flex items-center justify-between text-xs font-semibold">
          <span>Local AI Fit Score</span>
          <span className="font-mono text-sm">
            {job.fit_score !== null ? `${job.fit_score}/100` : "Not scored yet"}
          </span>
        </div>
        {job.fit_score !== null && (
          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-500/20">
            <div
              className={`h-full rounded-full transition-all duration-500 ${fitBarColor(
                job.fit_score
              )}`}
              style={{ width: `${job.fit_score}%` }}
            />
          </div>
        )}
        {(job.model_name || job.prompt_version || job.latency_ms !== null) && (
          <p className="theme-muted mt-2 font-mono text-[11px]">
            {job.model_name ? `Model: ${job.model_name}` : ""}
            {job.prompt_version ? ` · Prompt: ${job.prompt_version}` : ""}
            {job.latency_ms !== null && job.latency_ms !== undefined
              ? ` · ${job.latency_ms}ms`
              : ""}
          </p>
        )}
      </div>

      {/* Skills & preference notes */}
      <div className="mt-5 space-y-4 text-sm">
        {job.matching_skills?.length > 0 && (
          <div>
            <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-emerald-600">
              Matching Skills
            </p>
            <div className="flex flex-wrap gap-1.5">
              {job.matching_skills.map((skill) => (
                <span
                  key={skill}
                  className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-600"
                >
                  {skill}
                </span>
              ))}
            </div>
          </div>
        )}

        {job.missing_skills?.length > 0 && (
          <div>
            <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-amber-600">
              Missing Skills
            </p>
            <div className="flex flex-wrap gap-1.5">
              {job.missing_skills.map((skill) => (
                <span
                  key={skill}
                  className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 text-xs font-medium text-amber-600"
                >
                  {skill}
                </span>
              ))}
            </div>
          </div>
        )}

        {job.preference_mismatches?.length > 0 && (
          <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-3 text-sm text-rose-600">
            Preference notes: {job.preference_mismatches.join("; ")}
          </p>
        )}

        {job.tailored_cover_note && (
          <div className="theme-surface-2 rounded-lg border p-4 text-sm">
            <strong className="block">Grounded cover note</strong>
            <p className="theme-muted mt-1">{job.tailored_cover_note}</p>
          </div>
        )}
      </div>

      <details className="mt-5 text-sm">
        <summary className="cursor-pointer text-sm font-semibold hover:opacity-80">
          Job description
        </summary>
        <p className="theme-surface-2 theme-muted mt-3 max-h-60 overflow-y-auto whitespace-pre-line rounded-lg border p-4 text-sm leading-relaxed">
          {job.job_description}
        </p>
      </details>

      {/* Primary & Secondary Actions */}
      <div className="mt-6 space-y-4 border-t border-inherit pt-5">
        <div className="flex flex-wrap items-center gap-2">
          {job.status === "DISCOVERED" && (
            <button
              type="button"
              disabled={busy}
              onClick={() => run(() => onScore(job))}
              className="theme-accent-btn rounded-lg px-4 py-2 text-sm font-semibold shadow-sm disabled:opacity-50"
            >
              Score job
            </button>
          )}

          {job.status === "QUEUED" && (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => onStartPrefill(job))}
                className="theme-accent-btn rounded-lg px-4 py-2 text-sm font-semibold shadow-sm disabled:opacity-50"
              >
                Open application and prefill
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => onQuickSkip(job))}
                className="theme-surface-2 rounded-lg border px-3.5 py-2 text-sm font-medium hover:opacity-80 disabled:opacity-50"
              >
                Reject/Skip
              </button>
              <p className="theme-muted w-full text-xs">
                Tip: You can also click the Chrome/Edge extension popup on any open
                application tab to prefill and learn new questions.
              </p>
            </>
          )}

          {job.status === "FILLED" && (
            <button
              type="button"
              disabled={busy}
              onClick={() => run(() => onMarkApplied(job))}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:-translate-y-0.5 hover:bg-emerald-700 disabled:opacity-50"
            >
              Confirm &amp; Mark Applied
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 pt-1">
          <select
            aria-label={`Status for ${job.job_title} at ${job.company_name}`}
            value={selectedStatus}
            onChange={(e) => setSelectedStatus(e.target.value)}
            className="theme-input rounded-lg border px-2.5 py-1.5 text-xs"
          >
            {options.map((value) => (
              <option key={value} value={value}>
                {value.replaceAll("_", " ")}
              </option>
            ))}
          </select>

          <button
            type="button"
            disabled={busy || selectedStatus === job.status}
            onClick={() => run(() => onSaveStatus(job, selectedStatus))}
            className="theme-surface-2 rounded-lg border px-3 py-1.5 text-xs font-medium hover:opacity-80 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Save status
          </button>
        </div>
      </div>
    </div>
  );
}
