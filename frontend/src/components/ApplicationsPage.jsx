import React, { useMemo, useState } from "react";

const TABS = [
  { label: "All Tracked", value: "ALL" },
  { label: "FILLED", value: "FILLED" },
  { label: "APPLIED", value: "APPLIED" },
  { label: "REJECTED", value: "REJECTED" },
];

export default function ApplicationsPage({
  jobs,
  onMarkApplied,
  onInspectJob,
}) {
  const [tab, setTab] = useState("ALL");
  const [sortField, setSortField] = useState("score");

  const rows = useMemo(() => {
    const trackedStatuses = new Set(["FILLED", "APPLIED", "REJECTED"]);
    const filtered = jobs.filter((j) =>
      tab === "ALL" ? trackedStatuses.has(j.status) : j.status === tab
    );
    if (sortField === "score") {
      filtered.sort((a, b) => (b.fit_score ?? -1) - (a.fit_score ?? -1));
    } else if (sortField === "company") {
      filtered.sort((a, b) => a.company_name.localeCompare(b.company_name));
    } else {
      filtered.sort((a, b) => b.id - a.id);
    }
    return filtered;
  }, [jobs, tab, sortField]);

  return (
    <section id="page-applications" className="animate-fade-up space-y-6">
      <div className="theme-surface rounded-2xl border p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-2xl font-bold">Applications Tracker</h2>
            <p className="theme-muted mt-1 text-sm">
              Track filled, applied, and rejected applications and export your local history.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <a
              href="/api/jobs/export.csv"
              className="theme-surface-2 rounded-lg border px-3.5 py-2 text-xs font-semibold hover:opacity-80"
            >
              Download CSV
            </a>
            <a
              href="/api/jobs/export.json"
              className="theme-surface-2 rounded-lg border px-3.5 py-2 text-xs font-semibold hover:opacity-80"
            >
              Download JSON
            </a>
          </div>
        </div>

        <div className="mt-5 flex flex-wrap items-center justify-between gap-4 border-t border-inherit pt-5">
          <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Applications filter tabs">
            {TABS.map((t) => (
              <button
                key={t.value}
                type="button"
                role="tab"
                aria-selected={tab === t.value}
                onClick={() => setTab(t.value)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                  tab === t.value
                    ? "theme-accent-btn border-transparent"
                    : "theme-surface-2 hover:opacity-80"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          <select
            aria-label="Sort applications"
            value={sortField}
            onChange={(e) => setSortField(e.target.value)}
            className="theme-input rounded-lg border px-3 py-1.5 text-xs"
          >
            <option value="score">Sort: Highest Fit Score</option>
            <option value="company">Sort: Company A–Z</option>
            <option value="newest">Sort: Newest</option>
          </select>
        </div>
      </div>

      <div className="theme-surface overflow-hidden rounded-2xl border">
        {rows.length === 0 ? (
          <p className="theme-muted p-8 text-center text-sm">
            No applications match this filter yet.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="theme-surface-2 border-b border-inherit text-xs uppercase tracking-wider">
                <tr>
                  <th className="px-5 py-4 font-semibold">Company</th>
                  <th className="px-5 py-4 font-semibold">Role</th>
                  <th className="px-5 py-4 font-semibold">Location</th>
                  <th className="px-5 py-4 font-semibold">Fit Score</th>
                  <th className="px-5 py-4 font-semibold">Status</th>
                  <th className="px-5 py-4 font-semibold">Updated</th>
                  <th className="px-5 py-4 font-semibold">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-inherit">
                {rows.map((job) => (
                  <tr key={job.id} className="hover:bg-slate-500/5">
                    <td className="px-5 py-4 font-semibold">{job.company_name}</td>
                    <td className="px-5 py-4">{job.job_title}</td>
                    <td className="theme-muted px-5 py-4">{job.location || "Unspecified"}</td>
                    <td className="px-5 py-4 font-mono font-bold">
                      {job.fit_score !== null ? `${job.fit_score}%` : "-"}
                    </td>
                    <td className="px-5 py-4">
                      <span className="theme-surface-2 rounded-full border px-2.5 py-1 text-xs font-semibold">
                        {job.status}
                      </span>
                    </td>
                    <td className="theme-muted px-5 py-4 font-mono">
                      {job.created_at ? String(job.created_at).slice(0, 10) : "-"}
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex flex-wrap items-center gap-2">
                        <a
                          href={job.job_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="theme-surface-2 rounded border px-2 py-1 font-medium hover:opacity-80"
                        >
                          Open
                        </a>
                        <button
                          type="button"
                          onClick={() => onInspectJob(job.id)}
                          className="theme-surface-2 rounded border px-2 py-1 font-medium hover:opacity-80"
                        >
                          Inspect
                        </button>
                        {job.status === "FILLED" && (
                          <button
                            type="button"
                            onClick={() => onMarkApplied(job)}
                            className="rounded bg-emerald-600 px-2 py-1 font-semibold text-white hover:bg-emerald-700"
                          >
                            Mark Applied
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}
