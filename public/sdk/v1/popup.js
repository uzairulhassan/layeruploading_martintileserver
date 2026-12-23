/**
 * Click-to-inspect popups. ``featurePopupContent`` is also used by GeoLayers' own map
 * builder (static/js/sdk_shared.js), so both show a feature the same way.
 */
import { h } from './dom.js'

const SKIP_FEATURE_KEYS = new Set([
  'geom',
  'geometry',
  'gid',
  'ogc_fid',
  'fid',
  'objectid',
  'object_id',
  'id',
  'kml_color',
  'kml_stroke',
  'kml_width',
  'kml_fill',
  'kml_outline',
])

const MAX_POPUP_FIELDS = 8

function isBlankValue(value) {
  return value == null || (typeof value === 'string' && value.trim() === '')
}

/** Simple label: road_name → Road name */
function simpleFieldLabel(name) {
  const spaced = String(name || '')
    .trim()
    .replace(/[_-]+/g, ' ')
    .replace(/\s+/g, ' ')
  if (!spaced) return ''
  const lower = spaced.toLowerCase()
  return lower.charAt(0).toUpperCase() + lower.slice(1)
}

function formatAttrValue(value) {
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (typeof value === 'number' && Number.isFinite(value)) {
    return Number.isInteger(value) ? String(value) : String(Math.round(value * 1e4) / 1e4)
  }
  return String(value ?? '').trim()
}

function propertyByName(properties, fieldName) {
  if (!properties || !fieldName) return undefined
  if (Object.prototype.hasOwnProperty.call(properties, fieldName)) return properties[fieldName]
  const wanted = String(fieldName).toLowerCase()
  const match = Object.keys(properties).find((key) => key.toLowerCase() === wanted)
  return match === undefined ? undefined : properties[match]
}

function pickTitleField(properties, layer) {
  const labelField = layer?.label_field
  if (labelField && !isBlankValue(propertyByName(properties, labelField))) return labelField
  return (
    Object.keys(properties || {}).find(
      (key) => /^(name|title|label)$/i.test(key) && !isBlankValue(properties[key]),
    )
    || Object.keys(properties || {}).find(
      (key) => /name|title|label/i.test(key) && !isBlankValue(properties[key]),
    )
    || null
  )
}

function orderedAttributeEntries(properties, layer, skipKeys) {
  const skip = new Set([...SKIP_FEATURE_KEYS, ...skipKeys].map((key) => String(key).toLowerCase()))
  const seen = new Set()
  const entries = []

  const push = (name, value) => {
    const key = name.toLowerCase()
    if (!name || skip.has(key) || seen.has(key) || isBlankValue(value)) return
    if (key.startsWith('kml_')) return
    seen.add(key)
    entries.push([name, value])
  }

  ;(layer?.attribute_schema || []).forEach((col) => {
    if (col?.name) push(col.name, propertyByName(properties, col.name))
  })
  Object.keys(properties || {}).forEach((name) => push(name, properties[name]))
  return entries.slice(0, MAX_POPUP_FIELDS)
}

/** The popup's content for one feature. ``layer`` is ``{ name, attribute_schema, label_field }``. */
export function featurePopupContent(properties, layer) {
  const titleField = pickTitleField(properties, layer)
  const title = titleField ? formatAttrValue(propertyByName(properties, titleField)) : ''
  const rows = orderedAttributeEntries(properties, layer, titleField ? [titleField] : [])
  return h(
    'div',
    { class: 'feature-popup' },
    h('p', { class: 'feature-popup-layer' }, layer?.name || 'Layer'),
    title && h('p', { class: 'feature-popup-title' }, title),
    rows.length
      ? h(
          'div',
          { class: 'feature-popup-attrs' },
          rows.map(([name, value]) =>
            h(
              'div',
              { class: 'feature-popup-row' },
              h('span', { class: 'feature-popup-key' }, simpleFieldLabel(name)),
              h('span', { class: 'feature-popup-val' }, formatAttrValue(value)),
            ),
          ),
        )
      : h('p', { class: 'feature-popup-empty' }, 'No details'),
  )
}

const GAP = 14 // between the clicked spot and the popup's edge
const MARGIN = 8 // kept clear of the map's edges

/**
 * Shows a popup in ``root`` when a feature is clicked. It is plain HTML placed with
 * ``map.project``, so it does not depend on the host app's copy of the map library.
 * ``featureAt(point)`` returns ``{ properties, info }`` or ``null``.
 */
export class FeaturePopup {
  constructor(map, root, featureAt) {
    this.map = map
    this.root = root
    this.node = null
    this.lngLat = null
    this.pointing = false
    this.listeners = {
      click: (event) => {
        const hit = featureAt(event.point)
        if (hit) this.open(event.lngLat, featurePopupContent(hit.properties, hit.info))
        else this.close()
      },
      mousemove: (event) => this.setPointer(Boolean(featureAt(event.point))),
      mouseout: () => this.setPointer(false),
      move: () => this.place(),
      resize: () => this.place(),
    }
    this.onKeyDown = (event) => {
      if (event.key === 'Escape') this.close()
    }
    Object.entries(this.listeners).forEach(([type, listener]) => map.on(type, listener))
    document.addEventListener('keydown', this.onKeyDown)
  }

  /** Only touches the cursor when it changes, so a host app's own cursors survive. */
  setPointer(pointing) {
    if (pointing === this.pointing) return
    this.pointing = pointing
    this.map.getCanvas().style.cursor = pointing ? 'pointer' : ''
  }

  open(lngLat, content) {
    this.close()
    this.lngLat = lngLat
    this.node = h(
      'div',
      { class: 'feature-popup-wrap' },
      content,
      h('button', { type: 'button', class: 'feature-popup-close', 'aria-label': 'Close', onclick: () => this.close() }, '×'),
    )
    this.root.append(this.node)
    this.place()
  }

  place() {
    if (!this.node) return
    const { x, y } = this.map.project(this.lngLat)
    const { offsetWidth: width, offsetHeight: height } = this.node
    const inside = x >= 0 && y >= 0 && x <= this.root.clientWidth && y <= this.root.clientHeight
    this.node.style.visibility = inside ? '' : 'hidden'
    const left = Math.max(MARGIN, Math.min(x - width / 2, this.root.clientWidth - width - MARGIN))
    const below = y - height - GAP < MARGIN
    this.node.classList.toggle('is-below', below)
    this.node.style.setProperty('--tip-x', `${Math.max(16, Math.min(x - left, width - 16))}px`)
    this.node.style.transform = `translate(${left}px, ${below ? y + GAP : y - height - GAP}px)`
  }

  close() {
    this.node?.remove()
    this.node = null
  }

  destroy() {
    this.close()
    this.setPointer(false)
    Object.entries(this.listeners).forEach(([type, listener]) => this.map.off(type, listener))
    document.removeEventListener('keydown', this.onKeyDown)
  }
}
