import { useState } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { AlertTriangle, Play } from "lucide-react"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { evidenceAPI } from "../api"
import type { ProcessGate } from "../hooks/use-guarded-process"
import { dollars, waitingSentence } from "../waiting-words"

const WAITING_REFRESH_MS = 60_000

/**
 * One quiet line on the Evidence page: which files wait to be processed (never processed, or stopped when a paid AI
 * service ran out of credit), with one action to process them all once the estimated cost is shown. An AI service
 * out of credit is said in plain words above it.
 */
export function WaitingFilesBar({
  caseId,
  canEdit,
  gate,
}: {
  caseId: string
  canEdit: boolean
  gate: ProcessGate
}) {
  const [open, setOpen] = useState(false)
  const queryClient = useQueryClient()
  const waiting = useQuery({
    queryKey: ["evidence-waiting", caseId],
    queryFn: () => evidenceAPI.waiting(caseId),
    refetchInterval: WAITING_REFRESH_MS,
  })
  const data = waiting.data
  if (!data || (data.count === 0 && data.credit.length === 0)) return null

  const processAll = async () => {
    const outcome = await gate.start({ fileIds: data.file_ids })
    setOpen(false)
    if (outcome !== "started") return
    toast.success("Processing started")
    void queryClient.invalidateQueries({ queryKey: ["evidence-waiting", caseId] })
  }
  const busy = gate.isChecking || gate.isProcessing

  return (
    <div className="space-y-2 border-b border-border px-4 py-2 text-sm" data-testid="waiting-files">
      {data.credit.map((item) => (
        <div
          key={item.provider}
          role="status"
          className="flex items-start gap-2 rounded-md border border-status-warning/50 bg-status-warning-soft px-3 py-2"
        >
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-status-warning" aria-hidden />
          <span>
            {item.message} An administrator adds credit on the {item.provider} website.
          </span>
        </div>
      ))}
      {data.count > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-muted-foreground">{waitingSentence(data.count, data.stopped_for_credit)}</span>
          {canEdit && (
            <Button size="sm" variant="outline" onClick={() => setOpen(true)} disabled={busy}>
              <Play className="size-3.5" aria-hidden />
              Process the waiting files
            </Button>
          )}
        </div>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Process {data.count.toLocaleString("en-US")} waiting files?</DialogTitle>
            <DialogDescription>
              Estimated cost: {dollars(data.estimated_cost_usd)}. This is an estimate from what{" "}
              {data.estimate_basis.files_measured.toLocaleString("en-US")} files of the same kinds cost in the last{" "}
              {data.estimate_basis.days} days, not a price.
            </DialogDescription>
          </DialogHeader>
          <ul className="max-h-40 overflow-auto text-sm text-muted-foreground" aria-label="Waiting files by kind">
            {data.kinds.map((item) => (
              <li key={item.kind}>
                {item.count.toLocaleString("en-US")} {item.kind.toUpperCase()}
              </li>
            ))}
          </ul>
          <p className="text-sm text-muted-foreground">
            To choose files one by one instead, show only Unprocessed files in the list and select them.
          </p>
          {data.credit.length > 0 && (
            <p className="text-sm text-amber-700 dark:text-amber-400">
              {data.credit.map((item) => item.provider).join(" and ")} still has no credit. The files will wait
              again until credit is added.
            </p>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Not now
            </Button>
            <Button onClick={processAll} disabled={busy}>
              Process {data.count.toLocaleString("en-US")} files
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
