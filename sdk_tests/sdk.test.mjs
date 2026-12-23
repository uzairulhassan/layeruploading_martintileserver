// Run from the project root, no install needed:  node --test sdk_tests/sdk.test.mjs
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { beforeEach, test } from 'node:test'

const RULE = JSON.parse(readFileSync(new URL('role_visibility.json', import.meta.url)))
const OPACITY = JSON.parse(readFileSync(new URL('opacity.json', import.meta.url)))
const LINK = 'https://maps.test/s/tok_1'

const store = new Map()
globalThis.localStorage = {
  getItem: (key) => store.get(key) ?? null,
  setItem: (key, value) => store.set(key, value),
  removeItem: (key) => store.delete(key),
}
globalThis.window = globalThis

/** A GeoLayers map link with one layer. ``down`` makes every answer that HTTP status. */
function fakeGeoLayers() {
  const server = { kind: 'map', visible: true, revision: 1, down: 0, key: 'glk_ok', saved: [] }
  globalThis.fetch = async (url, { method, headers, body }) => {
    const answer = (status, data) => new Response(JSON.stringify(data), { status })
    if (server.down) return answer(server.down, { detail: `HTTP ${server.down}` })
    if (!url.endsWith('/display')) {
      const layer = { id: 'a', name: 'Roads', visible: server.visible, show_labels: true, show_icons: true, opacity: null }
      const metadata = { 'geolayers:kind': server.kind, 'geolayers:revision': String(server.revision), 'geolayers:layers': [layer] }
      return answer(200, { version: 8, name: 'Ops', sources: {}, layers: [], metadata })
    }
    if (headers['X-GeoLayers-Edit-Key'] !== server.key) return answer(403, { detail: 'Wrong key.', code: 'edit_key_invalid' })
    if (method === 'PATCH') {
      const { layers } = JSON.parse(body)
      server.saved.push(layers)
      server.visible = layers.a.visible
      server.revision += 1
    }
    return answer(200, {})
  }
  return server
}

const settled = () => new Promise((resolve) => setTimeout(resolve, 5))

beforeEach(() => store.clear())

for (const version of ['next', 'v1']) {
  const load = (file) => import(`../public/sdk/${version}/${file}`)

  async function openSession(key = '') {
    const { ShareSession } = await load('session.js')
    const errors = []
    const session = new ShareSession({ onChange: () => {}, onError: (error) => errors.push(error.message) })
    session.open(LINK)
    session.setKey(key)
    await settled()
    return { session, errors }
  }

  test(`${version}: switches follow the same rule as GeoLayers`, async () => {
    const { roleVisible } = await load('layer-state.js')
    RULE.cases.forEach(({ switches, shown }) => {
      assert.deepEqual(RULE.roles.filter((role) => roleVisible(role, switches)), shown)
    })
  })

  test(`${version}: opacity follows the same rule as GeoLayers`, async () => {
    const { capOpacity } = await load('layer-state.js')
    OPACITY.cases.forEach(({ full, opacity, drawn }) => assert.deepEqual(capOpacity(full, opacity), drawn))
  })

  test(`${version}: share links are recognised`, async () => {
    const { parseShareUrl } = await load('share-client.js')
    assert.equal(parseShareUrl(`${LINK}/a/{z}/{x}/{y}.pbf`).displayUrl, `${LINK}/display`)
    assert.equal(parseShareUrl('https://maps.test/layers/'), null)
    assert.equal(parseShareUrl('javascript:/s/x'), null)
  })

  test(`${version}: without a key, switches stay on this device`, async () => {
    const server = fakeGeoLayers()
    const { session } = await openSession()
    await session.change('a', { visible: false })
    assert.equal(session.layers[0].visible, false)
    assert.equal(server.saved.length, 0)
    assert.equal((await openSession()).session.layers[0].visible, false) // remembered
  })

  test(`${version}: without a key, opacity stays on this device`, async () => {
    const server = fakeGeoLayers()
    const { session } = await openSession()
    await session.change('a', { opacity: 0.5 })
    assert.equal(session.layers[0].opacity, 0.5)
    assert.equal(server.saved.length, 0)
    assert.equal((await openSession()).session.layers[0].opacity, 0.5) // remembered
    await session.change('a', { opacity: null })
    assert.equal(session.layers[0].opacity, null) // what the link says
    await assert.rejects(session.change('a', { opacity: 7 }), /0 to 1/)
    await assert.rejects(session.change('a', { opacity: NaN }), /0 to 1/)
  })

  test(`${version}: a single-layer link's key saves labels, not opacity`, async () => {
    const server = fakeGeoLayers()
    server.kind = 'layer'
    const { session } = await openSession('glk_ok')
    await session.change('a', { opacity: 0.5 })
    assert.equal(server.saved.length, 0)
    await session.change('a', { show_labels: false })
    assert.deepEqual(server.saved, [{ a: { show_labels: false } }])
    assert.equal(session.layers[0].opacity, 0.5)
  })

  test(`${version}: with a key, switches are saved to GeoLayers`, async () => {
    const server = fakeGeoLayers()
    const { session } = await openSession('glk_ok')
    assert.equal(session.editing, true)
    await session.change('a', { visible: false })
    assert.deepEqual(server.saved, [{ a: { visible: false } }])
    assert.equal(session.layers[0].visible, false)
    assert.equal(store.size, 0)
  })

  test(`${version}: a failed save reverts the switch`, async () => {
    const server = fakeGeoLayers()
    const { session, errors } = await openSession('glk_ok')
    server.down = 500
    await assert.rejects(session.change('a', { visible: false }))
    assert.equal(session.layers[0].visible, true)
    assert.deepEqual(errors, ['HTTP 500'])
  })

  test(`${version}: a wrong key is reported and changes nothing in GeoLayers`, async () => {
    const server = fakeGeoLayers()
    const { session, errors } = await openSession('glk_wrong')
    assert.equal(session.editing, false)
    assert.match(errors[0], /Wrong key/)
    await session.change('a', { visible: false })
    assert.equal(server.saved.length, 0)
  })

  test(`${version}: the map stays through an outage and is cleared when the link is revoked`, async () => {
    const server = fakeGeoLayers()
    const { session, errors } = await openSession()
    server.down = 502
    await session.refresh()
    await session.refresh()
    assert.ok(session.doc)
    assert.equal(errors.length, 1) // a lasting problem is reported once
    server.down = 404
    await session.refresh()
    assert.equal(session.doc, null)
    server.down = 0
    await session.refresh()
    assert.ok(session.doc)
  })

  test(`${version}: a link and key opened during an outage work once it ends`, async () => {
    const server = fakeGeoLayers()
    server.down = 502
    const { session } = await openSession('glk_ok')
    assert.equal(session.keyState, 'unchecked')
    server.down = 0
    await session.refresh()
    await settled()
    assert.ok(session.doc)
    assert.equal(session.editing, true)
  })
}
