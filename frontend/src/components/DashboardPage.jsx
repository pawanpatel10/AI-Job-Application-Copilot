import React from "react";
import emptyImg from "../assets/empty-queue.jpg";
import heroImg from "../assets/hero-copilot.jpg";

export default function DashboardPage({
  summary,
  jobs,
  lastFetchActivity,
  profileExists,
  onNavigate,
  onSelectJob,
  onFetchJobs,
  fetching,
}) {
  const topQueued = jobs
    .filter((j) => j.status === "QUEUED")
    .sort((a, b) => (b.fit_score ?? -1) - (a.fit_score ?? -1))
    .slice(0, 5);

  return (
    <section id="page-dashboard" className="animate-fade-up space-y-7">
      {/* Compact Hero Overview Card */}
      <div className="theme-hero flex flex-col items-center justify-between gap-5 overflow-hidden rounded-2xl p-6 text-white shadow-lg sm:flex-row">
        <div className="max-w-xl space-y-2">
          <span className="inline-block rounded-full bg-white/15 px-3 py-1 text-xs font-semibold tracking-wide backdrop-blur">
            India Edition · Local-First HITL · Never clicks Submit
          </span>
          <h2 className="text-xl font-bold tracking-tight sm:text-2xl">
            Local Job Pipeline Overview
          </h2>
          <p className="text-xs text-white/85 sm:text-sm">
            Review top-scoring queued roles, track applications, and run local Ollama
            scoring without leaving your machine.
          </p>
          <div className="flex flex-wrap gap-2 pt-2">
            <button
              type="button"
              onClick={() => onNavigate("jobs")}
              className="rounded-lg bg-white px-3.5 py-2 text-xs font-bold text-slate-900 shadow hover:bg-slate-100"
            >
              Open Job Queue →
            </button>
            {!profileExists && (
              <button
                type="button"
                onClick={() => onNavigate("profile")}
                className="rounded-lg border border-white/30 bg-white/10 px-3.5 py-2 text-xs font-semibold text-white hover:bg-white/20"
              >
                Set Up Profile &amp; Resume
              </button>
            )}
          </div>
        </div>
        <img
          src={heroImg}
          alt="AI Job Application Copilot"
          className="h-28 w-48 shrink-0 rounded-xl border border-white/20 object-cover shadow-xl"
        />
      </div>

      {/* 4 KPI Cards */}
      <section
        id="summary"
        aria-label="Job pipeline summary"
        className="grid grid-cols-2 gap-5 lg:grid-cols-4"
      >
        <div className="theme-surface rounded-2xl border p-5">
          <p className="theme-muted text-xs font-medium">Queued (High Fit)</p>
          <strong id="queued-count" className="mt-1 block font-mono text-2xl font-bold text-blue-500">
            {summary.by_status?.QUEUED ?? 0}
          </strong>
          <span className="theme-muted text-xs">
            Avg score:{" "}
            <span id="average-score">
              {summary.average_fit_score === null ? "-" : `${summary.average_fit_score}/100`}
            </span>
          </span>
        </div>

        <div className="theme-surface rounded-2xl border p-5">
          <p className="theme-muted text-xs font-medium">Filled (Pending Submit)</p>
          <strong id="filled-count" className="mt-1 block font-mono text-2xl font-bold text-emerald-500">
            {summary.by_status?.FILLED ?? 0}
          </strong>
          <span className="theme-muted text-xs">Awaiting manual Submit</span>
        </div>

        <div className="theme-surface rounded-2xl border p-5">
          <p className="theme-muted text-xs font-medium">Applied</p>
          <strong id="applied-count" className="mt-1 block font-mono text-2xl font-bold text-teal-500">
            {summary.by_status?.APPLIED ?? 0}
          </strong>
          <span className="theme-muted text-xs">Confirmed submissions</span>
        </div>

        <div className="theme-surface rounded-2xl border p-5">
          <p className="theme-muted text-xs font-medium">Total Discovered / Rejected</p>
          <strong id="total-jobs" className="mt-1 block font-mono text-2xl font-bold">
            {summary.total ?? 0}
          </strong>
          <span className="theme-muted text-xs">
            Discovered: {summary.by_status?.DISCOVERED ?? 0} · Rejected:{" "}
            {summary.by_status?.REJECTED ?? 0}
          </span>
        </div>
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Action Needed: Top 5 Queued */}
        <div className="theme-surface rounded-2xl border p-6 lg:col-span-7">
          <div className="flex items-center justify-between border-b border-inherit pb-4">
            <div>
              <h3 className="text-base font-bold">Action Needed (Top Queued)</h3>
              <p className="theme-muted text-xs">
                Highest-scoring roles ready for browser prefill &amp; manual review.
              </p>
            </div>
            <button
              type="button"
              onClick={() => onNavigate("jobs")}
              className="theme-accent-soft rounded-lg border px-3 py-1.5 text-xs font-semibold"
            >
              View All →
            </button>
          </div>

          {topQueued.length === 0 ? (
            <div className="flex flex-col items-center py-8 text-center">
              <img
                src={emptyImg}
                alt="No queued jobs"
                className="mb-3 h-24 w-24 rounded-xl object-cover shadow"
              />
              <p className="text-sm font-semibold">No queued jobs yet</p>
              <p className="theme-muted mt-1 text-xs">
                Fetch jobs from configured sources or score discovered jobs with local Ollama.
              </p>
            </div>
          ) : (
            <div className="mt-4 space-y-3">
              {topQueued.map((job) => (
                <div
                  key={job.id}
                  className="theme-surface-2 flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm font-semibold">{job.job_title}</p>
                    <p className="theme-muted truncate text-xs">
                      {job.company_name} · {job.location || "Location unspecified"}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    {job.fit_score !== null && (
                      <span className="rounded-md border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 font-mono text-xs font-bold text-emerald-500">
                        {job.fit_score}%
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        onSelectJob(job.id);
                        onNavigate("jobs");
                      }}
                      className="theme-accent-btn rounded-lg px-3 py-1.5 text-xs font-semibold"
                    >
                      Review / Prefill
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Recent Fetch Activity */}
        <div className="theme-surface rounded-2xl border p-6 lg:col-span-5">
          <div className="flex items-center justify-between border-b border-inherit pb-4">
            <div>
              <h3 className="text-base font-bold">Recent Fetch Activity</h3>
              <p className="theme-muted text-xs">Latest batch run from configured boards.</p>
            </div>
            <button
              type="button"
              disabled={fetching}
              onClick={onFetchJobs}
              className="theme-accent-btn rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-50"
            >
              {fetching ? "Fetching..." : "Fetch Now"}
            </button>
          </div>

          {!lastFetchActivity ? (
            <div className="py-8 text-center">
              <p className="theme-muted text-xs">
                No fetch run recorded in this session yet. Click <strong>Fetch Now</strong>{" "}
                or visit <strong>Sources</strong> to pull listings.
              </p>
            </div>
          ) : (
            <div className="mt-4 space-y-3 text-xs">
              <p className="theme-muted font-mono">
                Last run: {lastFetchActivity.timestamp}
              </p>
              <div className="grid grid-cols-2 gap-2.5">
                <div className="theme-surface-2 rounded-lg border p-3">
                  <span className="theme-muted block">Fetched</span>
                  <strong className="font-mono text-lg">{lastFetchActivity.fetched}</strong>
                </div>
                <div className="theme-surface-2 rounded-lg border p-3">
                  <span className="theme-muted block">New Added</span>
                  <strong className="font-mono text-lg">{lastFetchActivity.added}</strong>
                </div>
                <div className="theme-surface-2 rounded-lg border p-3">
                  <span className="theme-muted block">Queued</span>
                  <strong className="font-mono text-lg text-blue-500">{lastFetchActivity.queued}</strong>
                </div>
                <div className="theme-surface-2 rounded-lg border p-3">
                  <span className="theme-muted block">Rejected</span>
                  <strong className="font-mono text-lg text-rose-500">{lastFetchActivity.rejected}</strong>
                </div>
              </div>
              {lastFetchActivity.errors?.length > 0 && (
                <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-amber-600">
                  <strong>Notes / Errors:</strong> {lastFetchActivity.errors.join(" | ")}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
