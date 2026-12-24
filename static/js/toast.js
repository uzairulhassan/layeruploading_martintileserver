/**
 * Centralized toast notifications (success / error / info).
 * Loaded after ui.js and auth.js from base.html; toasts go in #toast-host.
 */
const Toast = (() => {
  const FLASH_KEY = "geolayers_toast_flash";
  const DEFAULT_DURATION = {
    success: 3200,
    error: 5200,
    info: 3600,
  };

  const { escapeHtml } = Auth; // auth.js loads just before this file

  const ICONS = { success: "check", error: "alert", info: "info" };

  function show(message, type = "info", duration) {
    const text = String(message || "").trim();
    if (!text) return null;

    const kind = ["success", "error", "info"].includes(type) ? type : "info";
    const ms = typeof duration === "number" ? duration : DEFAULT_DURATION[kind];
    const el = document.createElement("div");
    el.className = `toast toast--${kind}`;
    el.setAttribute("role", kind === "error" ? "alert" : "status");
    el.innerHTML = `
      <span class="toast-icon">${UI.icon(ICONS[kind])}</span>
      <p class="toast-message">${escapeHtml(text)}</p>
      <button type="button" class="icon-btn" aria-label="Dismiss">${UI.icon("close")}</button>
    `;

    const remove = () => {
      if (el.dataset.leaving === "1") return;
      el.dataset.leaving = "1";
      el.classList.add("is-leaving");
      window.setTimeout(() => el.remove(), 220);
    };

    el.querySelector(".icon-btn").addEventListener("click", remove);
    document.getElementById("toast-host").appendChild(el);
    requestAnimationFrame(() => el.classList.add("is-visible"));

    if (ms > 0) {
      window.setTimeout(remove, ms);
    }
    return el;
  }

  function success(message, duration) {
    return show(message, "success", duration);
  }

  function error(message, duration) {
    return show(message, "error", duration);
  }

  /** Persist a toast across a full-page redirect (sessionStorage). */
  function flash(message, type = "success") {
    const text = String(message || "").trim();
    if (!text) return;
    try {
      sessionStorage.setItem(FLASH_KEY, JSON.stringify({ message: text, type }));
    } catch {
      /* ignore quota / private mode */
    }
  }

  function consumeFlash() {
    let raw = null;
    try {
      raw = sessionStorage.getItem(FLASH_KEY);
      if (raw) sessionStorage.removeItem(FLASH_KEY);
    } catch {
      return;
    }
    if (!raw) return;
    try {
      const data = JSON.parse(raw);
      if (data?.message) show(data.message, data.type || "info");
    } catch {
      /* ignore malformed */
    }
  }

  /** Human-readable message from a parsed API JSON body. */
  function fromApiBody(body, fallback, options) {
    return Auth.formatApiErrors(body, fallback, options);
  }

  /** Human-readable message from a failed fetch Response. */
  async function fromResponse(response, fallback = "Something went wrong.") {
    const body = await response.json().catch(() => ({}));
    return fromApiBody(body, fallback, { status: response.status });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", consumeFlash);
  } else {
    consumeFlash();
  }

  return { success, error, flash, fromApiBody, fromResponse };
})();
