import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiRequest } from "./api.js";
import emptyImg from "./assets/empty-queue.jpg";
import AddJobModal from "./components/AddJobModal.jsx";
import ApplicationsPage from "./components/ApplicationsPage.jsx";
import DashboardPage from "./components/DashboardPage.jsx";
import ExtensionPage from "./components/ExtensionPage.jsx";
import JobCard from "./components/JobCard.jsx";
import JobInspector from "./components/JobInspector.jsx";
import PreferencesPage from "./components/PreferencesPage.jsx";
import PrefillModal from "./components/PrefillModal.jsx";
import SettingsPage from "./components/SettingsPage.jsx";
import SourcesPage from "./components/SourcesPage.jsx";

const ROUTE_META = {
  dashboard: { path: "/", title: "Dashboard", label: "Dashboard" },
  jobs: { path: "/jobs", title: "Job Queue", label: "Job Queue" },
  applications: { path: "/applications", title: "Applications", label: "Applications" },
  sources: { path: "/sources", title: "Sources", label: "Sources" },
  profile: { path: "/profile", title: "Profile & Resume", label: "Profile & Resume" },
  extension: { path: "/extension", title: "Extension", label: "Extension" },
  settings: { path: "/settings", title: "Settings", label: "Settings" },
};

function pageFromPath(pathname) {
  if (pathname === "/jobs") return "jobs";
  if (pathname === "/applications") return "applications";
  if (pathname === "/sources") return "sources";
  if (pathname === "/profile" || pathname === "/preferences") return "profile";
  if (pathname === "/extension") return "extension";
  if (pathname === "/settings") return "settings";
  return "dashboard";
}

const QUICK_TABS = [
  { label: "All", value: "" },
  { label: "Queued", value: "QUEUED" },
  { label: "Filled", value: "FILLED" },
  { label: "Applied", value: "APPLIED" },
  { label: "Rejected", value: "REJECTED" },
  { label: "Discovered", value: "DISCOVERED" },
];

const THEMES = [
  { id: "midnight", label: "Midnight Slate" },
  { id: "daylight", label: "Crisp Daylight" },
  { id: "india", label: "India Saffron" },
  { id: "emerald", label: "Emerald Terminal" },
];

export default function App() {
  const [theme, setTheme] = useState(
    () => window.localStorage.getItem("copilot_theme") || "midnight"
  );
  const [page, setPage] = useState(() => pageFromPath(window.location.pathname));
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [jobs, setJobs] = useState([]);
  const [summary, setSummary] = useState({
    total: 0,
    average_fit_score: null,
    by_status: { QUEUED: 0, FILLED: 0, APPLIED: 0, DISCOVERED: 0, REJECTED: 0 },
  });
  const [statusFilter, setStatusFilter] = useState("");
  const [jobTypeFilter, setJobTypeFilter] = useState("all");
  const [sortBy, setSortBy] = useState("score");
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedJobId, setSelectedJobId] = useState(null);
  const [message, setMessage] = useState("");
  const [fetchSummary, setFetchSummary] = useState("");
  const [lastFetchActivity, setLastFetchActivity] = useState(null);
  const [pollMs, setPollMs] = useState(0);
  const [fetching, setFetching] = useState(false);
  const [batchBusy, setBatchBusy] = useState(false);
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [profileExists, setProfileExists] = useState(true);
  const [profileData, setProfileData] = useState(null);
  const [sources, setSources] = useState({
    india_only: true,
    job_type: "all",
    greenhouse: [],
    lever: [],
    ashby: [],
    remotive: false,
    arbeitnow: false,
  });
  const [ollamaStatus, setOllamaStatus] = useState({ online: false, model: "qwen3" });
  const [apiOnline, setApiOnline] = useState(true);
  const [prefillSession, setPrefillSession] = useState(null);
  const [prefillAudit, setPrefillAudit] = useState(null);

  const pollTimerRef = useRef(null);

  const refreshJobsAndSummary = useCallback(async () => {
    try {
      const [sumData, jobsData] = await Promise.all([
        apiRequest("/api/summary"),
        apiRequest("/api/jobs"),
      ]);
      setSummary(sumData);
      setJobs(jobsData.jobs || []);
    } catch (error) {
      setMessage(error.message);
    }
  }, []);

  const loadProfile = useCallback(async (showErrors = false) => {
    try {
      const data = await apiRequest("/api/profile");
      setProfileExists(Boolean(data.exists));
      setProfileData(data.profile);
    } catch (error) {
      if (showErrors) setMessage(error.message);
    }
  }, []);

  const loadSources = useCallback(async () => {
    try {
      const data = await apiRequest("/api/sources");
      setSources(data.sources);
    } catch (error) {
      setMessage(error.message);
    }
  }, []);

  const refreshStatusPills = useCallback(async () => {
    try {
      const [ollama, health] = await Promise.all([
        apiRequest("/api/ollama/status").catch(() => ({ online: false })),
        apiRequest("/api/health").catch(() => ({ status: "offline" })),
      ]);
      setOllamaStatus(ollama);
      setApiOnline(health.status === "ok");
    } catch {
      setOllamaStatus({ online: false });
      setApiOnline(false);
    }
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    window.localStorage.setItem("copilot_theme", theme);
  }, [theme]);

  useEffect(() => {
    refreshJobsAndSummary();
    loadProfile(false);
    refreshStatusPills();
  }, [refreshJobsAndSummary, loadProfile, refreshStatusPills]);

  useEffect(() => {
    const onPop = () => setPage(pageFromPath(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const navigate = (target) => {
    const resolved = ROUTE_META[target] ? target : "dashboard";
    setPage(resolved);
    setMobileNavOpen(false);
    const path = ROUTE_META[resolved].path;
    if (window.location.pathname !== path) {
      window.history.pushState({}, "", path);
    }
    if (resolved === "profile") loadProfile(true);
    if (resolved === "sources") loadSources();
    if (resolved === "applications" || resolved === "dashboard" || resolved === "jobs") {
      refreshJobsAndSummary();
    }
    if (resolved === "settings" || resolved === "extension") {
      refreshStatusPills();
    }
  };

  const runFetchSources = useCallback(async () => {
    setFetching(true);
    setFetchSummary("Fetching configured boards and scoring...");
    try {
      const result = await apiRequest("/api/sources/fetch", { method: "POST" });
      const parts = [
        `Fetched: ${result.fetched}`,
        `Duplicates: ${result.duplicates}`,
        `Queued: ${result.queued}`,
        `Rejected: ${result.rejected}`,
      ];
      const allErrors = [
        ...(result.board_errors || []),
        ...(result.scoring_errors || []),
      ];
      if (allErrors.length > 0) parts.push(`Errors: ${allErrors.length}`);
      const text = parts.join(" · ");
      setFetchSummary(text);
      setLastFetchActivity({
        timestamp: new Date().toLocaleTimeString(),
        fetched: result.fetched,
        added: result.added,
        queued: result.queued,
        rejected: result.rejected,
        errors: allErrors,
      });
      setMessage(allErrors.length > 0 ? `${text} (${allErrors.join(" | ")})` : text);
      await refreshJobsAndSummary();
    } catch (error) {
      setMessage(error.message);
    } finally {
      setFetching(false);
    }
  }, [refreshJobsAndSummary]);

  useEffect(() => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (pollMs > 0) {
      pollTimerRef.current = setInterval(() => {
        if (!fetching) runFetchSources();
      }, pollMs);
    }
    return () => {
      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
    };
  }, [pollMs, fetching, runFetchSources]);

  const handleScoreDiscovered = async () => {
    setBatchBusy(true);
    setMessage("Scoring DISCOVERED jobs with local Ollama...");
    try {
      const res = await apiRequest("/api/jobs/score-discovered", { method: "POST" });
      const errText =
        (res.errors || []).length > 0 ? ` (${res.errors.length} failed)` : "";
      setMessage(
        `Scored ${res.scored} jobs: ${res.queued} queued, ${res.rejected} rejected${errText}.`
      );
      await refreshJobsAndSummary();
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBatchBusy(false);
    }
  };

  const handleRetryFailed = async () => {
    setBatchBusy(true);
    try {
      const res = await apiRequest("/api/jobs/retry-failed", { method: "POST" });
      setMessage(`Moved ${res.retried} failed job(s) back to DISCOVERED.`);
      await refreshJobsAndSummary();
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBatchBusy(false);
    }
  };

  const handleManualAdd = async (formValues) => {
    setBatchBusy(true);
    try {
      const payload = {
        ...formValues,
        location: formValues.location || null,
        work_mode: formValues.work_mode || null,
        salary_info: formValues.salary_info || null,
      };
      const created = await apiRequest("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const result = await apiRequest(`/api/jobs/${created.job.id}/score`, {
        method: "POST",
      });
      setMessage(
        `Scored ${result.job.job_title}: ${result.job.fit_score}/100, ${result.job.status}.`
      );
      setAddModalOpen(false);
      setSelectedJobId(result.job.id);
      await refreshJobsAndSummary();
      return true;
    } catch (error) {
      setMessage(error.message);
      return false;
    } finally {
      setBatchBusy(false);
    }
  };

  const handleSaveStatus = async (job, nextStatus) => {
    let submissionConfirmed = false;
    if (nextStatus === "APPLIED") {
      submissionConfirmed = window.confirm(
        "Have you personally reviewed and submitted this application? Click OK only if it was submitted."
      );
      if (!submissionConfirmed) {
        setMessage(
          "Status unchanged. Confirm only after personally submitting the application."
        );
        return;
      }
    }
    try {
      await apiRequest(`/api/jobs/${job.id}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status: nextStatus,
          submission_confirmed: submissionConfirmed,
        }),
      });
      setMessage("Job status updated.");
      await refreshJobsAndSummary();
    } catch (error) {
      setMessage(error.message);
    }
  };

  const handleScoreOne = async (job) => {
    try {
      const result = await apiRequest(`/api/jobs/${job.id}/score`, {
        method: "POST",
      });
      setMessage(
        `Scored ${result.job.job_title}: ${result.job.fit_score}/100, ${result.job.status}.`
      );
      await refreshJobsAndSummary();
    } catch (error) {
      setMessage(error.message);
    }
  };

  const handleStartPrefill = async (job) => {
    setMessage(
      "Opening visible browser... Navigate to the application form, then confirm below."
    );
    try {
      const result = await apiRequest(`/api/jobs/${job.id}/prefill/start`, {
        method: "POST",
      });
      setPrefillSession(result);
    } catch (error) {
      setMessage(error.message);
    }
  };

  const handleRefreshTabs = async () => {
    if (!prefillSession) return;
    try {
      const res = await apiRequest(
        `/api/prefill/${encodeURIComponent(prefillSession.session_id)}/tabs`
      );
      setPrefillSession((prev) => (prev ? { ...prev, tabs: res.tabs || [] } : null));
    } catch (error) {
      setMessage(error.message);
    }
  };

  const handleFillTab = async (tabIndex) => {
    if (!prefillSession) return;
    try {
      const res = await apiRequest(
        `/api/prefill/${encodeURIComponent(prefillSession.session_id)}/fill`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ tab_index: tabIndex }),
        }
      );
      setPrefillSession(null);
      setMessage(
        res.message || "Form prefilled. Review in browser and submit manually if ready."
      );
      setPrefillAudit(res.prefill_report || null);
      await refreshJobsAndSummary();
    } catch (error) {
      setMessage(error.message);
    }
  };

  const handleCancelPrefill = async () => {
    if (!prefillSession) return;
    try {
      const res = await apiRequest(
        `/api/prefill/${encodeURIComponent(prefillSession.session_id)}/cancel`,
        { method: "POST" }
      );
      setPrefillSession(null);
      setMessage(res.message);
    } catch (error) {
      setMessage(error.message);
    }
  };

  const handleQuickSkip = async (job) => {
    try {
      await apiRequest(`/api/jobs/${job.id}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: "SKIPPED", submission_confirmed: false }),
      });
      setMessage(`Skipped ${job.job_title}.`);
      await refreshJobsAndSummary();
    } catch (error) {
      setMessage(error.message);
    }
  };

  const handleMarkApplied = async (job) => {
    const confirmed = window.confirm(
      "Have you personally reviewed and submitted this application? Click OK only if it was submitted."
    );
    if (!confirmed) {
      setMessage(
        "Status unchanged. Confirm only after personally submitting the application."
      );
      return;
    }
    try {
      await apiRequest(`/api/jobs/${job.id}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: "APPLIED", submission_confirmed: true }),
      });
      setMessage(`Marked ${job.job_title} as APPLIED.`);
      await refreshJobsAndSummary();
    } catch (error) {
      setMessage(error.message);
    }
  };

  const internRe = /\b(intern|internship|internships|trainee|apprentice|apprenticeship|co-op)\b/i;

  const internshipCount = useMemo(
    () => jobs.filter((job) => internRe.test(job.job_title || "")).length,
    [jobs]
  );

  const visibleJobs = useMemo(() => {
    const normalizedSearch = searchTerm.trim().toLowerCase();
    const filtered = jobs
      .filter((job) => (!statusFilter ? true : job.status === statusFilter))
      .filter((job) => {
        if (jobTypeFilter === "internship") return internRe.test(job.job_title || "");
        if (jobTypeFilter === "full_time") return !internRe.test(job.job_title || "");
        return true;
      })
      .filter((job) => {
        if (!normalizedSearch) return true;
        const hay = `${job.job_title} ${job.company_name} ${job.location || ""}`.toLowerCase();
        return hay.includes(normalizedSearch);
      });

    if (statusFilter === "QUEUED" || sortBy === "score") {
      filtered.sort((a, b) => (b.fit_score ?? -1) - (a.fit_score ?? -1));
    } else if (sortBy === "newest") {
      filtered.sort((a, b) => b.id - a.id);
    }
    return filtered;
  }, [jobs, statusFilter, jobTypeFilter, searchTerm, sortBy]);

  const selectedJob = useMemo(() => {
    if (visibleJobs.length === 0) return null;
    return visibleJobs.find((j) => j.id === selectedJobId) || visibleJobs[0];
  }, [visibleJobs, selectedJobId]);

  const exportSuffix = statusFilter
    ? `?status=${encodeURIComponent(statusFilter)}`
    : "";

  const sidebarItems = Object.entries(ROUTE_META);

  return (
    <div className="flex min-h-screen">
      {/* Persistent Left Sidebar (Desktop) + Slide-over (Mobile) */}
      <aside
        className={`theme-surface fixed inset-y-0 left-0 z-50 flex w-64 shrink-0 flex-col border-r transition-transform lg:static lg:translate-x-0 ${
          mobileNavOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex items-center justify-between border-b border-inherit px-4 py-4">
          <div className="flex items-center gap-2.5">
            <div className="theme-hero flex h-9 w-9 items-center justify-center rounded-xl font-mono text-xs font-bold text-white shadow">
              JC
            </div>
            <div>
              <h1 className="text-sm font-bold tracking-tight">AI Job Copilot</h1>
              <p className="theme-muted text-xs">India · Local-First HITL</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            className="theme-surface-2 rounded-md border px-2 py-1 text-xs lg:hidden"
          >
            ✕
          </button>
        </div>

        <nav
          aria-label="Primary navigation"
          className="flex-1 space-y-1 overflow-y-auto px-3 py-4"
        >
          {sidebarItems.map(([key, meta]) => (
            <a
              key={key}
              href={meta.path}
              onClick={(e) => {
                e.preventDefault();
                navigate(key);
              }}
              className={`flex items-center justify-between rounded-xl px-3.5 py-2.5 text-sm font-medium transition ${
                page === key
                  ? "theme-accent-btn shadow-sm"
                  : "theme-muted hover:opacity-90"
              }`}
            >
              <span>{meta.label}</span>
              {key === "jobs" && (summary.by_status?.QUEUED ?? 0) > 0 && (
                <span className="rounded-full bg-white/20 px-2 py-0.5 font-mono text-xs font-bold">
                  {summary.by_status.QUEUED}
                </span>
              )}
            </a>
          ))}
        </nav>

        {/* Bottom Sidebar Status Footer */}
        <div className="space-y-2 border-t border-inherit px-4 py-3.5 text-xs">
          <div className="flex items-center justify-between">
            <span className="theme-muted">Local Ollama</span>
            <span
              id="ollama-status-pill"
              className="inline-flex items-center gap-1.5 font-semibold"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  ollamaStatus.online ? "animate-pulse bg-emerald-500" : "bg-rose-500"
                }`}
              />
              {ollamaStatus.online ? "Connected" : "Offline"}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="theme-muted">Local API Server</span>
            <span
              id="api-status-pill"
              className="inline-flex items-center gap-1.5 font-semibold"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  apiOnline ? "animate-pulse bg-emerald-500" : "bg-rose-500"
                }`}
              />
              {apiOnline ? "Connected" : "Offline"}
            </span>
          </div>
        </div>
      </aside>

      {/* Main Content Shell */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Header Bar */}
        <header className="theme-header sticky top-0 z-30 border-b">
          <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
            <div className="flex items-center gap-3">
              <button
                type="button"
                aria-label="Open menu"
                onClick={() => setMobileNavOpen(true)}
                className="theme-surface-2 rounded-lg border px-2.5 py-1.5 text-xs font-semibold lg:hidden"
              >
                ☰
              </button>
              <h2 className="text-base font-bold tracking-tight sm:text-lg">
                {ROUTE_META[page]?.title || "Dashboard"}
              </h2>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                id="theme-selector"
                aria-label="Choose color theme"
                value={theme}
                onChange={(e) => setTheme(e.target.value)}
                className="theme-input rounded-lg border px-2.5 py-1.5 text-xs font-medium"
              >
                {THEMES.map((t) => (
                  <option key={t.id} value={t.id}>
                    Theme: {t.label}
                  </option>
                ))}
              </select>

              <button
                id="fetch-sources-btn"
                type="button"
                disabled={fetching}
                onClick={runFetchSources}
                className="theme-accent-btn rounded-lg px-3.5 py-1.5 text-xs font-semibold shadow-sm disabled:opacity-50"
              >
                {fetching ? "Fetching..." : "Fetch & Score New Jobs"}
              </button>

              <button
                type="button"
                onClick={() => setAddModalOpen(true)}
                className="theme-surface-2 rounded-lg border px-3 py-1.5 text-xs font-semibold transition hover:opacity-85"
              >
                + Add Job
              </button>
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-7 sm:px-6 sm:py-8">
          <p
            id="message"
            role="status"
            aria-live="polite"
            className={`theme-surface animate-fade-up mb-4 rounded-xl border px-4 py-2.5 text-xs font-medium ${
              message ? "" : "hidden"
            }`}
          >
            {message}
          </p>

          {page === "dashboard" && (
            <DashboardPage
              summary={summary}
              jobs={jobs}
              lastFetchActivity={lastFetchActivity}
              profileExists={profileExists}
              onNavigate={navigate}
              onSelectJob={setSelectedJobId}
              onFetchJobs={runFetchSources}
              fetching={fetching}
            />
          )}

          {page === "jobs" && (
            <section id="page-jobs" className="space-y-5">
              <PrefillModal
                session={prefillSession}
                onRefreshTabs={handleRefreshTabs}
                onFillTab={handleFillTab}
                onCancel={handleCancelPrefill}
              />

              {prefillAudit && (
                <section
                  id="prefill-audit"
                  aria-label="Last prefill summary"
                  className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-4 text-xs"
                >
                  <strong className="block text-emerald-600">Prefill Field Summary</strong>
                  <p className="mt-1">
                    Filled ({prefillAudit.filled_fields.length}):{" "}
                    {prefillAudit.filled_fields.join(", ") || "none"}
                  </p>
                  <p>
                    Skipped / Unmatched ({prefillAudit.skipped_fields.length}):{" "}
                    {prefillAudit.skipped_fields.join(", ") || "none"}
                  </p>
                  {prefillAudit.details?.length > 0 && (
                    <p className="theme-muted mt-1">
                      Notes: {prefillAudit.details.join(" | ")}
                    </p>
                  )}
                </section>
              )}

              <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
                <div className="space-y-4 lg:col-span-5">
                  <div className="theme-surface rounded-2xl border p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        id="job-search"
                        type="search"
                        aria-label="Search jobs"
                        value={searchTerm}
                        onChange={(e) => setSearchTerm(e.target.value)}
                        placeholder="Search title, company, or city..."
                        className="theme-input min-w-[160px] flex-1 rounded-lg border px-3 py-1.5 text-xs"
                      />
                      <select
                        id="job-type-filter"
                        aria-label="Opportunity type"
                        value={jobTypeFilter}
                        onChange={(e) => setJobTypeFilter(e.target.value)}
                        className="theme-input rounded-lg border px-2.5 py-1.5 text-xs"
                      >
                        <option value="all">All Roles ({jobs.length})</option>
                        <option value="full_time">
                          Full-time ({jobs.length - internshipCount})
                        </option>
                        <option value="internship">Internships ({internshipCount})</option>
                      </select>
                      <select
                        aria-label="Sort jobs"
                        value={sortBy}
                        onChange={(e) => setSortBy(e.target.value)}
                        className="theme-input rounded-lg border px-2.5 py-1.5 text-xs"
                      >
                        <option value="score">Highest Fit Score</option>
                        <option value="newest">Newest</option>
                      </select>
                    </div>

                    <div
                      className="mt-3 flex flex-wrap gap-1.5"
                      role="tablist"
                      aria-label="Status quick tabs"
                    >
                      {QUICK_TABS.map((tab) => (
                        <button
                          key={tab.label}
                          type="button"
                          role="tab"
                          aria-selected={statusFilter === tab.value}
                          onClick={() => setStatusFilter(tab.value)}
                          className={`rounded-md border px-2.5 py-1 text-xs font-medium transition ${
                            statusFilter === tab.value
                              ? "theme-accent-btn border-transparent"
                              : "theme-surface-2 hover:opacity-80"
                          }`}
                        >
                          {tab.label}
                        </button>
                      ))}
                    </div>

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-inherit pt-3 text-xs">
                      <div className="flex items-center gap-1.5">
                        <label htmlFor="status-filter" className="theme-muted">
                          Filter jobs by status
                        </label>
                        <select
                          id="status-filter"
                          value={statusFilter}
                          onChange={(e) => setStatusFilter(e.target.value)}
                          className="theme-input rounded-md border px-2 py-1 text-xs"
                        >
                          <option value="">All statuses</option>
                          <option value="DISCOVERED">Discovered</option>
                          <option value="SCORED">Scored</option>
                          <option value="QUEUED">Queued</option>
                          <option value="REJECTED">Rejected</option>
                          <option value="FILLED">Filled</option>
                          <option value="APPLIED">Applied</option>
                          <option value="FAILED">Failed</option>
                          <option value="SKIPPED">Skipped</option>
                        </select>
                      </div>

                      <div className="flex items-center gap-2">
                        <a
                          id="export-csv"
                          href={`/api/jobs/export.csv${exportSuffix}`}
                          className="font-medium underline-offset-2 hover:underline"
                        >
                          CSV
                        </a>
                        <a
                          id="export-json"
                          href={`/api/jobs/export.json${exportSuffix}`}
                          className="font-medium underline-offset-2 hover:underline"
                        >
                          JSON
                        </a>
                      </div>
                    </div>

                    <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-inherit pt-3">
                      <button
                        id="score-discovered-btn"
                        type="button"
                        disabled={batchBusy}
                        onClick={handleScoreDiscovered}
                        className="theme-surface-2 rounded-md border px-2.5 py-1 text-xs font-medium hover:opacity-80 disabled:opacity-50"
                      >
                        Score Discovered
                      </button>
                      <button
                        id="retry-failed-btn"
                        type="button"
                        disabled={batchBusy}
                        onClick={handleRetryFailed}
                        className="theme-surface-2 rounded-md border px-2.5 py-1 text-xs font-medium hover:opacity-80 disabled:opacity-50"
                      >
                        Retry Failed
                      </button>
                      <select
                        id="poll-interval"
                        aria-label="Auto-poll interval"
                        value={pollMs}
                        onChange={(e) => setPollMs(Number(e.target.value))}
                        className="theme-input rounded-md border px-2 py-1 text-xs"
                      >
                        <option value={0}>Auto-poll: Off</option>
                        <option value={900000}>Every 15 min</option>
                        <option value={1800000}>Every 30 min</option>
                        <option value={3600000}>Every 60 min</option>
                      </select>
                    </div>

                    <p id="fetch-summary" className="theme-muted mt-2 text-xs">
                      {fetchSummary}
                    </p>
                  </div>

                  <div id="jobs" aria-label="Saved jobs" className="space-y-3">
                    {fetching ? (
                      <div className="space-y-2.5">
                        {[1, 2, 3].map((n) => (
                          <div
                            key={n}
                            className="animate-shimmer h-24 rounded-xl border border-inherit"
                          />
                        ))}
                      </div>
                    ) : visibleJobs.length === 0 ? (
                      <div className="theme-surface animate-fade-up flex flex-col items-center rounded-2xl border border-dashed p-8 text-center">
                        <img
                          src={emptyImg}
                          alt="No jobs found"
                          className="mb-3 h-28 w-28 rounded-xl object-cover shadow"
                        />
                        <p className="text-sm font-semibold">
                          No jobs match this view yet.
                        </p>
                        <p className="theme-muted mt-1 text-xs">
                          Try clearing your search filter, or click{" "}
                          <strong>Fetch &amp; Score New Jobs</strong> above.
                        </p>
                      </div>
                    ) : (
                      visibleJobs.map((job) => (
                        <JobCard
                          key={job.id}
                          job={job}
                          selected={selectedJob?.id === job.id}
                          onSelect={setSelectedJobId}
                        />
                      ))
                    )}
                  </div>
                </div>

                <div className="lg:col-span-7">
                  <JobInspector
                    job={selectedJob}
                    onSaveStatus={handleSaveStatus}
                    onScore={handleScoreOne}
                    onStartPrefill={handleStartPrefill}
                    onQuickSkip={handleQuickSkip}
                    onMarkApplied={handleMarkApplied}
                  />
                </div>
              </div>
            </section>
          )}

          {page === "applications" && (
            <ApplicationsPage
              jobs={jobs}
              onMarkApplied={handleMarkApplied}
              onInspectJob={(id) => {
                setSelectedJobId(id);
                navigate("jobs");
              }}
            />
          )}

          {page === "sources" && (
            <SourcesPage
              sources={sources}
              setSources={setSources}
              onSaveAndFetch={async () => {
                await apiRequest("/api/sources", {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify(sources),
                });
                navigate("jobs");
                await runFetchSources();
              }}
            />
          )}

          {page === "profile" && (
            <PreferencesPage
              profileData={profileData}
              ollamaStatus={ollamaStatus}
              onMessage={setMessage}
              onSettingsSaved={refreshStatusPills}
              onSaved={async (savedProfile, andFetch) => {
                setProfileExists(true);
                setProfileData(savedProfile);
                if (andFetch) {
                  setMessage("India preferences saved. Fetching & scoring jobs...");
                  navigate("jobs");
                  await runFetchSources();
                } else {
                  setMessage("India job preferences saved to profile.json.");
                }
              }}
            />
          )}

          {page === "extension" && (
            <ExtensionPage
              profileExists={profileExists}
              profileData={profileData}
              onProfileSaved={(savedProfile) => {
                setProfileExists(true);
                setProfileData(savedProfile);
              }}
              onNavigatePreferences={() => navigate("profile")}
              onMessage={setMessage}
            />
          )}

          {page === "settings" && (
            <SettingsPage
              ollamaStatus={ollamaStatus}
              theme={theme}
              themes={THEMES}
              onChangeTheme={setTheme}
              onSettingsSaved={refreshStatusPills}
              onMessage={setMessage}
            />
          )}
        </main>
      </div>

      <AddJobModal
        open={addModalOpen}
        onClose={() => setAddModalOpen(false)}
        onSubmit={handleManualAdd}
        busy={batchBusy}
      />
    </div>
  );
}
