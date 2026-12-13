import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { FilePlus2 } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { clientReportsAPI, type ItemType } from "./api"

/** Adds items to the case's most recently changed client report (a new one when there is none) and says which. */
export function AddToReport({ caseId, items, label, className }: {
  caseId: string
  items: { type: ItemType; id: string }[]
  label?: string
  className?: string
}) {
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const add = async () => {
    setBusy(true)
    let added = 0
    let already = 0
    let reportId = ""
    let title = ""
    try {
      for (const item of items) {
        const result = await clientReportsAPI.addItem(caseId, item.type, item.id, reportId || undefined)
        reportId = result.report.id
        title = result.report.title
        if (result.added) added += 1
        else already += 1
      }
      const words = [added ? `${added} added to` : "", already ? `${already} already in` : ""].filter(Boolean).join(", ")
      toast.success(`${words} the report "${title}"`, {
        action: { label: "Open report", onClick: () => navigate(`/cases/${caseId}/reports?report=${reportId}`) },
      })
    } catch (error) {
      const done = added + already
      const message = error instanceof Error ? error.message : "Not added. Try again."
      toast.error(done ? `${done} of ${items.length} added; the rest were not. ${message}` : message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Button variant="outline" size="sm" className={className} onClick={add} disabled={busy || items.length === 0}
      title="Add to the client report you changed last, or start one">
      <FilePlus2 className="size-3.5" />
      {busy ? "Adding…" : label ?? "Add to report"}
    </Button>
  )
}
