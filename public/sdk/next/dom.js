/** Small DOM helpers. Text always goes in as text, never as HTML. */

/** ``h('button', { class: 'x', onclick: fn, 'aria-label': 'y' }, 'text', node, …)`` */
export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag)
  Object.entries(props).forEach(([key, value]) => {
    if (value === undefined || value === null || value === false) return
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value)
    else if (value === true) node.setAttribute(key, '')
    else node.setAttribute(key, value)
  })
  node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false))
  return node
}

function load(node, url) {
  return new Promise((resolve, reject) => {
    node.onload = resolve
    node.onerror = () => {
      node.remove()
      reject(new Error(`GeoLayers could not load ${url}`))
    }
    document.head.append(node)
  })
}

export const loadScript = (url) => load(h('script', { src: url }), url)

const stylesheets = new Map()

/** Add a stylesheet to the page once. */
export function loadStylesheet(url) {
  if (!stylesheets.has(url)) {
    const loading = load(h('link', { rel: 'stylesheet', href: url }), url)
    loading.catch(() => stylesheets.delete(url)) // try again on the next call
    stylesheets.set(url, loading)
  }
  return stylesheets.get(url)
}
