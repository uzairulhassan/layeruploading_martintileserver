/**
 * Renders map-builder legends from server-built ``map_layer.legend`` payloads
 * (same shape as ``geolayers:legend`` on share styles).
 */
(function (global) {
  const { escapeHtml } = Auth; // auth.js (base.html) loads first

  function legendSectionsFromMapLayers(mapLayers) {
    return [...(mapLayers || [])]
      .filter((ml) => ml.visible && ml.legend)
      .sort((a, b) => a.order - b.order)
      .map((ml) => ml.legend);
  }

  function iconImg(iconId, color, alt) {
    if (!iconId) return "";
    const src = escapeHtml(global.GeoLayersShared.legendIconDataUrl(iconId, color));
    return `<img class="swatch is-icon" src="${src}" alt="${escapeHtml(alt || "icon")}" width="16" height="16">`;
  }

  function swatchHtml(item) {
    const color = escapeHtml(item.color || "#0F2D53");
    const kind = String(item.swatch || (item.icon ? "icon" : "fill")).toLowerCase();

    if (kind === "icon" && item.icon) {
      return iconImg(item.icon, item.color, item.label);
    }
    if (kind === "line") {
      return `<span class="swatch is-line" style="--swatch:${color}" aria-hidden="true"></span>`;
    }
    if (kind === "circle") {
      return `<span class="swatch is-circle" style="background:${color}" aria-hidden="true"></span>`;
    }
    return `<span class="swatch" style="background:${color}" aria-hidden="true"></span>`;
  }

  function itemRowsHtml(items) {
    return (items || [])
      .map(
        (item) => `<li>${swatchHtml(item)}<span>${escapeHtml(item.label)}</span></li>`,
      )
      .join("");
  }

  function groupHtml(group) {
    if (!group?.items?.length) return "";
    const caption = group.caption || (group.field ? `By ${group.field}` : "");
    const captionHtml = caption
      ? `<p>${escapeHtml(caption)}</p>`
      : "";
    return `${captionHtml}<ul>${itemRowsHtml(group.items)}</ul>`;
  }

  function sectionHtml(section) {
    const titleHtml = section.title
      ? `<h4>${escapeHtml(section.title)}</h4>`
      : "";
    if (Array.isArray(section.sections) && section.sections.length) {
      const groups = section.sections.map(groupHtml).join("");
      return `<section>${titleHtml}${groups}</section>`;
    }
    return `<section>${titleHtml}${groupHtml(section)}</section>`;
  }

  function renderMapLegend(container, sections, { collapsed = false } = {}) {
    container.hidden = !sections.length;
    container.classList.toggle("is-collapsed", collapsed);
    container.innerHTML = sections.length
      ? `<button type="button" class="legend-toggle" aria-expanded="${!collapsed}">Legend${UI.icon("chevron-down")}</button>
        <div class="legend-body"><div>${sections.map(sectionHtml).join("")}</div></div>`
      : "";
    container.querySelector(".legend-toggle")?.addEventListener("click", (event) => {
      const nowCollapsed = container.classList.toggle("is-collapsed");
      event.currentTarget.setAttribute("aria-expanded", String(!nowCollapsed));
    });
  }

  global.GeoLayersLegend = {
    legendSectionsFromMapLayers,
    renderMapLegend,
  };
})(typeof window !== "undefined" ? window : globalThis);
