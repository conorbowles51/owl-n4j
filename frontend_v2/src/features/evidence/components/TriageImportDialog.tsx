import { useEffect, useRef, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Progress } from "@/components/ui/progress"
import { triageImportsKey, useTriageImports, type TriageImport } from "../hooks/use-triage-imports"

const when = (iso: string) => new Date(iso).toLocaleString()
const REFUSED_AT_ONCE = 100

function ImportRow({ item, onContinue, busy }: { item: TriageImport; onContinue: () => void; busy: boolean }) {
  const [all, setAll] = useState(false)
  const running = item.status === "pending" || item.status === "running"
  const { total, completed } = item.progress
  const refused = all ? item.refused : item.refused.slice(0, REFUSED_AT_ONCE)
  return (
    <li className="min-w-0 space-y-2 rounded-lg border p-3 text-xs" data-testid="triage-import">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="break-all font-medium">{item.bundle}</p>
          <p className="text-muted-foreground">
            {running ? "Importing" : item.status === "completed" ? "Finished" : item.status === "stopped" ? "Stopped" : "Not finished"} · {when(item.finished_at ?? item.started_at)}
          </p>
        </div>
        {(item.status === "stopped" || item.status === "failed") && (
          <Button size="sm" variant="outline" disabled={busy} onClick={onContinue}>Continue</Button>
        )}
      </div>
      {running && total > 0 && (
        <>
          <Progress value={(100 * completed) / total} aria-label="Files checked" />
          <p>{completed.toLocaleString()} of {total.toLocaleString()} files checked</p>
        </>
      )}
      {item.error && <p role="alert" className="break-words text-destructive">{item.error}</p>}
      {item.message && <p>{item.message}</p>}
      {!!item.sent && <p>{item.sent.toLocaleString()} sent to processing, highest in triage first.</p>}
      {item.processing_problems.map((problem) => (
        <p key={problem} className="text-status-warning">Some files were not sent to processing: {problem}</p>
      ))}
      {item.refused.length > 0 && (
        <div className="space-y-1">
          <p className="font-medium">Refused ({item.refused.length.toLocaleString()})</p>
          <ul className="space-y-1">
            {refused.map((file, index) => (
              <li key={index} className="min-w-0"><span className="break-all">{file.path}</span> <span className="text-muted-foreground">{file.reason}</span></li>
            ))}
          </ul>
          {refused.length < item.refused.length && (
            <Button size="sm" variant="ghost" className="h-6 px-1 text-xs" onClick={() => setAll(true)}>Show all {item.refused.length.toLocaleString()}</Button>
          )}
        </div>
      )}
    </li>
  )
}

/** Bundles the triage tool left in this machine's import folder, and the imports of this case. */
export function TriageImportDialog({ caseId, open, onOpenChange }: { caseId: string; open: boolean; onOpenChange: (open: boolean) => void }) {
  const client = useQueryClient()
  const query = useTriageImports(caseId, open)
  const start = useMutation({
    mutationFn: (bundle: string) => fetchAPI("/api/triage-import", { method: "POST", body: { case_id: caseId, bundle, process: true } }),
    onSettled: () => client.invalidateQueries({ queryKey: triageImportsKey(caseId) }),
  })
  const imports = query.data?.imports ?? []
  const active = imports.some((i) => i.status === "pending" || i.status === "running")
  const wasActive = useRef(false)
  useEffect(() => {
    if (wasActive.current && !active) {
      for (const key of ["evidence", "evidence-jobs", "evidence-folder-contents", "evidence-folder-tree"]) {
        void client.invalidateQueries({ queryKey: [key] })
      }
    }
    wasActive.current = active
  }, [active, client])
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-xl" data-tour="evidence-triage-import">
        <DialogHeader>
          <DialogTitle>Import from triage</DialogTitle>
          <DialogDescription>Each file keeps the place it came from on the drive.</DialogDescription>
        </DialogHeader>
        {query.isLoading && <p className="text-xs text-muted-foreground">Loading…</p>}
        {query.error && <p role="alert" className="text-xs text-destructive">The bundles could not be loaded.</p>}
        {query.data && query.data.bundles.length === 0 && <p className="text-xs">No bundles are waiting. Make one in the triage tool.</p>}
        <ul className="space-y-2">
          {query.data?.bundles.map((bundle) => (
            <li key={bundle.name} className="flex items-center justify-between gap-2 rounded-lg border p-3 text-xs">
              <div className="min-w-0">
                <p className="break-all font-medium">{bundle.name}</p>
                <p className="text-muted-foreground">Made {when(bundle.made_at)}</p>
              </div>
              <Button size="sm" variant="primary" disabled={active || start.isPending} onClick={() => start.mutate(bundle.name)} data-tour="evidence-triage-import-start">Import</Button>
            </li>
          ))}
        </ul>
        {start.error && <p role="alert" className="text-xs text-destructive">{(start.error as Error).message}</p>}
        {imports.length > 0 && (
          <section aria-label="Imports" className="min-w-0 space-y-2">
            <h3 className="text-xs font-medium">Imports</h3>
            <ul className="space-y-2">
              {imports.map((item) => (
                <ImportRow key={item.id} item={item} busy={active || start.isPending} onContinue={() => start.mutate(item.bundle)} />
              ))}
            </ul>
          </section>
        )}
      </DialogContent>
    </Dialog>
  )
}
