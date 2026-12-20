import React, { useState } from "react";

const PRESETS = [
  { type: "greenhouse", company: "Stripe", token: "stripe" },
  { type: "greenhouse", company: "GitLab", token: "gitlab" },
  { type: "greenhouse", company: "MongoDB", token: "mongodb" },
  { type: "greenhouse", company: "Okta", token: "okta" },
  { type: "greenhouse", company: "Databricks", token: "databricks" },
  { type: "greenhouse", company: "Rubrik", token: "rubrik" },
  { type: "greenhouse", company: "Elastic", token: "elastic" },
  { type: "greenhouse", company: "Twilio", token: "twilio" },
  { type: "greenhouse", company: "Datadog", token: "datadog" },
  { type: "greenhouse", company: "Coinbase", token: "coinbase" },
  { type: "greenhouse", company: "Cloudflare", token: "cloudflare" },
  { type: "greenhouse", company: "Discord", token: "discord" },
  { type: "greenhouse", company: "Pinterest", token: "pinterest" },
  { type: "greenhouse", company: "Dropbox", token: "dropbox" },
  { type: "greenhouse", company: "Coursera", token: "coursera" },
  { type: "greenhouse", company: "Asana", token: "asana" },
  { type: "greenhouse", company: "Brex", token: "brex" },
  { type: "greenhouse", company: "Chime", token: "chime" },
  { type: "greenhouse", company: "Affirm", token: "affirm" },
  { type: "greenhouse", company: "Instacart", token: "instacart" },
  { type: "greenhouse", company: "Reddit", token: "reddit" },
  { type: "greenhouse", company: "Twitch", token: "twitch" },
];

function tokenKey(type) {
  if (type === "greenhouse") return "board_token";
  if (type === "ashby") return "board_name";
  return "site";
}

export default function SourcesPage({
  sources,
  setSources,
  onSaveAndFetch,
}) {
  const [platform, setPlatform] = useState("greenhouse");
  const [company, setCompany] = useState("");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);

  const entries = [
    ...(sources.greenhouse || []).map((b, i) => ({
      type: "greenhouse",
      index: i,
      company: b.company_name,
      token: b.board_token,
    })),
    ...(sources.lever || []).map((b, i) => ({
      type: "lever",
      index: i,
      company: b.company_name,
      token: b.site,
    })),
    ...(sources.ashby || []).map((b, i) => ({
      type: "ashby",
      index: i,
      company: b.company_name,
      token: b.board_name,
    })),
  ];

  const addBoard = (type, companyName, boardToken) => {
    const key = tokenKey(type);
    setSources((prev) => {
      const list = prev[type] || [];
      if (list.some((b) => b[key] === boardToken)) return prev;
      return {
        ...prev,
        [type]: [...list, { company_name: companyName, [key]: boardToken }],
      };
    });
  };

  const removeBoard = (type, index) => {
    setSources((prev) => ({
      ...prev,
      [type]: (prev[type] || []).filter((_, idx) => idx !== index),
    }));
  };

  const handleSaveAndFetch = async () => {
    setBusy(true);
    try {
      await onSaveAndFetch();
    } finally {
      setBusy(false);
    }
  };

  const inputClass =
    "theme-input w-full rounded-lg border px-3 py-2 text-sm";

  return (
    <section
      id="page-sources"
      className="theme-surface animate-fade-up rounded-2xl border p-6"
    >
      <h2 className="text-2xl font-bold">
        Configured Job Sources (Greenhouse, Lever &amp; Ashby)
      </h2>
      <p className="theme-muted mt-1 text-sm">
        Manage company job boards with official public JSON feeds and filter
        openings for India &amp; Remote-India roles.
      </p>

      <div className="mt-6 space-y-3">
        <label className="flex items-center gap-2 text-sm font-medium">
          <input
            id="india-only-toggle"
            type="checkbox"
            checked={Boolean(sources.india_only)}
            onChange={(e) =>
              setSources((prev) => ({ ...prev, india_only: e.target.checked }))
            }
            className="theme-checkbox h-4 w-4 rounded border"
          />
          Only import India &amp; Remote-India openings (recommended when filtering global boards)
        </label>
        <label className="flex items-center gap-2 text-sm font-medium">
          <input
            type="checkbox"
            checked={Boolean(sources.remotive)}
            onChange={(e) =>
              setSources((prev) => ({ ...prev, remotive: e.target.checked }))
            }
            className="theme-checkbox h-4 w-4 rounded border"
          />
          Include Remotive public remote jobs feed
        </label>
        <label className="flex items-center gap-2 text-sm font-medium">
          <input
            type="checkbox"
            checked={Boolean(sources.arbeitnow)}
            onChange={(e) =>
              setSources((prev) => ({ ...prev, arbeitnow: e.target.checked }))
            }
            className="theme-checkbox h-4 w-4 rounded border"
          />
          Include Arbeitnow public tech job board feed
        </label>
        <label className="flex items-center gap-2 pt-1 text-sm font-medium">
          Opportunity Type to Fetch:
          <select
            value={sources.job_type || "all"}
            onChange={(e) =>
              setSources((prev) => ({ ...prev, job_type: e.target.value }))
            }
            className="theme-input rounded-lg border px-2.5 py-1 text-sm"
          >
            <option value="all">All (Full-time + Internships)</option>
            <option value="full_time">Full-time Jobs Only</option>
            <option value="internship">Internships Only</option>
          </select>
        </label>
      </div>

      <div className="mt-5 flex flex-wrap gap-2.5">
        {PRESETS.map((preset) => (
          <button
            key={preset.token}
            type="button"
            onClick={() => addBoard(preset.type, preset.company, preset.token)}
            className="theme-surface-2 rounded-full border px-3 py-1 text-xs font-medium hover:opacity-80"
          >
            + {preset.company}
          </button>
        ))}
      </div>

      <div id="sources-list" className="mt-5 space-y-3">
        {entries.length === 0 ? (
          <p className="theme-muted text-sm">
            No boards configured yet. Add one below or click a preset.
          </p>
        ) : (
          entries.map((entry) => (
            <div
              key={`${entry.type}-${entry.token}`}
              className="theme-surface-2 flex items-center justify-between rounded-lg border px-3.5 py-2 text-sm"
            >
              <span className="font-medium">
                {entry.company}{" "}
                <span className="theme-muted font-normal">
                  ({entry.type}: {entry.token})
                </span>
              </span>
              <button
                type="button"
                onClick={() => removeBoard(entry.type, entry.index)}
                className="theme-surface-2 rounded-md border px-2.5 py-1 text-xs font-medium hover:border-rose-500/50 hover:bg-rose-500/10 hover:text-rose-500"
              >
                Remove
              </button>
            </div>
          ))
        )}
      </div>

      <form
        id="add-board-form"
        onSubmit={(e) => {
          e.preventDefault();
          addBoard(platform, company.trim(), token.trim());
          setCompany("");
          setToken("");
        }}
        className="mt-6 grid grid-cols-1 gap-5 md:grid-cols-2"
      >
        <label className="grid gap-1 text-sm font-medium">
          Platform
          <select
            name="platform"
            value={platform}
            onChange={(e) => setPlatform(e.target.value)}
            className={inputClass}
          >
            <option value="greenhouse">Greenhouse</option>
            <option value="lever">Lever</option>
            <option value="ashby">Ashby</option>
          </select>
        </label>

        <label className="grid gap-1 text-sm font-medium">
          Company Name
          <input
            name="company_name"
            required
            value={company}
            onChange={(e) => setCompany(e.target.value)}
            placeholder="e.g. Stripe"
            className={inputClass}
          />
        </label>

        <label className="grid gap-1 text-sm font-medium md:col-span-2">
          Board Token / Handle
          <input
            name="token"
            required
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="e.g. stripe"
            className={inputClass}
          />
        </label>

        <div className="flex flex-wrap gap-2 md:col-span-2">
          <button
            type="submit"
            className="theme-surface-2 rounded-lg border px-4 py-2 text-sm font-medium hover:opacity-80"
          >
            Add Board
          </button>
          <button
            id="save-and-fetch-sources-btn"
            type="button"
            disabled={busy}
            onClick={handleSaveAndFetch}
            className="theme-accent-btn rounded-lg px-4 py-2 text-sm font-semibold shadow-sm disabled:opacity-50"
          >
            Save Sources &amp; Fetch Now
          </button>
        </div>
      </form>
    </section>
  );
}
