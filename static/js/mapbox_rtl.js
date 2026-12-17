/* Mapbox GL RTL text plugin: shapes Arabic labels (joined letters, right-to-left order).
 * Lazy: the script is only downloaded the first time a map shows right-to-left text.
 * Load right after mapbox-gl.js and before any map is created. */
(function () {
  if (typeof mapboxgl === "undefined" || mapboxgl.getRTLTextPluginStatus() !== "unavailable") return;
  mapboxgl.setRTLTextPlugin(
    "https://api.mapbox.com/mapbox-gl-js/plugins/mapbox-gl-rtl-text/v0.3.0/mapbox-gl-rtl-text.js",
    (error) => {
      if (error) console.warn("Arabic label shaping is unavailable:", error);
    },
    true
  );
})();
