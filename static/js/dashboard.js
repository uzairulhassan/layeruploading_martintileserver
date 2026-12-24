/** Overview: totals, the latest map and what changed recently. */
document.addEventListener("DOMContentLoaded", async () => {
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const esc = Auth.escapeHtml;
  const byId = (id) => document.getElementById(id);
  const plural = (count, word) => `${count.toLocaleString()} ${count === 1 ? word : `${word}s`}`;

  function countUp(el, target) {
    if (reduceMotion || target === 0) {
      el.textContent = target.toLocaleString();
      return;
    }
    const start = performance.now();
    requestAnimationFrame(function step(now) {
      const t = Math.min(1, (now - start) / 700);
      el.textContent = Math.round(target * (1 - Math.pow(1 - t, 3))).toLocaleString();
      if (t < 1) requestAnimationFrame(step);
    });
  }

  function setStat(name, count, note) {
    countUp(byId(`${name}-num`), count);
    byId(`${name}-copy`).textContent = note;
  }

  const changedAt = (item) => item.updated_at || item.created_at;
  const byRecent = (a, b) => new Date(changedAt(b) || 0) - new Date(changedAt(a) || 0);

  function relative(iso) {
    if (!iso) return "";
    const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
    if (seconds < 60) return "Just now";
    if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
    if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
    if (seconds < 86400 * 7) return `${Math.floor(seconds / 86400)} d ago`;
    return Auth.formatAppDate(iso);
  }

  function renderList(id, items, { empty, row }) {
    byId(id).innerHTML = items.length
      ? items.slice(0, 5).map((item) => {
        const { href, picture, meta } = row(item);
        return `
        <li><a class="recent-item" href="${href}">
          ${picture}
          <span class="recent-copy"><span class="truncate recent-name">${esc(item.name)}</span><span class="recent-meta">${meta}</span></span>
          <span class="recent-time">${esc(relative(changedAt(item)))}</span>
          ${UI.icon("chevron-right")}
        </a></li>`;
      }).join("")
      : `<li class="empty is-compact"><span class="icon-tile">${UI.icon(empty.icon)}</span><strong>Nothing here yet</strong><a class="link" href="${empty.href}">${empty.label}</a></li>`;
  }

  function renderLatestMap(map) {
    if (!map) return;
    const el = byId("latest-map");
    el.href = `/maps/${map.id}/`;
    el.innerHTML = `${UI.mapStack(Auth.mapLayers(map))}
      <span class="welcome-map-copy"><span>Latest map</span><strong class="truncate">${esc(map.name)}</strong></span>${UI.icon("arrow-up-right")}`;
    el.hidden = false;
  }

  try {
    const [layers, maps] = await Promise.all(["/api/layers/?page_size=500", "/api/maps/?page_size=500"].map(async (url) => {
      const data = await (await Auth.apiFetch(url)).json();
      return data.results || data;
    }));
    const ownLayers = layers.filter((layer) => layer.my_permission === "owner");
    const ownMaps = maps.filter((map) => map.my_permission === "owner").length;
    const sharedLayers = layers.length - ownLayers.length;
    const sharedMaps = maps.length - ownMaps;
    const features = ownLayers.reduce((sum, layer) => sum + Number(layer.feature_count || 0), 0);

    setStat("owned-layers", ownLayers.length, plural(features, "feature"));
    setStat("shared-layers", sharedLayers, sharedLayers ? "Shared by others" : "None yet");
    setStat("owned-maps", ownMaps, ownMaps ? "Open one to keep working" : "Start with a new map");
    setStat("shared-maps", sharedMaps, sharedMaps ? "Shared by others" : "None yet");

    maps.sort(byRecent);
    renderLatestMap(maps[0]);
    renderList("recent-layers", layers.sort(byRecent), {
      empty: { icon: "layers", href: "/layers/?upload=1", label: "Upload your first layer" },
      row: (layer) => ({
        href: "/layers/",
        picture: UI.layerGlyph(layer),
        meta: `${Auth.geometryLabel(layer.geometry_type)}, ${plural(Number(layer.feature_count || 0), "feature")}`,
      }),
    });
    renderList("recent-maps", maps, {
      empty: { icon: "map", href: "/maps/?new=1", label: "Create your first map" },
      row: (map) => ({
        href: `/maps/${map.id}/`,
        picture: `<span class="recent-stack">${UI.mapStack(Auth.mapLayers(map))}</span>`,
        meta: plural((map.map_layers || []).length, "layer"),
      }),
    });
  } catch {
    ["owned-layers", "shared-layers", "owned-maps", "shared-maps"].forEach((name) => {
      byId(`${name}-copy`).textContent = "Unavailable";
    });
    ["recent-layers", "recent-maps"].forEach((id) => {
      byId(id).innerHTML = `<li class="empty is-compact">Couldn't load this list.</li>`;
    });
    Toast.error("Couldn't load your overview.");
  }
});
