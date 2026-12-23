/**
 * What the map remembers on this device. Every call is safe when storage is
 * blocked or full: nothing is remembered, the map keeps working.
 */

export const storageKeys = {
  shareUrl: 'geotrak.maps.shareUrl',
  rawTiles: 'geotrak.maps.rawTiles',
  editKey: (token) => `geotrak.maps.editKey.${token}`,
  display: (token) => `geotrak.maps.display.${token}`,
}

export function readText(key) {
  try {
    return localStorage.getItem(key) || ''
  } catch {
    return ''
  }
}

/** Store ``value``; an empty value removes the key. */
export function writeText(key, value) {
  try {
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
  } catch {
    /* blocked or full */
  }
}

/** A stored JSON object, or ``{}``. */
export function readObject(key) {
  try {
    const parsed = JSON.parse(readText(key) || '{}')
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {}
  } catch {
    return {}
  }
}

/** Store a JSON object; an empty or missing object removes the key. */
export function writeObject(key, value) {
  writeText(key, value && Object.keys(value).length ? JSON.stringify(value) : '')
}
