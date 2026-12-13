import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import { failureText } from "../api"
import { renamePhone } from "../summary/overview-api"

/** The longest name a phone can have. The server refuses longer (``LABEL_LIMIT`` in backend
 * ``services/phone/corrections.py``, counted after runs of spaces become one), so the box stops at the same length. */
export const PHONE_NAME_LIMIT = 40

/** "Report name: ..." under a renamed phone's name: the name its report gives it, to match it to the extraction
 * tool's own report. Nothing when the phone keeps its report's name. */
export function ReportName({ label, reportLabel, className }: { label: string | null | undefined; reportLabel: string | null | undefined; className?: string }) {
  if (!reportLabel || reportLabel === label) return null
  return <p className={className ?? "text-xs text-muted-foreground"} data-testid="report-name">Report name: {reportLabel}</p>
}

/**
 * A phone's name with Rename beside it; Rename turns the name into a box in place. Saved as a person's decision
 * (``set_phone_label``); the report's own name stays stored and shows as "Report name". ``heading`` shows the name
 * as the page's heading (a phone's page); a list row shows it as plain text.
 */
export function RenamePhone({ caseId, extraction, label, canEdit, heading = false, compact = false }: {
  caseId: string
  extraction: string
  label: string
  canEdit: boolean
  heading?: boolean
  compact?: boolean
}) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(label)
  const save = useMutation({
    mutationFn: () => renamePhone(caseId, extraction, name.trim()),
    onSuccess: () => {
      setEditing(false)
      void qc.invalidateQueries({ queryKey: ["phone-overview", caseId] })
      void qc.invalidateQueries({ queryKey: ["phone-profile", caseId] })
      void qc.invalidateQueries({ queryKey: ["phones", caseId] })
    },
  })
  if (!editing)
    return (
      <>
        {heading && <h1 className="min-w-0 text-2xl font-bold tracking-tight [overflow-wrap:anywhere]">{label}</h1>}
        <Button size="sm" variant={compact ? "ghost" : "outline"} className={compact ? "min-h-11 px-2 text-xs sm:min-h-8" : undefined}
          onClick={() => { setName(label); setEditing(true) }} disabled={!canEdit}
          aria-label={heading ? "Rename" : `Rename ${label}`}
          disabledReason="A case member who can edit can rename a phone.">Rename</Button>
      </>
    )
  return (
    <form aria-label={`Rename ${heading ? "this phone" : label}`} className="flex flex-wrap items-center gap-2"
      onSubmit={(e) => { e.preventDefault(); if (name.trim() === label) setEditing(false); else if (name.trim()) save.mutate() }}>
      <label htmlFor={`phone-name-${extraction}`} className="sr-only">Phone name</label>
      <input id={`phone-name-${extraction}`} autoFocus maxLength={PHONE_NAME_LIMIT} value={name} onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Escape") setEditing(false) }}
        className={heading ? "min-w-[16rem] rounded border bg-background px-2 py-1 text-lg font-semibold" : "min-h-11 min-w-0 flex-1 rounded border bg-background px-2 py-1 text-sm sm:min-h-8"} />
      <Button type="submit" size="sm" disabled={!name.trim() || save.isPending}>Save name</Button>
      <Button type="button" size="sm" variant="outline" onClick={() => setEditing(false)}>Cancel</Button>
      {save.isPending && <span role="status" className="text-xs">Saving</span>}
      {save.isError && <p role="alert" className="w-full text-xs">{failureText(save.error, "The name could not be saved. Try again.")}</p>}
      <p className="w-full text-xs text-muted-foreground">Every screen, conversation and export uses the new name. The report’s own name stays beside it. Up to {PHONE_NAME_LIMIT} characters.</p>
    </form>
  )
}
