/**
 * Layer switches and the rules that turn them into map layer visibility and opacity.
 * Keep ``roleVisible`` and ``capOpacity`` in sync with ``role_visible`` and ``cap_opacity``
 * in GeoLayers (apps/layers/share_style.py); role_visibility.json and opacity.json in
 * sdk_tests check both sides.
 */
import { readObject, storageKeys, writeObject } from './storage.js'

const DISPLAY_FIELDS = ['visible', 'show_labels', 'show_icons', 'opacity']

/** Fields an edit key can save: map links save all four, layer links labels and icons. */
export function savableFields(kind) {
  return kind === 'map' ? DISPLAY_FIELDS : ['show_labels', 'show_icons']
}

export function roleVisible(role, display) {
  if (!display?.visible) return false
  if (role === 'label') return Boolean(display.show_labels)
  if (role === 'marker-dot' || role === 'marker-icon') return Boolean(display.show_icons)
  if (role === 'marker-plain') return !display.show_icons
  return true
}

/** ``full`` (a number, or a zoom interpolate of numbers) with no value above ``opacity``. */
export function capOpacity(full, opacity) {
  if (!Array.isArray(full)) return Math.min(full, opacity)
  return full.map((part, i) => (i >= 4 && i % 2 === 0 ? Math.min(part, opacity) : part))
}

/** Layer entries from the document metadata, in draw order (bottom first). */
export function documentLayers(doc) {
  const layers = doc?.metadata?.['geolayers:layers']
  return Array.isArray(layers) ? layers : []
}

/** Merge per-layer overrides (``{ [id]: {field: value} }``) over the document's state. */
export function withOverrides(layers, overrides) {
  return layers.map((layer) => {
    const override = overrides?.[layer.id]
    if (!override) return layer
    return { ...layer, ...override, opacity: override.opacity ?? layer.opacity }
  })
}

/** The public shape handed to ``onLayersChange`` / ``getLayers()``. */
export function publicLayer(layer) {
  return {
    id: layer.id,
    name: layer.name,
    geometryType: layer.geometry_type,
    visible: Boolean(layer.visible),
    showLabels: Boolean(layer.show_labels),
    showIcons: Boolean(layer.show_icons),
    opacity: layer.opacity ?? null,
    effectiveOpacity: layer.opacity ?? layer.effective_opacity ?? 1,
    hasLabels: Boolean(layer.has_labels),
    hasIcons: Boolean(layer.has_icons),
  }
}

/** Switches changed on this device for one link (no edit key), kept between visits. */
export function loadLocalOverrides(token) {
  return token ? readObject(storageKeys.display(token)) : {}
}

export function saveLocalOverrides(token, overrides) {
  if (token) writeObject(storageKeys.display(token), overrides)
}
