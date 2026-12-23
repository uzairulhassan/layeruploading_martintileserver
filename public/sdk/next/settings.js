import { h } from './dom.js'
import { isTileTemplate, parseShareUrl } from './share-client.js'
import { readText, storageKeys } from './storage.js'

const LOGO = new URL('geotrak-logo.png', import.meta.url).href

const KEY_NOTES = {
  none: 'No edit key: changes stay on this device.',
  checking: 'Checking the edit key…',
  unchecked: 'GeoLayers could not check the edit key yet: changes stay on this device.',
  valid: 'Edit key accepted: changes are saved to GeoLayers.',
  invalid: 'The edit key was not accepted: changes stay on this device.',
}

let dialogs = 0

/**
 * Paste a share link (and its edit key), or a raw ``{z}/{x}/{y}`` tile URL.
 * ``fixedUrl`` / ``fixedKey``: the host app set them, so they can't be changed here.
 * ``onOpen(url, editKey, raw)`` opens a link; ``raw`` is ``{ sourceLayer, geometry }`` for
 * a raw tile URL and ``null`` for a share link.
 */
export class SettingsDialog {
  constructor({ url, editKey, raw, fixedUrl, fixedKey, onOpen, onClear, onStatus, onClose }) {
    Object.assign(this, { fixedKey, onOpen, onClear, onStatus, onClose })
    const id = `geolayers-settings-${++dialogs}`
    const field = (name, label, control) => {
      control.id = `${id}-${name}`
      return [h('label', { for: control.id }, label), control]
    }
    const text = (placeholder, value) => h('input', { type: 'text', placeholder, value, spellcheck: 'false' })

    this.url = text('https://…/s/…', url)
    this.url.disabled = fixedUrl
    this.key = h('input', { type: 'password', placeholder: 'glk_…', value: editKey, autocomplete: 'off', spellcheck: 'false' })
    this.sourceLayer = text('e.g. layer_abc123…', raw.sourceLayer)
    this.geometry = h(
      'select',
      {},
      [['line', 'Line'], ['circle', 'Point'], ['fill', 'Polygon']].map(([value, label]) =>
        h('option', { value, selected: value === raw.geometry }, label),
      ),
    )
    this.closeButton = h('button', { type: 'button', class: 'modal-close-trigger', 'aria-label': 'Close', onclick: onClose }, '✕')
    this.keyNote = h('p', { class: 'field-hint' })
    this.statusBox = h('div')
    this.token = parseShareUrl(url)?.token
    this.url.addEventListener('input', () => this.onUrlInput())

    this.advanced = h(
      'div',
      { class: 'advanced-panel' },
      h('p', { class: 'field-hint' }, 'Only for a raw {z}/{x}/{y} vector tile URL, not a share link.'),
      h(
        'div',
        { class: 'config-form-row' },
        h('div', { class: 'config-form-field' }, field('source-layer', 'Source layer', this.sourceLayer)),
        h('div', { class: 'config-form-field' }, field('geometry', 'Draw as', this.geometry)),
      ),
    )
    this.advancedToggle = h('button', {
      type: 'button',
      class: 'advanced-toggle',
      onclick: () => this.showAdvanced(this.advanced.hidden),
    })

    this.node = h(
      'div',
      {
        class: 'config-backdrop',
        role: 'dialog',
        'aria-modal': 'true',
        'aria-label': 'Settings',
        onkeydown: (event) => {
          if (event.key === 'Escape') onClose()
        },
      },
      h(
        'div',
        { class: 'config-modal' },
        this.closeButton,
        h(
          'div',
          { class: 'panel-header' },
          h(
            'div',
            { class: 'panel-header-brand' },
            h('img', { src: LOGO, alt: 'GeoTrak', class: 'panel-header-logo geotrak-logo-on-light' }),
            h('div', {}, h('h1', {}, 'GeoTrak Maps'), h('p', {}, 'Paste a share link from GeoLayers')),
          ),
        ),
        h(
          'form',
          { class: 'config-form', onsubmit: (event) => this.submit(event) },
          field('url', 'Share link', this.url),
          !fixedKey && field('key', ['Edit key ', h('span', { class: 'field-optional' }, '(optional)')], this.key),
          this.keyNote,
          this.advancedToggle,
          this.advanced,
          h(
            'div',
            { class: 'actions' },
            h('button', { type: 'submit', class: 'gt-btn gt-btn-primary', disabled: fixedUrl }, 'Open'),
            h('button', { type: 'button', class: 'gt-btn gt-btn-secondary', disabled: fixedUrl, onclick: () => this.clear() }, 'Clear'),
          ),
        ),
        this.statusBox,
      ),
    )
    this.showAdvanced(Boolean(url && !this.token))
  }

  /** Keyboard focus moves into the dialog, so Escape closes it. */
  focus() {
    const first = this.url.disabled ? this.closeButton : this.url
    first.focus()
  }

  showAdvanced(open) {
    this.advanced.hidden = !open
    this.advancedToggle.textContent = open ? 'Hide advanced' : 'Advanced · raw tile URL'
    this.advancedToggle.setAttribute('aria-expanded', String(open))
  }

  onUrlInput() {
    const token = parseShareUrl(this.url.value)?.token
    // Each link has its own edit key: show the one remembered for the pasted link.
    if (token !== this.token) this.key.value = token ? readText(storageKeys.editKey(token)) : ''
    this.token = token
    this.update(this.session)
  }

  /** Follow the open link's state while the dialog is shown. */
  update(session) {
    this.session = session
    const isLink = Boolean(this.token)
    this.key.disabled = !isLink
    this.sourceLayer.disabled = isLink
    this.geometry.disabled = isLink
    this.keyNote.textContent =
      session.link && session.url === this.url.value.trim()
        ? KEY_NOTES[session.keyState]
        : 'With the link’s edit key, layer switches are saved to GeoLayers.'
    const { type, message } = session.status
    this.statusBox.className = `status${type ? ` status-${type}` : ''}`
    this.statusBox.textContent = message || 'No link yet. Basemap only.'
  }

  clear() {
    this.url.value = ''
    this.key.value = ''
    this.token = undefined
    this.onClear()
  }

  submit(event) {
    event.preventDefault()
    const url = this.url.value.trim()
    if (!url) {
      this.clear()
    } else if (parseShareUrl(url)) {
      this.onOpen(url, this.key.value.trim(), null)
    } else if (!isTileTemplate(url)) {
      this.onStatus('error', 'Paste a GeoLayers share link (…/s/<token>) or a {z}/{x}/{y} tile URL.')
    } else if (!this.sourceLayer.value.trim()) {
      this.showAdvanced(true)
      this.onStatus('error', 'For a raw tile URL, enter the source layer name below.')
    } else {
      this.onOpen(url, '', { sourceLayer: this.sourceLayer.value.trim(), geometry: this.geometry.value })
    }
  }
}
