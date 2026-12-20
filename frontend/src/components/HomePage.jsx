import React from "react";
import heroImg from "../assets/hero-copilot.jpg";

export default function HomePage({
  summary,
  profileExists,
  ollamaOnline,
  onNavigate,
  onFetchJobs,
  fetching,
}) {
  return (
    <section id="page-home" className="animate-fade-up space-y-8">
      {/* Full Hero Section */}
      <div className="theme-hero relative overflow-hidden rounded-3xl p-8 text-white shadow-2xl sm:p-12">
        <div className="grid grid-cols-1 items-center gap-8 lg:grid-cols-12">
          <div className="space-y-5 lg:col-span-7">
            <span className="inline-flex items-center gap-2 rounded-full border border-white/20 bg-white/10 px-3.5 py-1 text-xs font-semibold tracking-wide backdrop-blur-md">
              <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-400" />
              India Edition · 100% Local-First · Human-in-the-Loop
            </span>

            <h2 className="text-3xl font-extrabold tracking-tight sm:text-4xl lg:text-5xl">
              Your Private AI Copilot for India Tech Job Applications
            </h2>

            <p className="max-w-2xl text-sm leading-relaxed text-white/85 sm:text-base">
              Discover real openings from top product companies, score every role locally
              with Ollama against your resume and CTC preferences, and prefill forms in
              Chrome/Edge—without ever sending your personal data to remote AI APIs or
              auto-submitting blindly.
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <button
                type="button"
                onClick={() => onNavigate("jobs")}
                className="rounded-xl bg-white px-5 py-3 text-sm font-bold text-slate-900 shadow-lg transition hover:-translate-y-0.5 hover:bg-slate-100"
              >
                Open Job Queue →
              </button>
              <button
                type="button"
                onClick={() => onNavigate("preferences")}
                className="rounded-xl border border-white/30 bg-white/10 px-5 py-3 text-sm font-semibold text-white backdrop-blur transition hover:bg-white/20"
              >
                {profileExists ? "Edit India Preferences" : "Set India Preferences"}
              </button>
              <button
                type="button"
                onClick={() => onNavigate("extension")}
                className="rounded-xl border border-white/30 bg-white/10 px-5 py-3 text-sm font-semibold text-white backdrop-blur transition hover:bg-white/20"
              >
                Get Browser Extension
              </button>
            </div>
          </div>

          <div className="lg:col-span-5">
            <div className="overflow-hidden rounded-2xl border border-white/20 bg-white/10 p-2 shadow-2xl backdrop-blur-md transition duration-300 hover:scale-[1.02]">
              <img
                src={heroImg}
                alt="AI Job Application Copilot dashboard artwork"
                className="h-64 w-full rounded-xl object-cover sm:h-72"
              />
            </div>
          </div>
        </div>
      </div>

      {/* Live Pipeline Metrics */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {[
          { label: "Total Jobs Tracked", value: summary.total ?? 0, sub: "In local SQLite" },
          { label: "Queued (High Fit)", value: summary.by_status?.QUEUED ?? 0, sub: "Ready to prefill" },
          { label: "Filled Forms", value: summary.by_status?.FILLED ?? 0, sub: "Awaiting manual Submit" },
          { label: "Applied", value: summary.by_status?.APPLIED ?? 0, sub: "Confirmed by you" },
        ].map((stat) => (
          <div key={stat.label} className="theme-surface rounded-2xl border p-5">
            <p className="theme-muted text-xs font-medium">{stat.label}</p>
            <p className="mt-1 font-mono text-3xl font-bold">{stat.value}</p>
            <p className="theme-muted mt-1 text-[11px]">{stat.sub}</p>
          </div>
        ))}
      </div>

      {/* 3-Step Architecture & Quick Start */}
      <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
        <div className="theme-surface rounded-2xl border p-6">
          <span className="theme-accent-soft inline-block rounded-lg border px-2.5 py-1 font-mono text-xs font-bold">
            01 · PROFILE &amp; RESUME
          </span>
          <h3 className="mt-3 text-base font-bold">Local Resume &amp; India CTC</h3>
          <p className="theme-muted mt-1.5 text-sm">
            Upload your PDF resume locally, set preferred Indian cities (Bengaluru,
            Hyderabad, Pune, Delhi NCR), notice period, and minimum LPA.
          </p>
          <p className="mt-3 text-xs font-semibold">
            Status:{" "}
            <span className={profileExists ? "text-emerald-500" : "text-amber-500"}>
              {profileExists ? "Configured" : "Needs setup"}
            </span>
          </p>
        </div>

        <div className="theme-surface rounded-2xl border p-6">
          <span className="theme-accent-soft inline-block rounded-lg border px-2.5 py-1 font-mono text-xs font-bold">
            02 · LOCAL OLLAMA SCORING
          </span>
          <h3 className="mt-3 text-base font-bold">Grounded Fit Evaluation</h3>
          <p className="theme-muted mt-1.5 text-sm">
            Fetches from Greenhouse, Lever, Ashby, Remotive, Arbeitnow, and Adzuna India,
            then scores fit strictly on your listed skills via local Ollama.
          </p>
          <p className="mt-3 text-xs font-semibold">
            Ollama:{" "}
            <span className={ollamaOnline ? "text-emerald-500" : "text-rose-500"}>
              {ollamaOnline ? "Connected" : "Offline (start locally to score)"}
            </span>
          </p>
        </div>

        <div className="theme-surface rounded-2xl border p-6">
          <span className="theme-accent-soft inline-block rounded-lg border px-2.5 py-1 font-mono text-xs font-bold">
            03 · EXTENSION &amp; HITL PREFILL
          </span>
          <h3 className="mt-3 text-base font-bold">Safe Form Prefill &amp; Learning</h3>
          <p className="theme-muted mt-1.5 text-sm">
            Use the Chrome/Edge extension to prefill forms (including iframes &amp; Shadow
            DOM), learn new Q&amp;A answers, and submit manually yourself.
          </p>
          <button
            type="button"
            disabled={fetching}
            onClick={() => {
              onNavigate("jobs");
              onFetchJobs();
            }}
            className="theme-accent-btn mt-4 rounded-lg px-3.5 py-1.5 text-xs font-semibold"
          >
            {fetching ? "Fetching..." : "Fetch & Score Jobs Now"}
          </button>
        </div>
      </div>
    </section>
  );
}
