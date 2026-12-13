import { Popup } from "react-map-gl/maplibre"
import { Crosshair, ExternalLink, History, MapPin, Search } from "lucide-react"
import { Button } from "@/components/ui/button"
import { NodeBadge } from "@/components/ui/node-badge"
import { Badge } from "@/components/ui/badge"
import { markdownToPlainText } from "@/lib/markdown-text"
import {
  coordinatePrecisionForLocation,
  formatDisplayCoordinates,
  isApproximateLocation,
  type ManualCorrection,
  type MapLocation,
} from "../hooks/use-map-data"
import {
  getConfidenceTier,
  CONFIDENCE_TIER_LABELS,
  CONFIDENCE_TIER_BADGE_VARIANTS,
  isUnconfirmedLookup,
} from "@/lib/location-confidence"
import type { EntityType } from "@/lib/theme"
import { useParams } from "react-router-dom"
import { SignificantEntityButton } from "@/features/significant/components/SignificantEntityButton"
import { AddToTheory } from "@/features/theory/AddToTheory"
import { KIND_LABEL, lookedUpFromWords, pointKind } from "../lib/point-kind"

interface EntityPopupProps {
  location: MapLocation
  onClose: () => void
  onSetProximityAnchor: (key: string) => void
  onMouseEnter?: () => void
  onMouseLeave?: () => void
}

function formatValue(value: number | string | null | undefined, precision: number) {
  if (value === null || value === undefined || value === "") return "unset"
  const numeric = Number(value)
  if (Number.isFinite(numeric)) return numeric.toFixed(precision)
  return String(value)
}

function formatCorrectionCoordinates(correction: ManualCorrection, prefix: "from" | "to", precision: number) {
  const lat = correction[`${prefix}_latitude`]
  const lon = correction[`${prefix}_longitude`]
  return `${formatValue(lat, precision)}, ${formatValue(lon, precision)}`
}

function formatCorrectionDate(value: string | null | undefined) {
  if (!value) return "unknown time"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString()
}

function PointKindNote({ location }: { location: MapLocation }) {
  const kind = pointKind(location)
  if (kind === "looked_up") {
    return (
      <div className="rounded border border-dashed border-border px-2 py-1 text-[10px]" data-testid="point-kind">
        <p className="font-semibold">{KIND_LABEL.looked_up}</p>
        <p>{lookedUpFromWords(location.looked_up_from)}</p>
        <p className="text-muted-foreground">The evidence holds no coordinates for this place, so it may be the wrong place.</p>
      </div>
    )
  }
  return (
    <p className="text-[10px] font-semibold" data-testid="point-kind">
      {KIND_LABEL[kind]}
      {kind === "recorded" && location.evidence_file_id ? ": the photo file holds these coordinates itself." : "."}
    </p>
  )
}

export function EntityPopup({
  location,
  onClose,
  onSetProximityAnchor,
  onMouseEnter,
  onMouseLeave,
}: EntityPopupProps) {
  const { id: caseId } = useParams()
  const summaryText = location.summary ? markdownToPlainText(location.summary) : null
  const approximate = isApproximateLocation(location)
  const displayPrecision = coordinatePrecisionForLocation(location)
  const hasProvenance =
    location.geocoding_provider ||
    location.geocoding_query ||
    location.geocoding_formatted_address

  return (
    <Popup
      longitude={location.longitude}
      latitude={location.latitude}
      onClose={onClose}
      closeOnClick={false}
      offset={12}
      className="map-entity-popup"
      maxWidth="320px"
    >
      <div className="flex flex-col gap-2 p-1" onMouseEnter={onMouseEnter} onMouseLeave={onMouseLeave}>
        {/* Header */}
        <div className="flex items-center gap-2">
          <NodeBadge type={location.type as EntityType} />
          <span className="min-w-0 flex-1 truncate text-xs font-semibold">{location.name}</span>
          {caseId ? (
            <SignificantEntityButton
              caseId={caseId}
              entityKey={location.key}
              surface="map_popup"
              compact
            />
          ) : null}
          {caseId ? (
            <AddToTheory caseId={caseId} surface="map" label="Theory…" items={[{ target_type: "graph_entity", target_id: location.key, target_label: location.name, source_anchor: { latitude: location.latitude, longitude: location.longitude } }]} />
          ) : null}
        </div>

        {/* Coordinates */}
        <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground">
          <MapPin className="size-3" />
          <span>
            {formatDisplayCoordinates(location)}
          </span>
          {approximate && (
            <Badge variant="secondary" className="ml-1 text-[9px]">
              approximate
            </Badge>
          )}
          <Badge
            variant={CONFIDENCE_TIER_BADGE_VARIANTS[getConfidenceTier(location)]}
            className="ml-1 text-[9px]"
          >
            {CONFIDENCE_TIER_LABELS[getConfidenceTier(location)]}
          </Badge>
        </div>

        {/* Which kind of point this is (cf-map): looked-up places say what words they came from and where */}
        <PointKindNote location={location} />

        {/* Location info */}
        {location.location_formatted && (
          <p className="text-[10px] text-muted-foreground">
            {location.location_formatted}
          </p>
        )}

        {location.thumbnail_url && (
          <img
            src={location.thumbnail_url}
            alt={`Photo ${location.name}`}
            loading="lazy"
            className="h-24 w-auto max-w-full rounded border object-cover"
          />
        )}
        {location.evidence_file_id && (
          <a
            className="text-[10px] underline"
            href={`/api/evidence/${location.evidence_file_id}/file`}
            target="_blank"
            rel="noopener"
          >
            Open the photo file
          </a>
        )}
        {location.altitude_m != null && (
          <p className="text-[10px] text-muted-foreground">Altitude {location.altitude_m} m</p>
        )}

        {/* Geocoding provenance */}
        {hasProvenance && (
          <div className="space-y-1 border-t border-border pt-1.5 text-[10px] text-muted-foreground">
            <div className="flex items-center gap-1.5 font-medium text-foreground">
              <Search className="size-3" />
              Geocoding
            </div>
            {location.geocoding_provider && (
              <p>Provider: {location.geocoding_provider}</p>
            )}
            {location.geocoding_query && (
              <p>Query: {location.geocoding_query}</p>
            )}
            {location.geocoding_formatted_address && (
              <p>Resolved: {location.geocoding_formatted_address}</p>
            )}
            {location.geocoding_status === "looked_up" && (
              <p>
                {location.geocoding_lookup_mode === "auto"
                  ? "Placed by automatic address lookup"
                  : `Placed by address lookup${
                      location.geocoding_requested_by_name ? `, asked by ${location.geocoding_requested_by_name}` : ""
                    }`}
                {location.geocoding_requested_at && !Number.isNaN(Date.parse(location.geocoding_requested_at))
                  ? ` on ${new Date(location.geocoding_requested_at).toLocaleString()}`
                  : ""}
                {isUnconfirmedLookup(location)
                  ? " · not confirmed"
                  : location.geocoding_confirmed_by_name
                    ? ` · confirmed by ${location.geocoding_confirmed_by_name}`
                    : ""}
              </p>
            )}
          </div>
        )}

        {/* Manual correction history */}
        {location.manual_correction_history.length > 0 && (
          <div className="space-y-1 border-t border-border pt-1.5 text-[10px] text-muted-foreground">
            <div className="flex items-center gap-1.5 font-medium text-foreground">
              <History className="size-3" />
              Manual corrections
            </div>
            {location.manual_correction_history.map((correction, index) => (
              <p key={`${correction.moved_at ?? "correction"}-${index}`}>
                {(correction.moved_by_name || correction.moved_by || "Unknown")} moved it from{" "}
                {formatCorrectionCoordinates(correction, "from", displayPrecision)} to{" "}
                {formatCorrectionCoordinates(correction, "to", displayPrecision)} on{" "}
                {formatCorrectionDate(correction.moved_at)}
              </p>
            ))}
          </div>
        )}

        {/* Summary */}
        {summaryText && (
          <p className="text-[10px] leading-relaxed text-muted-foreground line-clamp-2">
            {summaryText}
          </p>
        )}

        {/* Date */}
        {location.date && (
          <p className="text-[10px] text-muted-foreground">
            Date: {location.date}
          </p>
        )}

        {/* Connections */}
        {location.connections && location.connections.length > 0 && (
          <p className="text-[10px] text-muted-foreground">
            {location.connections.length} connection{location.connections.length !== 1 ? "s" : ""}
          </p>
        )}

        {/* Actions */}
        <div className="flex items-center gap-1 border-t border-border pt-1.5">
          <Button
            variant="ghost"
            size="sm"
            className="h-6 text-[10px]"
            onClick={() => onSetProximityAnchor(location.key)}
          >
            <Crosshair className="mr-1 size-3" />
            Set as anchor
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="h-6 text-[10px]"
            asChild
          >
            <a href={`#graph?highlight=${location.key}`}>
              <ExternalLink className="mr-1 size-3" />
              View in graph
            </a>
          </Button>
        </div>
      </div>
    </Popup>
  )
}
