import { useCallback, useMemo, useState } from "react"
import type { ErrorEvent as MapErrorEvent, MapSourceDataEvent } from "react-map-gl/maplibre"
import {
  basemapCoverage,
  basemapDetailEnds,
  outsideCoverage,
  BASEMAP_PATH,
  BASEMAP_SOURCE_ID,
  basemapTransformRequest,
  buildBasemapStyle,
  ensureBasemapProtocol,
} from "../lib/basemap-style"

function isDarkMode(): boolean {
  return document.documentElement.classList.contains("dark")
}

/** The note shown on the map when the base map held on this server cannot be read. */
export const BASEMAP_UNAVAILABLE_NOTE = "Base map could not be loaded from this server; the points are still placed."
export const BASEMAP_NOT_HELD_NOTE = "Detailed map not held on this server for this area"
export const BASEMAP_NO_STREETS_NOTE = "The map on this server shows towns and main roads, not every street"

function isBasemapError(event: MapErrorEvent): boolean {
  const e = event as MapErrorEvent & { sourceId?: string }
  if (e.sourceId === BASEMAP_SOURCE_ID) return true
  const message = String(e.error?.message ?? "")
  return message.includes(`${BASEMAP_PATH}/`)
}

/** The base map style (held on this server, light or dark with the page) and what a map needs to load it. */
export function useMapTheme() {
  const isDark = useMemo(() => isDarkMode(), [])
  const mapStyle = useMemo(() => {
    ensureBasemapProtocol(window.location.origin)
    return buildBasemapStyle(isDark, window.location.origin)
  }, [isDark])
  const [failed, setFailed] = useState(false)
  const [notHeld, setNotHeld] = useState(false)
  const [noStreets, setNoStreets] = useState(false)
  const onMapError = useCallback((event: MapErrorEvent) => {
    if (isBasemapError(event)) setFailed(true)
  }, [])
  /** A base-map tile that arrives clears the note: one request that failed or timed out on a loaded box while the
   *  map was still loading is not "could not be loaded" (sitefilms 15 Nov: the note showed, then the map drew). */
  const onMapSourceData = useCallback((event: MapSourceDataEvent) => {
    if (event.sourceId === BASEMAP_SOURCE_ID && event.tile != null) setFailed(false)
  }, [])
  /** Call with the view centre and zoom after the map loads or moves. */
  const onMapView = useCallback((lng: number, lat: number, zoom = 0) => {
    void basemapDetailEnds().then((ends) => setNoStreets(ends !== null && zoom > ends + 1))
    void basemapCoverage().then((coverage) => setNotHeld(outsideCoverage(coverage, lng, lat)))
  }, [])
  const basemapNote = failed ? BASEMAP_UNAVAILABLE_NOTE : notHeld ? BASEMAP_NOT_HELD_NOTE : noStreets ? BASEMAP_NO_STREETS_NOTE : null

  return { mapStyle, isDark, transformRequest: basemapTransformRequest, onMapError, onMapSourceData, onMapView, basemapNote }
}
