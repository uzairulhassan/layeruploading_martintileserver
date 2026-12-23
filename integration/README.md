# Show GeoLayers maps in your app

Your app loads one script from GeoLayers and opens a **share link** with it. New features and
fixes arrive on their own the next time your page loads. There are no files to update.

You need:

- the script address: `http://139.162.60.105:8081/sdk/v1/geolayers.js`
- a share link: `http://139.162.60.105:8081/s/…`
- an edit key (`glk_…`), only if your users may save layer changes back to GeoLayers

## Any web app

```html
<div id="map" style="height: 600px"></div>
<script src="http://139.162.60.105:8081/sdk/v1/geolayers.js"></script>
<script>
  GeoLayers.createMap('#map', { shareUrl: 'http://139.162.60.105:8081/s/…' })
    .then((map) => { /* see Methods */ })
    .catch((error) => console.warn(error.message))
</script>
```

The map fills its element, so give the element a height.

## React

Copy `GeoTrakMap.jsx` into your app. It needs only React.

```jsx
import { GeoTrakMap } from './GeoTrakMap'

<div style={{ height: 600 }}>
  <GeoTrakMap ref={mapRef} shareUrl="http://139.162.60.105:8081/s/…" onLayersChange={setLayers} />
</div>
```

Every option below is a prop, and `sdkUrl` changes the script address. The methods are on the ref (`mapRef.current.setLayerVisible(id, false)`),
and `mapRef.current.getHandle()` gives everything else, such as `map`. `onReady(handle)` is called once the
map is there. If GeoLayers can't be reached, `onError` is called, the rest of your app keeps
working, and the map appears when GeoLayers is back.

**Moving from the `geotrak-maps` folder?** Delete the folder, add `GeoTrakMap.jsx` and change the
import. Props and ref methods are the same. `maplibre-gl` can go too, unless your app uses it itself.

## On a map your app already has

If your app has its own MapLibre GL JS map, add the layers to it instead:

```js
const layers = await GeoLayers.attach(map, { shareUrl, beforeId: 'my-first-layer' })
```

- **Your own content stays on top.** Markers always do. For map layers added before `attach`, pass the
  lowest one as `beforeId`; layers you add later go on top by themselves.
- **Your map's view is left alone** unless you pass `fitToLink: true`.
- **Label fonts** come from your map's `glyphs` server. If it has no `Noto Sans Regular`, name a font it does have:
  `labelFont: ['Open Sans Regular']`. A map without `glyphs` gets one set.
- **Arabic labels** need MapLibre's right-to-left plugin, once per page:
  `maplibregl.setRTLTextPlugin('http://139.162.60.105:8081/sdk/vendor/mapbox-gl-rtl-text-0.4.0/mapbox-gl-rtl-text.js', true)`

With Google Maps, Leaflet or another library, use `createMap`.

## Options

| Option | Default | What it does |
| --- | --- | --- |
| `shareUrl` | none | The share link to open. Without it, `createMap` lets the user paste one and remembers it on the device |
| `editKey` | none | The link's edit key. Without it, `createMap` lets the user enter one |
| `refreshInterval` | `30000` | How often to check GeoLayers for changes, in ms. `0` turns it off |
| `popups` | `true` | Show a feature's details when it is clicked. Turn off if it clashes with your own clicks |
| `showLayerPanel` | `true` | The built-in layer panel. Turn off to use your own buttons with the methods below |
| `panelPosition` | `'bottom-left'` | `'top-left'`, `'top-right'`, `'bottom-left'` or `'bottom-right'` |
| `panelContainer` | none | An element of your page to put the panel in, instead of on the map |
| `fitToLink` | `true` (`attach`: `false`) | Move the map to the link's view when it opens |
| `onLayersChange(layers)` | none | Called with every layer's state after any change |
| `onError(error)` | none | A link failed to open or was revoked, or a save failed |

Only for `createMap` and React:

| Option | Default | What it does |
| --- | --- | --- |
| `showBrand` | `true` | The GeoTrak logo |
| `showSettings` | `true` | The settings button, for pasting a link and key |
| `showBasemaps` | `true` | The Streets / Satellite buttons |
| `basemapPosition` | `'top-right'` | A corner, as for `panelPosition`. Use a different corner from the panel |
| `basemapContainer` | none | An element of your page to put the buttons in |
| `onShareUrlChange(url)` | none | The user opened or cleared a link in settings |

Only for `attach`: `beforeId` and `labelFont`, described above.

## Methods

Both functions return a promise of an object with:

| Method | What it does |
| --- | --- |
| `getLayers()` | All layers, bottom first |
| `setLayerVisible(id, on)` | Show or hide a layer |
| `setLabelsVisible(id, on)` | Show or hide its labels |
| `setIconsVisible(id, on)` | Icons, or plain dots |
| `setLayerOpacity(id, 0 to 1 or null)` | Map links with an edit key only. `null` is the layer's own opacity |
| `canSave()` | `true` when changes are saved to GeoLayers |
| `refresh()` | Check GeoLayers for changes now |
| `setOptions(options)` | Change any option above |
| `setBasemap('streets' or 'satellite')` | `createMap` only |
| `remove()` | Take everything off the page |
| `map`, `maplibregl` | The MapLibre map, to draw your own content on it. `maplibregl` with `createMap` only |

The setters return a promise. With an edit key it resolves once GeoLayers has saved the change; if
that fails, the switch goes back and the promise rejects. Without a key, changes stay on the device.

A layer is `{ id, name, geometryType, visible, showLabels, showIcons, opacity, effectiveOpacity, hasLabels, hasIcons }`.

### Your own buttons

```js
const map = await GeoLayers.createMap('#map', { shareUrl, showLayerPanel: false, onLayersChange: drawMyButtons })
myButton.onclick = () => map.setLayerVisible(layerId, false)
```

## Good to know

- **HTTPS:** a page on `https://` can't load a script from an `http://` address. Until GeoLayers has HTTPS, this works on `http://` pages only.
- **Edit key:** a key in browser code can be read by everyone who can open your page, and lets them change what the link shows.
- **Content Security Policy:** if your app has one, allow the GeoLayers address for scripts, styles, fonts, images and connections, `blob:` for workers, and the basemap and label font hosts (`tile.openstreetmap.org`, `services.arcgisonline.com`, `demotiles.maplibre.org`).
- **Colours:** the controls use CSS variables on `.map-screen`, such as `--geotrak-brand`.
