const healthPill = document.getElementById("health-pill");
const resumeInfo = document.getElementById("resume-info");
const jobTitleEl = document.getElementById("job-title");
const jobMetaEl = document.getElementById("job-meta");
const jobSkillsEl = document.getElementById("job-skills");
const prefillBtn = document.getElementById("prefill-btn");
const learnBtn = document.getElementById("learn-btn");
const markFilledBtn = document.getElementById("mark-filled-btn");
const markAppliedBtn = document.getElementById("mark-applied-btn");
const saveTabBtn = document.getElementById("save-tab-btn");
const statusMsg = document.getElementById("status-msg");
const learnBox = document.getElementById("learn-box");
const learnList = document.getElementById("learn-list");
const saveLearnedBtn = document.getElementById("save-learned-btn");
const cancelLearnedBtn = document.getElementById("cancel-learned-btn");
const auditBox = document.getElementById("audit-box");
const auditFilled = document.getElementById("audit-filled");
const auditSkipped = document.getElementById("audit-skipped");
const auditSensitive = document.getElementById("audit-sensitive");

let activeTab = null;
let profileState = null;
let trackedJob = null;
let pendingConfirmAction = null;

function bgRequest(payload) {
  return chrome.runtime.sendMessage(payload);
}

function renderAudit(audit) {
  if (!audit) {
    auditBox.hidden = true;
    return;
  }
  auditBox.hidden = false;
  auditFilled.textContent = `Filled (${audit.filled.length}): ${audit.filled.join(", ") || "none"}`;
  auditSkipped.textContent = `Skipped (${audit.skipped.length}): ${audit.skipped.join(", ") || "none"}`;
  auditSensitive.textContent = `Sensitive (${audit.sensitive.length}): ${audit.sensitive.join(", ") || "none"}`;
}

async function refreshTabLookup() {
  if (!activeTab?.url) return;
  const lookupRes = await bgRequest({
    type: "API_REQUEST",
    method: "GET",
    path: `/api/jobs/lookup?url=${encodeURIComponent(activeTab.url)}`,
  });
  if (lookupRes.ok && lookupRes.data.found) {
    trackedJob = lookupRes.data.job;
    jobTitleEl.textContent = trackedJob.job_title;
    jobMetaEl.textContent = `${trackedJob.company_name} · ${trackedJob.status}${
      trackedJob.fit_score !== null ? ` · Fit ${trackedJob.fit_score}/100` : ""
    }`;
    const matching = (trackedJob.matching_skills || []).join(", ");
    const missing = (trackedJob.missing_skills || []).join(", ");
    jobSkillsEl.textContent = [
      matching ? `Matching: ${matching}` : "",
      missing ? `Missing: ${missing}` : "",
    ]
      .filter(Boolean)
      .join(" | ");
    saveTabBtn.hidden = true;
    markFilledBtn.disabled = false;
    markAppliedBtn.disabled = false;
  } else {
    trackedJob = null;
    jobTitleEl.textContent = activeTab.title || "Current Browser Tab";
    jobMetaEl.textContent = "Not yet tracked in local database.";
    jobSkillsEl.textContent = "";
    saveTabBtn.hidden = false;
    markFilledBtn.disabled = true;
    markAppliedBtn.disabled = false;
  }
}

async function init() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  activeTab = tab || null;

  const health = await bgRequest({
    type: "API_REQUEST",
    method: "GET",
    path: "/api/health",
  });
  if (health.ok) {
    healthPill.textContent = "Connected";
    healthPill.className = "pill ok";
  } else {
    healthPill.textContent = "Offline";
    healthPill.className = "pill err";
    statusMsg.textContent = "Start local server at http://127.0.0.1:8765/ first.";
    return;
  }

  const profRes = await bgRequest({
    type: "API_REQUEST",
    method: "GET",
    path: "/api/profile",
  });
  if (profRes.ok && profRes.data.exists) {
    profileState = profRes.data.profile;
    prefillBtn.disabled = false;
    learnBtn.disabled = false;
    resumeInfo.textContent = profRes.data.resume_available
      ? `Resume ready: ${profRes.data.resume_filename}`
      : "No resume PDF configured in profile.json";
  } else {
    resumeInfo.textContent = "Configure profile.json on the dashboard first.";
  }

  await refreshTabLookup();

  if (activeTab?.id) {
    const prev = await bgRequest({ type: "GET_LAST_AUDIT", tabId: activeTab.id });
    if (prev?.ok && prev.audit) {
      renderAudit(prev.audit);
    }
  }
}

prefillBtn.addEventListener("click", async () => {
  if (!activeTab?.id || !profileState) return;
  if (pendingConfirmAction !== "prefill") {
    pendingConfirmAction = "prefill";
    prefillBtn.textContent = "Confirm Prefill";
    statusMsg.textContent =
      "Click 'Confirm Prefill' again to fill supported fields. Review carefully before submitting.";
    return;
  }

  pendingConfirmAction = null;
  prefillBtn.textContent = "Prefill Current Form";
  statusMsg.textContent = "Prefilling visible form fields...";
  try {
    const res = await chrome.tabs.sendMessage(activeTab.id, {
      type: "PREFILL_FORM",
      profile: profileState,
      coverNote: trackedJob?.tailored_cover_note || "",
    });
    if (!res?.ok) {
      statusMsg.textContent = res?.error || "Could not prefill this page.";
      return;
    }
    renderAudit(res.audit);
    await bgRequest({ type: "SET_LAST_AUDIT", tabId: activeTab.id, audit: res.audit });
    statusMsg.textContent = `Prefilled ${res.audit.filled.length} field(s). Review carefully before submitting.`;
  } catch (error) {
    const msg = String(error?.message || error);
    statusMsg.textContent = msg.includes("Receiving end does not exist")
      ? "Refresh this browser tab once so the extension attaches, then click Prefill again."
      : `Prefill error: ${msg}`;
  }
});

let learnedCandidates = [];

function renderLearnBox(candidates) {
  learnedCandidates = candidates;
  learnList.replaceChildren();
  if (!candidates.length) {
    learnBox.hidden = true;
    statusMsg.textContent = "No new or updated answers found on this form.";
    return;
  }
  learnBox.hidden = false;
  candidates.forEach((item, index) => {
    const row = document.createElement("label");
    row.style.cssText = "display:flex; gap:6px; align-items:flex-start; margin:4px 0; font-size:12px;";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.dataset.index = String(index);
    cb.checked = !item.sensitive;
    const text = document.createElement("span");
    const tag = item.is_update ? `Update ${item.field_key}` : "New Q&A";
    text.textContent = `[${tag}] ${item.question} = ${item.answer}`;
    row.append(cb, text);
    learnList.append(row);
  });
}

learnBtn.addEventListener("click", async () => {
  if (!activeTab?.id || !profileState) return;
  statusMsg.textContent = "Scanning form for new or updated answers...";
  try {
    const res = await chrome.tabs.sendMessage(activeTab.id, {
      type: "CAPTURE_FORM_ANSWERS",
      profile: profileState,
    });
    if (!res?.ok) {
      statusMsg.textContent = res?.error || "Could not scan form.";
      return;
    }
    renderLearnBox(res.candidates || []);
  } catch (error) {
    const msg = String(error?.message || error);
    statusMsg.textContent = msg.includes("Receiving end does not exist")
      ? "Refresh this browser tab once so the extension attaches, then try again."
      : `Scan error: ${msg}`;
  }
});

cancelLearnedBtn.addEventListener("click", () => {
  learnBox.hidden = true;
  learnedCandidates = [];
});

saveLearnedBtn.addEventListener("click", async () => {
  const checked = Array.from(learnList.querySelectorAll("input[type='checkbox']:checked"));
  const updates = checked
    .map((cb) => learnedCandidates[Number(cb.dataset.index)])
    .filter(Boolean)
    .map(({ field_key, question, answer }) => ({ field_key, question, answer }));

  if (!updates.length) {
    statusMsg.textContent = "Select at least one answer to save.";
    return;
  }
  const res = await bgRequest({
    type: "API_REQUEST",
    method: "POST",
    path: "/api/profile/learn",
    body: { updates },
  });
  if (res.ok) {
    profileState = res.data.profile;
    learnBox.hidden = true;
    learnedCandidates = [];
    statusMsg.textContent = `Saved ${res.data.learned_count} answer(s) to local profile.json.`;
  } else {
    statusMsg.textContent = res.data?.error || "Could not save learned answers.";
  }
});

saveTabBtn.addEventListener("click", async () => {
  if (!activeTab?.url) return;
  const res = await bgRequest({
    type: "API_REQUEST",
    method: "POST",
    path: "/api/jobs/status",
    body: {
      url: activeTab.url,
      title: activeTab.title || "Visited Job Posting",
      status: "DISCOVERED",
    },
  });
  statusMsg.textContent = res.ok ? "Saved job as DISCOVERED." : res.data?.error || "Save failed.";
  await refreshTabLookup();
});

markFilledBtn.addEventListener("click", async () => {
  if (!activeTab?.url) return;
  const res = await bgRequest({
    type: "API_REQUEST",
    method: "POST",
    path: "/api/jobs/status",
    body: {
      job_id: trackedJob?.id,
      url: activeTab.url,
      status: "FILLED",
      extension_prefilled: true,
    },
  });
  statusMsg.textContent = res.ok ? "Marked job as FILLED." : res.data?.error || "Update failed.";
  await refreshTabLookup();
});

markAppliedBtn.addEventListener("click", async () => {
  if (!activeTab?.url) return;
  if (pendingConfirmAction !== "applied") {
    pendingConfirmAction = "applied";
    markAppliedBtn.textContent = "Confirm Applied";
    statusMsg.textContent =
      "Click 'Confirm Applied' again only if you personally submitted this application.";
    return;
  }

  pendingConfirmAction = null;
  markAppliedBtn.textContent = "Mark Applied";
  const res = await bgRequest({
    type: "API_REQUEST",
    method: "POST",
    path: "/api/jobs/status",
    body: {
      job_id: trackedJob?.id,
      url: activeTab.url,
      title: activeTab.title || "Visited Job Posting",
      status: "APPLIED",
      submission_confirmed: true,
    },
  });
  statusMsg.textContent = res.ok ? "Marked job as APPLIED." : res.data?.error || "Update failed.";
  await refreshTabLookup();
});

init();
