/**
 * One open share link: its document, the layer switches, the edit key, saving and polling.
 * Knows nothing about maps or the page; ``onChange`` fires after every change of state.
 */
import { documentLayers, loadLocalOverrides, saveLocalOverrides, savableFields, withOverrides } from './layer-state.js'
import { ShareLinkError, fetchDisplay, fetchShareDocument, isTileTemplate, parseShareUrl, saveDisplay } from './share-client.js'

/** Revoked, blocked or expired. Anything else (offline, a restart, 429) may pass, so the map stays. */
const GONE = new Set([403, 404, 410])

/** Remove ``fields`` from every override entry; drop entries left empty. */
function dropFields(overrides, fields) {
  const next = {}
  Object.entries(overrides).forEach(([id, entry]) => {
    const kept = Object.fromEntries(Object.entries(entry).filter(([field]) => !fields.includes(field)))
    if (Object.keys(kept).length) next[id] = kept
  })
  return next
}

function mergeOverride(overrides, id, patch) {
  return { ...overrides, [id]: { ...(overrides[id] || {}), ...patch } }
}

export class ShareSession {
  constructor({ onChange, onError }) {
    this.onChange = onChange
    this.onError = onError
    this.status = { type: '', message: '' }
    this.reset()
    this.onVisible = () => {
      if (!document.hidden) this.refresh()
    }
  }

  reset() {
    this.url = ''
    this.link = null // parsed share link
    this.raw = null // { sourceLayer, geometry } while a raw tile URL is open
    this.doc = null
    this.key = ''
    this.keyState = 'none' // none | checking | valid | invalid | unchecked
    this.localOverrides = {}
    this.pending = {} // values being saved
    this.refreshError = '' // the last failure while polling, so a lasting problem is reported once
    this.fetchCount = 0
    this.appliedFetch = 0
    this.opened?.abort()
    this.opened = new AbortController()
    this.keyCheck?.abort()
  }

  get kind() {
    return this.doc?.metadata?.['geolayers:kind'] || 'layer'
  }

  /** ``true`` while changes are saved to GeoLayers instead of on this device. */
  get editing() {
    return Boolean(this.link && this.key && this.keyState === 'valid')
  }

  get savable() {
    return this.editing ? savableFields(this.kind) : []
  }

  /** Layer entries with the switches to show, bottom first. */
  get layers() {
    if (!this.doc) return []
    // With a valid key, saved fields come from GeoLayers; only unsavable ones stay local.
    let overrides = dropFields(this.localOverrides, this.savable)
    Object.entries(this.pending).forEach(([id, entry]) => {
      overrides = mergeOverride(overrides, id, entry)
    })
    return withOverrides(documentLayers(this.doc), overrides)
  }

  setStatus(type, message) {
    this.status = { type, message }
    this.onChange()
  }

  report(error) {
    this.setStatus('error', error?.message || 'Something went wrong.')
    this.onError(error)
  }

  /**
   * Open a share link, or a raw tile URL with ``rawTiles`` (``{ sourceLayer, geometry }``).
   * An empty ``url`` closes. Opening what is already open changes nothing.
   */
  open(url, rawTiles) {
    const link = parseShareUrl(url)
    const raw = !link && isTileTemplate(url) && rawTiles?.sourceLayer ? rawTiles : null
    if (url === this.url && JSON.stringify(raw) === JSON.stringify(this.raw)) return
    this.reset()
    this.url = url
    this.link = link
    this.raw = raw
    if (!url) {
      this.setStatus('', '')
    } else if (this.link) {
      this.localOverrides = loadLocalOverrides(this.link.token)
      this.setStatus('', 'Opening…')
      this.load()
    } else if (raw) {
      this.setStatus('success', 'Tiles opened.')
    } else {
      this.report(new Error('This is not a GeoLayers share link. For raw tiles, use Advanced and name the source layer.'))
    }
  }

  async load() {
    const { signal } = this.opened
    try {
      if (!(await this.fetch())) return
      const count = documentLayers(this.doc).length
      this.setStatus('success', `Opened “${this.doc.name}” · ${count} layer${count === 1 ? '' : 's'}`)
    } catch (error) {
      if (signal.aborted) return
      this.refreshError = error.message
      this.report(error)
    }
  }

  /** Fetch the document. ``false`` when a newer answer, or another link, got there first. */
  async fetch() {
    const { signal } = this.opened
    const order = ++this.fetchCount
    const doc = await fetchShareDocument(this.link, { signal })
    if (signal.aborted || order < this.appliedFetch) return false
    this.appliedFetch = order
    this.doc = doc
    return true
  }

  setKey(key) {
    if (key === this.key || !this.link) return
    this.keyCheck?.abort()
    this.key = key
    this.keyState = key ? 'checking' : 'none'
    this.onChange()
    if (key) this.checkKey()
  }

  async checkKey() {
    this.keyCheck = new AbortController()
    const { signal } = this.keyCheck
    this.keyState = 'checking'
    try {
      await fetchDisplay(this.link, this.key, { signal })
      if (signal.aborted) return
      this.keyState = 'valid'
      this.setStatus('success', 'Edit key accepted: changes are saved to GeoLayers.')
    } catch (error) {
      if (signal.aborted) return
      // GeoLayers could not answer: the next refresh asks again.
      this.keyState = GONE.has(error.status) ? 'invalid' : 'unchecked'
      // A missing, expired or blocked link is reported when the document is opened.
      if (error.code === 'edit_key_invalid') {
        this.report(new ShareLinkError(`${error.message} Changes will stay on this device.`, error))
      } else {
        this.onChange()
      }
    }
  }

  /** Check GeoLayers for changes now. */
  async refresh() {
    if (!this.link) return
    const { signal } = this.opened
    const before = this.doc?.metadata['geolayers:revision']
    try {
      const applied = await this.fetch()
      if (signal.aborted) return
      if (this.keyState === 'unchecked') this.checkKey()
      if (this.refreshError) {
        this.refreshError = ''
        this.setStatus('success', 'The link is working again.')
      } else if (applied && this.doc.metadata['geolayers:revision'] !== before) {
        this.onChange()
      }
    } catch (error) {
      if (signal.aborted) return
      if (GONE.has(error.status)) this.doc = null
      if (this.refreshError !== error.message) {
        this.refreshError = error.message
        this.report(error)
      }
    }
  }

  /** Check for changes every ``interval`` ms (0 = never) and whenever the tab comes back. */
  poll(interval) {
    this.stopPolling()
    if (!interval) return
    this.timer = window.setInterval(this.onVisible, interval)
    window.addEventListener('focus', this.onVisible)
    document.addEventListener('visibilitychange', this.onVisible)
  }

  stopPolling() {
    window.clearInterval(this.timer)
    window.removeEventListener('focus', this.onVisible)
    document.removeEventListener('visibilitychange', this.onVisible)
  }

  /**
   * Change switches of one layer: ``{ visible?, show_labels?, show_icons?, opacity? }``.
   * Resolves once saved (or kept on this device); rejects, and reverts, when a save fails.
   */
  async change(layerId, patch) {
    if (!this.layers.some((layer) => layer.id === layerId)) throw new Error(`Layer ${layerId} is not part of this link.`)
    const { savable, link, key } = this
    const { signal } = this.opened
    const pick = (saved) => Object.fromEntries(Object.entries(patch).filter(([field]) => savable.includes(field) === saved))
    const toSave = pick(true)
    const toKeep = pick(false)

    if ('opacity' in toKeep) {
      const error = new Error('Opacity can only be changed with the edit key of a map link.')
      this.report(error)
      throw error
    }
    if (Object.keys(toKeep).length) {
      this.localOverrides = mergeOverride(this.localOverrides, layerId, toKeep)
      saveLocalOverrides(link.token, this.localOverrides)
      this.onChange()
    }
    if (!Object.keys(toSave).length) return

    this.pending = mergeOverride(this.pending, layerId, toSave)
    this.onChange()
    try {
      await saveDisplay(link, key, { [layerId]: toSave })
      if (!signal.aborted) await this.refresh()
    } catch (error) {
      if (!signal.aborted) this.report(error)
      throw error
    } finally {
      // Saved: the refreshed document now holds the value. Failed: this reverts it.
      // A value changed again in the meantime is still being saved, so it stays.
      if (!signal.aborted) {
        const now = this.pending[layerId] || {}
        const done = Object.keys(toSave).filter((field) => now[field] === toSave[field])
        this.pending = { ...this.pending, [layerId]: dropFields({ [layerId]: now }, done)[layerId] || {} }
        this.onChange()
      }
    }
  }

  forgetLocalChanges() {
    if (this.link) saveLocalOverrides(this.link.token, {})
  }

  close() {
    this.stopPolling()
    this.reset()
  }
}
