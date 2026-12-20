(() => {
  const SENSITIVE_RE =
    /(salary|compensation|ctc|pay\b|wage|start\s*date|notice|legal|authorized|authorization|sponsorship|visa|consent|agree|acknowledge|gender|race|ethnicity|veteran|disability)/i;

  function collectControls(root, out = []) {
    const elements = root.querySelectorAll("input, textarea, select");
    for (const el of elements) {
      out.push(el);
    }
    const allNodes = root.querySelectorAll("*");
    for (const node of allNodes) {
      if (node.shadowRoot) {
        collectControls(node.shadowRoot, out);
      }
    }
    return out;
  }

  function isVisible(el) {
    if (el.offsetParent !== null) return true;
    const style = window.getComputedStyle(el);
    return style.display !== "none" && style.visibility !== "hidden";
  }

  function getFieldLabel(el) {
    const parts = [];
    const root = el.getRootNode();
    if (el.id && root && typeof root.querySelector === "function") {
      try {
        const lbl = root.querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (lbl && lbl.textContent) parts.push(lbl.textContent.trim());
      } catch {}
    }
    const labelledBy = el.getAttribute("aria-labelledby");
    if (labelledBy && root && typeof root.getElementById === "function") {
      const text = labelledBy
        .split(/\s+/)
        .map((id) => root.getElementById(id)?.textContent?.trim() || "")
        .filter(Boolean)
        .join(" ");
      if (text) parts.push(text);
    }
    const wrappingLabel = el.closest("label");
    if (wrappingLabel && wrappingLabel.textContent) {
      parts.push(wrappingLabel.textContent.trim());
    }
    const ariaLabel = el.getAttribute("aria-label");
    if (ariaLabel) parts.push(ariaLabel.trim());
    const placeholder = el.getAttribute("placeholder");
    if (placeholder) parts.push(placeholder.trim());
    const name = el.getAttribute("name");
    if (name) parts.push(name.trim());
    const autocomplete = el.getAttribute("autocomplete");
    if (autocomplete && autocomplete !== "off" && autocomplete !== "on") {
      parts.push(autocomplete.trim());
    }
    if (el.id) parts.push(el.id.trim());

    if (parts.length === 0) {
      const container = el.closest("fieldset, [role='group'], [role='radiogroup'], .field, .form-group");
      const legend = container?.querySelector("legend, label, [role='heading']");
      if (legend && legend.textContent) parts.push(legend.textContent.trim());
    }
    return parts.find(Boolean) || "";
  }

  function getRadioGroupLabel(el) {
    const container = el.closest("fieldset, [role='group'], [role='radiogroup']");
    if (container) {
      const aria = container.getAttribute("aria-label");
      if (aria) return aria.trim();
      const legend = container.querySelector("legend");
      if (legend && legend.textContent) return legend.textContent.trim();
    }
    return el.getAttribute("name") || "";
  }

  function getRadioOptionText(el) {
    const wrapping = el.closest("label");
    if (wrapping && wrapping.textContent) return wrapping.textContent.trim();
    if (el.id) {
      const root = el.getRootNode();
      if (root && typeof root.querySelector === "function") {
        try {
          const lbl = root.querySelector(`label[for="${CSS.escape(el.id)}"]`);
          if (lbl && lbl.textContent) return lbl.textContent.trim();
        } catch {}
      }
    }
    return el.value || "";
  }

  function setNativeValue(el, value) {
    const tag = el.tagName.toLowerCase();
    const proto =
      tag === "textarea"
        ? HTMLTextAreaElement.prototype
        : tag === "select"
        ? HTMLSelectElement.prototype
        : HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, "value");
    if (descriptor && typeof descriptor.set === "function") {
      descriptor.set.call(el, value);
    } else {
      el.value = value;
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function buildCandidatePairs(profile, coverNote) {
    const fullName = (profile.full_name || "").trim();
    const parts = fullName.split(/\s+/);
    const firstName = parts[0] || "";
    const lastName = parts.length > 1 ? parts.slice(1).join(" ") : "";
    const sa = profile.screening_answers || {};
    const sponsorship =
      sa.requires_sponsorship === true
        ? "Yes"
        : sa.requires_sponsorship === false
        ? "No"
        : "";

    const pairs = [
      { key: "Full name", aliases: ["full name", "your name", "candidate name", "name"], value: fullName },
      { key: "First name", aliases: ["first name", "given name", "fname", "first"], value: firstName },
      { key: "Last name", aliases: ["last name", "family name", "surname", "lname", "last"], value: lastName },
      { key: "Email", aliases: ["email", "email address", "e mail"], value: profile.email || "" },
      { key: "Phone", aliases: ["phone", "phone number", "mobile", "contact number", "tel"], value: profile.phone || "" },
      { key: "Location", aliases: ["location", "city", "current location", "current city"], value: profile.location || "" },
      { key: "LinkedIn", aliases: ["linkedin", "linkedin profile", "linkedin url"], value: profile.linkedin_url || "" },
      { key: "GitHub", aliases: ["github", "github profile", "github url"], value: profile.github_url || "" },
      { key: "Portfolio", aliases: ["portfolio", "website", "personal website", "portfolio url"], value: profile.portfolio_url || "" },
      { key: "Work authorization", aliases: ["work authorization", "authorized to work", "legally authorized"], value: sa.work_authorization || "" },
      { key: "Notice period", aliases: ["notice period", "notice"], value: sa.notice_period || "" },
      { key: "Years of experience", aliases: ["years of experience", "years experience", "total experience"], value: sa.years_experience || "" },
      { key: "Sponsorship", aliases: ["sponsorship", "visa sponsorship", "require sponsorship"], value: sponsorship },
      { key: "Current CTC", aliases: ["current ctc", "current salary", "current compensation"], value: sa.current_ctc || "" },
      { key: "Expected CTC", aliases: ["expected ctc", "expected salary", "desired salary", "expected compensation"], value: sa.expected_ctc || "" },
      { key: "Experience summary", aliases: ["experience summary", "summary", "additional information"], value: profile.experience_summary || "" },
      { key: "Cover note", aliases: ["cover letter", "cover note", "why do you want to work"], value: coverNote || "" },
    ];

    if (sa.custom_answers && typeof sa.custom_answers === "object") {
      for (const [q, a] of Object.entries(sa.custom_answers)) {
        if (q.trim() && String(a).trim()) {
          pairs.push({ key: q.trim(), aliases: [q.trim().toLowerCase()], value: String(a).trim() });
        }
      }
    }
    return pairs.filter((p) => p.value);
  }

  function normalizeText(text) {
    return String(text || "")
      .toLowerCase()
      .replace(/[_*:\-\s]+/g, " ")
      .trim();
  }

  function matchPair(labelText, pairs) {
    const normalized = normalizeText(labelText);
    if (!normalized) return null;
    for (const pair of pairs) {
      for (const alias of pair.aliases) {
        const normAlias = normalizeText(alias);
        if (
          normalized === normAlias ||
          (normAlias.length > 4 && normalized.includes(normAlias))
        ) {
          return pair;
        }
      }
    }
    return null;
  }

  function prefillForm(profile, coverNote) {
    const pairs = buildCandidatePairs(profile, coverNote);
    const controls = collectControls(document);
    const filled = [];
    const skipped = [];
    const sensitive = [];

    for (const el of controls) {
      const tag = el.tagName.toLowerCase();
      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (["hidden", "submit", "button", "reset", "password", "file"].includes(type)) {
        continue;
      }
      if (el.disabled || el.readOnly || !isVisible(el)) continue;

      if (type === "radio") {
        const groupLabel = getRadioGroupLabel(el);
        const matched = matchPair(groupLabel, pairs);
        if (!matched) continue;
        const optText = normalizeText(getRadioOptionText(el));
        const valText = normalizeText(el.value);
        const targetText = normalizeText(matched.value);
        if (optText === targetText || valText === targetText) {
          el.click();
          el.dispatchEvent(new Event("change", { bubbles: true }));
          filled.push(matched.key);
        }
        continue;
      }

      const labelText = getFieldLabel(el);
      if (!labelText) continue;

      const isSensitive = SENSITIVE_RE.test(labelText);
      if (isSensitive) {
        sensitive.push(labelText);
      }

      const matched = matchPair(labelText, pairs);
      if (!matched) {
        skipped.push(labelText);
        if (isSensitive) {
          el.style.outline = "2px dashed #d97706";
        }
        continue;
      }

      if (tag === "select") {
        const target = matched.value.trim().toLowerCase();
        const option = Array.from(el.options).find(
          (opt) =>
            opt.value.trim().toLowerCase() === target ||
            opt.text.trim().toLowerCase() === target
        );
        if (!option) {
          skipped.push(labelText);
          continue;
        }
        setNativeValue(el, option.value);
      } else {
        setNativeValue(el, matched.value);
      }

      el.style.outline = isSensitive ? "2px solid #d97706" : "2px solid #16a34a";
      filled.push(matched.key);
    }

    return {
      filled: Array.from(new Set(filled)),
      skipped: Array.from(new Set(skipped)),
      sensitive: Array.from(new Set(sensitive)),
    };
  }

  function cleanQuestionLabel(label) {
    return String(label || "").replace(/[*:\s]+$/g, "").replace(/\s+/g, " ").trim();
  }

  function captureFormAnswers(profile) {
    const pairs = buildCandidatePairs(profile, "");
    const controls = collectControls(document);
    const seen = new Set();
    const candidates = [];

    for (const el of controls) {
      const tag = el.tagName.toLowerCase();
      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (["hidden", "submit", "button", "reset", "password", "file", "checkbox"].includes(type)) {
        continue;
      }
      if (el.disabled || !isVisible(el)) continue;

      let question = "";
      let answer = "";

      if (type === "radio") {
        if (!el.checked) continue;
        question = cleanQuestionLabel(getRadioGroupLabel(el));
        answer = (getRadioOptionText(el) || el.value || "").trim();
      } else if (tag === "select") {
        const selected = el.options[el.selectedIndex];
        if (!selected || !selected.value) continue;
        question = cleanQuestionLabel(getFieldLabel(el));
        answer = (selected.text || selected.value || "").trim();
      } else {
        question = cleanQuestionLabel(getFieldLabel(el));
        answer = (el.value || "").trim();
      }

      if (!question || !answer) continue;
      const normQ = normalizeText(question);
      if (!normQ || seen.has(normQ)) continue;
      seen.add(normQ);

      const isSensitive = SENSITIVE_RE.test(question);
      const matched = matchPair(question, pairs);
      if (matched) {
        if (matched.key === "Cover note") continue;
        if (normalizeText(answer) === normalizeText(matched.value)) continue;
        candidates.push({
          field_key: matched.key,
          question,
          answer,
          is_update: true,
          sensitive: isSensitive,
        });
      } else {
        candidates.push({
          field_key: null,
          question,
          answer,
          is_update: false,
          sensitive: isSensitive,
        });
      }
    }

    return candidates;
  }

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message || typeof message !== "object") return false;
    const controls = collectControls(document).filter((el) => {
      const type = (el.getAttribute("type") || "text").toLowerCase();
      return !["hidden", "submit", "button", "reset", "password", "file"].includes(type);
    });
    if (controls.length === 0) return false;

    if (message.type === "PREFILL_FORM") {
      try {
        const audit = prefillForm(message.profile || {}, message.coverNote || "");
        sendResponse({ ok: true, audit });
      } catch (error) {
        sendResponse({ ok: false, error: error.message });
      }
      return false;
    }

    if (message.type === "CAPTURE_FORM_ANSWERS") {
      try {
        const candidates = captureFormAnswers(message.profile || {});
        sendResponse({ ok: true, candidates });
      } catch (error) {
        sendResponse({ ok: false, error: error.message });
      }
      return false;
    }

    return false;
  });
})();
