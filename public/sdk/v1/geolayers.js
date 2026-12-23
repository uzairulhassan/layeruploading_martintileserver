/**
 * GeoLayers maps for any web app. Load this file with a plain script tag, then:
 *
 *   GeoLayers.createMap(element, { shareUrl, editKey })  a ready-made map
 *   GeoLayers.attach(map, { shareUrl, editKey })         layers on the app's own MapLibre map
 *
 * Both return a promise of a handle. Options and methods: integration/README.md.
 * This file only loads main.js, so a page that never opens a map downloads almost nothing.
 */
;(() => {
  const main = new URL('main.js', document.currentScript.src).href
  const call = (name) => async (...args) => (await import(main))[name](...args)
  window.GeoLayers = { createMap: call('createMap'), attach: call('attach') }
})()
