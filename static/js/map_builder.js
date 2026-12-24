/** Map builder: a full-screen map with a floating layers panel. */

let MAP_DATA = null;
let ALL_LAYERS = [];
let GL_MAP = null;
let MAP_ID = null;
let FEATURE_POPUP = null;
let MAP_REVISION = null;
let BASEMAP = "";
const ADDED_MAPBOX_LAYER_IDS = [];
// Pick up edits made elsewhere (share-link apps, other users) while the builder is open.
const REVISION_POLL_MS = 30000;

const BASEMAPS = [
  { id: "streets", label: "Streets", url: "mapbox://styles/mapbox/streets-v12" },
  { id: "light", label: "Light", url: "mapbox://styles/mapbox/light-v11" },
  { id: "dark", label: "Dark", url: "mapbox://styles/mapbox/dark-v11" },
  { id: "satellite", label: "Satellite", url: "mapbox://styles/mapbox/satellite-streets-v12" },
  { id: "outdoors", label: "Outdoors", url: "mapbox://styles/mapbox/outdoors-v12" },
];

function setHidden(el, hidden) {
  if (!el) return;
  el.classList.toggle("hidden", !!hidden);
}

function opacityPct(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return 100;
  return Math.round(Math.min(1, Math.max(0, n)) * 100);
}

function isReadOnly() {
  return MAP_DATA?.my_permission === "view";
}

function isMapOwner() {
  return MAP_DATA?.my_permission === "owner";
}

function hasUsableBounds(bounds) {
  return (
    Array.isArray(bounds) &&
    bounds.length === 4 &&
    bounds.every((v) => typeof v === "number" && Number.isFinite(v))
  );
}

/* -- Panel chrome -- */

function setBuilderTab(tab) {
  document.querySelectorAll("[data-builder-tab]").forEach((btn) => {
    const active = btn.dataset.builderTab === tab;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll("[data-builder-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.builderPanel !== tab;
  });
}

function setLayersPanelOpen(open) {
  document.getElementById("layers-panel")?.classList.toggle("is-collapsed", !open);
  document.getElementById("layers-panel-open")?.setAttribute("aria-expanded", String(open));
}

function updateLayersBadge() {
  const badge = document.getElementById("layers-count-badge");
  if (badge) badge.textContent = String(MAP_DATA?.map_layers?.length || 0);
}

/* -- Basemap -- */

function renderBasemaps() {
  document.getElementById("basemap-list").innerHTML = BASEMAPS.map((item) => `
    <button type="button" class="basemap" role="radio" data-basemap="${item.url}">
      <span class="basemap-art is-${item.id}" aria-hidden="true"></span><span>${item.label}</span>
    </button>`).join("");
  document.querySelectorAll("[data-basemap]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.basemap !== BASEMAP) applyBasemapStyle(btn.dataset.basemap);
    });
  });
}

function markBasemap(styleUrl) {
  BASEMAP = styleUrl;
  document.querySelectorAll("[data-basemap]").forEach((btn) => {
    const active = btn.dataset.basemap === styleUrl;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-checked", String(active));
    btn.disabled = isReadOnly();
  });
}

let BASEMAP_RESTORE_TOKEN = 0;

function applyBasemapStyle(styleUrl) {
  markBasemap(styleUrl);
  if (!GL_MAP) return;

  // setStyle wipes custom sources/layers. Old IDs are invalid after the swap.
  const token = ++BASEMAP_RESTORE_TOKEN;
  closeFeaturePopup();
  ADDED_MAPBOX_LAYER_IDS.length = 0;
  GL_MAP.setStyle(styleUrl);

  const restore = () => {
    if (token !== BASEMAP_RESTORE_TOKEN || !GL_MAP || !MAP_DATA) return;
    if (!GL_MAP.isStyleLoaded()) return;
    renderMapLayers();
  };

  GL_MAP.once("style.load", () => {
    // Restore immediately, then again on idle in case the first pass raced the style swap.
    requestAnimationFrame(restore);
    GL_MAP.once("idle", restore);
  });
}

function closeOpenLayerMenus(except = null) {
  document.querySelectorAll(".layer-menu .popover").forEach((menu) => {
    if (menu === except) return;
    setHidden(menu, true);
    menu.closest(".layer-menu")?.querySelector("[data-layer-menu]")?.setAttribute("aria-expanded", "false");
  });
}

function isCompactBuilder() {
  // Matches the bottom-sheet breakpoint in css/map.css.
  return window.matchMedia("(max-width: 760px)").matches;
}

function bindBuilderChrome() {
  document.querySelectorAll("[data-builder-tab]").forEach((btn) => {
    btn.addEventListener("click", () => setBuilderTab(btn.dataset.builderTab));
  });

  document.getElementById("layers-panel-collapse")?.addEventListener("click", () => setLayersPanelOpen(false));
  document.getElementById("layers-panel-open")?.addEventListener("click", () => setLayersPanelOpen(true));

  // Phones: map first; layers open from the Layers button as a bottom sheet.
  if (isCompactBuilder()) setLayersPanelOpen(false);

  document.getElementById("add-layer-btn")?.addEventListener("click", () => {
    const picker = document.getElementById("add-layer-picker");
    const open = picker?.classList.contains("hidden");
    setHidden(picker, !open);
  });
  document.getElementById("apply-stack-order-btn")?.addEventListener("click", applyRecommendedStackOrder);

  renderBasemaps();
  document.getElementById("save-map-btn")?.addEventListener("click", saveMapMeta);
  document.getElementById("share-map-btn")?.addEventListener("click", openShareModal);
  document.getElementById("edit-map-name-btn")?.addEventListener("click", toggleMapNameEditing);

  document.addEventListener("click", (event) => {
    if (!event.target.closest(".layer-menu")) closeOpenLayerMenus();
  });
}

/* -- Init / load -- */

async function init() {
  const root = document.getElementById("builder-root");
  mapboxgl.accessToken = root.dataset.mapboxToken || "";
  MAP_ID = root.dataset.mapId || "";
  if (!MAP_ID) {
    console.error("Map builder needs a map id.");
    return;
  }
  bindBuilderChrome();
  bindShareModal();
  await loadMap();
  startRevisionWatch();
}

async function fetchRevision() {
  const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/revision/`);
  if (!res.ok) return null;
  return (await res.json()).revision || null;
}

async function checkForOutsideChanges() {
  if (!MAP_DATA || document.hidden) return;
  const revision = await fetchRevision().catch(() => null);
  if (!revision || revision === MAP_REVISION) return;
  // Don't redraw under an open layer menu or a slider being dragged.
  if (document.querySelector(".layer-menu .popover:not(.hidden), .opacity-slider:active")) return;
  await refreshAfterLayerChange();
}

function startRevisionWatch() {
  window.setInterval(checkForOutsideChanges, REVISION_POLL_MS);
  window.addEventListener("focus", checkForOutsideChanges);
  document.addEventListener("visibilitychange", checkForOutsideChanges);
}

function toggleMapNameEditing() {
  const input = document.getElementById("map-name-input");
  const btn = document.getElementById("edit-map-name-btn");
  if (!input || input.disabled) return;
  const editing = input.readOnly;
  input.readOnly = !editing;
  btn?.setAttribute("aria-pressed", String(editing));
  if (editing) {
    input.focus();
    input.select();
  }
}

async function loadMap() {
  const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/`);
  if (!res.ok) {
    document.getElementById("builder-panel").innerHTML =
      `<div class="card empty builder-error"><span class="icon-tile">${UI.icon("map")}</span><strong>Map not found</strong><span>This map doesn't exist, or you don't have access to it.</span><a class="btn btn-primary" href="/maps/">Back to maps</a></div>`;
    return;
  }
  MAP_DATA = await res.json();
  MAP_REVISION = await fetchRevision();

  document.getElementById("map-name-input").value = MAP_DATA.name;
  document.title = `${MAP_DATA.name} · GeoTrak Layers`;
  markBasemap(MAP_DATA.basemap_style);

  const readOnly = isReadOnly();
  const permissionValue = document.getElementById("permission-value");
  if (permissionValue) {
    permissionValue.textContent = Auth.accessLabel(MAP_DATA.my_permission) || "Unknown";
    permissionValue.dataset.perm = MAP_DATA.my_permission || "";
    setHidden(permissionValue, false);
  }
  setHidden(document.getElementById("save-map-btn"), readOnly);
  setHidden(document.getElementById("share-map-btn"), !isMapOwner());
  setHidden(document.getElementById("edit-map-name-btn"), readOnly);
  setHidden(document.getElementById("add-layer-btn"), readOnly);
  setHidden(document.getElementById("apply-stack-order-btn"), readOnly);
  document.getElementById("map-name-input").disabled = readOnly;

  GL_MAP = new mapboxgl.Map({
    container: "map-canvas",
    style: MAP_DATA.basemap_style,
    center: [MAP_DATA.center_lng, MAP_DATA.center_lat],
    zoom: MAP_DATA.zoom,
  });
  GL_MAP.addControl(new mapboxgl.NavigationControl({ visualizePitch: true }), "top-right");
  GL_MAP.addControl(new mapboxgl.ScaleControl({ maxWidth: 120 }), "bottom-left");
  bindFeatureInspect();
  GL_MAP.on("load", () => {
    renderMapLayers();
    if (shouldAutoFitOnLoad()) fitMapToLayers({ animate: true });
  });

  renderActiveLayers();
  if (!readOnly) await loadAvailableLayers();
}

/* -- Layer list UI -- */

function renderActiveLayers() {
  const container = document.getElementById("active-layers");
  const layers = [...MAP_DATA.map_layers].sort((a, b) => b.order - a.order);
  const readOnly = isReadOnly();
  updateLayersBadge();

  const stackBtn = document.getElementById("apply-stack-order-btn");
  if (stackBtn) stackBtn.disabled = readOnly || !layers.length;

  if (!layers.length) {
    container.innerHTML = `<div class="empty is-compact"><span class="icon-tile">${UI.icon("layers")}</span><strong>No layers yet</strong><span>Use Add layer to start.</span></div>`;
    renderMapLegendPanel();
    return;
  }

  const orders = layers.map((ml) => ml.order);
  const maxOrder = Math.max(...orders);
  const minOrder = Math.min(...orders);

  const disabled = readOnly ? "disabled" : "";
  const chip = (field, label, on) =>
    `<button type="button" class="chip${on ? " is-on" : ""}" data-toggle-field="${field}" aria-pressed="${on}" ${disabled}>${label}</button>`;
  const menuItem = (attributes, icon, label, extra = "") =>
    `<button type="button" role="menuitem" class="menu-item${extra}" ${attributes}>${UI.icon(icon)}${label}</button>`;

  container.innerHTML = layers.map((ml) => {
    const pct = opacityPct(ml.effective_opacity);
    const name = Auth.escapeHtml(ml.layer_detail.name);
    const chips = [
      ml.available ? "" : `<span class="badge is-warn" title="This layer is no longer shared with the map owner, so it isn't drawn or shared.">Unavailable</span>`,
      ml.has_labels ? chip("show_labels", "Labels", ml.show_labels) : "",
      ml.has_icons ? chip("show_icons", "Icons", ml.show_icons) : "",
    ].join("");
    return `
    <div class="layer-row${ml.visible ? "" : " is-off"}" data-map-layer-id="${ml.id}" style="--opacity-pct:${pct}%">
      ${UI.layerGlyph(ml.layer_detail)}
      <span class="truncate layer-name" title="${name}">${name}</span>
      ${readOnly ? "" : `
      <div class="menu-anchor layer-menu">
        <button type="button" class="icon-btn" data-layer-menu aria-haspopup="true" aria-expanded="false" title="Layer options" aria-label="Options for ${name}">${UI.icon("more")}</button>
        <div class="popover hidden" role="menu">
          ${ml.order < maxOrder ? menuItem('data-move="up"', "bring-forward", "Bring forward") : ""}
          ${ml.order > minOrder ? menuItem('data-move="down"', "send-back", "Send back") : ""}
          ${menuItem("data-remove", "trash", "Remove", " is-danger")}
        </div>
      </div>`}
      <input class="switch" type="checkbox" role="switch" data-toggle-visible ${ml.visible ? "checked" : ""} ${disabled} aria-label="Show ${name}">
      <div class="layer-opacity">
        <input class="opacity-slider" type="range" min="0" max="1" step="0.05" value="${ml.effective_opacity}" data-opacity ${disabled} aria-label="Opacity for ${name}">
        <span data-opacity-label>${pct}%</span>
      </div>
      ${chips ? `<div class="chips">${chips}</div>` : ""}
    </div>`;
  }).join("");

  container.querySelectorAll("[data-map-layer-id]").forEach((row) => {
    const mapLayerId = row.dataset.mapLayerId;
    row.querySelector("[data-toggle-visible]").addEventListener("change", (e) => {
      row.classList.toggle("is-off", !e.target.checked);
      updateMapLayer(mapLayerId, { visible: e.target.checked });
    });
    row.querySelectorAll("[data-toggle-field]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const on = btn.getAttribute("aria-pressed") !== "true";
        btn.setAttribute("aria-pressed", String(on));
        btn.classList.toggle("is-on", on);
        updateMapLayer(mapLayerId, { [btn.dataset.toggleField]: on });
      });
    });

    const opacityInput = row.querySelector("[data-opacity]");
    const opacityLabel = row.querySelector("[data-opacity-label]");
    if (opacityInput) {
      opacityInput.addEventListener("input", () => {
        const pct = opacityPct(opacityInput.value);
        row.style.setProperty("--opacity-pct", `${pct}%`);
        if (opacityLabel) opacityLabel.textContent = `${pct}%`;
      });
      opacityInput.addEventListener("change", (e) => {
        updateMapLayer(mapLayerId, { opacity: parseFloat(e.target.value) });
      });
    }

    const menuBtn = row.querySelector("[data-layer-menu]");
    const menu = row.querySelector(".layer-menu .popover");
    menuBtn?.addEventListener("click", (event) => {
      event.stopPropagation();
      const willOpen = menu?.classList.contains("hidden");
      closeOpenLayerMenus(willOpen ? menu : null);
      if (!menu) return;
      setHidden(menu, !willOpen);
      menuBtn.setAttribute("aria-expanded", String(!!willOpen));
    });
    row.querySelector("[data-remove]")?.addEventListener("click", () => removeMapLayer(mapLayerId));
    row.querySelectorAll("[data-move]").forEach((btn) => {
      btn.addEventListener("click", () => moveLayer(mapLayerId, btn.dataset.move));
    });
  });
  renderMapLegendPanel();
}

function renderMapLegendPanel() {
  const root = document.getElementById("map-legend");
  if (!root || !window.GeoLayersLegend) return;
  const sections = GeoLayersLegend.legendSectionsFromMapLayers(MAP_DATA?.map_layers || []);
  // Start collapsed on phones so the legend does not cover the map.
  const firstRender = !root.dataset.rendered;
  root.dataset.rendered = "1";
  const collapsed = firstRender
    ? isCompactBuilder()
    : root.classList.contains("is-collapsed");
  GeoLayersLegend.renderMapLegend(root, sections, { collapsed });
}

async function loadAvailableLayers() {
  const res = await Auth.apiFetch("/api/layers/?page_size=500");
  const data = await res.json();
  ALL_LAYERS = data.results || data;
  renderAvailableLayers();
}

function addItemHtml(picture, name, attributes, label) {
  const safe = Auth.escapeHtml(name);
  return `
    <div class="add-item">
      <span class="add-item-picture">${picture}</span>
      <span class="truncate" title="${safe}">${safe}</span>
      <button type="button" class="btn btn-sm" ${attributes}>${label}</button>
    </div>`;
}

function renderAvailableLayers() {
  const container = document.getElementById("available-layers");
  if (!container) return;
  const onMapIds = new Set(MAP_DATA.map_layers.map((ml) => ml.layer_detail.id));
  const remaining = ALL_LAYERS.filter((l) => !onMapIds.has(l.id));

  if (!remaining.length) {
    container.innerHTML = `<p class="panel-note">All your layers are already on this map.</p>`;
    return;
  }

  // KML/KMZ uploads share a group id, so offer one "Add group" control plus per-layer Add.
  const groups = new Map();
  remaining.forEach((layer) => {
    const groupId = layer.group || layer.group_detail?.id;
    if (!groupId) return;
    if (!groups.has(String(groupId))) {
      groups.set(String(groupId), {
        id: groupId,
        name: layer.group_detail?.name || "KML/KMZ group",
        format: String(layer.group_detail?.source_format || "").toUpperCase(),
        layers: [],
      });
    }
    groups.get(String(groupId)).layers.push(layer);
  });

  const groupBlocks = [...groups.values()]
    .filter((g) => g.layers.length > 1)
    .map((g) => {
      const label = g.format ? `${g.format}: ${g.name}` : g.name;
      return addItemHtml(UI.icon("layers"), `${label} (${g.layers.length})`, `data-add-group="${g.id}"`, "Add all");
    })
    .join("");

  const layerBlocks = remaining
    .map((l) => addItemHtml(UI.layerGlyph(l), l.name, `data-add-layer="${l.id}"`, "Add"))
    .join("");

  container.innerHTML = groupBlocks + layerBlocks;

  container.querySelectorAll("[data-add-layer]").forEach((btn) => {
    btn.addEventListener("click", () => addLayerToMap(btn.dataset.addLayer));
  });
  container.querySelectorAll("[data-add-group]").forEach((btn) => {
    btn.addEventListener("click", () => addGroupToMap(btn.dataset.addGroup));
  });
}

/* -- Layer CRUD / map rendering -- */

async function addLayerToMap(layerId) {
  const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/layers/`, {
    method: "POST",
    body: { layer: layerId },
  });
  if (!res.ok) {
    Toast.error(await Toast.fromResponse(res, "Couldn't add layer to map."));
    return;
  }
  await refreshAfterLayerChange();
  fitMapToLayers({ preferLayerId: layerId });
  window.setTimeout(() => fitMapToLayers({ preferLayerId: layerId, animate: true }), 400);
  Toast.success("Layer added to map.");
}

async function addGroupToMap(groupId) {
  const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/layers/`, {
    method: "POST",
    body: { group: groupId },
  });
  if (!res.ok) {
    Toast.error(await Toast.fromResponse(res, "Couldn't add KML/KMZ group to map."));
    return;
  }
  await refreshAfterLayerChange();
  fitMapToLayers();
  window.setTimeout(() => fitMapToLayers({ animate: true }), 400);
  Toast.success("Group added to map.");
}

async function removeMapLayer(mapLayerId) {
  try {
    const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/layers/${mapLayerId}/`, { method: "DELETE" });
    if (!res.ok && res.status !== 204) {
      throw new Error(await Toast.fromResponse(res, "Couldn't remove layer from map."));
    }
    await refreshAfterLayerChange();
    Toast.success("Layer removed from map.");
  } catch (err) {
    Toast.error(err.message || "Couldn't remove layer from map.");
  }
}

async function updateMapLayer(mapLayerId, payload) {
  try {
    const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/layers/${mapLayerId}/`, { method: "PATCH", body: payload });
    if (!res.ok) {
      throw new Error(await Toast.fromResponse(res, "Couldn't update layer."));
    }
    await refreshAfterLayerChange();
  } catch (err) {
    Toast.error(err.message || "Couldn't update layer.");
  }
}

async function moveLayer(mapLayerId, direction) {
  const sorted = [...MAP_DATA.map_layers].sort((a, b) => a.order - b.order);
  const idx = sorted.findIndex((ml) => String(ml.id) === String(mapLayerId));
  const swapWith = direction === "up" ? idx + 1 : idx - 1;
  if (swapWith < 0 || swapWith >= sorted.length) return;
  [sorted[idx], sorted[swapWith]] = [sorted[swapWith], sorted[idx]];

  try {
    const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/reorder/`, {
      method: "POST",
      body: { order: sorted.map((ml) => ml.id) },
    });
    if (!res.ok) {
      throw new Error(await Toast.fromResponse(res, "Couldn't reorder layers."));
    }
    await refreshAfterLayerChange();
  } catch (err) {
    Toast.error(err.message || "Couldn't reorder layers.");
  }
}

async function applyRecommendedStackOrder() {
  if (isReadOnly()) return;
  const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/apply-recommended-order/`, {
    method: "POST",
    body: {},
  });
  if (!res.ok) {
    Toast.error(await Toast.fromResponse(res, "Couldn't sort the layers."));
    return;
  }
  await refreshAfterLayerChange();
  Toast.success("Layers sorted.");
}

async function refreshAfterLayerChange() {
  const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/`);
  if (!res.ok) return;
  MAP_DATA = await res.json();
  MAP_REVISION = await fetchRevision();
  renderActiveLayers();
  if (!isReadOnly()) renderAvailableLayers();
  renderMapLayers();
}

function shouldAutoFitOnLoad() {
  if (!MAP_DATA?.map_layers?.length) return false;
  const nearNullIsland =
    Math.abs(MAP_DATA.center_lng) < 0.01 && Math.abs(MAP_DATA.center_lat) < 0.01;
  const lowZoom = (MAP_DATA.zoom ?? 0) <= 3;
  return nearNullIsland || lowZoom;
}

/** Keep fitted layers clear of the bar and the open panel. */
function mapPadding() {
  if (isCompactBuilder()) return { top: 110, right: 32, bottom: 110, left: 32 };
  const panel = document.getElementById("layers-panel");
  const left = panel.classList.contains("is-collapsed") ? 60 : panel.offsetWidth + 60;
  return { top: 120, right: 80, bottom: 70, left };
}

function fitMapToLayers({ preferLayerId = null, animate = true } = {}) {
  if (!GL_MAP || !MAP_DATA) return false;

  let boundsList = [];
  if (preferLayerId) {
    const preferred = MAP_DATA.map_layers.find(
      (ml) => String(ml.layer_detail.id) === String(preferLayerId)
    );
    if (hasUsableBounds(preferred?.layer_detail?.bounds)) {
      boundsList = [preferred.layer_detail.bounds];
    }
  }
  if (!boundsList.length) {
    boundsList = MAP_DATA.map_layers
      .map((ml) => ml.layer_detail?.bounds)
      .filter(hasUsableBounds);
  }
  if (!boundsList.length) return false;

  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  boundsList.forEach(([x1, y1, x2, y2]) => {
    minX = Math.min(minX, x1, x2);
    minY = Math.min(minY, y1, y2);
    maxX = Math.max(maxX, x1, x2);
    maxY = Math.max(maxY, y1, y2);
  });
  if (![minX, minY, maxX, maxY].every(Number.isFinite)) return false;

  if (Math.abs(minX - maxX) < 1e-9 && Math.abs(minY - maxY) < 1e-9) {
    GL_MAP.flyTo({ center: [minX, minY], zoom: 12, essential: true });
    return true;
  }

  GL_MAP.fitBounds(
    [[minX, minY], [maxX, maxY]],
    { padding: mapPadding(), maxZoom: 16, duration: animate ? 900 : 0, essential: true }
  );
  return true;
}

function closeFeaturePopup() {
  FEATURE_POPUP?.remove();
}

function featureAtPoint(point) {
  if (!GL_MAP) return null;
  const ids = [...ADDED_MAPBOX_LAYER_IDS].reverse().filter((id) => GL_MAP.getLayer(id));
  if (!ids.length) return null;
  return GL_MAP.queryRenderedFeatures(point, { layers: ids })[0] || null;
}

function mapLayerForFeature(feature) {
  const sourceId = String(feature?.source || "");
  if (!sourceId.startsWith("src-")) return null;
  const layerId = sourceId.slice(4);
  return MAP_DATA?.map_layers?.find((ml) => String(ml.layer_detail?.id) === layerId) || null;
}

function featurePopupContent(feature) {
  const layer = mapLayerForFeature(feature)?.layer_detail;
  return GeoLayersShared.featurePopupContent(feature.properties || {}, {
    name: layer?.name,
    label_field: layer?.label_config?.field,
    attribute_schema: layer?.attribute_schema,
  });
}

function showFeaturePopup(feature, lngLat) {
  if (!GL_MAP || !feature) return;
  if (!FEATURE_POPUP) {
    FEATURE_POPUP = new mapboxgl.Popup({
      closeButton: true,
      closeOnClick: false,
      maxWidth: "19rem",
      offset: 10,
    });
  }
  FEATURE_POPUP.setLngLat(lngLat).setDOMContent(featurePopupContent(feature)).addTo(GL_MAP);
}

function bindFeatureInspect() {
  if (!GL_MAP) return;
  GL_MAP.on("click", (event) => {
    const feature = featureAtPoint(event.point);
    if (!feature) {
      closeFeaturePopup();
      return;
    }
    showFeaturePopup(feature, event.lngLat);
  });
  GL_MAP.on("mousemove", (event) => {
    GL_MAP.getCanvas().style.cursor = featureAtPoint(event.point) ? "pointer" : "";
  });
  GL_MAP.on("mouseleave", () => {
    GL_MAP.getCanvas().style.cursor = "";
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeFeaturePopup();
  });
}

function clearMapboxLayers() {
  closeFeaturePopup();
  if (!GL_MAP) {
    ADDED_MAPBOX_LAYER_IDS.length = 0;
    return;
  }
  const layerIds = ADDED_MAPBOX_LAYER_IDS.splice(0, ADDED_MAPBOX_LAYER_IDS.length);
  layerIds.forEach((id) => {
    if (GL_MAP.getLayer(id)) GL_MAP.removeLayer(id);
  });
  const sources = GL_MAP.getStyle()?.sources || {};
  Object.keys(sources).forEach((sourceId) => {
    if (sourceId.startsWith("src-") && GL_MAP.getSource(sourceId)) {
      GL_MAP.removeSource(sourceId);
    }
  });
}

function renderMapLayers() {
  if (!GL_MAP || !MAP_DATA) return;
  if (!GL_MAP.isStyleLoaded()) {
    GL_MAP.once("style.load", () => {
      GL_MAP.once("idle", renderMapLayers);
    });
    return;
  }
  clearMapboxLayers();
  GeoLayersShared.ensureGeoLayersIcons(GL_MAP, collectRequiredIconsFromMap());
  [...MAP_DATA.map_layers]
    .sort((a, b) => (a.order ?? 0) - (b.order ?? 0))
    .forEach((ml) => addMapboxLayer(ml));
}

function addInvisibleHitLayers(mapLayer, sourceId, tableName, geomType, visibility) {
  const needsPointHit = !geomType || geomType === "Point" || geomType === "MultiPoint" || geomType === "Geometry";
  const needsLineHit = !geomType || geomType === "LineString" || geomType === "MultiLineString" || geomType === "Geometry";
  if (needsPointHit) {
    const id = `layer-${mapLayer.id}-hit-circle`;
    GL_MAP.addLayer({
      id, source: sourceId, "source-layer": tableName, type: "circle",
      layout: { visibility },
      paint: {
        "circle-radius": 16,
        "circle-opacity": 0,
        "circle-stroke-width": 0,
      },
    });
    ADDED_MAPBOX_LAYER_IDS.push(id);
  }
  if (needsLineHit) {
    const id = `layer-${mapLayer.id}-hit-line`;
    GL_MAP.addLayer({
      id, source: sourceId, "source-layer": tableName, type: "line",
      layout: { visibility },
      paint: {
        "line-width": 16,
        "line-opacity": 0,
      },
    });
    ADDED_MAPBOX_LAYER_IDS.push(id);
  }
}

function collectRequiredIconsFromMap() {
  // Prefer server-built required_icons from MapLayerSerializer (same as share styles).
  const icons = new Set();
  (MAP_DATA?.map_layers || []).forEach((ml) => {
    (ml.required_icons || []).forEach((id) => {
      if (typeof id === "string" && id) icons.add(id);
    });
  });
  return [...icons];
}

function addMapboxLayer(mapLayer) {
  const layer = mapLayer.layer_detail;
  if (!layer?.xyz_url) return;

  const sourceId = `src-${layer.id}`;
  const tableName = layer.source_layer;
  if (!tableName) return;

  if (GL_MAP.getSource(sourceId)) GL_MAP.removeSource(sourceId);

  GL_MAP.addSource(sourceId, {
    type: "vector",
    tiles: [layer.xyz_url],
    minzoom: 0,
    maxzoom: 22,
  });

  const visibility = mapLayer.visible ? "visible" : "none";
  const geomType = layer.geometry_type || "";
  (mapLayer.style_layers || []).forEach((styleLayer) => {
    if (!styleLayer?.id) return;
    GL_MAP.addLayer(styleLayer);
    ADDED_MAPBOX_LAYER_IDS.push(styleLayer.id);
  });

  addInvisibleHitLayers(mapLayer, sourceId, tableName, geomType, visibility);
}

async function saveMapMeta() {
  const btn = document.getElementById("save-map-btn");
  if (btn) btn.disabled = true;
  try {
    const center = GL_MAP.getCenter();
    const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/`, {
      method: "PATCH",
      body: {
        name: document.getElementById("map-name-input").value,
        basemap_style: BASEMAP,
        center_lng: center.lng,
        center_lat: center.lat,
        zoom: GL_MAP.getZoom(),
      },
    });
    if (!res.ok) {
      throw new Error(await Toast.fromResponse(res, "Couldn't save map."));
    }
    const input = document.getElementById("map-name-input");
    input.readOnly = true;
    document.getElementById("edit-map-name-btn").setAttribute("aria-pressed", "false");
    document.title = `${input.value} · GeoTrak Layers`;
    Toast.success("Map saved.");
  } catch (err) {
    Toast.error(err.message || "Couldn't save map.");
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* -- Share modal (GeoTrak Layers users + share links) -- */

async function removeMapShare(userId) {
  try {
    const res = await Auth.apiFetch(`/api/maps/${MAP_ID}/unshare/`, {
      method: "POST",
      body: { user_id: userId },
    });
    if (!res.ok) {
      throw new Error(await Toast.fromResponse(res, "Couldn't remove access."));
    }
    await refreshAfterLayerChange();
    ShareUi.renderPeople(MAP_DATA?.shares);
    Toast.success("Access removed.");
  } catch (err) {
    Toast.error(err.message || "Couldn't remove access.");
  }
}

function openShareModal() {
  ShareUi.open({
    id: MAP_ID,
    name: MAP_DATA?.name,
    shares: MAP_DATA?.shares,
    canManage: isMapOwner(),
    onRemovePerson: removeMapShare,
  });
}

function bindShareModal() {
  ShareUi.bindModal({
    kind: "map",
    shareUrl: (id) => `/api/maps/${id}/share/`,
    shareSuccess: "Map shared.",
    shareError: "Couldn't share map.",
    afterPeopleChange: async () => {
      await refreshAfterLayerChange();
      ShareUi.renderPeople(MAP_DATA?.shares);
    },
  });
}

document.addEventListener("DOMContentLoaded", init);
