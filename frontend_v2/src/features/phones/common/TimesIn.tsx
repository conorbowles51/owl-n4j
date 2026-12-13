import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Link } from "react-router-dom"
import { useCase } from "@/features/cases/hooks/use-cases"
import { cn } from "@/lib/cn"
import { putOwnZone, putSettings } from "../api"
import { setupError, ZONES } from "../summary/setup-words"
import { COMMON_ZONES, otherZones, zoneOptionLabel } from "../ui/zone-choice"
import { timesInChoices, VIEW_ZONE_CHANGED } from "./times-in-words"
import { useViewZone } from "./use-view-zone"

const EDIT_ROLES = ["owner", "editor", "admin_access"]

/**
 * "Times in" (pd-found D), on the right of every phone screen's header. The case's zone stays the case's choice; any
 * person who can view the case, viewers included, can read it in another zone "just for me". That choice is stored
 * for them on the server, in this case only, and changes nothing anyone else sees. Exports keep the case's zone.
 * Someone who can edit the case can also change the case's zone for everyone, after a confirmation.
 */
export function TimesIn({ caseId, onChanged, className }: {
  caseId: string
  /** Reloads a list that does not use the query cache (the stream list). */
  onChanged?: () => void
  className?: string
}) {
  const qc = useQueryClient()
  const kase = useCase(caseId)
  const canEditCase = !!kase.data?.user_role && EDIT_ROLES.includes(kase.data.user_role)
  const vz = useViewZone(caseId)
  const done = async () => {
    // every time on screen moves: lists, day headers, the phone page and the conversations
    await qc.invalidateQueries()
    // lists that keep their own state (the stream list) listen for this and read again
    document.dispatchEvent(new CustomEvent(VIEW_ZONE_CHANGED))
    onChanged?.()
  }
  const own = useMutation({ mutationFn: (zone: string | null) => putOwnZone(caseId, zone), onSuccess: done })
  const all = useMutation({ mutationFn: (zone: string) => putSettings(caseId, zone), onSuccess: done })
  if (!vz.loaded) return null
  const { caseWords, mine, value } = timesInChoices(vz.caseZone, vz.caseBasis, vz.own)
  const others = otherZones(ZONES(), vz.own ?? vz.caseZone).filter((z) => z !== vz.caseZone)
  const busy = own.isPending || all.isPending
  const choose = (v: string) => {
    if (v === "case") return own.mutate(null)
    if (v.startsWith("me:")) return own.mutate(v.slice(3))
    if (v.startsWith("all:")) {
      const z = v.slice(4)
      if (window.confirm(`Show every time in this case in ${zoneOptionLabel(z)}, for everyone in the case? Exports will use it too.`)) all.mutate(z)
    }
  }
  const error = own.error ?? all.error
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-2 text-sm", className)} data-testid="times-in">
      <label className="inline-flex min-w-0 items-center gap-2 text-muted-foreground">
        Times in
        <select
          aria-label="Times in"
          className="h-8 min-w-0 max-w-[15rem] rounded-md border bg-background px-2 text-sm font-medium text-foreground"
          value={value}
          disabled={busy}
          title={vz.own ? `Your own choice, just for you. The case’s time zone is ${zoneOptionLabel(vz.caseZone)}; exports use it.` : vz.caseBasis === "case_setting" ? "The case’s time zone. Choose another just for you; nobody else’s view changes." : vz.caseBasis === "proposed_from_reports" ? "Nobody has set the case’s time zone yet, so times are in the zone the phones’ reports state. Someone who can edit the case sets it on the phones’ Set up page." : "Nobody has set the case’s time zone yet, so times are in UTC. Someone who can edit the case sets it on the phones’ Set up page."}
          onChange={(e) => choose(e.target.value)}
        >
          <option value="case">{caseWords}</option>
          <optgroup label="Just for me">
            {mine.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
          </optgroup>
          <optgroup label="Other zones, just for me">
            {others.map((z) => <option key={z} value={`me:${z}`}>{zoneOptionLabel(z)} (just for me)</option>)}
          </optgroup>
          {canEditCase && (
            <optgroup label="For everyone in the case">
              {COMMON_ZONES.filter((z) => z.zone !== vz.caseZone || vz.caseBasis !== "case_setting").map((z) => (
                <option key={z.zone} value={`all:${z.zone}`}>Make {z.label} the case’s zone</option>
              ))}
            </optgroup>
          )}
        </select>
      </label>
      {vz.caseBasis !== "case_setting" && (canEditCase ? (
        <Link
          to={`/cases/${encodeURIComponent(caseId)}/phones/set-up#setup-zone`}
          className="inline-flex min-h-8 shrink-0 items-center whitespace-nowrap text-xs font-medium text-foreground underline underline-offset-2"
        >
          Set the case’s zone
        </Link>
      ) : (
        <span className="hidden shrink-0 text-xs text-muted-foreground lg:inline">Someone who can edit the case sets its zone</span>
      ))}
      {error && <span role="alert" className="text-destructive">{setupError(error, "The time zone was not saved. Try again.")}</span>}
    </span>
  )
}
