/**
 * GeoLayers themes. Each theme is a palette in css/tokens.css.
 * Loaded in <head> before the stylesheets so data-theme / data-mode apply before paint.
 * "system" follows the device: GeoTrak by day, Midnight by night.
 */
(function (global) {
  const STORAGE_KEY = "geolayers_theme";
  const SYSTEM = "system";
  const DEFAULT_CHOICE = "geotrak";
  const LIGHT_FALLBACK = "geotrak";
  const DARK_FALLBACK = "midnight";

  const THEMES = Object.freeze([
    { id: "geotrak", label: "GeoTrak", mode: "light" },
    { id: "indigo", label: "Indigo", mode: "light" },
    { id: "emerald", label: "Emerald", mode: "light" },
    { id: "sunset", label: "Sunset", mode: "light" },
    { id: "midnight", label: "Midnight", mode: "dark" },
    { id: "carbon", label: "Carbon", mode: "dark" },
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

  /** ``from`` is the button that was pressed: the new look opens out from it. */
  function transition(swap, from) {
    if (typeof document.startViewTransition !== "function" || (reducedMotion && reducedMotion.matches)) {
      swap();
      return;
    }
    const root = document.documentElement;
    if (from) {
      const box = from.getBoundingClientRect();
      root.style.setProperty("--reveal-x", `${box.left + box.width / 2}px`);
      root.style.setProperty("--reveal-y", `${box.top + box.height / 2}px`);
    }
    root.classList.add("is-theming");
    document.startViewTransition(swap).finished.finally(() => root.classList.remove("is-theming"));
  }

  function setTheme(next, from) {
    const value = normalize(next) || DEFAULT_CHOICE;
    if (value === choice) return;
    choice = value;
    persist();
    transition(apply, from);
  }

  /** A tiny page in the theme's own colours: data-theme gives it that theme's tokens. */
  function preview(theme) {
    return `<span class="theme-preview" data-theme="${theme.id}" data-mode="${theme.mode}">
      <span class="theme-preview-bar"></span><span class="theme-preview-hero"></span><span class="theme-preview-card"></span><span class="theme-preview-pill"></span>
    </span>`;
  }

  function option(id, label, previews) {
    return `<button type="button" class="theme-option" role="menuitemradio" data-theme-option="${id}" aria-checked="false">
      <span class="theme-swatch" aria-hidden="true">${previews}</span><span class="theme-option-label">${label}</span>
    </button>`;
  }

  function markup() {
    const group = (mode) => THEMES.filter((t) => t.mode === mode).map((t) => option(t.id, t.label, preview(t))).join("");
    return `<p class="theme-menu-title">Light</p>
      <div class="theme-grid">${group("light")}</div>
      <p class="theme-menu-title">Dark and automatic</p>
      <div class="theme-grid">${group("dark")}${option(SYSTEM, "Match device", preview(BY_ID[LIGHT_FALLBACK]) + preview(BY_ID[DARK_FALLBACK]))}</div>`;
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
    if (!btn || !menu || rootEl.dataset.themeBound === "1") return;
    rootEl.dataset.themeBound = "1";
    menu.innerHTML = markup();
    syncOptions();

    btn.addEventListener("click", (event) => {
      event.stopPropagation();
      const open = menu.classList.contains("hidden");
      if (open) closeAll(rootEl);
      menu.classList.toggle("hidden", !open);
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });

    menu.addEventListener("click", (event) => {
      const opt = event.target.closest("[data-theme-option]");
      if (opt) setTheme(opt.getAttribute("data-theme-option"), opt);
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
