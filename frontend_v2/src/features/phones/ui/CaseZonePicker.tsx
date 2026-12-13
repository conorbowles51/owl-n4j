import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import { InfoTip } from "@/components/ui/info-tip"
import { cn } from "@/lib/cn"
import { useCase } from "@/features/cases/hooks/use-cases"
import { getSettings, putSettings } from "../api"
import { setupError, ZONES } from "../summary/setup-words"
import { COMMON_ZONES, otherZones, zoneExplanation, zoneMark, zoneOptionLabel, zoneState } from "./zone-choice"

const EDIT_ROLES = ["owner", "editor", "admin_access"]

/**
 * The one control for the case time zone, for the header of every screen that shows times: "Times in Eastern Time",
 * the common US zones first. The choice is the case's and is remembered (PUT /api/phones/settings, written to the
 * audit log with the old and new zone). A zone Loupe proposed from the phones' reports is marked until a person
 * confirms it. `onChanged` reloads lists that do not use the query cache.
 */
export function CaseZonePicker({ caseId, onChanged, className }: { caseId: string; onChanged?: () => void; className?: string }) {
  const qc = useQueryClient()
  const kase = useCase(caseId)
  const canEdit = !!kase.data?.user_role && EDIT_ROLES.includes(kase.data.user_role)
  const q = useQuery({ queryKey: ["phone-settings", caseId], queryFn: () => getSettings(caseId), enabled: !!caseId, staleTime: 60_000 })
  const save = useMutation({
    mutationFn: (zone: string) => putSettings(caseId, zone),
    onSuccess: async () => {
      // Every time on screen moves to the new zone: lists, day headers, the timeline and exports.
      await qc.invalidateQueries()
      onChanged?.()
    },
  })
  if (!q.data) return null
  // the case's own zone, not this person's own view zone (pd-found D): this control sets the case's
  const z = q.data.case_effective ?? q.data.effective
  const state = zoneState(z)
  const mark = zoneMark(z)
  const others = otherZones(ZONES(), z.name)
  return (
    <span className={cn("inline-flex min-w-0 max-w-full flex-wrap items-center gap-1.5 text-xs", className)} data-testid="case-zone">
      <label className="inline-flex min-w-0 max-w-full items-center gap-1.5">
        <span className="text-muted-foreground">Times in</span>
        <select
          aria-label="Time zone for this case"
          className="min-w-0 max-w-[9.5rem] sm:max-w-56 rounded border bg-background px-1.5 py-0.5 text-xs font-medium disabled:opacity-100"
          value={z.name}
          disabled={!canEdit || save.isPending}
          title={canEdit ? undefined : "Someone who can edit this case chooses the time zone."}
          onChange={(e) => save.mutate(e.target.value)}
        >
          <optgroup label="Common">
            {COMMON_ZONES.map((c) => <option key={c.zone} value={c.zone}>{c.label}</option>)}
          </optgroup>
          <optgroup label="Other zones">
            {others.map((o) => <option key={o} value={o}>{o === z.name ? zoneOptionLabel(o) : o.replace(/_/g, " ")}</option>)}
          </optgroup>
        </select>
      </label>
      {mark && <span className={cn("rounded px-1.5 py-0.5", state === "proposed" ? "bg-status-info-soft" : "bg-status-warning-soft")}>{mark}</span>}
      <InfoTip text={zoneExplanation(z, q.data.updated_by, q.data.updated_at, canEdit)} />
      {state === "proposed" && canEdit && (
        <Button size="sm" variant="outline" className="h-6 px-2 text-xs" disabled={save.isPending} onClick={() => save.mutate(z.name)}>
          Use {zoneOptionLabel(z.name)} for the case
        </Button>
      )}
      {save.isError && <span role="alert" className="text-destructive">{setupError(save.error, "The time zone was not saved. Try again.")}</span>}
    </span>
  )
}
