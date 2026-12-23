'use client'

import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react'

/**
 * React wrapper for the hosted GeoLayers map. The map itself is loaded from GeoLayers, so
 * new features and fixes arrive without changing this file. Props and methods: README.md.
 */
const SDK_URL = 'http://139.162.60.105:8081/sdk/v1/geolayers.js'
const RETRY_MS = 30000

const loading = new Map()

function loadSdk(url) {
  if (!loading.has(url)) {
    loading.set(
      url,
      new Promise((resolve, reject) => {
        const script = document.createElement('script')
        script.src = url
        script.onload = () => resolve(window.GeoLayers)
        script.onerror = () => {
          script.remove()
          loading.delete(url)
          reject(new Error('Could not reach GeoLayers to load the map.'))
        }
        document.head.append(script)
      }),
    )
  }
  return loading.get(url)
}

/** Every prop except ``sdkUrl`` and ``onReady`` is passed on as a GeoLayers option. */
export const GeoTrakMap = forwardRef(function GeoTrakMap({ sdkUrl = SDK_URL, onReady, ...options }, ref) {
  const elementRef = useRef(null)
  const handleRef = useRef(null)
  const latestRef = useRef({})
  const appliedRef = useRef({})

  // Props removed since the last render go back to their default.
  useEffect(() => {
    latestRef.current = { options, onReady }
    const removed = Object.fromEntries(Object.keys(appliedRef.current).map((name) => [name, undefined]))
    appliedRef.current = options
    handleRef.current?.setOptions({ ...removed, ...options })
  })

  useEffect(() => {
    let stopped = false
    let timer = null
    let reported = false

    const start = async () => {
      try {
        const sdk = await loadSdk(sdkUrl)
        if (stopped) return
        const handle = await sdk.createMap(elementRef.current, latestRef.current.options)
        if (stopped) {
          handle.remove()
          return
        }
        handleRef.current = handle
        handle.setOptions(latestRef.current.options) // props may have changed while loading
        latestRef.current.onReady?.(handle)
      } catch (error) {
        if (stopped) return
        // The rest of the app keeps working; the map appears once GeoLayers answers.
        if (!reported) latestRef.current.options.onError?.(error)
        reported = true
        timer = setTimeout(start, RETRY_MS)
      }
    }
    start()

    return () => {
      stopped = true
      clearTimeout(timer)
      handleRef.current?.remove()
      handleRef.current = null
    }
  }, [sdkUrl])

  useImperativeHandle(ref, () => {
    const call =
      (name) =>
      async (...args) => {
        if (!handleRef.current) throw new Error('The map is still loading.')
        return handleRef.current[name](...args)
      }
    return {
      getLayers: () => handleRef.current?.getLayers() ?? [],
      canSave: () => handleRef.current?.canSave() ?? false,
      setLayerVisible: call('setLayerVisible'),
      setLabelsVisible: call('setLabelsVisible'),
      setIconsVisible: call('setIconsVisible'),
      setLayerOpacity: call('setLayerOpacity'),
      refresh: call('refresh'),
      /** Everything the hosted map offers, including methods newer than this file; ``null`` while loading. */
      getHandle: () => handleRef.current,
    }
  }, [])

  return <div ref={elementRef} style={{ width: '100%', height: '100%' }} />
})

export default GeoTrakMap
