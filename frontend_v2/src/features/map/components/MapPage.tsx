import { useEffect, useMemo, useRef, useState } from "react"
import { InfoTip } from "@/components/ui/info-tip"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { getPhoneMapNear, getPhoneMapPoints, getPhoneMapSummary, getPhoneMapTrajectory, type PhoneMapFilter } from "@/features/phones/api"
import { PhoneLayerPanel } from "./PhoneLayer"
import { RouteLayers } from "./RouteLayers"
import { trajectory, type PlacePoint } from "../lib/places-geo"
import { PhoneLayers } from "@/features/phones/ui/PhoneLayers"
import { useCasePhones } from "@/features/phones/ui/use-case-phones"
import { layersOn as phonesOn, phoneLayersEnabled } from "@/features/phones/lib/phone-layers"
import { phoneTogetherEnabled } from "@/features/phones/together/enabled"
import { LazyMeetingLayer, LazyTogetherPanel } from "@/features/phones/together/lazy"
import { phoneMark } from "@/features/phones/lib/phone-palette"
import { NearMessageNote } from "./NearMessageNote"
import { PhonesInArea } from "./PhonesInArea"
import { LazyAreaCompare } from "@/features/overlap/area/lazy"
import { usePhonesInArea } from "../hooks/use-phones-in-area"
import { useParams, useSearchParams } from "react-router-dom"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { DEFAULT_VIEW, viewToFilter } from "@/features/phones/lib/filter-url"
import { phoneSettingsQuery } from "@/features/phones/phone-queries"
import { ScopeBar } from "@/features/phones/ui/ScopeBar"
import { ScopeCrossings } from "@/features/phones/ui/ScopeCrossings"
import { useUrlScope } from "@/features/phones/ui/use-phone-scope"
import { MapPin } from "lucide-react"
import { Button } from "@/components/ui/button"
import { LoadProgress } from "@/features/financial/components/LoadProgress"
import { EmptyState } from "@/components/ui/empty-state"
import { useMapData, useMapReviewQueue } from "../hooks/use-map-data"
import { useProximityAnalysis } from "../hooks/use-proximity-analysis"
import { useMapStore } from "../stores/map.store"
import { useGraphStore } from "@/stores/graph.store"
import { useUIStore } from "@/stores/ui.store"
import { needsReview } from "@/lib/location-confidence"
import { pointKind, splitByKind } from "../lib/point-kind"
import { MapCanvas } from "./MapCanvas"
import { MapToolbar } from "./MapToolbar"
import { MapLegend } from "./MapLegend"
import { MapCorner } from "./MapCorner"
import { MapControls } from "./MapControls"
import { NeedsReviewPanel } from "./NeedsReviewPanel"
import { ProximityAnalysisPanel } from "./ProximityAnalysisPanel"
import { useCaseLayer } from "@/features/significant/stores/case-layer.store"
import { SignificantEmptyState } from "@/features/significant/components/SignificantEmptyState"

export function MapPage() {
  const { id: caseId } = useParams()
  const caseLayer = useCaseLayer(caseId)
  const locationsQuery = useMapData(caseId)
  const { data: locations, isLoading } = locationsQuery
  const {
    data: reviewQueue,
    isLoading: isReviewQueueLoading,
    isError: isReviewQueueError,
    refetch: refetchReviewQueue,
  } = useMapReviewQueue(caseId)
  const safeLocations = useMemo(() => locations ?? [], [locations])
  const reviewQueueCount = (reviewQueue ?? []).filter(needsReview).length
  // Recorded points first (cf-map): places Loupe looked up from words sit on their own layer, off until a person
  // turns it on, and are counted while off. Nothing is removed: Needs review still lists every pin.
  const showLookedUp = useMapStore((s) => s.showLookedUp)
  const setShowLookedUp = useMapStore((s) => s.setShowLookedUp)
  useEffect(() => {
    setShowLookedUp(false)
    return () => setShowLookedUp(false)
  }, [caseId, setShowLookedUp])
  const byKind = useMemo(() => splitByKind(safeLocations), [safeLocations])
  const drawn = showLookedUp ? safeLocations : byKind.shown
  const placedByPerson = byKind.shown.filter((l) => pointKind(l) === "placed_by_person").length

  const zoomIn = useMapStore((s) => s.zoomIn)
  const zoomOut = useMapStore((s) => s.zoomOut)
  const fitBounds = useMapStore((s) => s.fitBounds)
  const flyTo = useMapStore((s) => s.flyTo)
  const proximityAnchorKey = useMapStore((s) => s.proximityAnchorKey)
  const proximityRadius = useMapStore((s) => s.proximityRadius)
  const needsReviewMode = useMapStore((s) => s.needsReviewMode)
  const setProximityRadius = useMapStore((s) => s.setProximityRadius)

  const { anchor, results } = useProximityAnalysis(drawn)
  // Show on Map from a record (03 section 3.6): ?phone_point=<lon>,<lat> opens the phone layer centred on it
  const [params] = useSearchParams()
  const focusPoint = parsePoint(params.get("phone_point"))
  // Show on Map from a message: ?phone_near=<record uid> shows the same phone's positions within the hour of it
  const nearUid = params.get("phone_near")
  const near = useQuery({
    queryKey: ["phone-map-near", caseId, nearUid],
    queryFn: ({ signal }) => getPhoneMapNear(caseId!, nearUid!, signal),
    enabled: !!caseId && !!nearUid,
  })
  const nearFilter: PhoneMapFilter | undefined =
    near.data && near.data.within > 0
      ? { phones: [near.data.extraction_id], from_instant: near.data.from_instant ?? undefined, to_instant: near.data.to_instant ?? undefined, include_no_time: false }
      : undefined
  // a scope carried from another phone screen (07 4.5): phones and dates apply; people and kinds are stated as not
  const carried = useUrlScope(caseId ?? "", { window: true })
  const { canEdit } = useCasePermissions(useCase(caseId ?? "").data)
  const settings = useQuery({ ...phoneSettingsQuery(caseId ?? ""), enabled: !!caseId })
  const zoneName = settings.data?.effective?.name ?? "UTC"
  const carriedFilter = useMemo<PhoneMapFilter | undefined>(() => {
    const { phones: picked, window: span } = carried.scope
    if (!picked.length && !span) return undefined
    const f = viewToFilter(caseId ?? "", { ...DEFAULT_VIEW, phones: picked.map((p) => p.id), from: span?.from ?? null, to: span?.to ?? null }, zoneName)
    return { phones: f.phones, from_instant: f.from_instant, to_instant: f.to_instant, ...(span ? { include_no_time: false } : {}) }
  }, [carried.scope, caseId, zoneName])
  const scoped = !!carriedFilter || carried.scope.people.length > 0 || carried.scope.kinds.length > 0
  const phones = usePhoneLayer(caseId, isLoading ? null : byKind.shown.length, !!focusPoint || !!nearUid || scoped, nearFilter ?? carriedFilter)
  // Phone layers (behind the phone_layers setting): each phone its own layer, and each phone's route over time
  const layersOn = phoneLayersEnabled()
  const phoneList = useCasePhones(caseId ?? "")
  const [routes, setRoutes] = useState(false)
  // Phones together (behind the phone_together setting): where the phones that are on were in the same place
  const [together, setTogether] = useState(true)
  const [pickedMeeting, setPickedMeeting] = useState<string | null>(null)
  const togetherOn = layersOn && phoneTogetherEnabled()
  const onIds = phonesOn(phoneList.map((p) => p.id), carried.scope.phones.map((p) => p.id))
  const routeScope = nearFilter ?? carriedFilter
  const routeQuery = useQuery({
    queryKey: ["phone-map-trajectory", caseId, routeScope ?? null],
    queryFn: ({ signal }) => getPhoneMapTrajectory(caseId!, routeScope ?? {}, signal),
    enabled: !!caseId && layersOn && routes && phones.on,
    staleTime: 30_000,
  })
  const route = useMemo(() => {
    const pts: PlacePoint[] = (routeQuery.data?.items ?? []).map((i) => ({
      id: i.point_uid, extraction_id: i.extraction_id, lat: i.lat, lon: i.lon, radius_m: i.accuracy_m,
      start_utc: i.instant, end_utc: i.instant, kind: "position", source_kind: "phone",
    }))
    return trajectory(pts)
  }, [routeQuery.data])
  const colours = useMemo(() => Object.fromEntries(phoneList.map((p) => [p.id, phoneMark(p.index).light])), [phoneList])
  const labels = useMemo(() => Object.fromEntries(phoneList.map((p) => [p.id, p.label])), [phoneList])
  const shapes = useMapStore((s) => s.boundingShapes)
  const lastShape = shapes.length ? shapes[shapes.length - 1] : null
  // the same query the "Phones seen in this area" panel reads, so the banner counts what the panel lists
  const areaPhones = usePhonesInArea(caseId ?? "", phones.on ? lastShape : null)

  // Auto-expand CaseLayout's side panel to detail tab when a node is selected from the map
  const expandGraphPanelTo = useUIStore((s) => s.expandGraphPanelTo)
  const selectedNodeKeys = useGraphStore((s) => s.selectedNodeKeys)

  const prevKeysRef = useRef(selectedNodeKeys)
  useEffect(() => {
    const prev = prevKeysRef.current
    prevKeysRef.current = selectedNodeKeys
    if (selectedNodeKeys.size > 0 && selectedNodeKeys !== prev) {
      expandGraphPanelTo("detail")
    }
  }, [selectedNodeKeys, expandGraphPanelTo])

  if (isLoading || phones.summary.isLoading || (safeLocations.length === 0 && isReviewQueueLoading)) {
    // The page-speed standard's panel (step in words, true counts, time left, slow and failed parts named), not a
    // bare spinner: the located entities of a large case take 0.7-0.8 s on the server and arrive as 1.8 MB.
    return (
      <div className="flex h-full items-start justify-center pt-6">
        <div className="w-full max-w-2xl">
          <LoadProgress caseId={caseId} page="case/map" />
        </div>
      </div>
    )
  }

  // A read that failed is named with a retry; it is never shown as "No location data".
  const failed = [
    locationsQuery.isError && !locations ? "the case's located entities" : null,
    phones.summary.isError && !phones.summary.data ? "the phones' positions" : null,
    isReviewQueueError && !reviewQueue ? "the locations needing review" : null,
  ].filter((part): part is string => part !== null)
  const retryFailed = () => {
    if (locationsQuery.isError) void locationsQuery.refetch()
    if (phones.summary.isError) void phones.summary.refetch()
    if (isReviewQueueError) void refetchReviewQueue()
  }
  if (failed.length && !safeLocations.length && !phones.summary.data?.positioned) {
    return (
      <div className="flex h-full items-start justify-center pt-6">
        <div role="alert" className="w-full max-w-2xl space-y-2 rounded-md border border-border bg-card p-4 text-sm" data-testid="map-load-failed">
          <p>The map could not load {failed.join(" and ")}. Nothing is shown rather than an empty map.</p>
          <Button variant="outline" onClick={retryFailed}>
            Try again
          </Button>
        </div>
      </div>
    )
  }

  if (!safeLocations.length && reviewQueueCount === 0 && !phones.summary.data?.positioned) {
    if (caseId && caseLayer === "significant") {
      return (
        <SignificantEmptyState
          caseId={caseId}
          icon={MapPin}
          eligibleTitle="No significant entities can be mapped"
          eligibleDescription="Your Significant layer has entities, but none currently have usable geographic coordinates."
        />
      )
    }
    return (
      <EmptyState
        icon={MapPin}
        title="No location data"
        description="Process evidence with geographic data to populate the map"
      />
    )
  }

  return (
    <div className="flex h-full flex-col bg-canvas">
      {failed.length > 0 && (
        <div role="alert" className="flex items-center gap-3 border-b border-border bg-card px-3 py-2 text-sm" data-testid="map-part-failed">
          <span>The map could not load {failed.join(" and ")}; what is shown does not include them.</span>
          <Button size="sm" variant="outline" onClick={retryFailed}>
            Try again
          </Button>
        </div>
      )}
      {phones.summary.data && (scoped || phones.summary.data.total > 0) && (
        <ScopeBar scope={carried.scope} onChange={carried.apply} presets={carried.presets} recent={carried.recent} restored={carried.restored} notApplied={carried.notApplied}
          count={{ shown: phones.summary.data.positioned, total: phones.summary.data.total, noun: "records with a position" }}>
          <ScopeCrossings caseId={caseId!} scope={carried.scope} here="map" />
        </ScopeBar>
      )}
      {layersOn && phones.on && phoneList.length > 1 && (
        <PhoneLayers phones={phoneList} chosen={carried.scope.phones.map((p) => p.id)} noun="positions"
          counts={phones.summary.data ? Object.fromEntries(phones.summary.data.by_phone.map((b) => [b.extraction_id, b.positioned])) : undefined}
          onChange={(ids) => carried.apply({ ...carried.scope, phones: phoneList.filter((p) => ids.includes(p.id)) })} />
      )}
      {layersOn && phones.on && (
        <div className="flex flex-wrap items-center gap-3 border-b bg-card px-3 py-1 text-sm" data-testid="route-bar" data-guide="map-routes">
          <label className="inline-flex items-center gap-1.5">
            <input type="checkbox" checked={routes} onChange={(e) => setRoutes(e.target.checked)} /> Show routes
          </label>
          <InfoTip text="Draws each phone's path in time order. Gaps of more than 2 hours are not drawn and are counted instead." term="Show routes" />
          {routes && routeQuery.isLoading && <span role="status">Reading routes</span>}
          {routes && routeQuery.isError && <span role="alert">The routes could not be read. Try again.</span>}
          {routes && routeQuery.data && (
            <span role="status">
              {route.segments.toLocaleString("en-US")} {route.segments === 1 ? "move" : "moves"} drawn
              {` · ${route.gaps.toLocaleString("en-US")} ${route.gaps === 1 ? "gap" : "gaps"} over 2 hours not drawn`}
              {routeQuery.data.untimed > 0 ? ` · ${routeQuery.data.untimed.toLocaleString("en-US")} positions with no time are not in a route` : ""}
              {routeQuery.data.limits.map((l) => ` · ${l.message}`).join("")}
            </span>
          )}
        </div>
      )}
      {togetherOn && phones.on && (
        <div className="border-b bg-card text-sm" data-testid="together-bar">
          <label className="inline-flex items-center gap-1.5 px-3 py-1">
            <input type="checkbox" checked={together} onChange={(e) => setTogether(e.target.checked)} /> Show where the phones were together
          </label>
          {together && <LazyTogetherPanel caseId={caseId!} phoneIds={onIds} from={carried.scope.window?.from} to={carried.scope.window?.to} parts={["places"]} onPick={(m) => setPickedMeeting(m.id)} />}
        </div>
      )}
      <MapToolbar
        caseId={caseId!}
        locations={drawn}
        lookedUpHidden={showLookedUp ? 0 : byKind.lookedUp.length}
        phonePositions={phones.on ? phones.summary.data?.positioned ?? null : null}
        areaPhonePositions={phones.on && lastShape ? (areaPhones.data ? areaPhones.data.points_total : "counting") : null}
      />

      <div className="relative flex-1" data-guide="map-canvas" data-tour="map-canvas">
        <MapCanvas
          locations={drawn}
          phoneItems={phones.on ? phones.points.data?.items : undefined}
          phoneColours={layersOn ? colours : undefined}
          onView={phones.setView}
          fitTo={phones.on ? phones.summary.data?.bbox ?? null : null}
          focusPoint={focusPoint}
          focusBox={nearFilter ? near.data?.bbox ?? null : null}
        >
          {togetherOn && phones.on && together && <LazyMeetingLayer caseId={caseId!} phoneIds={onIds} from={carried.scope.window?.from} to={carried.scope.window?.to} picked={pickedMeeting} />}
          {layersOn && phones.on && routes && <RouteLayers route={route} colours={colours} labels={labels} zone={zoneName} />}
        </MapCanvas>
        {nearUid && !focusPoint && <NearMessageNote loading={near.isLoading} failed={near.isError} near={near.data} />}
        {phones.summary.data && phones.summary.data.total > 0 && (
          <button
            type="button"
            aria-pressed={phones.on}
            onClick={() => phones.setOn(!phones.on)}
            className="absolute left-3 top-3 z-10 rounded-md border border-border bg-card px-2 py-1 text-xs shadow-sm"
          >
            Phones
          </button>
        )}
        {phones.on && lastShape && <PhonesInArea caseId={caseId!} shape={lastShape} />}
        {caseId && <LazyAreaCompare caseId={caseId} areas={shapes.map((b) => b.coordinates)} />}
        <MapCorner>
          {phones.on && phones.summary.data && phones.summary.data.total > 0 && (
            <PhoneLayerPanel caseId={caseId!} summary={phones.summary.data} points={phones.points.data} addDisabled={canEdit ? undefined : "A case member who can edit can add."} />
          )}
          <MapLegend
            locations={drawn}
            kinds={{
              recorded: byKind.shown.length - placedByPerson + (phones.on ? phones.summary.data?.positioned ?? 0 : 0),
              placedByPerson,
              lookedUp: byKind.lookedUp.length,
            }}
          />
        </MapCorner>
        <MapControls
          onZoomIn={zoomIn}
          onZoomOut={zoomOut}
          onFitBounds={fitBounds}
        />
        {needsReviewMode && (
          <NeedsReviewPanel caseId={caseId!} locations={safeLocations} />
        )}
        {proximityAnchorKey && (
          <div className="absolute bottom-3 right-3 z-10 w-72 max-w-[calc(100%-1.5rem)] rounded-lg border border-border bg-card/95 p-3 shadow-md backdrop-blur">
            <ProximityAnalysisPanel
              anchor={anchor}
              radius={proximityRadius}
              onRadiusChange={setProximityRadius}
              results={results}
              onSelectResult={(loc) =>
                flyTo({ longitude: loc.longitude, latitude: loc.latitude })
              }
            />
          </div>
        )}
      </div>
    </div>
  )
}

/**
 * The Map phone layer's state (03 section 13.3): on at first use when the case has phone positions (recorded points,
 * cf-map) or no other recorded or person-placed items, off otherwise; that choice is stored for this person and case
 * at first use and never recomputed (07 4.12). The key changed with cf-map (13 Dec 2026): the old first-use choice
 * counted looked-up places as "other located items" and turned the phones off in every case that had them.
 */
function parsePoint(v: string | null): [number, number] | null {
  const m = v?.split(",").map(Number)
  return m && m.length === 2 && m.every(Number.isFinite) && Math.abs(m[0]) <= 180 && Math.abs(m[1]) <= 90 ? [m[0], m[1]] : null
}

function usePhoneLayer(caseId: string | undefined, graphLocations: number | null, forced = false, scope?: PhoneMapFilter) {
  const key = `loupe.map.phones.v2.${caseId}`
  const [stored, setStored] = useState<string | null>(() => (caseId ? localStorage.getItem(key) : null))
  const [view, setView] = useState<{ bbox: number[]; zoom: number } | null>(null)
  const summary = useQuery({
    queryKey: ["phone-map-summary", caseId, scope ?? null],
    queryFn: ({ signal }) => getPhoneMapSummary(caseId!, scope ?? {}, signal),
    enabled: !!caseId,
    // switching a phone layer asks again: the map stays up on the last answer instead of dropping to the loading panel
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  })
  useEffect(() => {
    if (!caseId || stored !== null || graphLocations === null || !summary.data) return
    const first = summary.data.positioned > 0 || graphLocations === 0 ? "on" : "off"
    localStorage.setItem(key, first)
    setStored(first)
  }, [caseId, key, stored, graphLocations, summary.data])
  // a Show on Map link shows the layer for this visit without changing the stored choice
  const on = stored === "on" || forced
  const points = useQuery({
    queryKey: ["phone-map-points", caseId, view?.bbox.map((v) => v.toFixed(4)).join(","), view ? Math.round(view.zoom) : null, scope ?? null],
    queryFn: ({ signal }) => getPhoneMapPoints(caseId!, view!.bbox, view!.zoom, scope ?? {}, signal),
    enabled: !!caseId && on && !!view && !!summary.data?.positioned,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  })
  return {
    summary,
    points,
    on,
    setOn: (v: boolean) => {
      localStorage.setItem(key, v ? "on" : "off")
      setStored(v ? "on" : "off")
    },
    setView: (bbox: number[], zoom: number) => setView({ bbox, zoom }),
  }
}
