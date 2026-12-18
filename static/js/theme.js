/**
 * GeoLayers themes. Each theme is a full palette (canvas, sidebar, surfaces and accent).
 * Loaded in <head> before main.css so data-theme / data-mode apply before paint.
 * "system" follows the device: Indigo by day, Midnight by night.
 */
(function (global) {
  const STORAGE_KEY = "geolayers_theme";
  const SYSTEM = "system";
  const DEFAULT_CHOICE = "indigo";
  const LIGHT_FALLBACK = "indigo";
  const DARK_FALLBACK = "midnight";

  const THEMES = Object.freeze([
    { id: "indigo", label: "Indigo", mode: "light", preview: { bg: "#f4f5fb", side: "#161b3d", accent: "#4f46e5", card: "#ffffff" } },
    { id: "emerald", label: "Emerald", mode: "light", preview: { bg: "#f2f7f4", side: "#0e2a22", accent: "#0f8a63", card: "#ffffff" } },
    { id: "sunset", label: "Sunset", mode: "light", preview: { bg: "#faf6f1", side: "#2b1710", accent: "#d9541e", card: "#ffffff" } },
    { id: "midnight", label: "Midnight", mode: "dark", preview: { bg: "#0b1120", side: "#121b31", accent: "#6d8bff", card: "#111a2e" } },
    { id: "carbon", label: "Carbon", mode: "dark", preview: { bg: "#0e1012", side: "#171a1e", accent: "#2dd4bf", card: "#15181b" } },
  ]);

  const BY_ID = Object.freeze(Object.fromEntries(THEMES.map((t) => [t.id, t])));

  const darkQuery = global.matchMedia ? global.matchMedia("(prefers-color-scheme: dark)") : null;
  const reducedMotion = global.matchMedia ? global.matchMedia("(prefers-reduced-motion: reduce)") : null;
  let documentBound = false;

  function normalize(raw) {
    return raw === SYSTEM || BY_ID[raw] ? raw : null;
  }

  function readStored() {
    try {
      return normalize(localStorage.getItem(STORAGE_KEY));
    } catch (err) {
      return null; /* storage blocked */
    }
  }

  let choice = readStored() || DEFAULT_CHOICE;

  function resolve(value) {
    if (value === SYSTEM) return darkQuery && darkQuery.matches ? DARK_FALLBACK : LIGHT_FALLBACK;
    return BY_ID[value] ? value : LIGHT_FALLBACK;
  }

  function persist() {
    try {
      localStorage.setItem(STORAGE_KEY, choice);
    } catch (err) {
      /* ignore */
    }
  }

  function syncOptions() {
    document.querySelectorAll("[data-theme-option]").forEach((btn) => {
      const active = btn.getAttribute("data-theme-option") === choice;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-checked", active ? "true" : "false");
    });
  }

  function apply() {
    const theme = BY_ID[resolve(choice)];
    const root = document.documentElement;
    root.setAttribute("data-theme", theme.id);
    root.setAttribute("data-mode", theme.mode);
    root.style.colorScheme = theme.mode;
    syncOptions();
  }

  function transition(swap) {
    if (typeof document.startViewTransition === "function" && !(reducedMotion && reducedMotion.matches)) {
      document.startViewTransition(swap);
    } else {
      swap();
    }
  }

  function setTheme(next) {
    const value = normalize(next) || DEFAULT_CHOICE;
    if (value === choice) return;
    choice = value;
    persist();
    transition(apply);
  }

  function preview(p) {
    return `<span class="theme-preview" aria-hidden="true" style="--p-bg:${p.bg};--p-side:${p.side};--p-accent:${p.accent};--p-card:${p.card}">
      <span class="theme-preview-side"></span>
      <span class="theme-preview-main"><span class="theme-preview-card"></span><span class="theme-preview-pill"></span></span>
    </span>`;
  }

  function option(id, label, previewHtml) {
    return `<button type="button" class="theme-option" role="menuitemradio" data-theme-option="${id}" aria-checked="false">
      ${previewHtml}<span class="theme-option-label">${label}</span>
    </button>`;
  }

  function markup() {
    const light = BY_ID[LIGHT_FALLBACK].preview;
    const dark = BY_ID[DARK_FALLBACK].preview;
    const systemPreview = `<span class="theme-preview is-split" aria-hidden="true">
      <span style="--p-bg:${light.bg};--p-side:${light.side};--p-accent:${light.accent};--p-card:${light.card}"></span>
      <span style="--p-bg:${dark.bg};--p-side:${dark.side};--p-accent:${dark.accent};--p-card:${dark.card}"></span>
    </span>`;
    return `<p class="theme-menu-title">Theme</p>
      <div class="theme-grid">
        ${THEMES.map((t) => option(t.id, t.label, preview(t.preview))).join("")}
        ${option(SYSTEM, "Auto", systemPreview)}
      </div>`;
  }

  function closeAll(except) {
    document.querySelectorAll("[data-theme-picker]").forEach((rootEl) => {
      if (except && rootEl === except) return;
      const btn = rootEl.querySelector("[data-theme-trigger]");
      const menu = rootEl.querySelector("[data-theme-menu]");
      if (!btn || !menu) return;
      menu.classList.add("hidden");
      btn.setAttribute("aria-expanded", "false");
    });
  }

  function bindPicker(rootEl) {
    const btn = rootEl.querySelector("[data-theme-trigger]");
    const menu = rootEl.querySelector("[data-theme-menu]");
    const list = rootEl.querySelector("[data-theme-list]");
    if (!btn || !menu || !list || rootEl.dataset.themeBound === "1") return;
    rootEl.dataset.themeBound = "1";
    list.innerHTML = markup();
    syncOptions();

    btn.addEventListener("click", (event) => {
      event.stopPropagation();
      const open = menu.classList.contains("hidden");
      if (open) closeAll(rootEl);
      menu.classList.toggle("hidden", !open);
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });

    list.addEventListener("click", (event) => {
      const opt = event.target.closest("[data-theme-option]");
      if (opt) setTheme(opt.getAttribute("data-theme-option"));
    });
  }

  function bindDocumentOnce() {
    if (documentBound) return;
    documentBound = true;
    document.addEventListener("click", (event) => {
      if (!event.target.closest("[data-theme-picker]")) closeAll();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeAll();
    });
    if (darkQuery && darkQuery.addEventListener) {
      darkQuery.addEventListener("change", () => {
        if (choice === SYSTEM) transition(apply);
      });
    }
  }

  function init() {
    document.querySelectorAll("[data-theme-picker]").forEach(bindPicker);
    bindDocumentOnce();
  }

  apply();

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})(window);
