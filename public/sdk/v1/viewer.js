/**
 * Joins one share link (session.js), one map (overlay.js) and the controls around it.
 * ``ownsMap``: we made the map (createMap), as opposed to drawing on the host app's (attach).
 */
import { BASEMAPS, DEFAULT_BASEMAP, isBasemap, showBasemap } from './basemaps.js'
import { h } from './dom.js'
import { publicLayer } from './layer-state.js'
import { Overlay } from './overlay.js'
import { LayerPanel } from './panel.js'
import { FeaturePopup } from './popup.js'
import { ShareSession } from './session.js'
import { SettingsDialog } from './settings.js'
import { readObject, readText, storageKeys, writeObject, writeText } from './storage.js'

const LOGO = new URL('geotrak-logo.png', import.meta.url).href
const CORNERS = ['top-left', 'top-right', 'bottom-left', 'bottom-right']

const DEFAULTS = {
  refreshInterval: 30000,
  popups: true,
  showLayerPanel: true,
  panelPosition: 'bottom-left',
  panelContainer: null,
  onLayersChange: null,
  onError: null,
}

const OWN_MAP_DEFAULTS = {
  ...DEFAULTS,
  fitToLink: true,
  showBrand: true,
  showSettings: true,
  showBasemaps: true,
  basemapPosition: 'top-right',
  basemapContainer: null,
  onShareUrlChange: null,
}

const HOST_MAP_DEFAULTS = { ...DEFAULTS, fitToLink: false, beforeId: null, labelFont: null }

function boundsOf(raw) {
  if (!Array.isArray(raw) || raw.length !== 4 || !raw.every(Number.isFinite)) return null
  const [minx, miny, maxx, maxy] = raw
  return maxx > minx && maxy > miny ? [[minx, miny], [maxx, maxy]] : null
}

function rememberedRawTiles() {
  const saved = readObject(storageKeys.rawTiles)
  return { sourceLayer: String(saved.sourceLayer || ''), geometry: String(saved.geometry || 'line') }
}

export class Viewer {
  constructor({ map, root, options, ownsMap }) {
    this.map = map
    this.root = root
    this.ownsMap = ownsMap
    this.given = {}
    this.resolveOptions(options) // a mistake in the options shows before anything is drawn
    this.basemap = DEFAULT_BASEMAP
    this.framedToken = ''
    this.layersShown = null
    this.dismissed = null // the error the user closed
    this.dialog = null

    this.session = new ShareSession({
      onChange: () => this.render(),
      onError: (error) => {
        if (this.options.onError) this.options.onError(error)
        else console.warn('GeoLayers:', error.message)
      },
    })
    this.overlay = new Overlay(map, () => this.options)
    this.panel = new LayerPanel((id, patch) => this.session.change(id, patch).catch(() => {})) // reported by the session
    if (ownsMap) {
      this.buildMapControls()
      map.once('style.load', () => showBasemap(map, this.basemap))
    }
    this.setOptions(options)
  }

  // ---- options

  resolveOptions(given) {
    const set = Object.fromEntries(Object.entries(given).filter(([, value]) => value !== undefined))
    const options = { ...(this.ownsMap ? OWN_MAP_DEFAULTS : HOST_MAP_DEFAULTS), ...set }
    ;['panelPosition', 'basemapPosition'].forEach((name) => {
      if (name in options && !CORNERS.includes(options[name])) {
        throw new Error(`GeoLayers: ${name} must be one of ${CORNERS.join(', ')}.`)
      }
    })
    return options
  }

  /** Change any option at any time; ``undefined`` goes back to the default. */
  setOptions(patch) {
    const before = this.options || {}
    const given = { ...this.given, ...patch }
    this.options = this.resolveOptions(given)
    this.given = given

    if (this.options.refreshInterval !== before.refreshInterval) this.session.poll(this.options.refreshInterval)
    if (this.options.popups !== before.popups) this.setPopups(this.options.popups)
    this.placeControls()

    if (!this.started || this.options.shareUrl !== before.shareUrl || this.options.editKey !== before.editKey) {
      this.started = true
      this.openFromOptions()
    }
    this.render()
  }

  /** Without a ``shareUrl``, a ready-made map opens the link last pasted on this device. */
  openFromOptions() {
    const { shareUrl, editKey } = this.options
    const remembered = shareUrl === undefined && this.ownsMap
    this.open((remembered ? readText(storageKeys.shareUrl) : shareUrl) || '', editKey, remembered ? rememberedRawTiles() : null)
  }

  open(url, editKey, raw) {
    if (url !== this.session.url) this.popup?.close()
    this.session.open(url, raw)
    const token = this.session.link?.token
    this.session.setKey(editKey ?? (this.ownsMap && token ? readText(storageKeys.editKey(token)) : ''))
  }

  setPopups(on) {
    this.popup?.destroy()
    this.popup = on ? new FeaturePopup(this.map, this.root, (point) => this.overlay.featureAt(point)) : null
  }

  // ---- controls

  buildMapControls() {
    this.brand = h(
      'div',
      { class: 'map-brand', 'aria-label': 'GeoTrak Maps' },
      h('img', { src: LOGO, alt: 'GeoTrak', class: 'map-brand-logo geotrak-logo-on-light' }),
      h('span', { class: 'map-brand-title' }, 'GeoTrak Maps'),
    )
    this.basemapButtons = BASEMAPS.map(({ id, label }) =>
      h('button', { type: 'button', class: 'basemap-chip', onclick: () => this.setBasemap(id) }, label),
    )
    this.basemaps = h(
      'div',
      { class: 'map-toolbar' },
      h('div', { class: 'basemap-switcher', 'aria-label': 'Basemap' }, this.basemapButtons),
    )
    this.settings = h(
      'div',
      { class: 'settings-fab' },
      h(
        'button',
        { type: 'button', class: 'settings-trigger', 'aria-label': 'Open settings', onclick: () => this.openSettings() },
        h('span', { class: 'settings-icon', 'aria-hidden': 'true' }, '⚙'),
      ),
    )
    this.noticeText = h('span')
    this.notice = h(
      'div',
      { class: 'map-notice', role: 'alert' },
      this.noticeText,
      h(
        'button',
        {
          type: 'button',
          class: 'map-notice-close',
          'aria-label': 'Dismiss',
          onclick: () => {
            this.dismissed = this.session.status
            this.render()
          },
        },
        '✕',
      ),
    )
  }

  placeControls() {
    const { options } = this
    this.place(this.panel.node, options.showLayerPanel, options.panelContainer, options.panelPosition)
    if (!this.ownsMap) return
    this.place(this.basemaps, options.showBasemaps, options.basemapContainer, options.basemapPosition)
    this.place(this.brand, options.showBrand)
    this.place(this.settings, options.showSettings)
  }

  /** Put a control in its corner of the map, in the host app's ``container``, or nowhere. */
  place(node, shown, container = null, corner = null) {
    const wrapper = node.parentElement?.classList.contains('is-detached') ? node.parentElement : null
    const parent = !shown ? null : container || this.root
    if (corner) CORNERS.forEach((name) => node.classList.toggle(`at-${name}`, name === corner))
    if (parent === (wrapper || node).parentElement) return
    node.remove()
    wrapper?.remove()
    if (parent === this.root) parent.append(node)
    else parent?.append(h('div', { class: 'map-screen is-detached' }, node))
  }

  setBasemap(id) {
    if (!isBasemap(id)) throw new Error(`GeoLayers: basemap must be one of ${BASEMAPS.map((def) => def.id).join(', ')}.`)
    this.basemap = id
    showBasemap(this.map, id)
    this.render()
  }

  openSettings() {
    const { shareUrl, editKey } = this.options
    this.dialog = new SettingsDialog({
      url: this.session.url,
      editKey: editKey === undefined ? this.session.key : '',
      raw: rememberedRawTiles(),
      fixedUrl: shareUrl !== undefined,
      fixedKey: editKey !== undefined,
      onOpen: (url, key, raw) => {
        this.openPasted(url, key, raw)
        this.closeSettings()
      },
      onClear: () => {
        this.session.forgetLocalChanges()
        if (this.session.link && editKey === undefined) writeText(storageKeys.editKey(this.session.link.token), '')
        this.openPasted('', '', null)
        this.session.setStatus('warning', 'Cleared. Showing the basemap only.')
      },
      onStatus: (type, message) => this.session.setStatus(type, message),
      onClose: () => this.closeSettings(),
    })
    this.dialog.update(this.session)
    this.root.append(this.dialog.node)
    this.dialog.focus()
  }

  closeSettings() {
    this.dialog?.node.remove()
    this.dialog = null
    this.render()
  }

  /** Open what the user pasted, and remember it on this device. */
  openPasted(url, key, raw) {
    writeText(storageKeys.shareUrl, url)
    if (raw) writeObject(storageKeys.rawTiles, raw)
    this.framedToken = '' // reopening a link frames it again
    this.open(url, this.options.editKey ?? key, raw)
    if (this.session.link && this.options.editKey === undefined) writeText(storageKeys.editKey(this.session.link.token), key)
    this.options.onShareUrlChange?.(url)
  }

  // ---- state to screen

  render() {
    const { session, options } = this
    if (!options) return
    const { doc, layers, editing, status } = session

    if (session.raw) this.overlay.showRawTiles(session.url, session.raw)
    else if (doc) this.overlay.showDocument(doc, layers)
    else this.overlay.clear()
    if (!doc && !session.raw) this.popup?.close()
    if (doc) this.frame(doc)

    this.panel.update({ title: doc?.name, layers, saving: editing, canSetOpacity: editing && session.kind === 'map' })
    if (this.ownsMap) {
      this.basemapButtons.forEach((button, i) =>
        button.classList.toggle('basemap-chip-active', BASEMAPS[i].id === this.basemap),
      )
      this.dialog?.update(session)
      this.noticeText.textContent = status.message
      this.place(this.notice, status.type === 'error' && status !== this.dismissed && !this.dialog)
    }

    const publicLayers = layers.map(publicLayer)
    const key = JSON.stringify(publicLayers)
    if (key !== this.layersShown) {
      this.layersShown = key
      options.onLayersChange?.(publicLayers)
    }
  }

  /** The first time a link is shown: its basemap and viewport. */
  frame(doc) {
    const { token } = this.session.link
    if (this.framedToken === token) return
    this.framedToken = token
    const meta = doc.metadata
    if (this.ownsMap && isBasemap(meta['geolayers:basemap'])) {
      this.basemap = meta['geolayers:basemap']
      showBasemap(this.map, this.basemap)
    }
    if (!this.options.fitToLink) return
    const view = meta['geolayers:viewport'] || {}
    const bounds = boundsOf(meta['geolayers:bounds'])
    if (view.saved && view.center) this.map.jumpTo({ center: view.center, zoom: view.zoom })
    else if (bounds) this.map.fitBounds(bounds, { padding: 56, maxZoom: 14, duration: 0 })
  }

  remove() {
    if (this.removed) return
    this.removed = true
    this.session.close()
    try {
      this.popup?.destroy()
      this.overlay.destroy()
    } catch {
      /* the host app removed its map first */
    }
    this.place(this.panel.node, false)
    if (this.ownsMap) {
      this.place(this.basemaps, false)
      this.map.remove()
    }
    this.root.remove()
  }

  // ---- what the host app gets

  handle() {
    const { session } = this
    const change = (field) => (id, on) => session.change(id, { [field]: Boolean(on) })
    return {
      map: this.map,
      getLayers: () => session.layers.map(publicLayer),
      setLayerVisible: change('visible'),
      setLabelsVisible: change('show_labels'),
      setIconsVisible: change('show_icons'),
      setLayerOpacity: (id, opacity) => session.change(id, { opacity: opacity === null ? null : Number(opacity) }),
      refresh: () => session.refresh(),
      canSave: () => session.editing,
      setOptions: (options) => this.setOptions(options),
      remove: () => this.remove(),
      ...(this.ownsMap && { setBasemap: (id) => this.setBasemap(id) }),
    }
  }
}
