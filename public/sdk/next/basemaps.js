/** Basemaps drawn under share links. GeoLayers names one of these in ``geolayers:basemap``. */

// Same free glyph server GeoLayers puts in share documents (MAPLIBRE_GLYPHS).
const GLYPHS_URL = 'https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf'

export const BASEMAPS = [
  {
    id: 'streets',
    label: 'Streets',
    tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
    attribution: '&copy; OpenStreetMap contributors',
  },
  {
    id: 'satellite',
    label: 'Satellite',
    tiles: ['https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'],
    attribution: 'Source: Esri, Maxar, Earthstar Geographics',
  },
]

export const DEFAULT_BASEMAP = 'streets'
export const DEFAULT_CENTER = [46.727866, 24.72358]
export const DEFAULT_ZOOM = 9.5

const layerId = (id) => `basemap-${id}`

export function buildBasemapStyle(active = DEFAULT_BASEMAP) {
  return {
    version: 8,
    glyphs: GLYPHS_URL,
    sources: Object.fromEntries(
      BASEMAPS.map((def) => [
        layerId(def.id),
        { type: 'raster', tiles: def.tiles, tileSize: 256, attribution: def.attribution },
      ]),
    ),
    layers: BASEMAPS.map((def) => ({
      id: layerId(def.id),
      type: 'raster',
      source: layerId(def.id),
      layout: { visibility: def.id === active ? 'visible' : 'none' },
    })),
  }
}

export function showBasemap(map, active) {
  BASEMAPS.forEach((def) => {
    if (map.getLayer(layerId(def.id))) {
      map.setLayoutProperty(layerId(def.id), 'visibility', def.id === active ? 'visible' : 'none')
    }
  })
}

export const isBasemap = (id) => BASEMAPS.some((def) => def.id === id)
