import { CorroborateArea } from "@/features/corroborate/CorroborateArea"
import { CompareAreasButton } from "@/features/overlap/area/CompareAreasButton"
import { useState } from "react"
import {
  BoxSelect,
  Check,
  Crosshair,
  Layers,
  ListChecks,
  Pencil,
  ShieldCheck,
  Trash2,
  Undo2,
  Waypoints,
  X,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { useMapStore } from "../stores/map.store"
import { useMapReviewQueue, type MapLocation } from "../hooks/use-map-data"
import {
  CONFIDENCE_TIERS,
  CONFIDENCE_TIER_LABELS,
  getConfidenceTier,
  needsReview,
} from "@/lib/location-confidence"
import { getVisibleLocations } from "../lib/visible-locations"
import { AddToTheory } from "@/features/theory/AddToTheory"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"

interface MapToolbarProps {
  caseId: string
  locations: MapLocation[]
  /** Phone positions the phone layer draws (only when the layer is on); counted beside the case's locations. */
  phonePositions?: number | null
  /** Phone positions inside the last drawn area ("counting" while the query runs); null when the phone layer is off. */
  areaPhonePositions?: number | "counting" | null
  /** Places Loupe looked up from words that are on their own layer, switched off: counted so the map never reads as whole. */
  lookedUpHidden?: number
}

function FilterCheckmark({ checked }: { checked: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={`grid size-4 shrink-0 place-content-center rounded-[4px] border shadow-xs ${
        checked
          ? "border-primary bg-primary text-primary-foreground"
          : "border-input bg-background"
      }`}
    >
      {checked && <Check className="size-3.5" />}
    </span>
  )
}

export function MapToolbar({ caseId, locations, phonePositions, areaPhonePositions = null, lookedUpHidden = 0 }: MapToolbarProps) {
  const [areasOpen, setAreasOpen] = useState(false)
  const showHeatmap = useMapStore((s) => s.showHeatmap)
  const toggleHeatmap = useMapStore((s) => s.toggleHeatmap)
  const proximityMode = useMapStore((s) => s.proximityMode)
  const proximityAnchorKey = useMapStore((s) => s.proximityAnchorKey)
  const toggleProximityMode = useMapStore((s) => s.toggleProximityMode)
  const drawMode = useMapStore((s) => s.drawMode)
  const drawTool = useMapStore((s) => s.drawTool)
  const drawingPoints = useMapStore((s) => s.drawingPoints)
  const draftBoundingShapes = useMapStore((s) => s.draftBoundingShapes)
  const boundingShapes = useMapStore((s) => s.boundingShapes)
  const toggleDrawMode = useMapStore((s) => s.toggleDrawMode)
  const setDrawTool = useMapStore((s) => s.setDrawTool)
  const undoLastDrawingPoint = useMapStore((s) => s.undoLastDrawingPoint)
  const finishDrawingShape = useMapStore((s) => s.finishDrawingShape)
  const cancelDrawingShape = useMapStore((s) => s.cancelDrawingShape)
  const applyBoundingShapeFilter = useMapStore(
    (s) => s.applyBoundingShapeFilter
  )
  const discardBoundingShapeDraft = useMapStore(
    (s) => s.discardBoundingShapeDraft
  )
  const removeDraftBoundingShape = useMapStore(
    (s) => s.removeDraftBoundingShape
  )
  const removeBoundingShape = useMapStore((s) => s.removeBoundingShape)
  const clearBoundingShapes = useMapStore((s) => s.clearBoundingShapes)
  const hiddenConfidenceTiers = useMapStore((s) => s.hiddenConfidenceTiers)
  const hiddenTypes = useMapStore((s) => s.hiddenTypes)
  const toggleConfidenceTier = useMapStore((s) => s.toggleConfidenceTier)
  const clearConfidenceFilter = useMapStore((s) => s.clearConfidenceFilter)
  const needsReviewMode = useMapStore((s) => s.needsReviewMode)
  const toggleNeedsReviewMode = useMapStore((s) => s.toggleNeedsReviewMode)

  const { data: flaggedQueue } = useMapReviewQueue(caseId)

  // Review queue = low-confidence pins + flagged geocodes with no pin
  const reviewPinCount = locations.filter(needsReview).length
  const flaggedReviewCount = (flaggedQueue ?? []).filter(needsReview).length
  const reviewCount = reviewPinCount + flaggedReviewCount

  const tierCounts = new Map<string, number>()
  for (const loc of locations) {
    const tier = getConfidenceTier(loc)
    tierCounts.set(tier, (tierCounts.get(tier) ?? 0) + 1)
  }

  const confidenceFilterActive = hiddenConfidenceTiers.size > 0
  const shapeFilterActive = boundingShapes.length > 0
  const draftShapeActive = draftBoundingShapes.length > 0
  const visibleMapLocations = getVisibleLocations(locations, {
    hiddenTypes,
    hiddenConfidenceTiers,
    needsReviewMode,
    boundingShapes,
  })
  const visibleCount = visibleMapLocations.length
  const activeFilterLabels = [
    needsReviewMode ? "needs review" : null,
    confidenceFilterActive ? "confidence" : null,
    shapeFilterActive
      ? `${boundingShapes.length} area${boundingShapes.length !== 1 ? "s" : ""}`
      : null,
  ].filter(Boolean)

  // The area filter acts on the case's locations; the phone layer is counted on its own, so a 0 never sits beside the
  // phone positions the "Phones seen in this area" panel lists (sitefilms 15 Nov: "0 of 0" next to 106 positions).
  const inWhichArea = boundingShapes.length === 1 ? "the area" : "the last area drawn"
  const areaPhonesText =
    !shapeFilterActive || areaPhonePositions == null
      ? ""
      : areaPhonePositions === "counting"
        ? `; counting phone positions inside ${inWhichArea}`
        : `; ${areaPhonePositions.toLocaleString("en-US")} phone position${areaPhonePositions !== 1 ? "s" : ""} inside ${inWhichArea}`
  const locationsWord = phonePositions != null || areaPhonePositions != null ? "case locations" : "locations"

  const clearActiveFilters = () => {
    clearConfidenceFilter()
    clearBoundingShapes()
  }

  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5 border-b border-border bg-card px-3 py-1.5" data-testid="map-toolbar">
        {/* Layer toggles */}
        <Popover>
          <PopoverTrigger asChild>
            <Button variant="ghost" size="sm" className="h-7 text-xs">
              <Layers className="mr-1 size-3.5" />
              Layers
            </Button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-44 p-1">
            <button
              onClick={toggleHeatmap}
              className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-xs hover:bg-muted"
            >
              <FilterCheckmark checked={showHeatmap} />
              Heatmap
            </button>
          </PopoverContent>
        </Popover>

        {/* Confidence filter */}
        <Popover>
          <PopoverTrigger asChild>
            <Button
              variant={confidenceFilterActive ? "secondary" : "ghost"}
              size="sm"
              className="h-7 text-xs"
            >
              <ShieldCheck className="mr-1 size-3.5" />
              Confidence
              {confidenceFilterActive && (
                <Badge variant="amber" className="ml-1 text-[9px]">
                  Filtered
                </Badge>
              )}
            </Button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-48 p-1">
            {CONFIDENCE_TIERS.map((tier) => (
              <button
                key={tier}
                onClick={() => toggleConfidenceTier(tier)}
                className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-xs hover:bg-muted"
              >
                <FilterCheckmark checked={!hiddenConfidenceTiers.has(tier)} />
                {CONFIDENCE_TIER_LABELS[tier]}
                <span className="ml-auto text-[10px] text-muted-foreground">
                  {tierCounts.get(tier) ?? 0}
                </span>
              </button>
            ))}
          </PopoverContent>
        </Popover>

        {/* Needs review toggle */}
        <Button
          variant={needsReviewMode ? "secondary" : "ghost"}
          size="sm"
          className="h-7 text-xs"
          onClick={toggleNeedsReviewMode}
        >
          <ListChecks className="mr-1 size-3.5" />
          Needs review
          {reviewCount > 0 && (
            <Badge
              variant={needsReviewMode ? "amber" : "outline"}
              className="ml-1 text-[9px]"
            >
              {reviewCount}
            </Badge>
          )}
        </Button>

        {/* Proximity toggle */}
        <Button
          variant={proximityMode || proximityAnchorKey ? "secondary" : "ghost"}
          size="sm"
          className="h-7 text-xs"
          onClick={toggleProximityMode}
        >
          <Crosshair className="mr-1 size-3.5" />
          Proximity
          {proximityAnchorKey ? (
            <Badge variant="amber" className="ml-1 text-[9px]">
              Active
            </Badge>
          ) : proximityMode ? (
            <Badge variant="secondary" className="ml-1 text-[9px]">
              Selecting...
            </Badge>
          ) : null}
        </Button>

        {/* Bounding area drawing */}
        <Popover
          open={areasOpen}
          onOpenChange={(open) => {
            // While drawing, map clicks land "outside" the popover and Radix
            // would dismiss it — keep it open so Finish/Apply stay reachable
            if (!open && drawMode) return
            setAreasOpen(open)
          }}
        >
          <PopoverTrigger asChild>
            <Button
              variant={
                drawMode || shapeFilterActive || draftShapeActive
                  ? "secondary"
                  : "ghost"
              }
              size="sm"
              className="h-7 text-xs"
              data-guide="map-areas"
            >
              <Pencil className="mr-1 size-3.5" />
              Areas
              {shapeFilterActive ? (
                <Badge variant="amber" className="ml-1 text-[9px]">
                  {boundingShapes.length}
                </Badge>
              ) : draftShapeActive ? (
                <Badge variant="secondary" className="ml-1 text-[9px]">
                  {draftBoundingShapes.length}
                </Badge>
              ) : drawMode ? (
                <Badge variant="secondary" className="ml-1 text-[9px]">
                  Drawing
                </Badge>
              ) : null}
            </Button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-64 p-2">
            <div className="mb-2 flex items-center justify-between gap-2 px-1">
              <span className="shrink-0 text-xs font-medium">Area filter</span>
              <span className="text-[10px] text-muted-foreground">
                {visibleCount} of {locations.length} {locationsWord}
              </span>
            </div>

            <div className="mb-2 grid grid-cols-2 gap-1">
              <Button
                variant={drawTool === "box" ? "secondary" : "ghost"}
                size="sm"
                className="h-7 text-xs"
                onClick={() => setDrawTool("box")}
              >
                <BoxSelect className="size-3.5" />
                Box
              </Button>
              <Button
                variant={drawTool === "polygon" ? "secondary" : "ghost"}
                size="sm"
                className="h-7 text-xs"
                onClick={() => setDrawTool("polygon")}
              >
                <Waypoints className="size-3.5" />
                Polygon
              </Button>
            </div>

            <Button
              variant={drawMode ? "secondary" : "outline"}
              size="sm"
              className="mb-2 h-7 w-full text-xs"
              onClick={toggleDrawMode}
            >
              <Pencil className="size-3.5" />
              {drawMode ? "Stop drawing" : "Draw area"}
            </Button>

            {drawMode && drawTool === "polygon" && (
              <div className="mb-2 grid grid-cols-[1fr_auto_auto_auto] items-center gap-1 border-b border-border pb-2">
                <span className="px-1 text-[10px] text-muted-foreground">
                  {drawingPoints.length} point
                  {drawingPoints.length !== 1 ? "s" : ""}
                </span>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Undo last point"
                  disabled={drawingPoints.length === 0}
                  onClick={undoLastDrawingPoint}
                >
                  <Undo2 className="size-3.5" />
                </Button>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Cancel drawing"
                  disabled={drawingPoints.length === 0}
                  onClick={cancelDrawingShape}
                >
                  <X className="size-3.5" />
                </Button>
                <Button
                  variant="outline"
                  size="icon-sm"
                  aria-label="Finish area"
                  disabled={drawingPoints.length < 3}
                  onClick={finishDrawingShape}
                >
                  <Check className="size-3.5" />
                </Button>
              </div>
            )}

            {drawMode && drawTool === "box" && drawingPoints.length > 0 && (
              <div className="mb-2 grid grid-cols-[1fr_auto] items-center gap-1 border-b border-border pb-2">
                <span className="px-1 text-[10px] text-muted-foreground">
                  Box draft
                </span>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Cancel drawing"
                  onClick={cancelDrawingShape}
                >
                  <X className="size-3.5" />
                </Button>
              </div>
            )}

            {draftBoundingShapes.length > 0 && (
              <div className="mb-2 space-y-1 border-b border-border pb-2">
                <div className="flex items-center justify-between px-1">
                  <span className="text-[10px] font-medium text-muted-foreground">
                    Pending
                  </span>
                  <span className="text-[10px] text-muted-foreground">
                    {draftBoundingShapes.length}
                  </span>
                </div>
                {draftBoundingShapes.map((shape, index) => (
                  <div
                    key={shape.id}
                    className="flex items-center gap-2 rounded-md px-2 py-1.5 text-xs hover:bg-muted"
                  >
                    <span>Area {index + 1}</span>
                    <span className="ml-auto text-[10px] text-muted-foreground">
                      {Math.max(shape.coordinates.length - 1, 0)} points
                    </span>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button
                          type="button"
                          className="rounded p-0.5 text-muted-foreground hover:bg-background hover:text-foreground"
                          aria-label={`Remove pending area ${index + 1}`}
                          onClick={() => removeDraftBoundingShape(shape.id)}
                        >
                          <Trash2 className="size-3.5" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent>{`Remove pending area ${index + 1}`}</TooltipContent>
                    </Tooltip>
                  </div>
                ))}
                <div className="grid grid-cols-2 gap-1 pt-1">
                  <Button
                    variant="secondary"
                    size="sm"
                    className="h-7 text-xs"
                    disabled={drawingPoints.length > 0}
                    disabledReason="Finish or cancel the area you are drawing first."
                    onClick={applyBoundingShapeFilter}
                  >
                    <Check className="size-3.5" />
                    Apply
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-7 text-xs"
                    onClick={discardBoundingShapeDraft}
                  >
                    <X className="size-3.5" />
                    Discard
                  </Button>
                </div>
              </div>
            )}

            {boundingShapes.length > 0 ? (
              <div className="space-y-1">
                <div className="flex items-center justify-between px-1">
                  <span className="text-[10px] font-medium text-muted-foreground">
                    Applied
                  </span>
                  <span className="text-[10px] text-muted-foreground">
                    {boundingShapes.length}
                  </span>
                </div>
                {boundingShapes.map((shape, index) => (
                  <div
                    key={shape.id}
                    className="flex items-center gap-2 rounded-md px-2 py-1.5 text-xs hover:bg-muted"
                  >
                    <span>Area {index + 1}</span>
                    <span className="ml-auto text-[10px] text-muted-foreground">
                      {Math.max(shape.coordinates.length - 1, 0)} points
                    </span>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button
                          type="button"
                          className="rounded p-0.5 text-muted-foreground hover:bg-background hover:text-foreground"
                          aria-label={`Remove area ${index + 1}`}
                          onClick={() => removeBoundingShape(shape.id)}
                        >
                          <Trash2 className="size-3.5" />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent>{`Remove area ${index + 1}`}</TooltipContent>
                    </Tooltip>
                  </div>
                ))}
                {caseId && visibleMapLocations.length > 0 && (
                  // The places inside the drawn areas, as one group for a theory, with the areas themselves.
                  <AddToTheory
                    caseId={caseId}
                    surface="map"
                    label={`Add ${visibleMapLocations.length} places to theory…`}
                    group={{
                      group_type: "map_selection",
                      members: Array.from(new Set(visibleMapLocations.map((l) => l.key))).map((key) => ({ type: "graph_entity" as const, id: key, label: visibleMapLocations.find((l) => l.key === key)?.name })),
                      how: { areas: boundingShapes.map((b) => b.coordinates) },
                      words: `${visibleMapLocations.length} places inside ${boundingShapes.length} drawn area${boundingShapes.length === 1 ? "" : "s"} on the map`,
                    }}
                  />
                )}
                {caseId && <CorroborateArea caseId={caseId} areas={boundingShapes.map((b) => b.coordinates)} />}
                {caseId && <CompareAreasButton count={boundingShapes.length} />}
                <button
                  type="button"
                  onClick={clearBoundingShapes}
                  className="mt-1 flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  <Trash2 className="size-3.5" />
                  Clear areas
                </button>
              </div>
            ) : draftBoundingShapes.length === 0 ? (
              <div className="rounded-md border border-dashed border-border px-2 py-2 text-center text-[10px] text-muted-foreground">
                No areas
              </div>
            ) : null}
          </PopoverContent>
        </Popover>

        <div className="flex-1" />

        {/* Count */}
        <span className="text-[10px] text-muted-foreground">
          {locations.length.toLocaleString("en-US")} location{locations.length !== 1 ? "s" : ""}
          {phonePositions != null &&
            ` · ${phonePositions.toLocaleString("en-US")} phone position${phonePositions !== 1 ? "s" : ""}`}
          {lookedUpHidden > 0 && (
            <span data-testid="looked-up-hidden">
              {` · ${lookedUpHidden.toLocaleString("en-US")} looked up by Loupe, not shown`}
            </span>
          )}
        </span>
      </div>

      {/* Active filter banner: the map is NOT showing the full picture */}
      {(needsReviewMode || confidenceFilterActive || shapeFilterActive) && (
        <div className="flex items-center gap-2 border-b border-amber-500/40 bg-yellow-500/15 px-3 py-1 text-[11px] font-medium text-yellow-700 dark:text-yellow-400">
          {shapeFilterActive ? (
            <Pencil className="size-3.5" />
          ) : (
            <ShieldCheck className="size-3.5" />
          )}
          {`Showing ${visibleCount} of ${locations.length} ${locationsWord}${areaPhonesText} (${activeFilterLabels.join(", ")})`}
          {needsReviewMode && reviewCount > 0
            ? `; ${reviewCount} total locations need review`
            : ""}
          <button
            onClick={clearActiveFilters}
            className="ml-auto flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-yellow-500/20"
          >
            <X className="size-3" />
            Clear
          </button>
        </div>
      )}
    </>
  )
}
