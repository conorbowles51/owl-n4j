import { useState } from "react"
import { PhoneName } from "../common/PhoneName"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/cn"
import { chatMarks, chatSide, shownAttachments } from "../lib/chat-side"
import type { ReplyTarget, StreamRow } from "../schemas"
import { MentionMark } from "../mentions/MentionMark"
import { InlineAttachment } from "./InlineAttachment"
import { ParticipantMenu } from "./ParticipantMenu"
import { ReplyBlock } from "./ReplyBlock"
import { StateBadges } from "./StateBadges"
import { TimeCell } from "./TimeCell"

/**
 * One message as a chat bubble (lx-chatreader A): the phone owner's on the right, everyone else's on the left, a
 * message with no recorded sender in the middle saying so. The sender is named in words on every bubble, so the
 * side and the colour are never the only cue. Deleted messages say so in words. How Loupe read the message shows
 * as one quiet ring, explained on hover and once on the screen.
 */
export interface ChatBubbleProps {
  row: StreamRow
  caseId: string
  zone: string
  zoneBasis?: string
  /** The phone and app on each bubble: for lists that mix conversations (a person across threads). */
  showSource?: boolean
  body: React.ReactNode
  onGoToOriginal?: (target: ReplyTarget, row: StreamRow) => void
  /** lx-transview's slot: rendered under the original text, inside the bubble. */
  translation?: React.ReactNode
  extra?: React.ReactNode
  onOpenRecord?: (row: StreamRow) => void
}

/** A message whose report record holds no text, subject or attachment: said in words, never an empty bubble. */
function holdsNothing(row: StreamRow) {
  return row.kind !== "call" && !row.body?.trim() && !row.subject?.trim() && row.attachments.length === 0
}

const SIDE = {
  owner: { row: "justify-end", bubble: "bg-primary/10 border-primary/30", align: "items-end text-left" },
  other: { row: "justify-start", bubble: "bg-card", align: "items-start" },
  unknown: { row: "justify-center", bubble: "bg-muted border-dashed", align: "items-center" },
}

export function ChatBubble({ row, caseId, zone, zoneBasis, showSource, body, onGoToOriginal, translation, extra, onOpenRecord }: ChatBubbleProps) {
  const side = chatSide(row)
  const s = SIDE[side]
  const marks = chatMarks(row)
  const [readingOpen, setReadingOpen] = useState(false)
  const [deletedOpen, setDeletedOpen] = useState(false)
  return (
    <div className={cn("flex min-w-0 flex-1", s.row)} data-side={side}>
      <div className={cn("flex min-w-0 max-w-[85%] flex-col gap-0.5 @2xl:max-w-[70%]", s.align)}>
        <div className="flex flex-wrap items-center gap-x-2 text-xs" data-testid="bubble-sender">
          {side === "unknown" ? (
            <span className="text-muted-foreground">Who sent this is not recorded in the report</span>
          ) : (
            <span className="font-medium">
              <ParticipantMenu caseId={caseId} label={row.from} parties={row} />
            </span>
          )}
          {side === "owner" && <span className="text-muted-foreground">phone owner</span>}
          {showSource && <span className="text-muted-foreground"><PhoneName caseId={caseId} id={row.phone.extraction_id} label={row.phone.label} className="text-xs" />{row.kind === "record" ? "" : ` · ${row.app ?? "app not named in the report"}`}</span>}
        </div>
        <div className={cn("min-w-0 max-w-full rounded-lg border px-3 py-2 text-sm", s.bubble, marks.deleted && "border-status-deleted")} data-testid="message-body">
          <ReplyBlock row={row} onGo={onGoToOriginal} />
          {row.kind === "call" && <p>{row.call?.words}</p>}
          {row.subject && <p className="font-semibold">{row.subject}</p>}
          {body}
          {holdsNothing(row) && (
            <p className="text-xs italic text-muted-foreground" data-testid="bubble-nothing">
              No text. The report records only who sent it and when.
            </p>
          )}
          {row.attachments.length > 0 && (
            <div className="mt-1 flex flex-col gap-2">
              {shownAttachments(row.attachments).map((a, k) => (
                <InlineAttachment key={`${a.file_uid ?? a.filename ?? ""}-${k}`} caseId={caseId} attachment={a} />
              ))}
            </div>
          )}
          {translation}
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <TimeCell caseId={caseId} recordUid={row.record_uid} time={row.time} zone={zone} zoneBasis={zoneBasis} />
          {marks.reading && (
            // a tap shows the words too: a touch screen has no hover
            <button type="button" className="inline-flex h-4 w-4 items-center justify-center" title={marks.reading} aria-label={marks.reading} aria-expanded={readingOpen}
              data-testid="reading-mark" onClick={(e) => (e.stopPropagation(), setReadingOpen((o) => !o))}>
              <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-full border border-current" />
            </button>
          )}
          {marks.deleted && (
            // a small mark, explained on hover; a tap shows the words too (COMMON rule 5)
            <button type="button" className="rounded bg-status-deleted-soft px-1 font-medium text-status-deleted" title={marks.deleted.words}
              aria-label={marks.deleted.words} aria-expanded={deletedOpen} data-testid="bubble-deleted"
              onClick={(e) => (e.stopPropagation(), setDeletedOpen((o) => !o))}>
              {marks.deleted.mark}
            </button>
          )}
          <StateBadges badges={marks.badges} />
          {row.kind !== "call" && <MentionMark caseId={caseId} recordUid={row.record_uid} />}
          {onOpenRecord && (
            <Button size="sm" variant="ghost" className="h-6 px-1 text-xs" onClick={() => onOpenRecord(row)} aria-label="Open the record behind this">
              Record
            </Button>
          )}
        </div>
        {readingOpen && marks.reading && <p className="max-w-prose text-xs text-muted-foreground" role="note">{marks.reading}</p>}
        {deletedOpen && marks.deleted && <p className="max-w-prose text-xs text-muted-foreground" role="note">{marks.deleted.words}</p>}
        {extra}
      </div>
    </div>
  )
}
