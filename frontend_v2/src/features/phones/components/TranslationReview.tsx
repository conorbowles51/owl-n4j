import { useState } from "react"
import { Button } from "@/components/ui/button"
import { confirmTranslation, correctTranslation } from "../api"
import type { Translation } from "../schemas"

/** The mark a machine translation carries, and a person's correction above the machine translation (07 4.6): both
 * stay shown, and the correction is the text searched. */
export function TranslationOrigin({ t }: { t: Translation }) {
  return (
    <>
      {t.origin?.words && <p className="font-medium" data-origin={t.origin.state}>{t.origin.words}</p>}
      {t.corrected_text != null && (
        <>
          <p className="text-muted-foreground">Corrected translation, used in search:</p>
          <p className="whitespace-pre-wrap break-words text-sm">{t.corrected_text}</p>
          <p className="text-muted-foreground">Machine translation, kept as it was made:</p>
        </>
      )}
    </>
  )
}

/** Confirm a machine translation against the original, or correct it with a reason. */
export function TranslationReview({ caseId, t, onSaved }: { caseId: string; t: Translation; onSaved: () => Promise<unknown> | void }) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState("")
  const [reason, setReason] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  if (t.state !== "done" || t.outcome !== "translated" || t.stale) return null
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
      setEditing(false)
      await onSaved()
    } catch (e) {
      setError(e instanceof Error ? e.message : "The change could not be saved.")
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="flex flex-col gap-1" onClick={(e) => e.stopPropagation()}>
      {!editing && (
        <div className="flex flex-wrap gap-1">
          {t.origin?.state !== "confirmed" && (
            <Button size="sm" variant="outline" className="h-auto max-w-full whitespace-normal py-0.5 text-left text-xs" disabled={busy} onClick={() => run(() => confirmTranslation(caseId, t.id))}>
              I checked it against the original: confirm
            </Button>
          )}
          <Button size="sm" variant="outline" className="h-auto max-w-full whitespace-normal py-0.5 text-left text-xs" disabled={busy} onClick={() => { setDraft(t.effective_text ?? t.text ?? ""); setReason(""); setEditing(true) }}>
            Correct this translation
          </Button>
        </div>
      )}
      {editing && (
        <form className="flex flex-col gap-1" onSubmit={(e) => { e.preventDefault(); void run(() => correctTranslation(caseId, t.id, draft, reason)) }}>
          <label className="flex flex-col gap-0.5">Corrected translation
            <textarea className="rounded border bg-background p-1" rows={3} value={draft} onChange={(e) => setDraft(e.target.value)} />
          </label>
          <label className="flex flex-col gap-0.5">Reason, in your own words
            <input className="rounded border bg-background p-1" value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          <p className="text-muted-foreground">The machine translation stays shown beside your correction. Your correction is the text searched.</p>
          <div className="flex gap-1">
            <Button size="sm" type="submit" disabled={busy || !draft.trim() || !reason.trim()}>Save correction</Button>
            <Button size="sm" type="button" variant="ghost" disabled={busy} onClick={() => setEditing(false)}>Cancel</Button>
          </div>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  )
}
