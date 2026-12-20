import React from "react";

const STATUS_BADGE_CLASSES = {
  QUEUED: "bg-blue-500/10 text-blue-600 border-blue-500/30",
  FILLED: "bg-emerald-500/10 text-emerald-600 border-emerald-500/30",
  APPLIED: "bg-teal-500/10 text-teal-600 border-teal-500/30",
  DISCOVERED: "bg-amber-500/10 text-amber-600 border-amber-500/30",
  SCORED: "bg-indigo-500/10 text-indigo-600 border-indigo-500/30",
  REJECTED: "bg-rose-500/10 text-rose-600 border-rose-500/30",
  FAILED: "bg-rose-500/10 text-rose-600 border-rose-500/30",
  SKIPPED: "bg-slate-500/10 theme-muted border-slate-500/30",
};

function fitBadgeClass(score) {
  if (score === null || score === undefined) {
    return "border-slate-400/30 bg-slate-500/10 theme-muted";
  }
  if (score >= 80) return "border-emerald-500/40 bg-emerald-500/15 text-emerald-600";
  if (score >= 65) return "border-amber-500/40 bg-amber-500/15 text-amber-600";
  return "border-slate-400/30 bg-slate-500/10 theme-muted";
}

export default function JobCard({ job, selected, onSelect }) {
  const badgeClass =
    STATUS_BADGE_CLASSES[job.status] ||
    "bg-slate-500/10 theme-muted border-slate-500/30";

  return (
    <article
      onClick={() => onSelect(job.id)}
      className={`theme-surface animate-fade-up cursor-pointer rounded-xl border p-4 hover:-translate-y-0.5 ${
        selected ? "ring-2 ring-blue-500/60 border-blue-500" : ""
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="truncate text-base font-semibold">{job.job_title}</h2>
          <p className="theme-muted mt-1 truncate text-sm font-medium">
            {job.company_name}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {job.fit_score !== null && (
            <span
              className={`rounded-md border px-2 py-0.5 font-mono text-xs font-bold ${fitBadgeClass(
                job.fit_score
              )}`}
            >
              {job.fit_score}%
            </span>
          )}
          <span
            className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${badgeClass}`}
          >
            {job.status}
          </span>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
        <span className="theme-surface-2 rounded-md border px-2.5 py-1">
          {job.location || "Location unspecified"}
        </span>
        {job.work_mode && (
          <span className="theme-surface-2 rounded-md border px-2.5 py-1">
            {job.work_mode}
          </span>
        )}
        {job.salary_info && (
          <span className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 font-mono text-emerald-600">
            {job.salary_info}
          </span>
        )}
      </div>
    </article>
  );
}
