import React, { useState } from "react";

export default function PrefillModal({
  session,
  onRefreshTabs,
  onFillTab,
  onCancel,
}) {
  const [selectedTab, setSelectedTab] = useState("0");
  const [busy, setBusy] = useState(false);

  if (!session) return null;

  const run = async (fn) => {
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  };

  return (
    <section
      id="prefill-modal"
      aria-label="Confirm browser prefill"
      className="theme-surface animate-modal-pop my-4 rounded-2xl border-2 border-blue-500 p-5"
    >
      <h2 className="text-base font-bold">
        Confirm Application Form Before Filling
      </h2>
      <p className="theme-muted mt-1 text-sm">
        Navigate to the employer&apos;s application form in the visible browser window
        and complete any CAPTCHA or security checks yourself. Then select the form
        tab and click <strong>Fill Selected Tab</strong>.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <select
          id="prefill-tabs-select"
          aria-label="Open browser tabs"
          value={selectedTab}
          onChange={(e) => setSelectedTab(e.target.value)}
          className="theme-input min-w-[280px] rounded-lg border px-3 py-1.5 text-sm"
        >
          {(session.tabs || []).map((tab) => (
            <option key={tab.index} value={String(tab.index)}>
              {tab.index + 1}: {tab.title || tab.url} ({tab.url})
            </option>
          ))}
        </select>
        <button
          id="prefill-refresh-tabs-btn"
          type="button"
          disabled={busy}
          onClick={() => run(onRefreshTabs)}
          className="theme-surface-2 rounded-lg border px-3 py-1.5 text-sm font-medium hover:opacity-80"
        >
          Refresh Tabs
        </button>
        <button
          id="prefill-confirm-fill-btn"
          type="button"
          disabled={busy}
          onClick={() => run(() => onFillTab(Number(selectedTab || "0")))}
          className="rounded-lg bg-blue-700 px-3.5 py-1.5 text-sm font-semibold text-white hover:bg-blue-800"
        >
          Fill Selected Tab
        </button>
        <button
          id="prefill-cancel-btn"
          type="button"
          disabled={busy}
          onClick={() => run(onCancel)}
          className="theme-surface-2 rounded-lg border px-3 py-1.5 text-sm font-medium hover:opacity-80"
        >
          Cancel &amp; Close Browser
        </button>
      </div>
    </section>
  );
}
