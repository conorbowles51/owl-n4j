import { useState } from "react"
import { X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { useItemHistory, useReviewItem, type ReviewNote } from "./reading.api"
import { canCorrect, canReview, clock, findItem, GROUPS, groupOf, momentOf, readWords, wordsNow, type ParsedValue, type Reading, type ReadingItem, type ReadingLayer } from "./reading"

const VALUE_NAMES: Record<string, string> = {
  date: "date", time: "time", datetime: "date and time", plate: "number plate", phone: "phone number", amount: "amount", speed: "speed", place: "place",
}

function valueWords(value: ParsedValue) {
  const kind = VALUE_NAMES[value.type] ?? value.type
  if (!value.unclear) return `Taken as the ${kind} ${(value.value ?? value.printed).replace("T", " ")}`
  const could = value.could_be?.length ? ` It could be ${value.could_be.join(" or ")}.` : ""
  return `The ${kind} "${value.printed}" is unclear.${could}${value.why ? ` ${value.why}` : ""}`
}

function when(at: string | null) {
  return at ? new Date(at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" }) : ""
}

function noteWords(note: ReviewNote) {
  const who = `${note.by ?? "Someone"}, ${when(note.at)}`
  if (note.verdict === "confirmed") return `Confirmed by ${who}`
  if (note.verdict === "withdrawn") return `Undone by ${who}`
  return `Corrected to "${note.words}" by ${who}`
}

/** One item: what it says, who read it and how sure they were, and a person's word on it. */
export function ItemCard({ evidenceId, reading, layer, item, canEdit, onChoose, onClose, onPlay, onShowFrame }: {
  evidenceId: string
  reading: Reading
  layer: ReadingLayer
  item: ReadingItem
  canEdit: boolean
  onChoose: (id: string) => void
  onClose: () => void
  /** Plays the recording from this item. Left out for a picture. */
  onPlay?: (ms: number) => void
  /** Holds the video on the frame this was read from, with its box. */
  onShowFrame?: () => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const [showHistory, setShowHistory] = useState(false)
  const save = useReviewItem(evidenceId)
  const history = useItemHistory(evidenceId, item.id, showHistory)
  const group = groupOf(layer)
  const read = readWords(layer.kind, item)
  const now = wordsNow(layer.kind, item)
  const moment = momentOf(item)
  const say = (verdict: "confirm" | "correct" | "withdraw", words?: string) =>
    save.mutate({ itemId: item.id, verdict, words }, { onSuccess: () => setDraft(null) })
  const start = item.anchor.start_ms

  return (
    <section aria-label="Chosen item" className="space-y-2 rounded-lg border bg-card p-3 text-sm" data-tour="reading-item">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-medium text-muted-foreground">
          {group ? GROUPS[group].one : "Item"}
          {start !== undefined && <span className="ml-2 font-mono tabular-nums">{clock(start)}{item.anchor.end_ms! - start >= 1000 ? ` to ${clock(item.anchor.end_ms!)}` : ""}</span>}
        </p>
        <Button size="icon-sm" variant="ghost" aria-label="Close this item" onClick={onClose}><X className="size-4" /></Button>
      </div>
      <p className="max-h-40 overflow-y-auto whitespace-pre-wrap break-words text-foreground" data-testid="item-words">{layer.kind === "speech" && item.speaker ? `${item.speaker.charAt(0).toUpperCase()}${item.speaker.slice(1)}: ` : ""}{now}</p>
      {now !== read && <p className="break-words text-xs text-muted-foreground">As first read: <q>{read}</q></p>}
      {!item.review?.words && item.parsed?.map((value) => (
        <p key={`${value.type}:${value.printed}`} className={value.unclear ? "text-xs text-status-warning" : "text-xs text-muted-foreground"}>{valueWords(value)}</p>
      ))}
      <p className="text-xs text-muted-foreground">
        {layer.producer.made_by === "model" ? "Read by the model " : "Read by the program "}
        {layer.producer.name}{layer.producer.version ? ` ${layer.producer.version}` : ""}
        {item.confidence !== undefined && `, which puts its own certainty at ${Math.round(item.confidence * 100)}%`}.{" "}
        {item.review ? "" : "No person has confirmed it."}
      </p>
      {item.review && (
        <p className="text-xs text-status-success">
          {noteWords(item.review)}{" "}
          <button type="button" className="underline underline-offset-2" onClick={() => setShowHistory((on) => !on)} aria-expanded={showHistory}>History</button>
        </p>
      )}
      {showHistory && (
        <ul className="space-y-1 border-l-2 pl-2 text-xs text-muted-foreground" aria-label="What was said about this item">
          {history.isLoading && <li>Loading…</li>}
          {history.isError && <li role="alert">The history could not be loaded. Close it and open it again.</li>}
          {history.data?.reviews.map((note, n) => <li key={n}>{noteWords(note)}</li>)}
        </ul>
      )}
      {!!item.rests_on?.length && (
        <div className="space-y-1 text-xs">
          <p className="text-muted-foreground">{layer.kind === "checks" ? "The two sides" : "Put together from"}</p>
          <ul className="max-h-32 space-y-1 overflow-y-auto">
            {item.rests_on.map((id) => {
              const found = findItem(reading, id)
              return found && (
                <li key={id}>
                  <button type="button" className="text-left underline underline-offset-2 hover:text-foreground" onClick={() => onChoose(id)}>
                    {found.item.anchor.start_ms !== undefined && <span className="mr-1 font-mono tabular-nums">{clock(found.item.anchor.start_ms)}</span>}
                    {wordsNow(found.layer.kind, found.item)}
                  </button>
                </li>
              )
            })}
          </ul>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {onPlay && moment !== null && <Button size="sm" variant="outline" onClick={() => onPlay(start ?? moment)}>Play from {clock(start ?? moment)}</Button>}
        {onShowFrame && <Button size="sm" variant="outline" onClick={onShowFrame}>Show the frame</Button>}
        {canEdit && canReview(layer.kind) && draft === null && (
          <>
            {!item.review && <Button size="sm" variant="outline" disabled={save.isPending} onClick={() => say("confirm")} data-tour="reading-confirm">Confirm</Button>}
            {canCorrect(layer.kind, item) && <Button size="sm" variant="outline" disabled={save.isPending} onClick={() => setDraft(layer.kind === "objects" || layer.kind === "sound" ? (item.review?.words ?? item.label ?? "") : (item.review?.words ?? item.text ?? ""))} data-tour="reading-correct">Correct</Button>}
            {item.review && <Button size="sm" variant="ghost" disabled={save.isPending} onClick={() => say("withdraw")}>Undo {item.review.verdict === "corrected" ? "the correction" : "the confirmation"}</Button>}
          </>
        )}
      </div>
      {draft !== null && (
        <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); say("correct", draft) }}>
          <label className="block space-y-1 text-xs">
            <span>What it says. Search finds your words; the reading stays on record.</span>
            <Textarea value={draft} onChange={(event) => setDraft(event.target.value)} rows={2} maxLength={10_000} autoFocus />
          </label>
          <div className="flex gap-2">
            <Button size="sm" type="submit" disabled={save.isPending || !draft.trim()}>Save correction</Button>
            <Button size="sm" type="button" variant="ghost" onClick={() => setDraft(null)}>Cancel</Button>
          </div>
        </form>
      )}
      {save.isError && <p role="alert" className="text-xs text-destructive">{save.error.message}</p>}
    </section>
  )
}
