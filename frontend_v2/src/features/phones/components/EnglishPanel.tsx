import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { Button } from "@/components/ui/button"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { editTranslation, failureText, getTranslations, markTranslationsReviewed, replaceInThread, translateMessage, type ReplacePreview } from "../api"
import { translationKey } from "../lib/translation-key"
import { offersTranslation } from "../lib/translation-offer"
import { TranslateFrom } from "./TranslateFrom"
import type { StreamRow, Translation } from "../schemas"

/**
 * The English panel (lx-transview): the conversation's English in a column beside the original, one line per message.
 * A line is corrected in place (Enter saves and moves to the next line, Escape puts it back); the machine translation
 * stays as made and stays visible under a corrected line, and the corrected one is the text searched and exported.
 * One sentence in the header says what the marks mean; each line carries a small mark with its details on hover.
 */

const waiting = (t: Translation | null | undefined) => t?.state === "queued" || t?.state === "running"
const hasText = offersTranslation

/** The translation shown for a row, kept in the same cache as the rest of the screen. */
function useRowTranslation(caseId: string, row: StreamRow) {
  return useQuery({
    queryKey: translationKey(caseId, row.event_uid, row.body),
    queryFn: async () => (await getTranslations(caseId, "message", [row.event_uid]))[row.event_uid] ?? null,
    initialData: row.translation ?? null,
    enabled: hasText(row),
    staleTime: Infinity,
    refetchInterval: (query) => (waiting(query.state.data) ? 3000 : false),
  })
}

/** The translation of a row as last seen on this screen (for marking a stretch reviewed). */
function shownTranslation(qc: ReturnType<typeof useQueryClient>, caseId: string, row: StreamRow): Translation | null {
  return (qc.getQueryData(translationKey(caseId, row.event_uid, row.body)) as Translation | null | undefined) ?? row.translation ?? null
}

function Mark({ t }: { t: Translation }) {
  const state = t.stale ? "stale" : t.origin?.state === "corrected" ? "corrected" : t.origin?.state === "confirmed" ? "confirmed" : "machine"
  const word = { stale: "Out of date", corrected: "Corrected", confirmed: "Reviewed", machine: "Machine" }[state]
  // the model, not the screen label: that one says the original is "above", and here it is beside
  const madeBy = `Made by ${[t.model ?? "a translation model", t.model_version].filter(Boolean).join(" ")} on this server.`
  const detail = [t.stale ? t.stale_words : t.origin?.words, madeBy].filter(Boolean).join(" ")
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span tabIndex={0} data-mark={state} className={state === "machine" ? "rounded border px-1 text-[10px] text-muted-foreground" : "rounded border border-status-review px-1 text-[10px] font-medium"}>
          {word}
        </span>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs text-xs">{detail}</TooltipContent>
    </Tooltip>
  )
}

/** Focus the next English line below this one, if there is one on screen. */
function focusNext(from: HTMLElement) {
  const all = Array.from(document.querySelectorAll<HTMLTextAreaElement>("textarea[data-english-edit]"))
  const i = all.indexOf(from as HTMLTextAreaElement)
  all[i + 1]?.focus()
}

export function EnglishCell({ caseId, row, canEdit = true }: { caseId: string; row: StreamRow; canEdit?: boolean }) {
  const qc = useQueryClient()
  const q = useRowTranslation(caseId, row)
  const t = q.data
  const used = t?.effective_text ?? t?.text ?? ""
  const [draft, setDraft] = useState(used)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => setDraft(used), [used])
  if (!hasText(row)) return null

  const ask = async (language?: string) => {
    setError(null)
    try {
      qc.setQueryData(translationKey(caseId, row.event_uid, row.body), await (language ? translateMessage(caseId, row.event_uid, language) : translateMessage(caseId, row.event_uid)))
    } catch (e) {
      setError(failureText(e, "The translation could not be asked for."))
    }
  }
  const save = async () => {
    const value = draft.trim()
    if (!t || !value || value === used.trim()) {
      setDraft(used)
      return
    }
    setBusy(true)
    setError(null)
    try {
      await editTranslation(caseId, t.id, value)
      await q.refetch()
    } catch (e) {
      setError(failureText(e, e instanceof Error && e.message ? e.message : "The correction could not be saved. Your words are still in the line."))
    } finally {
      setBusy(false)
    }
  }

  if (waiting(t)) return <p className="text-xs text-muted-foreground" data-testid="english-cell">Being translated on this server.</p>
  if (!t || t.state === "failed" || t.outcome !== "translated") {
    // not translated: say why, and offer to ask again or name the language (the identifier can be wrong)
    const words = !t ? "Not translated yet." : t.state === "failed" ? t.error : t.outcome_words
    return (
      <div className="flex flex-col gap-0.5 text-xs text-muted-foreground" data-testid="english-cell" onClick={(e) => e.stopPropagation()}>
        <p role={t?.state === "failed" ? "alert" : undefined} title={t?.language_words ?? undefined}>{words}</p>
        {canEdit && (
          <>
            {(!t || t.state === "failed" || t.asks_again) && (
              <Button size="sm" variant="link" className="h-auto self-start p-0 text-xs" onClick={() => void ask()}>
                {t ? "Try translating again" : "Translate"}
              </Button>
            )}
            <TranslateFrom busy={false} onAsk={(l) => void ask(l)} />
          </>
        )}
        {error && <p role="alert">{error}</p>}
      </div>
    )
  }

  const editable = canEdit && !t.stale
  return (
    <div className="flex flex-col gap-0.5" data-testid="english-cell" onClick={(e) => e.stopPropagation()}>
      <div className="flex items-start gap-1">
        <Mark t={t} />
        {editable ? (
          <textarea
            data-english-edit
            aria-label="English translation of this message"
            className="min-w-0 flex-1 resize-none rounded border border-transparent bg-transparent px-1 text-sm [field-sizing:content] hover:border-border focus:border-ring focus:outline-none"
            rows={Math.max(1, used.split("\n").length)}
            value={draft}
            disabled={busy}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => void save()}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault()
                const el = e.currentTarget
                focusNext(el)
                el.blur()
              } else if (e.key === "Escape") {
                e.preventDefault()
                setDraft(used)
                e.currentTarget.blur()
              }
            }}
          />
        ) : (
          <p className="min-w-0 flex-1 whitespace-pre-wrap break-words px-1 text-sm">{used}</p>
        )}
      </div>
      {t.corrected_text != null && (
        <p className="pl-1 text-xs text-muted-foreground" data-testid="machine-kept">
          Machine translation, as made: {t.text}
        </p>
      )}
      {t.stale && (
        <Button size="sm" variant="link" className="h-auto self-start p-0 text-xs" onClick={() => void ask()}>
          Translate the corrected text
        </Button>
      )}
      {busy && <p role="status" className="text-xs">Saving</p>}
      {error && <p role="alert" className="text-xs">{error}</p>}
    </div>
  )
}

const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`

/** The panel's header: the two columns named once, what the marks mean, the case switch and the bulk tools. */
export function EnglishPanelHeader({ caseId, threadKey, caseShown, onCaseShown, selection, canEdit = true }: {
  caseId: string
  threadKey: string | null
  caseShown: boolean
  onCaseShown: (on: boolean) => void
  selection: { rows: StreamRow[]; all: boolean }
  canEdit?: boolean
}) {
  const qc = useQueryClient()
  const [find, setFind] = useState("")
  const [replacement, setReplacement] = useState("")
  const [matchCase, setMatchCase] = useState(false)
  const [wholeWords, setWholeWords] = useState(true)
  const [preview, setPreview] = useState<ReplacePreview | null>(null)
  const [finding, setFinding] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const refresh = () => qc.invalidateQueries({ queryKey: ["phone-translation", caseId] })
  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    setNote(null)
    try {
      await fn()
    } catch (e) {
      setNote(failureText(e, e instanceof Error && e.message ? e.message : "That could not be done. Nothing was changed."))
    } finally {
      setBusy(false)
    }
  }
  const selectedIds = selection.rows.map((r) => shownTranslation(qc, caseId, r)).filter((t): t is Translation => !!t && t.state === "done" && t.outcome === "translated" && !t.stale).map((t) => t.id)
  const markReviewed = () =>
    run(async () => {
      const got = await markTranslationsReviewed(caseId, selection.all && threadKey ? { threadKey } : { ids: selectedIds })
      await refresh()
      const out = got.left_out.out_of_date ? ` ${plural(got.left_out.out_of_date, "was", "were")} left out: made from an earlier text of a corrected message.` : ""
      setNote(`Marked the English of ${plural(got.marked, "message", "messages")} reviewed.${out}`)
    })
  const n = selection.all ? null : selectedIds.length
  return (
    <div className="flex flex-col gap-1 border-b bg-muted/30 px-3 py-1.5 text-xs" role="region" aria-label="English panel" data-testid="english-header">
      <p>
        {canEdit
          ? "English on the right is a machine translation unless marked Corrected or Reviewed. Click a line to correct it, Enter for the next; the machine translation is kept. Tick messages to mark their English reviewed."
          : "English on the right is a machine translation unless marked Corrected or Reviewed. Nothing for you to do: people who can edit this case correct it."}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <label className="inline-flex items-center gap-1" title={canEdit ? undefined : "Only people who can edit this case change this."}>
          <input type="checkbox" checked={caseShown} disabled={!canEdit} onChange={(e) => onCaseShown(e.target.checked)} />
          Show English in every conversation of this case
        </label>
        {canEdit && threadKey && !finding && (
          <Button size="sm" variant="outline" onClick={() => setFinding(true)}>
            Find and replace
          </Button>
        )}
        {canEdit && threadKey && (n === null || n > 0) && (
          <Button size="sm" variant="outline" disabled={busy} onClick={() => void markReviewed()}>
            {n === null ? "Mark all English here reviewed" : `Mark the English of ${plural(n, "message", "messages")} reviewed`}
          </Button>
        )}
      </div>
      {canEdit && threadKey && finding && (
        <form
          className="flex flex-wrap items-center gap-1"
          onSubmit={(e) => {
            e.preventDefault()
            void run(async () => setPreview(await replaceInThread(caseId, threadKey, find, replacement, matchCase, false, wholeWords)))
          }}
        >
          <input aria-label="Find in the English" placeholder="Find in the English" className="w-36 rounded border bg-background px-1 py-0.5" value={find} onChange={(e) => (setFind(e.target.value), setPreview(null))} />
          <input aria-label="Replace with" placeholder="Replace with" className="w-36 rounded border bg-background px-1 py-0.5" value={replacement} onChange={(e) => (setReplacement(e.target.value), setPreview(null))} />
          <label className="inline-flex items-center gap-1">
            <input type="checkbox" checked={matchCase} onChange={(e) => (setMatchCase(e.target.checked), setPreview(null))} />
            Match case
          </label>
          <label className="inline-flex items-center gap-1" title="When off, finding aces also changes places.">
            <input type="checkbox" checked={wholeWords} onChange={(e) => (setWholeWords(e.target.checked), setPreview(null))} />
            Whole words only
          </label>
          <Button size="sm" variant="outline" type="submit" disabled={busy || !find.trim()}>
            Show the changes
          </Button>
          <Button size="sm" variant="ghost" type="button" onClick={() => (setFinding(false), setPreview(null))}>
            Close
          </Button>
        </form>
      )}
      <div className="hidden font-semibold @3xl:flex" aria-hidden>
        <span className="flex-1">Original</span>
        <span className="w-[42%] shrink-0 pl-3">English</span>
      </div>
      {preview && threadKey && (
        <div className="flex flex-col gap-1 rounded border bg-background p-2" data-testid="replace-preview">
          <p role="status">
            {preview.messages
              ? `"${preview.find}" is in the English of ${plural(preview.messages, "message", "messages")} (${plural(preview.hits, "time", "times")}). Each change is saved as a correction; the machine translation is kept.`
              : wholeWords
                ? `"${preview.find}" is not a whole word in this conversation's English. Untick Whole words only to find it inside longer words.`
                : `"${preview.find}" is not in this conversation's English.`}
            {preview.left_out_out_of_date ? ` ${plural(preview.left_out_out_of_date, "translation is", "translations are")} left out: made from an earlier text of a corrected message.` : ""}
          </p>
          <ul className="max-h-40 overflow-auto">
            {preview.items.map((i) => (
              <li key={i.translation_id} className="border-b py-0.5">
                <span className="line-through">{i.before}</span> <span aria-hidden>→</span> <span>{i.after}</span>
              </li>
            ))}
          </ul>
          <div className="flex gap-1">
            {preview.messages > 0 && (
              <Button
                size="sm"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    const got = await replaceInThread(caseId, threadKey, preview.find, preview.replacement, matchCase, true, wholeWords)
                    await refresh()
                    setPreview(null)
                    setNote(`Replaced in ${plural(got.saved ?? 0, "message", "messages")}. Each keeps its machine translation.`)
                  })
                }
              >
                Replace in {plural(preview.messages, "message", "messages")}
              </Button>
            )}
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => setPreview(null)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {note && <p role="status" data-testid="english-note">{note}</p>}
    </div>
  )
}
