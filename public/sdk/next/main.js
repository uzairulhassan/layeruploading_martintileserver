import { buildBasemapStyle, DEFAULT_CENTER, DEFAULT_ZOOM } from './basemaps.js'
import { loadScript, loadStylesheet } from './dom.js'
import { Viewer } from './viewer.js'

const asset = (path) => new URL(path, import.meta.url).href

const MAPLIBRE = asset('../vendor/maplibre-gl-5.24.2/maplibre-gl')
const RTL_TEXT_PLUGIN = asset('../vendor/mapbox-gl-rtl-text-0.4.0/mapbox-gl-rtl-text.js')

let maplibre = null

/** Our own MapLibre, loaded once. A copy the host app has on ``window`` is left in place. */
function loadMaplibre() {
  maplibre ??= (async () => {
    const hosts = Object.getOwnPropertyDescriptor(window, 'maplibregl')
    try {
      await loadScript(`${MAPLIBRE}.js`)
      const lib = window.maplibregl
      // Lazy: only downloaded the first time a map shows right-to-left text.
      lib.setRTLTextPlugin(RTL_TEXT_PLUGIN, true).catch((error) => {
        console.warn('GeoLayers: Arabic label shaping is unavailable.', error)
      })
      return lib
    } catch (error) {
      maplibre = null // try again on the next call
      throw error
    } finally {
      if (hosts) Object.defineProperty(window, 'maplibregl', hosts)
      else delete window.maplibregl
    }
  })()
  return maplibre
}

function resolveElement(target) {
  const element = typeof target === 'string' ? document.querySelector(target) : target
  if (!(element instanceof Element)) throw new Error('GeoLayers.createMap needs an element or a selector that matches one.')
  return element
}

/** Show a ready-made map inside ``target`` (an element or a CSS selector). */
export async function createMap(target, options = {}) {
  const element = resolveElement(target)
  const [maplibregl] = await Promise.all([
    loadMaplibre(),
    loadStylesheet(`${MAPLIBRE}.css`),
    loadStylesheet(asset('geolayers.css')),
  ])

  const root = document.createElement('div')
  root.className = 'map-screen'
  const container = document.createElement('div')
  container.className = 'map-view'
  root.append(container)
  element.append(root)

  let map = null
  try {
    map = new maplibregl.Map({
      container,
      center: DEFAULT_CENTER,
      zoom: DEFAULT_ZOOM,
      minZoom: 2,
      maxZoom: 19,
      attributionControl: false,
      style: buildBasemapStyle(),
    })
    map.addControl(new maplibregl.NavigationControl(), 'top-left')
    map.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-right')
    const viewer = new Viewer({ map, root, options, ownsMap: true })
    return { ...viewer.handle(), maplibregl }
  } catch (error) {
    map?.remove() // no WebGL, or a mistake in the options
    root.remove()
    throw error
  }
}

/** Add a share link's layers to a MapLibre map the host app already has. */
export async function attach(map, options = {}) {
  if (typeof map?.addLayer !== 'function' || typeof map.getContainer !== 'function') {
    throw new Error('GeoLayers.attach needs a MapLibre map. For other map libraries, use GeoLayers.createMap.')
  }
  await loadStylesheet(asset('geolayers.css'))
  const root = document.createElement('div')
  root.className = 'map-screen is-overlay'
  map.getContainer().append(root)
  try {
    return new Viewer({ map, root, options, ownsMap: false }).handle()
  } catch (error) {
    root.remove()
    throw error
  }
}
