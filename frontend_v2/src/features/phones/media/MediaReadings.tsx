import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Fragment, useState } from "react"
import { Button } from "@/components/ui/button"
import { TranslateFrom } from "../components/TranslateFrom"
import { TranslationOrigin, TranslationReview } from "../components/TranslationReview"
import { useCollectTargets } from "../collect-targets"
import { translationKey } from "../lib/translation-key"
import { MachineTextPrompt } from "./MachineTextPrompt"
import { fmtSeconds } from "./media-words"
import { acceptDerivedText, confirmDerivedText, correctDerivedText, getDerivedTexts, getTranslations, requestDerivedText, translateDerivedText, type DerivedText } from "../api"

/** Exactly what made a machine text (05 17.4): model id, version, the weights' hash and the input's hash, in
 * full. Older texts that did not record it say so. */
function MadeBy({ x }: { x: DerivedText }) {
  if (!x.model_id) return <p className="text-xs text-muted-foreground">The model's exact weights were not recorded for this text.</p>
  const rows: [string, string][] = [
    ["Model", `${x.model_id} (${x.model_version ?? "version not recorded"})`],
    ["Weights SHA-256", x.weights_sha256 ?? "not recorded"],
    ["File read (SHA-256)", x.input_sha256 ?? "not recorded"],
  ]
  if (x.sniffed_container) rows.push(["File kind, from its contents", x.sniffed_container])
  if (x.language) rows.push(["Language detected", x.language])
  if (x.parameters) rows.push(["Settings", Object.entries(x.parameters).map(([k, v]) => `${k}: ${String(v)}`).join("; ")])
  return (
    <details className="text-xs text-muted-foreground">
      <summary className="cursor-pointer">What made this text</summary>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-2 gap-y-0.5">
        {rows.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd className="break-all font-mono">{v}</dd></Fragment>)}
      </dl>
    </details>
  )
}

/** A person checks machine text (07 4.6, M-6): confirm it stands, or correct it with a reason. The machine original
 * stays shown under a correction; the corrected text is the one searched and quoted. */
function Review({ caseId, x, onSaved }: { caseId: string; x: DerivedText; onSaved: () => Promise<unknown> }) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState("")
  const [reason, setReason] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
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
  const what = x.kind === "transcript" ? "the audio" : "the image"
  return (
    <div className="flex flex-col gap-1">
      {!editing && (
        <div className="flex flex-wrap gap-1">
          {x.origin?.state !== "confirmed" && (
            <Button size="sm" variant="outline" disabled={busy} onClick={() => run(() => confirmDerivedText(caseId, x.id))}>
              I checked it against {what}: confirm
            </Button>
          )}
          <Button size="sm" variant="outline" disabled={busy} onClick={() => { setDraft(x.effective_text ?? x.text ?? ""); setReason(""); setEditing(true) }}>
            Correct this text
          </Button>
        </div>
      )}
      {editing && (
        <form className="flex flex-col gap-1" onSubmit={(e) => { e.preventDefault(); void run(() => correctDerivedText(caseId, x.id, draft, reason)) }}>
          <label className="flex flex-col gap-0.5">Corrected text
            <textarea className="rounded border p-1" rows={4} value={draft} onChange={(e) => setDraft(e.target.value)} />
          </label>
          <label className="flex flex-col gap-0.5">Reason, in your own words
            <input className="rounded border p-1" value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          <p className="text-muted-foreground">The machine text stays shown beside your correction. Your correction is the text searched and quoted.</p>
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

function MachineBody({ x }: { x: DerivedText }) {
  return x.segments.length ? (
    <ol className="flex flex-col gap-0.5">
      {x.segments.map((s, i) => <li key={i}><span className="font-mono text-muted-foreground">{fmtSeconds(s.start)}</span> {s.text}</li>)}
    </ol>
  ) : x.text ? (
    <p className="whitespace-pre-wrap">{x.text}</p>
  ) : (
    <p>No text was found.</p>
  )
}

/** A machine translation of a finished transcript or image text (05 17.5), under the text it was made from: each
 * transcript segment keeps its time. Made by a local model; nothing is sent anywhere. */
function DerivedTranslation({ caseId, x }: { caseId: string; x: DerivedText }) {
  const qc = useQueryClient()
  const key = translationKey(caseId, x.id, x.effective_text ?? x.corrected_text ?? x.text)
  const q = useQuery({
    queryKey: key,
    queryFn: async () => (await getTranslations(caseId, "derived_text", [x.id]))[x.id] ?? null,
    refetchInterval: (query) => (query.state.data?.state === "queued" || query.state.data?.state === "running" ? 3000 : false),
  })
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (!(x.effective_text ?? x.text)) return null
  const t = q.data
  const ask = async (language?: string) => {
    setBusy(true)
    setError(null)
    try {
      qc.setQueryData(key, await (language ? translateDerivedText(caseId, x.id, language) : translateDerivedText(caseId, x.id)))
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : "The translation could not be asked for.")
    } finally {
      setBusy(false)
    }
  }
  const what = x.kind === "transcript" ? "transcript" : "text"
  return (
    <div className="flex flex-col gap-1" aria-label="Machine translation">
      {t?.state === "queued" && <p role="status">Waiting to be translated on this server.</p>}
      {t?.state === "running" && <p role="status">Being translated now.</p>}
      {t?.state === "failed" && <p role="alert">{t.error}</p>}
      {t?.state === "done" && t.outcome === "translated" && (
        <div className="flex flex-col gap-0.5 border-l-2 pl-2">
          {t.stale && <p className="font-medium">{t.stale_words}</p>}
          <p className="font-medium">Machine translation from {t.detected_language_name ?? "another language"}</p>
          <TranslationOrigin t={t} />
          <p className="italic text-muted-foreground">{t.label}</p>
          {t.segments.some((g) => g.start != null) ? (
            <ol className="flex flex-col gap-0.5">
              {t.segments.map((g, i) => <li key={i}><span className="font-mono text-muted-foreground">{fmtSeconds(g.start ?? 0)}</span> {g.text}</li>)}
            </ol>
          ) : (
            <p className="whitespace-pre-wrap">{t.text}</p>
          )}
          {t.language_words && <p className="text-muted-foreground">{t.language_words}</p>}
          <TranslationReview caseId={caseId} t={t} onSaved={() => q.refetch()} />
        </div>
      )}
      {t?.state === "done" && t.outcome !== "translated" && <p className="text-muted-foreground">{t.outcome_words} {t.language_words}</p>}
      {error && <p role="alert">{error}</p>}
      {!q.isLoading && (!t || t.state === "failed" || t.stale || t.asks_again) && (
        <Button size="sm" variant="outline" className="self-start" disabled={busy} onClick={() => void ask()}>
          {t?.stale ? `Translate the corrected ${what}` : t?.asks_again ? `Try translating this ${what} again` : `Translate this ${what}`}
        </Button>
      )}
      {!q.isLoading && t?.state !== "queued" && t?.state !== "running" && <TranslateFrom busy={busy} onAsk={(l) => void ask(l)} />}
    </div>
  )
}

/** CO-18 and M-7: machine text used in a dossier assessment. An unconfirmed text is shown with its original first
 * (confirm it, or keep it marked); the assessment is stored as AI-assisted, "Read by <model>, accepted by <name>". */
function UseInAssessment({ caseId, x, filename, onSaved }: { caseId: string; x: DerivedText; filename: string | null; onSaved: () => Promise<unknown> }) {
  const [open, setOpen] = useState(false)
  const [dossier, setDossier] = useState("")
  const [category, setCategory] = useState("Statement")
  const [settled, setSettled] = useState(false)
  const [done, setDone] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const targets = useCollectTargets(open ? caseId : "")
  const dossiers = targets.targets.filter((t) => t.kind === "dossier")
  const needsAnswer = !x.origin?.confirmed
  if (!open) return <Button size="sm" variant="outline" className="self-start" onClick={() => setOpen(true)}>Use in a dossier assessment</Button>
  const save = async () => {
    setBusy(true)
    setError(null)
    try {
      const r = await acceptDerivedText(caseId, x.id, dossier, category.trim())
      setDone(r.read_by ?? "Added.")
      await onSaved()
    } catch (e) {
      setError(e instanceof Error ? e.message : "The assessment could not be saved.")
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="flex flex-col gap-1 rounded border p-2">
      {needsAnswer && (
        <MachineTextPrompt caseId={caseId} onSettled={setSettled} onConfirmed={() => void onSaved()}
          facts={{ total: 1, unconfirmed: 1, items_cap: 1, items: [{ id: x.id, file_uid: x.file_uid, kind: x.kind, filename, words: x.origin?.words ?? x.label }] }} />
      )}
      <label className="flex flex-col gap-0.5">Dossier
        <select className="rounded border p-1" value={dossier} onChange={(e) => setDossier(e.target.value)}>
          <option value="">Choose a dossier</option>
          {dossiers.map((d) => <option key={d.id} value={d.id}>{d.label}</option>)}
        </select>
      </label>
      {targets.note && <p className="text-muted-foreground">{targets.note}</p>}
      <label className="flex flex-col gap-0.5">Assessment category
        <input className="rounded border p-1" value={category} maxLength={128} onChange={(e) => setCategory(e.target.value)} />
      </label>
      <p className="text-muted-foreground">Stored as AI-assisted, with the model that read it and your name.</p>
      {done ? <p role="status">Added to the dossier: {done}</p> : (
        <div className="flex gap-1">
          <Button size="sm" disabled={busy || !dossier || !category.trim() || (needsAnswer && !settled)} disabledReason={busy ? undefined : !dossier ? "Choose a dossier first." : !category.trim() ? "Type an assessment category." : needsAnswer && !settled ? "Confirm the machine-generated text above, or keep it marked." : undefined} onClick={save}>Add to the assessment</Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => setOpen(false)}>Cancel</Button>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  )
}


/** Machine-generated text (03 8.3, M-3): asked for here, made by a model on the server, always shown with its
 * label under the original. Nothing is sent anywhere. */
export function DerivedTexts({ caseId, fileUid, category, filename = null }: { caseId: string; fileUid: string; category: string | null; filename?: string | null }) {
  const client = useQueryClient()
  // A file the report left uncategorised may be read either way; its contents decide (05 17.4 point 1).
  const uncategorised = !category || category === "Uncategorized"
  const kinds: ("ocr" | "transcript")[] = category === "Image" ? ["ocr"] : category === "Audio" || category === "Video" ? ["transcript"] : uncategorised ? ["ocr", "transcript"] : []
  const q = useQuery({
    queryKey: ["phone-media-derived", caseId, fileUid],
    queryFn: () => getDerivedTexts(caseId, fileUid),
    refetchInterval: (query) => (query.state.data?.items.some((x) => x.state === "queued" || x.state === "running") ? 3000 : false),
  })
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const items = q.data?.items ?? []
  const waiting = items.some((x) => x.state === "queued" || x.state === "running")
  const ask = async (kind: "ocr" | "transcript") => {
    setBusy(true)
    setError(null)
    try {
      await requestDerivedText(caseId, fileUid, kind)
      await client.invalidateQueries({ queryKey: ["phone-media-derived", caseId, fileUid] })
    } catch (e) {
      setError(e instanceof Error ? e.message : "The request could not be made.")
    } finally {
      setBusy(false)
    }
  }
  if (!kinds.length && !items.length) return null
  return (
    <section aria-label="Machine-generated text" className="flex flex-col gap-1">
      <h3 className="font-medium">Machine-generated text</h3>
      {uncategorised && kinds.length > 0 && <p className="text-muted-foreground">The report does not say what kind of file this is; its contents decide which reading works.</p>}
      {kinds.map((kind) => (
        <Button key={kind} size="sm" variant="outline" onClick={() => ask(kind)} disabled={busy || waiting} className="self-start">
          {kind === "ocr" ? "Read text in this image" : "Transcribe this audio"}
        </Button>
      ))}
      <p className="text-muted-foreground">Made by a model on this server; nothing is sent anywhere. Until a person confirms or corrects it, it is marked as not checked.</p>
      {error && <p role="alert">{error}</p>}
      {items.map((x) => (
        <div key={x.id} className="flex flex-col gap-1 rounded border p-2">
          {x.state === "queued" && <p role="status">Waiting to be read.</p>}
          {x.state === "running" && <p role="status">Being read now.</p>}
          {x.state === "failed" && <p role="alert">{x.error}</p>}
          {x.state === "done" && (
            <>
              {x.origin?.words && <p className="font-medium" data-origin={x.origin.state}>{x.origin.words}</p>}
              {x.in_use === false && <p className="text-muted-foreground">Another reading of this file is the one searched and exported.</p>}
              {x.corrected_text != null ? (
                <>
                  <p className="text-muted-foreground">Corrected text, used in search and quotes:</p>
                  <p className="whitespace-pre-wrap">{x.corrected_text}</p>
                  <details open className="text-muted-foreground">
                    <summary className="cursor-pointer">Machine original, kept as it was read</summary>
                    <p className="italic">{x.label}</p>
                    <MachineBody x={x} />
                  </details>
                </>
              ) : (
                <>
                  <p className="italic text-muted-foreground">{x.label}</p>
                  <MachineBody x={x} />
                </>
              )}
              {x.provider_words && <p className="text-muted-foreground">{x.provider_words}</p>}
              <MadeBy x={x} />
              <DerivedTranslation caseId={caseId} x={x} />
              <Review caseId={caseId} x={x} onSaved={() => client.invalidateQueries({ queryKey: ["phone-media-derived", caseId, fileUid] })} />
              {x.text || x.corrected_text ? <UseInAssessment caseId={caseId} x={x} filename={filename} onSaved={() => client.invalidateQueries({ queryKey: ["phone-media-derived", caseId, fileUid] })} /> : null}
            </>
          )}
        </div>
      ))}
    </section>
  )
}
