import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Check, Pencil } from "lucide-react"
import { useRowTranslation, waiting } from "./hooks"
import { useEffect, useState } from "react"
import { Button } from "@/components/ui/button"
import { failureText, translateMessage } from "../api"
import { translationKey } from "../lib/translation-key"
import { offersTranslation } from "../lib/translation-offer"
import type { StreamRow, Translation } from "../schemas"
import { TranslateFrom } from "../components/TranslateFrom"
import { lineIsRight, makeRule, previewRule, saveLine, undoLine } from "./api"
import { changedWords, doubtfulEnglish, markKind, originalWords, plural, signKind, signWords, sourceWordFor, splitDoubtful, staleWords } from "./words"

/**
 * One message's English, beside its original or in its place (pd-trans, design English; cf-trans B). The machine's
 * own English carries no badge: the footer line says once that English is a translation model's. A line a person
 * corrected carries a small pencil, and one a person checked a small tick; each says who and when on hover and in the
 * line's details, and a correction keeps the machine's English visible, struck through. A person who can edit the
 * case corrects the line in place and can apply the change of one word to every line of the case that uses it; each
 * change can be undone.
 */

/** The pencil or the tick beside a line's English; nothing for the machine's own English. */
export function EnglishSign({ t }: { t: Translation }) {
  const kind = signKind(t)
  const words = signWords(t)
  if (!kind || !words) return null
  const Icon = kind === "pencil" ? Pencil : Check
  return (
    <span
      tabIndex={0}
      role="img"
      data-sign={kind}
      data-mark={markKind(t)}
      aria-label={words}
      title={words}
      className="inline-flex size-4 shrink-0 items-center justify-center rounded text-status-review focus:outline-none focus:ring-2 focus:ring-ring"
    >
      <Icon className="size-3" aria-hidden />
    </span>
  )
}

function EnglishText({ t, value }: { t: Translation; value: string }) {
  const parts = splitDoubtful(value, doubtfulEnglish(t))
  return (
    <p className="whitespace-pre-wrap break-words text-sm leading-relaxed" lang="en">
      {parts.map((p, i) =>
        p.doubtful ? (
          <span key={i} data-doubtful title="The translation model was unsure of this word: check it against the original." className="underline decoration-status-warning decoration-dotted decoration-2 underline-offset-4">
            {p.text}
          </span>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </p>
  )
}

/** The editor under a line: the English, and (for a one-word change) the offer to use it in every line. */
function Corrector({ caseId, row, t, onDone }: { caseId: string; row: StreamRow; t: Translation; onDone: (note: string | null) => void }) {
  const used = t.effective_text ?? t.text ?? ""
  const [value, setValue] = useState(used)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const change = changedWords(used, value)
  const guessed = change ? sourceWordFor(t, change.from) : null
  const [source, setSource] = useState<string>("")
  const sourceWord = source || guessed || ""
  const [everywhere, setEverywhere] = useState(true)
  const ruleQ = useQuery({
    queryKey: ["translation-rule-preview", caseId, sourceWord, change?.from, change?.to],
    queryFn: () => previewRule(caseId, sourceWord, change!.from, change!.to),
    enabled: !!change && !!sourceWord,
    retry: false,
  })
  const lines = ruleQ.data?.lines ?? 0
  const save = async () => {
    setBusy(true)
    setError(null)
    try {
      if (change && sourceWord && everywhere && lines > 1) {
        const got = await makeRule(caseId, sourceWord, change.from, change.to)
        onDone(`“${got.source_word}” is now “${got.english}” in ${plural(got.changed, "line", "lines")} of this case.${got.left ? ` ${plural(got.left, "line uses", "lines use")} the word with other English: check ${got.left === 1 ? "it" : "them"} on the Translations page.` : ""}`)
      } else {
        await saveLine(caseId, t.id, value)
        onDone(null)
      }
    } catch (e) {
      setError(failureText(e, e instanceof Error && e.message ? e.message : "The English could not be saved. Your words are still here."))
    } finally {
      setBusy(false)
    }
  }
  const words = originalWords(row.body ?? "")
  return (
    <form
      className="mt-2 flex flex-col gap-2 rounded-lg border bg-card p-3 text-left"
      onSubmit={(e) => {
        e.preventDefault()
        void save()
      }}
    >
      <label htmlFor={`fix-${t.id}`} className="text-xs font-semibold">
        Correct this line
      </label>
      <input
        id={`fix-${t.id}`}
        autoFocus
        className="h-9 rounded-md border border-ring bg-background px-2 text-sm"
        value={value}
        disabled={busy}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onDone(null)
        }}
      />
      {change && (
        <div className="flex flex-col gap-1 text-xs">
          {!guessed && (
            <label className="flex flex-wrap items-center gap-1">
              The word in the original for “{change.from}”:
              <select className="rounded border bg-background px-1 py-0.5" value={source} onChange={(e) => setSource(e.target.value)} lang="es">
                <option value="">choose a word</option>
                {words.map((w) => (
                  <option key={w} value={w}>
                    {w}
                  </option>
                ))}
              </select>
            </label>
          )}
          {sourceWord && lines > 1 && (
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-0.5" checked={everywhere} onChange={(e) => setEverywhere(e.target.checked)} />
              <span>
                Translate “{sourceWord}” as “{change.to}” in all {plural(lines, "line", "lines")} of this case that use it. You can see and undo each one.
              </span>
            </label>
          )}
          {sourceWord && ruleQ.isSuccess && lines <= 1 && <span className="text-muted-foreground">No other line of this case uses “{sourceWord}” with “{change.from}”.</span>}
        </div>
      )}
      <div className="flex gap-2">
        <Button size="sm" type="submit" disabled={busy || !value.trim() || value.trim() === used.trim()}>
          Save
        </Button>
        <Button size="sm" variant="outline" type="button" disabled={busy} onClick={() => onDone(null)}>
          Cancel
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-xs">
          {error}
        </p>
      )}
    </form>
  )
}

export function EnglishCell({ caseId, row, canEdit = true, only = false }: { caseId: string; row: StreamRow; canEdit?: boolean; only?: boolean }) {
  const qc = useQueryClient()
  const q = useRowTranslation(caseId, row)
  const t = q.data
  const [editing, setEditing] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => setEditing(false), [t?.id])
  if (!offersTranslation(row)) return null
  const refresh = () => qc.invalidateQueries({ queryKey: ["phone-translation", caseId] })
  const act = async (fn: () => Promise<unknown>, failed: string) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
      await refresh()
    } catch (e) {
      setError(failureText(e, e instanceof Error && e.message ? e.message : failed))
    } finally {
      setBusy(false)
    }
  }

  if (waiting(t)) return <p className="text-xs text-muted-foreground" data-testid="english-cell">Being translated on this server.</p>
  if (!t || t.state === "failed" || t.outcome !== "translated") {
    if (t?.outcome === "already_english") return only ? <p className="whitespace-pre-wrap break-words text-sm">{row.body}</p> : <p className="text-xs text-muted-foreground" data-testid="english-cell">Written in English.</p>
    const words = !t ? "No English yet." : t.state === "failed" ? t.error : t.outcome_words
    return (
      <div className="flex flex-col gap-0.5 text-xs text-muted-foreground" data-testid="english-cell" onClick={(e) => e.stopPropagation()}>
        {only && <p className="whitespace-pre-wrap break-words text-sm text-foreground" lang="es">{row.body}</p>}
        <p title={t?.language_words ?? undefined}>{words}</p>
        {canEdit && t && (t.state === "failed" || t.asks_again || t.outcome === "unsure") && (
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="ghost" className="h-6 px-1 text-xs" onClick={() => void act(() => translateMessage(caseId, row.event_uid).then((x) => qc.setQueryData(translationKey(caseId, row.event_uid, row.body), x)), "The translation could not be asked for.")}>
              Try again
            </Button>
            <TranslateFrom busy={busy} onAsk={(l) => void act(() => translateMessage(caseId, row.event_uid, l).then((x) => qc.setQueryData(translationKey(caseId, row.event_uid, row.body), x)), "The translation could not be asked for.")} />
          </div>
        )}
        {error && <p role="alert">{error}</p>}
      </div>
    )
  }

  const used = t.effective_text ?? t.text ?? ""
  const kind = markKind(t)
  const was = t.mark?.was ?? (t.corrected_text != null ? t.text : null)
  const sign = signKind(t)
  return (
    <div className="group/en flex flex-col gap-1" data-testid="english-cell" onClick={(e) => e.stopPropagation()}>
      <div className="flex items-start gap-1">
        <div className="min-w-0 flex-1">
          <EnglishText t={t} value={used} />
        </div>
        <EnglishSign t={t} />
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs empty:hidden">
        {sign === "pencil" && was && (
          <span className="text-muted-foreground" data-testid="machine-kept">
            {(signWords(t) ?? "").replace(/ The machine's English, kept: .*$/, "")} Machine's English: <s>{was}</s>
          </span>
        )}
        {t.stale && <span className="text-muted-foreground" data-testid="english-stale">{staleWords(canEdit)}</span>}
        {canEdit && !t.stale && !editing && (
          <span className="flex gap-1 opacity-100 [@media(hover:hover)]:opacity-0 [@media(hover:hover)]:group-hover/en:opacity-100 [@media(hover:hover)]:group-focus-within/en:opacity-100">
            <Button size="sm" variant="ghost" className="h-6 px-1.5 text-xs" disabled={busy} onClick={() => setEditing(true)}>
              Correct
            </Button>
            {kind === "unsure" && (
              <Button size="sm" variant="ghost" className="h-6 px-1.5 text-xs" disabled={busy} onClick={() => void act(() => lineIsRight(caseId, t.id), "That could not be saved.")}>
                It is right
              </Button>
            )}
            {(kind === "person" || kind === "rule") && (
              <Button size="sm" variant="ghost" className="h-6 px-1.5 text-xs" disabled={busy} onClick={() => void act(() => undoLine(caseId, t.id), "That could not be undone.")}>
                Undo
              </Button>
            )}
          </span>
        )}
        {t.stale && canEdit && (
          <Button size="sm" variant="ghost" className="h-6 px-1.5 text-xs" onClick={() => void act(() => translateMessage(caseId, row.event_uid).then((x) => qc.setQueryData(translationKey(caseId, row.event_uid, row.body), x)), "The translation could not be asked for.")}>
            Translate the corrected original
          </Button>
        )}
      </div>
      {editing && (
        <Corrector
          caseId={caseId}
          row={row}
          t={t}
          onDone={(n) => {
            setEditing(false)
            setNote(n)
            void refresh()
          }}
        />
      )}
      {note && (
        <p role="status" className="text-xs">
          {note}
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs">
          {error}
        </p>
      )}
    </div>
  )
}
