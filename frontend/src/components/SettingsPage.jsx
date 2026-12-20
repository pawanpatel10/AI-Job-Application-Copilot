import React, { useEffect, useState } from "react";
import { apiRequest } from "../api.js";

export default function SettingsPage({
  ollamaStatus,
  theme,
  themes,
  onChangeTheme,
  onSettingsSaved,
  onMessage,
}) {
  const [model, setModel] = useState(ollamaStatus?.model || "qwen3");
  const [minScore, setMinScore] = useState(ollamaStatus?.minimum_fit_score ?? 75);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (ollamaStatus?.model) setModel(ollamaStatus.model);
    if (ollamaStatus?.minimum_fit_score !== undefined) {
      setMinScore(ollamaStatus.minimum_fit_score);
    }
  }, [ollamaStatus]);

  const handleSave = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await apiRequest("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ollama_model: model.trim(),
          minimum_fit_score: Number(minScore),
        }),
      });
      onMessage(
        `Settings saved: model '${res.ollama_model}', minimum fit score ${res.minimum_fit_score}/100.`
      );
      await onSettingsSaved();
    } catch (error) {
      onMessage(error.message);
    } finally {
      setBusy(false);
    }
  };

  const inputClass = "theme-input w-full rounded-lg border px-3 py-2 text-sm";

  return (
    <section id="page-settings" className="animate-fade-up space-y-6">
      <div className="theme-surface rounded-2xl border p-6">
        <h2 className="text-2xl font-bold">Local AI &amp; Database Settings</h2>
        <p className="theme-muted mt-1 text-sm">
          Scoring is strictly locked to local loopback Ollama endpoints; candidate data
          never leaves your machine.
        </p>

        <form onSubmit={handleSave} className="mt-6 grid grid-cols-1 gap-5 md:grid-cols-2">
          <label className="grid gap-1 text-sm font-medium">
            Local Ollama URL (Enforced Loopback)
            <input
              readOnly
              value={ollamaStatus?.base_url || "http://127.0.0.1:11434/v1"}
              className={`${inputClass} font-mono opacity-80`}
            />
          </label>

          <label className="grid gap-1 text-sm font-medium">
            Ollama Status
            <input
              readOnly
              value={
                ollamaStatus?.online
                  ? `Connected (${(ollamaStatus.available_models || []).length} models detected)`
                  : "Offline (start Ollama locally)"
              }
              className={`${inputClass} opacity-80`}
            />
          </label>

          <label className="grid gap-1 text-sm font-medium">
            Local Ollama Model
            <input
              id="settings-ollama-model"
              required
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder="qwen3"
              className={inputClass}
            />
          </label>

          <label className="grid gap-1 text-sm font-medium">
            Minimum Fit Score for Queuing (0–100)
            <input
              id="settings-min-score"
              type="number"
              min="0"
              max="100"
              required
              value={minScore}
              onChange={(e) => setMinScore(e.target.value)}
              className={inputClass}
            />
          </label>

          <div className="md:col-span-2">
            <button
              id="save-ai-settings-btn"
              type="submit"
              disabled={busy}
              className="theme-accent-btn rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
            >
              {busy ? "Saving..." : "Save AI Settings"}
            </button>
          </div>
        </form>
      </div>

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <div className="theme-surface rounded-2xl border p-6">
          <h3 className="text-lg font-bold">SQLite Database Status</h3>
          <dl className="mt-3 space-y-2 text-sm">
            <div className="flex justify-between gap-2">
              <dt className="theme-muted">Database Path</dt>
              <dd className="font-mono text-xs">{ollamaStatus?.database_path || "jobs.sqlite3"}</dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="theme-muted">Total Stored Jobs</dt>
              <dd className="font-mono font-bold">{ollamaStatus?.total_jobs ?? "-"}</dd>
            </div>
          </dl>
        </div>

        <div className="theme-surface rounded-2xl border p-6">
          <h3 className="text-lg font-bold">Appearance &amp; Theme</h3>
          <p className="theme-muted mt-1 text-xs">
            Choose your preferred dashboard color theme.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {themes.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => onChangeTheme(t.id)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                  theme === t.id
                    ? "theme-accent-btn border-transparent"
                    : "theme-surface-2 hover:opacity-80"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
