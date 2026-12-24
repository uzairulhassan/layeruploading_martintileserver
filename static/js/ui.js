/**
 * Small drawings shared by every page: icons (templates/includes/icons.html), a layer's
 * thumbnail and a map's stack of layers. Both thumbnails use the layers' real colours.
 */
const UI = (() => {
  function icon(name) {
    return `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
  }

  /** point, line or area */
  function geometryKind(geometryType) {
    const type = String(geometryType || "").toLowerCase();
    if (type.includes("point")) return "point";
    if (type.includes("line")) return "line";
    return "area";
  }

  /** Four colours for a layer: its categories if it is coloured by a field, else its one colour. */
  function layerColors(layer) {
    const style = layer.style || {};
    const isHex = (value) => /^#[0-9a-f]{3,8}$/i.test(String(value || ""));
    const categories = Object.values(style.colorBy?.categories || {}).filter(isHex);
    const colors = categories.length ? categories : [isHex(style.color) ? style.color : "var(--accent)"];
    return [0, 1, 2, 3].map((i) => colors[i % colors.length]);
  }

  function layerGlyph(layer) {
    const [a, b, c, d] = layerColors(layer);
    const shapes = {
      area: `<path class="area" fill="${a}" d="M9 11l12-3 3 13-13 3z"/><path class="area" fill="${b}" d="M21 8l14 3-3 11-8-1z"/><path class="area" fill="${c}" d="M11 24l13-3 1 14-11-2z"/><path class="area" fill="${d}" d="M24 21l8 1 4 10-11 3z"/>`,
      line: `<path class="line" stroke="${a}" d="M8 31c8 1 9-15 17-15 5 0 7-3 11-6"/><path class="line" stroke="${b}" d="M9 13c8 0 10 5 15 11s7 8 12 8"/>`,
      point: `<circle class="dot" fill="${a}" cx="14" cy="16" r="4.5"/><circle class="dot" fill="${b}" cx="29" cy="13" r="4.5"/><circle class="dot" fill="${c}" cx="22" cy="27" r="4.5"/><circle class="dot" fill="${d}" cx="33" cy="31" r="3.5"/>`,
    };
    return `<svg class="layer-glyph" viewBox="0 0 44 44" aria-hidden="true">${shapes[geometryKind(layer.geometry_type)]}</svg>`;
  }

  // Each plane is a 100 x 100 plan, turned to look at it from a corner.
  const TILT = "matrix(0.82 0.41 -0.82 0.41 100 0)";
  const PLAN = {
    area: ([a, b, c, d]) => `<path class="area" fill="${a}" d="M12 12h36v30H12z"/><path class="area" fill="${b}" d="M52 12h36v44H52z"/><path class="area" fill="${c}" d="M12 46h36v42H12z"/><path class="area" fill="${d}" d="M52 60h36v28H52z"/>`,
    line: ([a, b]) => `<path class="line" stroke="${a}" d="M10 72C36 72 34 30 60 30h30"/><path class="line" stroke="${b}" d="M26 10c0 34 44 34 44 80"/>`,
    point: ([a, b, c, d]) => [[22, 28, a], [48, 20, b], [76, 34, c], [34, 60, d], [60, 56, a], [80, 74, b], [28, 84, c]]
      .map(([x, y, color]) => `<circle fill="${color}" cx="${x}" cy="${y}" r="5"/>`).join(""),
  };

  /** ``layers`` are drawn bottom first; at most four fit. */
  function mapStack(layers) {
    const shown = layers.slice(-4);
    const rise = 13 * shown.length + 6;
    const planes = shown.map((layer, i) =>
      `<g class="plane" style="--i:${i + 1}"><g transform="${TILT}"><rect class="sheet" width="100" height="100" rx="8"/>${PLAN[geometryKind(layer.geometry_type)](layerColors(layer))}</g></g>`);
    return `<svg class="map-stack" viewBox="14 ${-rise} 172 ${rise + 88}" aria-hidden="true">
      <g transform="${TILT}"><rect class="base" width="100" height="100" rx="8"/><path class="street" d="M0 32h100M0 68h100M32 0v100M68 0v100"/></g>${planes.join("")}</svg>`;
  }

  return { icon, layerGlyph, mapStack };
})();
