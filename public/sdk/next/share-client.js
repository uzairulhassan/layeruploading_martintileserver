/**
 * Talks to a GeoLayers share link.
 *
 *   GET   <origin>/s/<token>          MapLibre style document
 *   GET   <origin>/s/<token>/display  current switches (needs the edit key)
 *   PATCH <origin>/s/<token>/display  save switches   (needs the edit key)
 *
 * GeoLayers answers these with CORS for any origin, so no proxy is needed.
 */

const EDIT_KEY_HEADER = 'X-GeoLayers-Edit-Key'

export class ShareLinkError extends Error {
  constructor(message, { status = 0, code = '' } = {}) {
    super(message)
    this.name = 'ShareLinkError'
    this.status = status
    this.code = code
  }
}

/**
 * ``{ token, documentUrl, displayUrl }`` for a share link, or ``null``.
 * Accepts the link itself and any URL under it (a tile template, ``/display``).
 */
export function parseShareUrl(raw) {
  const text = String(raw || '').trim()
  if (!text) return null
  let url
  try {
    url = new URL(text)
  } catch {
    return null
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') return null
  const match = url.pathname.match(/^(.*?)\/s\/([A-Za-z0-9_-]+)(?:\/.*)?$/)
  if (!match) return null
  const base = `${url.origin}${match[1]}`
  const token = match[2]
  return {
    token,
    documentUrl: `${base}/s/${token}`,
    displayUrl: `${base}/s/${token}/display`,
  }
}

/** A raw vector tile URL template (``…/{z}/{x}/{y}…``), as opposed to a share link. */
export const isTileTemplate = (url) => /\{z\}/.test(url) && /\{x\}/.test(url) && /\{y\}/.test(url)

const STATUS_MESSAGES = {
  403: 'This link has been blocked.',
  404: 'This link does not exist or was revoked.',
  410: 'This link has expired.',
}

async function readError(response, fallback) {
  let detail = ''
  let code = ''
  try {
    const body = await response.json()
    detail = body?.detail || ''
    code = body?.code || ''
  } catch {
    /* not JSON */
  }
  return new ShareLinkError(detail || STATUS_MESSAGES[response.status] || fallback, {
    status: response.status,
    code,
  })
}

async function request(url, options, fallback) {
  let response
  try {
    response = await fetch(url, options)
  } catch (error) {
    if (error?.name === 'AbortError') throw error
    throw new ShareLinkError('Could not reach GeoLayers. Check the link and your connection.')
  }
  if (!response.ok) throw await readError(response, fallback)
  return response
}

/** Fetch the style document. ``no-cache`` revalidates with the server's ETag on every call. */
export async function fetchShareDocument(link, { signal } = {}) {
  const response = await request(
    link.documentUrl,
    { method: 'GET', cache: 'no-cache', headers: { Accept: 'application/json' }, signal },
    'Could not load this link.',
  )
  const doc = await response.json()
  const meta = doc?.metadata || {}
  if (doc?.version !== 8 || !doc.sources || !Array.isArray(doc.layers)) {
    throw new ShareLinkError('This link did not return a map style.')
  }
  if (!Array.isArray(meta['geolayers:layers'])) {
    throw new ShareLinkError('This is not a GeoLayers share link.')
  }
  return doc
}

/** Check an edit key; resolves to the current switches or throws (403 = wrong key). */
export async function fetchDisplay(link, editKey, { signal } = {}) {
  const response = await request(
    link.displayUrl,
    { method: 'GET', cache: 'no-store', headers: { [EDIT_KEY_HEADER]: editKey }, signal },
    'Could not check the edit key.',
  )
  return response.json()
}

/**
 * Save switches. ``layers`` is ``{ [layerId]: { visible?, show_labels?, show_icons?, opacity? } }``.
 * Resolves to ``{ kind, layers }``.
 */
export async function saveDisplay(link, editKey, layers) {
  const response = await request(
    link.displayUrl,
    {
      method: 'PATCH',
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json', [EDIT_KEY_HEADER]: editKey },
      body: JSON.stringify({ layers }),
    },
    'Could not save the change.',
  )
  return response.json()
}
