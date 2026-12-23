import { ensureGeoLayersIcons } from './icons.js'
import { roleVisible } from './layer-state.js'

const RAW_COLOR = '#686d75'

const layerIdOf = (spec) => spec.metadata?.['geolayers:layer_id'] || ''
const roleOf = (spec) => spec.metadata?.['geolayers:role'] || ''
const isDrawn = (spec) => spec?.id && spec.source && spec.type !== 'raster' && layerIdOf(spec)
const isPointMarker = (spec) => spec.type === 'circle' || (spec.type === 'symbol' && Boolean(spec.layout?.['icon-image']))

const differs = (a, b) => JSON.stringify(a ?? null) !== JSON.stringify(b ?? null)

function structure(spec) {
  const { paint: _paint, layout: _layout, ...rest } = spec
  return rest
}

let overlays = 0

/**
 * Draws one share document (or raw tiles) on one MapLibre map and keeps it in step with
 * later documents and switches. The map may belong to the host app, so:
 * ids are prefixed, layers keep their place under what the host draws above them, and
 * everything is drawn again if the host replaces the map's style.
 */
export class Overlay {
  /** ``options()`` returns the current ``{ beforeId, labelFont }``. */
  constructor(map, options) {
    this.map = map
    this.options = options
    this.prefix = `geolayers-${++overlays}-`
    this.wanted = null // { doc, layers } or { raw }
    this.lastAbove = undefined
    this.forget()
    this.onStyle = () => {
      if (this.wanted && !this.isDrawn()) this.draw()
    }
    map.on('style.load', this.onStyle)
    map.on('styledata', this.onStyle)
  }

  forget() {
    this.sourceIds = []
    this.sourcesKey = ''
    this.specs = [] // drawn style layers, in draw order
    this.hitOwner = new Map() // clickable layer id -> GeoLayers layer id
  }

  isDrawn() {
    return this.sourceIds.length > 0 && Boolean(this.map.getSource(this.sourceIds[0]))
  }

  /** The style's layers, or ``null`` while the map has no style to draw on. */
  styleLayers() {
    try {
      return this.map.getStyle()?.layers || null
    } catch {
      return null
    }
  }

  showDocument(doc, layers) {
    this.wanted = { doc, layers }
    this.draw()
  }

  /** A plain vector tile URL (not a share link): one grey layer, no styling or switches. */
  showRawTiles(url, { sourceLayer, geometry }) {
    this.wanted = { raw: { url, sourceLayer, geometry } }
    this.draw()
  }

  clear() {
    this.wanted = null
    const styleLayers = this.styleLayers()
    if (styleLayers) this.remove(styleLayers)
  }

  draw() {
    const styleLayers = this.styleLayers()
    if (!styleLayers) return // drawn on the next style event
    if (!this.isDrawn()) this.forget()
    if (this.wanted.raw) this.drawRaw(this.wanted.raw, styleLayers)
    else this.drawDocument(this.wanted.doc, styleLayers)
  }

  /** The host layer to stay below: the ``beforeId`` option, else whatever was above us last time. */
  layerAbove() {
    return [this.options().beforeId, this.lastAbove].find((id) => id && this.map.getLayer(id))
  }

  remove(styleLayers) {
    const { map } = this
    const top = styleLayers.findLastIndex(({ id }) => id.startsWith(this.prefix))
    if (top !== -1) this.lastAbove = styleLayers[top + 1]?.id
    ;[...this.hitOwner.keys(), ...this.specs.map((spec) => spec.id)].forEach((id) => {
      if (map.getLayer(id)) map.removeLayer(id)
    })
    this.sourceIds.forEach((id) => {
      if (map.getSource(id)) map.removeSource(id)
    })
    this.forget()
  }

  /** The document's vector sources and layers, with our ids and the host's label font. */
  prepare(doc) {
    const { labelFont } = this.options()
    const sources = Object.entries(doc.sources || {}).filter(([, source]) => source?.type === 'vector')
    const specs = doc.layers.filter(isDrawn).map((spec) => ({
      ...spec,
      id: this.prefix + spec.id,
      source: this.prefix + spec.source,
      ...(labelFont && spec.layout?.['text-font'] ? { layout: { ...spec.layout, 'text-font': labelFont } } : {}),
    }))
    return { sources: Object.fromEntries(sources.map(([id, source]) => [this.prefix + id, source])), specs }
  }

  /**
   * A new revision that only changes paint or switches is applied in place; anything
   * structural (layers added, removed, reordered) is drawn again.
   */
  drawDocument(doc, styleLayers) {
    const { map } = this
    const { sources, specs } = this.prepare(doc)
    const sourcesKey = JSON.stringify(sources)
    const sameShape =
      sourcesKey === this.sourcesKey &&
      specs.length === this.specs.length &&
      specs.every((spec, i) => !differs(structure(spec), structure(this.specs[i])))

    ensureGeoLayersIcons(map, doc.metadata['geolayers:required_icons'] || [])

    if (sameShape) {
      specs.forEach((spec, i) => this.patch(this.specs[i], spec))
    } else {
      this.remove(styleLayers)
      const above = this.layerAbove()
      if (doc.glyphs && !map.getStyle().glyphs) map.setGlyphs(doc.glyphs)
      Object.entries(sources).forEach(([id, source]) => map.addSource(id, source))
      specs.forEach((spec) => {
        map.addLayer(spec, above)
        this.addHitLayer(spec, above)
      })
      this.sourceIds = Object.keys(sources)
      this.sourcesKey = sourcesKey
    }
    this.specs = specs
    this.applySwitches()
  }

  patch(before, after) {
    const { map } = this
    const changed = (a = {}, b = {}) => Object.keys({ ...a, ...b }).filter((key) => differs(a[key], b[key]))
    changed(before.paint, after.paint).forEach((key) => map.setPaintProperty(after.id, key, after.paint?.[key]))
    changed(before.layout, after.layout)
      .filter((key) => key !== 'visibility')
      .forEach((key) => map.setLayoutProperty(after.id, key, after.layout?.[key]))
  }

  /** Lines and points are thin: an invisible wider layer takes their clicks. */
  addHitLayer(spec, above) {
    const isLine = spec.type === 'line'
    if (!isLine && !isPointMarker(spec)) return
    // A point layer draws as dot + icon (+ plain dot); they share one hit area.
    const id = isLine ? `${spec.id}__hit` : `${spec.source}__point-hit`
    if (this.hitOwner.has(id)) return
    this.map.addLayer(
      {
        id,
        source: spec.source,
        'source-layer': spec['source-layer'],
        ...(isLine
          ? { type: 'line', paint: { 'line-width': 16, 'line-opacity': 0 } }
          : { type: 'circle', paint: { 'circle-radius': 16, 'circle-opacity': 0, 'circle-stroke-width': 0 } }),
      },
      above,
    )
    this.hitOwner.set(id, layerIdOf(spec))
  }

  applySwitches() {
    const switches = new Map(this.wanted.layers.map((layer) => [layer.id, layer]))
    const show = (id, visible) => this.map.setLayoutProperty(id, 'visibility', visible ? 'visible' : 'none')
    this.specs.forEach((spec) => show(spec.id, roleVisible(roleOf(spec), switches.get(layerIdOf(spec)))))
    this.hitOwner.forEach((owner, id) => show(id, Boolean(switches.get(owner)?.visible)))
  }

  drawRaw({ url, sourceLayer, geometry }, styleLayers) {
    const sourcesKey = JSON.stringify({ url, sourceLayer, geometry })
    if (sourcesKey === this.sourcesKey) return
    const { map } = this
    this.remove(styleLayers)
    const above = this.layerAbove()
    const source = `${this.prefix}raw`
    map.addSource(source, { type: 'vector', tiles: [url], minzoom: 0, maxzoom: 22 })
    const add = (type, paint, layout = {}) => {
      const id = `${source}-${type}`
      map.addLayer({ id, type, source, 'source-layer': sourceLayer, paint, layout }, above)
      this.hitOwner.set(id, '')
    }
    if (geometry === 'circle') {
      add('circle', { 'circle-color': RAW_COLOR, 'circle-radius': 5, 'circle-opacity': 0.85 })
    } else if (geometry === 'fill') {
      add('fill', { 'fill-color': RAW_COLOR, 'fill-opacity': 0.35 })
      add('line', { 'line-color': RAW_COLOR, 'line-width': 1.5 })
    } else {
      add('line', { 'line-color': RAW_COLOR, 'line-width': 2 }, { 'line-cap': 'round', 'line-join': 'round' })
    }
    this.sourceIds = [source]
    this.sourcesKey = sourcesKey
  }

  /** ``{ properties, info }`` of the topmost feature at a screen point, or ``null``. */
  featureAt(point) {
    const ids = [...this.hitOwner.keys()].filter((id) => this.map.getLayer(id))
    const feature = ids.length ? this.map.queryRenderedFeatures(point, { layers: ids })[0] : null
    if (!feature) return null
    const { raw, layers } = this.wanted
    const info = raw ? { name: raw.sourceLayer } : layers.find((layer) => layer.id === this.hitOwner.get(feature.layer.id))
    return { properties: feature.properties, info: info || {} }
  }

  destroy() {
    this.map.off('style.load', this.onStyle)
    this.map.off('styledata', this.onStyle)
    this.clear()
  }
}
