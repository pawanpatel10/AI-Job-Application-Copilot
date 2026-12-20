const DEFAULT_BASE_URL = "http://127.0.0.1:8765";

async function getBaseUrl() {
  const stored = await chrome.storage.local.get(["backendBaseUrl"]);
  return stored.backendBaseUrl || DEFAULT_BASE_URL;
}

async function handleApiRequest(msg) {
  const baseUrl = await getBaseUrl();
  const method = msg.method || "GET";
  const options = {
    method,
    headers: { "Content-Type": "application/json" },
  };
  if (msg.body !== undefined && method !== "GET") {
    options.body = JSON.stringify(msg.body);
  }
  const response = await fetch(`${baseUrl}${msg.path}`, options);
  const data = await response.json().catch(() => ({}));
  return { ok: response.ok, status: response.status, data };
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message !== "object") return false;

  if (message.type === "API_REQUEST") {
    handleApiRequest(message)
      .then((res) => sendResponse(res))
      .catch((err) =>
        sendResponse({ ok: false, status: 0, data: { error: err.message } })
      );
    return true;
  }

  if (message.type === "SET_LAST_AUDIT") {
    const key = `audit_${message.tabId}`;
    chrome.storage.local
      .set({ [key]: message.audit })
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (message.type === "GET_LAST_AUDIT") {
    const key = `audit_${message.tabId}`;
    chrome.storage.local
      .get([key])
      .then((res) => sendResponse({ ok: true, audit: res[key] || null }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  return false;
});
