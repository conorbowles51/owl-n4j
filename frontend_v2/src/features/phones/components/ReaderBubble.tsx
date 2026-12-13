import { Phone } from "lucide-react"
import { Link } from "react-router-dom"
import { cn } from "@/lib/cn"
import { ReadByLoupe } from "../common"
import { chatMarks, chatSide, shownAttachments } from "../lib/chat-side"
import { useMentionMarks } from "../mentions/marks-store"
import type { ReplyTarget, StreamRow } from "../schemas"
import { InlineAttachment } from "./InlineAttachment"
import { ParticipantMenu } from "./ParticipantMenu"
import { ReplyBlock } from "./ReplyBlock"
import { StateBadges } from "./StateBadges"
import { TimeCell } from "./TimeCell"

/**
 * One message in the conversation reader (pd-chat B, the Chat design of 3 Dec 2026): the owner's on the right, everyone
 * else's on the left, the time inside the bubble, a deleted message labelled at its top. The sender is named above the
 * bubble only in a group or a mixed list; in a one-to-one chat the footer says whose messages are on the right, and the
 * sender stays in the bubble's words for screen readers. What Loupe read in the message, its badges and its record
 * wait in one line that shows on hover, on keyboard focus, or when the message is chosen (a touch screen has no
 * hover), so they never sit between messages.
 */
export interface ReaderBubbleProps {
  row: StreamRow
  caseId: string
  zone: string
  zoneBasis?: string
  /** Name the sender above every bubble: groups and lists that mix conversations. */
  namedSenders: boolean
  showSource?: boolean
  body: React.ReactNode
  /** The message is the focused one: its hover line stays shown. */
  focused: boolean
  onGoToOriginal?: (target: ReplyTarget, row: StreamRow) => void
  translation?: React.ReactNode
  extra?: React.ReactNode
  onOpenRecord?: (row: StreamRow) => void
  onOpenPicture?: (fileUid: string, row: StreamRow) => void
  /** English beside the original (cf-trans A): given, the message is two bubbles on its sender's side, the
   * original's and its English, side by side when the list is wide and the English under the original when it is
   * narrow. null: the message has no text to translate, so only the original's bubble shows. */
  english?: React.ReactNode
}

const SIDE = {
  owner: { row: "justify-end", bubble: "bg-primary/10 border-primary/30 rounded-br-sm", align: "items-end" },
  other: { row: "justify-start", bubble: "bg-card rounded-bl-sm", align: "items-start" },
  unknown: { row: "justify-center", bubble: "bg-muted border-dashed", align: "items-center" },
}

function holdsNothing(row: StreamRow) {
  return !row.body?.trim() && !row.subject?.trim() && row.attachments.length === 0
}

/** A call among the messages: one slim centred line (pd-chat B). */
export function CallLine({ row, caseId, zone, zoneBasis, onOpenRecord }: Pick<ReaderBubbleProps, "row" | "caseId" | "zone" | "zoneBasis" | "onOpenRecord">) {
  const side = chatSide(row)
  const who = side === "owner" ? "Call from the phone's owner" : row.from ? null : "Call"
  return (
    <div className="flex min-w-0 flex-1 items-center justify-center gap-2 py-0.5 text-xs text-muted-foreground" data-testid="call-line">
      <Phone className="size-3.5 shrink-0" aria-hidden />
      <span className="min-w-0 truncate">
        {who ?? <>Call from <ParticipantMenu caseId={caseId} label={row.from} parties={row} /></>}
        {row.call?.words ? ` · ${row.call.words.replace(/^Call, /, "")}` : ""}
      </span>
      <TimeCell caseId={caseId} recordUid={row.record_uid} time={row.time} zone={zone} zoneBasis={zoneBasis} />
      {onOpenRecord && (
        <button type="button" className="underline-offset-2 hover:underline" onClick={(e) => (e.stopPropagation(), onOpenRecord(row))}>
          Its record
        </button>
      )}
    </div>
  )
}

/** What Loupe's model read in the message, each marked as a model's reading, with where to check it. */
function Readings({ caseId, recordUid }: { caseId: string; recordUid: string }) {
  const marks = useMentionMarks(caseId, recordUid)
  if (!marks.length) return null
  return (
    <>
      {marks.map((m) => (
        <span key={m.id} className="inline-flex flex-wrap items-center gap-2" data-testid="bubble-reading">
          <ReadByLoupe reading={m.state === "confirmed" ? { state: "confirmed", by: m.read_by } : { state: "not_checked" }} />
          <span>
            mentions {m.kind_label.toLowerCase()}: “{m.phrase}”{m.outcome_label ? ` (${m.outcome_label.toLowerCase()})` : ""}
          </span>
          <Link className="text-primary underline-offset-2 hover:underline" to={`/cases/${encodeURIComponent(caseId)}/phones/mentions?mention=${encodeURIComponent(m.id)}`} onClick={(e) => e.stopPropagation()}>
            Check it against the case
          </Link>
        </span>
      ))}
    </>
  )
}

export function ReaderBubble({ row, caseId, zone, zoneBasis, namedSenders, showSource, body, focused, onGoToOriginal, translation, extra, onOpenRecord, onOpenPicture, english }: ReaderBubbleProps) {
  if (row.kind === "call") return <CallLine row={row} caseId={caseId} zone={zone} zoneBasis={zoneBasis} onOpenRecord={onOpenRecord} />
  const side = chatSide(row)
  const s = SIDE[side]
  const marks = chatMarks(row)
  const named = namedSenders || side === "unknown" || showSource
  const beside = english !== undefined
  const time = (
    <span className="ml-auto flex items-center gap-1" data-testid="bubble-time">
      {marks.reading && (
        <span aria-label={marks.reading} title={marks.reading} data-testid="reading-mark" className="inline-block h-2 w-2 rounded-full border border-muted-foreground" />
      )}
      <TimeCell caseId={caseId} recordUid={row.record_uid} time={row.time} zone={zone} zoneBasis={zoneBasis} />
    </span>
  )
  const sender = (cls?: string) =>
    named && (
      <div className={cn("flex flex-wrap items-center gap-x-2 text-xs", cls)} data-testid="bubble-sender">
        {side === "unknown" ? (
          <span className="text-muted-foreground">Who sent this is not recorded in the report</span>
        ) : (
          <span className="font-medium"><ParticipantMenu caseId={caseId} label={row.from} parties={row} /></span>
        )}
        {showSource && <span className="text-muted-foreground">{row.phone.label}{` · ${row.app ?? "app not named in the report"}`}</span>}
      </div>
    )
  const original = (
    <div
      className={cn("min-w-0 max-w-full rounded-xl border px-3 py-1.5 text-sm", s.bubble, marks.deleted && "border-dashed border-status-deleted")}
      data-testid="message-body"
    >
      {!named && <span className="sr-only">{side === "owner" ? "Sent by the phone's owner: " : "Received: "}</span>}
      {marks.deleted && (
        <p className="mb-0.5 text-xs font-semibold text-status-deleted" title={marks.deleted.words} data-testid="bubble-deleted">
          {marks.deleted.mark === "In trash" ? "In the phone's trash, recovered" : "Deleted on the phone, recovered"}
        </p>
      )}
      <ReplyBlock row={row} onGo={onGoToOriginal} />
      {row.subject && <p className="font-semibold">{row.subject}</p>}
      {row.attachments.length > 0 && (
        <div className="mb-1 flex flex-col gap-2">
          {shownAttachments(row.attachments).map((a, k) => (
            <InlineAttachment key={`${a.file_uid ?? a.filename ?? ""}-${k}`} caseId={caseId} attachment={a} withTranscript
              onOpenPicture={onOpenPicture ? (uid) => onOpenPicture(uid, row) : undefined} />
          ))}
        </div>
      )}
      {/* the time shares the last line when the words leave room for it, and drops below them when they do not */}
      <div className="flex flex-wrap items-end gap-x-3">
        <div className="min-w-0 max-w-full">
          {body}
          {holdsNothing(row) && (
            <p className="text-xs italic text-muted-foreground" data-testid="bubble-nothing">No text. The report records only who sent it and when.</p>
          )}
          {translation}
        </div>
        {time}
      </div>
    </div>
  )
  const hover = (
    <div
      className={cn(
        "flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground",
        focused ? "flex" : "hidden group-hover/msg:flex group-focus-within/msg:flex",
        beside && "@3xl:col-span-2",
        beside && s.row,
      )}
      data-testid="bubble-hover"
    >
      <Readings caseId={caseId} recordUid={row.record_uid} />
      <StateBadges badges={marks.badges} />
      {onOpenRecord && (
        <button type="button" className="text-primary underline-offset-2 hover:underline" onClick={(e) => (e.stopPropagation(), onOpenRecord(row))}>
          Open its record
        </button>
      )}
      {extra}
    </div>
  )
  if (beside) {
    // Two columns when the list is wide: the original's bubble on the left half, its English on the right half, each
    // on its sender's side, so who said what reads the same in both. Narrow: the English bubble sits under the
    // original, in the same group, named once as the English translation.
    return (
      <div className="group/msg grid min-w-0 flex-1 grid-cols-1 gap-x-6 gap-y-1 @3xl:grid-cols-2" data-side={side} data-beside>
        <div className={cn("flex min-w-0", s.row)}>
          <div className={cn("flex min-w-0 max-w-[92%] flex-col gap-0.5", s.align)}>
            {sender()}
            {original}
          </div>
        </div>
        <div className={cn("flex min-w-0", s.row)}>
          {english && (
            <div className={cn("flex min-w-0 max-w-[92%] flex-col gap-0.5", s.align)}>
              {sender("hidden @3xl:flex")}
              <div
                className={cn("min-w-0 max-w-full rounded-xl border px-3 py-1.5 text-sm", s.bubble, marks.deleted && "border-dashed border-status-deleted")}
                data-testid="english-bubble"
                lang="en"
              >
                <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground @3xl:sr-only">English translation</p>
                <div className="flex flex-wrap items-end gap-x-3">
                  <div className="min-w-0 max-w-full">{english}</div>
                  <span className="ml-auto hidden @3xl:flex">{time}</span>
                </div>
              </div>
            </div>
          )}
        </div>
        {hover}
      </div>
    )
  }
  return (
    <div className={cn("group/msg flex min-w-0 flex-1", s.row)} data-side={side}>
      <div className={cn("flex min-w-0 max-w-[85%] flex-col gap-0.5 @2xl:max-w-[62%]", s.align)}>
        {sender()}
        {original}
        {hover}
      </div>
    </div>
  )
}
