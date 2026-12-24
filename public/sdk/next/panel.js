import { h } from './dom.js'
import { legendIconDataUrl } from './icons.js'

function swatch(item) {
  const color = item.color || '#0F2D53'
  const kind = String(item.swatch || (item.icon ? 'icon' : 'fill')).toLowerCase()
  if (kind === 'icon' && item.icon) {
    return h('img', { class: 'legend-swatch legend-swatch-icon', src: legendIconDataUrl(item.icon, color), alt: '' })
  }
  const shape = { line: ' legend-swatch-line', circle: ' legend-swatch-circle' }[kind] || ''
  return h('span', { class: `legend-swatch${shape}`, style: `--swatch: ${color}; background: ${color}`, 'aria-hidden': 'true' })
}

function legendGroup(group) {
  if (!group?.items?.length) return null
  const caption = group.caption || (group.field ? `By ${group.field}` : '')
  return h(
    'div',
    { class: 'legend-group' },
    caption && h('p', { class: 'legend-caption' }, caption),
    h(
      'ul',
      { class: 'legend-list' },
      group.items.map((item) =>
        h('li', { class: 'legend-item' }, swatch(item), h('span', { class: 'legend-item-label' }, item.label)),
      ),
    ),
  )
}

/** GeoLayers' ``build_style_legend`` output: either ``items`` or nested ``sections``. */
function legend(data) {
  const groups = data.sections?.length ? data.sections : [data]
  return h('div', { class: 'layer-panel-legend' }, groups.map(legendGroup))
}

/**
 * Layers of the open link, topmost first, with switches and each layer's legend.
 * ``onChange(layerId, patch)`` is called with ``{ visible | show_labels | show_icons | opacity }``.
 */
export class LayerPanel {
  constructor(onChange) {
    this.onChange = onChange
    this.shown = ''
    this.dragging = false
    this.title = h('h3', { class: 'layer-panel-title' })
    this.toggle = h('button', { type: 'button', class: 'layer-panel-toggle', onclick: () => this.collapse() })
    this.list = h('ul', { class: 'layer-list' })
    this.note = h('p', { class: 'layer-panel-note' })
    this.node = h(
      'aside',
      { class: 'layer-panel', 'aria-label': 'Layers' },
      h(
        'div',
        { class: 'layer-panel-card' },
        h('div', { class: 'layer-panel-head' }, this.title, this.toggle),
        h('div', { class: 'layer-panel-body' }, this.list, this.note),
      ),
    )
    this.collapse(false)
  }

  collapse(collapsed = !this.node.classList.contains('is-collapsed')) {
    this.node.classList.toggle('is-collapsed', collapsed)
    this.toggle.setAttribute('aria-label', collapsed ? 'Show layers' : 'Hide layers')
    this.toggle.setAttribute('aria-expanded', String(!collapsed))
  }

  /** ``state`` is ``{ title, layers, note }``. Redraws only what a user would notice. */
  update(state) {
    this.latest = state
    const key = JSON.stringify(state)
    if (this.dragging || key === this.shown) return // a drag finishes first
    this.shown = key

    this.node.hidden = !state.layers.length
    this.title.textContent = state.title || 'Layers'
    this.title.title = state.title || ''
    this.note.textContent = state.note

    const focused = this.list.contains(document.activeElement) ? document.activeElement.dataset.control : null
    this.list.replaceChildren(...[...state.layers].reverse().map((layer) => this.row(layer)))
    if (focused) this.list.querySelector(`[data-control="${CSS.escape(focused)}"]`)?.focus()
  }

  /** Show what changed during the drag. */
  endDrag() {
    if (!this.dragging) return
    this.dragging = false
    this.update(this.latest)
  }

  row(layer) {
    const change = (patch) => this.onChange(layer.id, patch)
    const chip = (label, field) =>
      h(
        'button',
        {
          type: 'button',
          class: `layer-chip${layer[field] ? ' is-on' : ''}`,
          'aria-pressed': String(Boolean(layer[field])),
          'data-control': `${layer.id}:${field}`,
          onclick: () => change({ [field]: !layer[field] }),
        },
        label,
      )
    return h(
      'li',
      { class: `layer-row${layer.visible ? '' : ' is-off'}` },
      h(
        'label',
        { class: 'layer-row-head' },
        h('input', {
          type: 'checkbox',
          role: 'switch',
          checked: Boolean(layer.visible),
          'data-control': `${layer.id}:visible`,
          onchange: (event) => change({ visible: event.target.checked }),
        }),
        h('span', { class: 'layer-row-name', title: layer.name }, layer.name),
      ),
      (layer.has_labels || layer.has_icons) &&
        h(
          'div',
          { class: 'layer-row-chips' },
          layer.has_labels && chip('Labels', 'show_labels'),
          layer.has_icons && chip('Icons', 'show_icons'),
        ),
      this.opacity(layer, change),
      layer.visible && layer.legend && legend(layer.legend),
    )
  }

  opacity(layer, change) {
    // While no opacity is set, GeoLayers sends what the layer is drawn at as effective_opacity.
    const value = layer.opacity ?? layer.effective_opacity ?? 1
    const percent = h('span', { class: 'layer-row-pct' })
    const showPercent = () => {
      const text = `${Math.round(slider.value * 100)}%`
      percent.textContent = text
      slider.style.setProperty('--pct', text)
    }
    const slider = h('input', {
      type: 'range',
      min: 0,
      max: 1,
      step: 0.05,
      value,
      'aria-label': `Opacity for ${layer.name}`,
      'data-control': `${layer.id}:opacity`,
      oninput: () => {
        this.dragging = true
        showPercent()
      },
      // Once per drag or key press, not for every step on the way.
      onchange: () => {
        this.dragging = false
        change({ opacity: Number(slider.value) })
      },
      // A drag that ends where it began has no change event.
      onpointerup: () => setTimeout(() => this.endDrag()),
      onpointercancel: () => setTimeout(() => this.endDrag()),
    })
    showPercent()
    return h('div', { class: 'layer-row-opacity' }, slider, percent)
  }
}
