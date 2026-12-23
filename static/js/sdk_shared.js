/**
 * What GeoLayers' own pages share with the map script external apps load (public/sdk/next):
 * the point icons and the feature popup. Module scripts run before DOMContentLoaded, when
 * layers.js and map_builder.js start.
 */
import { ICON_OPTIONS, ensureGeoLayersIcons, legendIconDataUrl } from "/sdk/next/icons.js";
import { featurePopupContent } from "/sdk/next/popup.js";

window.GeoLayersShared = { ICON_OPTIONS, ensureGeoLayersIcons, legendIconDataUrl, featurePopupContent };
