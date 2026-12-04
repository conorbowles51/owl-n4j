import { useVirtualizer } from "@tanstack/react-virtual"
import { PhoneName } from "../common/PhoneName"
import { TimesIn } from "../common/TimesIn"
import { VIEW_ZONE_CHANGED } from "../common/times-in-words"
import { useTopRow } from "./use-top-row"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { useKeptScroll } from "../common/use-kept-scroll"
import { Button } from "@/components/ui/button"
import { copyInGesture, readyToCopySentence, type CopyPayload } from "@/lib/copy-text"
import { cn } from "@/lib/cn"
import { failureText, StaleSnapshotError } from "../api"
import type { UseStream } from "../hooks/use-stream"
import { WINDOW_FAILED } from "../hooks/use-stream"
import { rowsHtml, rowsText } from "../lib/copy-rows"
import { LONG_BODY, plural, STALE_AFTER_COPY, STALE_COPY, totalWords, undatedSentence, undatedWords } from "../lib/stream-words"
import { matchRanges } from "@/features/search/lib/fold"
import type { ReplyTarget, StreamRow } from "../schemas"
import { ReplyBlock } from "./ReplyBlock"
import { Arrow } from "./ParticipantLabel"
import { ParticipantMenu } from "./ParticipantMenu"
import { READING_NOTE, rowMarks, streamReadingMarked } from "../lib/chat-side"
import { ReadingMark } from "./ReadingMark"
import { StateBadges } from "./StateBadges"
import { MentionMark } from "../mentions/MentionMark"
import { TimeCell } from "./TimeCell"
import { corroAttrs } from "@/features/corroborate/item-target"
import { ChatBubble } from "./ChatBubble"
import { ReaderBubble } from "./ReaderBubble"
import { formatDayLong } from "@/lib/evidence-time"

/**
 * The one virtual list for phone rows (03 sections 3.1, 3.7, 3.9, 5.1), used by Conversations, the Timeline lens
 * and Search results. Sized to the exact total from the first paint; day headers name the day and the zone with
 * its offset; undated rows form one counted group, "N messages have no time and are listed at the end"; a failed window shows a Retry row in place. There is
 * no "Load more" control.
 *
 * Selection: click a row's box or press Space; Shift+Click and Shift+J/K extend; Ctrl/Cmd+A selects the whole
 * result (the total, not the rendered rows). Copy (Ctrl/Cmd+C or the toolbar) writes text and HTML through the
 * copy helper that works on plain http; a selection whose rows are not all loaded is prepared first and copied by
 * a second click. j/k move the focus (tracked by event, not position), r opens the record behind the row.
 */

const HEADER = 44
const ROW = 76
const ROW_COMPACT = 44
const BUBBLE = 104
const READER_HEADER = 32
const READER_BUBBLE = 48

export interface StreamListProps {
  stream: UseStream
  caseId: string
  caseName: string
  filterWords: string
  zoneName: string
  zone: string
  zoneBasis?: string
  noun?: { one: string; many: string }
  onOpenRecord?: (row: StreamRow) => void
  onFocusRow?: (row: StreamRow | null) => void
  /** The first message in view, as the person scrolls. */
  onTopRow?: (row: StreamRow) => void
  /** Keys the page handles (Around this time, Mark reviewed, Add to…); return true when handled. */
  onKey?: (e: KeyLike, focused: StreamRow | null, selected: StreamRow[]) => boolean
  /** Listen at the window too, so keys work before the list has focus (07 section 4.9). */
  globalKeys?: boolean
  /** Scroll to a day's header ("" for the undated group); `seq` changes for every request. */
  jumpTo?: { day: string | null; seq: number; offset?: number } | null
  /** Matches of a search marked in the bodies, without filtering the list (03 S-8). */
  highlight?: { query: string; exact: boolean } | null
  onSelectionChange?: (rows: StreamRow[], all: boolean) => void
  /** Extra line under a row (e.g. "In 2 dossiers"). */
  rowExtra?: (row: StreamRow) => React.ReactNode
  /** Replaces the row's phone name and app (list layout), e.g. the tags of every phone holding the message. */
  rowPhones?: (row: StreamRow) => React.ReactNode
  /** A second column beside each row (the English panel, lx-transview): in the same row, so it lines up message by
   * message and scrolls with the original; under the message when the list is narrow. */
  rowAside?: (row: StreamRow) => React.ReactNode
  /** Drawn once above the rows when `rowAside` is given: the two columns' headings and the panel's tools. */
  asideHeader?: React.ReactNode
  /** Words drawn in place of a message's own text (English only, pd-trans): the original is unchanged, only hidden.
   * Undefined or null keeps the message's own text. */
  rowBody?: (row: StreamRow) => React.ReactNode
  /** Comfortable (default) or Compact (07 section 4.4); neither removes the name or the number. */
  density?: "comfortable" | "compact"
  /** Offered on a reply whose original is in the extraction; without it the block is words only. */
  onGoToOriginal?: (target: ReplyTarget, row: StreamRow) => void
  /** "chat": one conversation read as bubbles, the owner's on one side (lx-chatreader A); "rows" (default): one row
   * per record, as Search and the Timeline lens show them. */
  layout?: "rows" | "chat"
  /** Chat layout: name the phone and app on each bubble (a list that mixes conversations). */
  showSource?: boolean
  /** lx-transview's slot: what shows under a message's original text, inside its bubble. */
  translationSlot?: (row: StreamRow) => React.ReactNode
  className?: string
  /** The page header carries "Times in" (PhonePageHeader), so the list does not show a second one. */
  zoneInHeader?: boolean
  /** The conversation reader (pd-chat B): day pills, the time inside each bubble, calls as slim lines, the toolbar
   * and the explanations only when they say something, each message's extras on hover. Chat layout only. */
  reader?: { namedSenders: boolean; onOpenPicture?: (fileUid: string, row: StreamRow) => void }
  /** The page's own heading says the total, the undated count and the ring's meaning (Several phones together), so
   * the list's toolbar and its reading note leave them out. */
  totalInHeader?: boolean
  /** A limit the page already states above the list (a partly read phone's line): the list does not repeat it. */
  limitShownAbove?: (limit: { kind: string; phone?: string | null }) => boolean
}

/** The fields of a key event the list reads; both React and DOM keyboard events have them. */
export interface KeyLike {
  key: string
  code: string
  ctrlKey: boolean
  metaKey: boolean
  shiftKey: boolean
  altKey: boolean
  target: EventTarget | null
  preventDefault: () => void
}

export function StreamList({
  stream,
  caseId,
  caseName,
  filterWords,
  zoneName,
  zone,
  zoneBasis,
  noun = { one: "message", many: "messages" },
  onOpenRecord,
  onFocusRow,
  onTopRow,
  onKey,
  globalKeys = false,
  jumpTo,
  highlight,
  onSelectionChange,
  rowExtra,
  rowPhones,
  rowAside,
  asideHeader,
  rowBody,
  density = "comfortable",
  onGoToOriginal,
  layout = "rows",
  showSource = false,
  translationSlot,
  zoneInHeader = false,
  reader,
  totalInHeader = false,
  limitShownAbove,
  className,
}: StreamListProps) {
  const inReader = !!reader && layout === "chat"
  const parentRef = useRef<HTMLDivElement>(null)
  // the list keeps its place when a person opens a record from it and comes Back (pd-walk round trip)
  const keptScroll = useKeptScroll("stream")
  const listRef = useCallback((n: HTMLDivElement | null) => { parentRef.current = n; keptScroll(n) }, [keptScroll])
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [allSelected, setAllSelected] = useState(false)
  const [anchor, setAnchor] = useState<number | null>(null)
  const [focusIndex, setFocusIndex] = useState<number | null>(null)
  const [copyState, setCopyState] = useState<{ kind: "idle" } | { kind: "preparing"; done: number; total: number } | { kind: "ready"; payload: CopyPayload; n: number } | { kind: "copied"; n: number } | { kind: "failed" } | { kind: "load_failed"; message: string }>({ kind: "idle" })
  const [expanded, setExpanded] = useState<Set<string>>(new Set())

  const virtualizer = useVirtualizer({
    count: stream.count,
    getScrollElement: () => parentRef.current,
    estimateSize: (i) => (stream.item(i).type === "header" ? (inReader ? READER_HEADER : HEADER) : layout === "chat" ? (inReader ? READER_BUBBLE : BUBBLE) : density === "compact" ? ROW_COMPACT : ROW),
    overscan: 8,
  })
  const virtualItems = virtualizer.getVirtualItems()
  const first = virtualItems[0]?.index ?? 0
  const last = virtualItems[virtualItems.length - 1]?.index ?? 0

  // Asked again when the visible range, the list or its loaded rows change, not on every render of the page (what
  // ensure asks for depends only on these).
  const { ensure, count: streamCount, rowsVersion } = stream
  // a person's zone changed ("Times in", wherever it sits): read the list again in the new zone
  const { reload } = stream
  useEffect(() => {
    const again = () => reload()
    document.addEventListener(VIEW_ZONE_CHANGED, again)
    return () => document.removeEventListener(VIEW_ZONE_CHANGED, again)
  }, [reload])
  useEffect(() => {
    if (streamCount) ensure(first, last)
  }, [first, last, ensure, streamCount, rowsVersion])

  // Rows show the reading flag as a ring; the list explains it once (the chat screen explains it itself). Read again
  // when the loaded rows change, not on each render of the page (it passes a new stream object each time).
  const { item: streamItem } = stream
  const readingMarked = useMemo(
    () => layout !== "chat" && rowsVersion >= 0 && streamReadingMarked({ count: streamCount, item: streamItem }),
    [layout, streamCount, streamItem, rowsVersion],
  )

  // Focus is tracked by event, so it stays on the same message when windows load or the list refreshes.
  const focusedRow = useMemo(() => {
    if (focusIndex === null) return null
    const it = stream.item(focusIndex)
    return it.type === "row" ? it.row : null
  }, [focusIndex, stream])
  useEffect(() => {
    stream.setFocused(focusedRow?.event_uid ?? null)
    onFocusRow?.(focusedRow)
  }, [focusedRow, stream, onFocusRow])

  useTopRow(stream, virtualizer.range?.startIndex ?? null, rowsVersion, onTopRow)

  const loadedSelection = useCallback((): StreamRow[] | null => {
    // nothing selected: no row to read (this runs after every render, over every row of the list)
    if (!allSelected && selected.size === 0) return []
    const out: StreamRow[] = []
    for (let i = 0; i < stream.count; i++) {
      const it = stream.item(i)
      if (it.type !== "row") continue
      if (!it.row) {
        if (allSelected) return null
        continue
      }
      if (allSelected || selected.has(it.row.event_uid)) out.push(it.row)
    }
    return out
  }, [stream, selected, allSelected])

  const selectionCount = allSelected ? stream.total : selected.size

  const copy = useCallback(() => {
    const rows = loadedSelection()
    if (rows && rows.length) {
      const payload = { text: rowsText(rows, caseName, filterWords, zoneName), html: rowsHtml(rows, caseName, filterWords, zoneName) }
      // copied at once from the loaded rows (a browser lets a page copy only inside the click), then checked against
      // the server: when new data arrived since they were loaded, the person is told what they copied may be out
      // of date and the list is re-read
      setCopyState(copyInGesture(payload) ? { kind: "copied", n: rows.length } : { kind: "ready", payload, n: rows.length })
      void stream
        .checkSnapshot()
        .then((current) => {
          if (!current)
            setCopyState((prev) =>
              prev.kind === "copied" ? { kind: "load_failed", message: STALE_AFTER_COPY } : prev.kind === "ready" ? { kind: "load_failed", message: STALE_COPY } : prev,
            )
        })
        .catch(() => {
          /* the check could not be made: what was copied stands, as before */
        })
      return
    }
    if (!allSelected) return
    // Rows outside the loaded windows: fetch them first, then a second click copies (03 3.7; never refused).
    setCopyState({ kind: "preparing", done: 0, total: stream.total })
    void stream
      .allRows((done, total) => setCopyState({ kind: "preparing", done, total }))
      .then((all) => {
        const payload = { text: rowsText(all, caseName, filterWords, zoneName), html: rowsHtml(all, caseName, filterWords, zoneName) }
        setCopyState({ kind: "ready", payload, n: all.length })
      })
      .catch((e) =>
        setCopyState({
          kind: "load_failed",
          message: e instanceof StaleSnapshotError ? STALE_COPY : failureText(e, "The rows to copy could not be loaded. Nothing was copied."),
        }),
      )
  }, [loadedSelection, allSelected, stream, caseName, filterWords, zoneName])

  const toggle = (row: StreamRow, index: number, shift: boolean) => {
    setAllSelected(false)
    setSelected((prev) => {
      const next = new Set(prev)
      if (shift && anchor !== null) {
        const [a, b] = anchor < index ? [anchor, index] : [index, anchor]
        for (let i = a; i <= b; i++) {
          const it = stream.item(i)
          if (it.type === "row" && it.row) next.add(it.row.event_uid)
        }
      } else if (next.has(row.event_uid)) next.delete(row.event_uid)
      else next.add(row.event_uid)
      return next
    })
    setAnchor(index)
  }

  const moveFocus = (delta: number, extend: boolean) => {
    let i = focusIndex ?? (delta > 0 ? -1 : stream.count)
    for (;;) {
      i += delta
      if (i < 0 || i >= stream.count) return
      if (stream.item(i).type === "row") break
    }
    setFocusIndex(i)
    virtualizer.scrollToIndex(i, { align: "auto" })
    if (extend) {
      const it = stream.item(i)
      if (it.type === "row" && it.row) {
        const r = it.row
        setSelected((prev) => new Set(prev).add(r.event_uid))
      }
    }
  }

  const onKeyDown = (e: KeyLike) => {
    const target = e.target as HTMLElement | null
    if (target?.closest?.("input:not([type=checkbox]), textarea, select, [contenteditable=true], [role=dialog], [role=menu]")) return
    const mod = e.ctrlKey || e.metaKey
    if (onKey && !mod && onKey(e, focusedRow, selectedRows())) return
    if (mod && e.key.toLowerCase() === "a") {
      e.preventDefault()
      setAllSelected(true)
      return
    }
    if (mod && e.key.toLowerCase() === "c") {
      if (selectionCount > 0) {
        e.preventDefault()
        copy()
      }
      return
    }
    if (e.key === "j" || e.key === "J" || e.key === "ArrowDown") {
      e.preventDefault()
      moveFocus(1, e.shiftKey)
    } else if (e.key === "k" || e.key === "K" || e.key === "ArrowUp") {
      e.preventDefault()
      moveFocus(-1, e.shiftKey)
    } else if (e.key === "Home") {
      e.preventDefault()
      setFocusIndex(null)
      virtualizer.scrollToIndex(0)
      moveFocus(1, false)
    } else if (e.key === "End") {
      e.preventDefault()
      virtualizer.scrollToIndex(stream.count - 1, { align: "end" })
      setFocusIndex(stream.count)
      moveFocus(-1, false)
    } else if (e.key === " " && focusIndex !== null) {
      e.preventDefault()
      const it = stream.item(focusIndex)
      if (it.type === "row" && it.row) toggle(it.row, focusIndex, false)
    } else if ((e.key === "r" || e.key === "Enter") && focusedRow) {
      e.preventDefault()
      onOpenRecord?.(focusedRow)
    } else if (e.key === "Escape") {
      setSelected(new Set())
      setAllSelected(false)
    } else if (e.altKey && (e.key === "j" || e.key === "k" || e.code === "KeyJ" || e.code === "KeyK")) {
      e.preventDefault()
      jumpDay(e.code === "KeyJ" || e.key === "j" ? 1 : -1)
    }
  }

  const selectedRows = (): StreamRow[] => loadedSelection() ?? []

  // Keys before the list has focus: the page's keys work wherever the reader is, except in fields and dialogs.
  const keyRef = useRef(onKeyDown)
  useEffect(() => {
    keyRef.current = onKeyDown
  })
  useEffect(() => {
    if (!globalKeys) return
    const h = (e: KeyboardEvent) => {
      if (parentRef.current?.closest("[data-stream-root]")?.contains(e.target as Node)) return // the list's own handler runs
      keyRef.current(e)
    }
    window.addEventListener("keydown", h)
    return () => window.removeEventListener("keydown", h)
  }, [globalKeys])

  useEffect(() => {
    if (!jumpTo) return
    const want = jumpTo.day || null
    const dated = stream.segments.filter((sg) => sg.day !== null)
    // a day with no messages (picked on the time strip) goes to the next day that has some, else the last one
    const seg =
      stream.segments.find((sg) => sg.day === want) ??
      (want === null ? undefined : (dated.find((sg) => (sg.day as string) > want) ?? dated[dated.length - 1]))
    if (!seg) return
    const at = jumpTo.offset === undefined || seg.day !== want ? null : seg.start + 1 + jumpTo.offset
    virtualizer.scrollToIndex(at ?? seg.start, { align: at === null ? "start" : "center" })
    setFocusIndex(at ?? seg.start + 1)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once per request (seq)
  }, [jumpTo?.seq, stream.segments])

  // Reported only when the selection changes: the stream object changes whenever its rows change, and a parent that
  // stores the rows (Conversations) would otherwise render again forever.
  const reported = useRef<string | null>(null)
  useEffect(() => {
    if (!onSelectionChange) return
    const rows = loadedSelection() ?? []
    const key = `${allSelected ? 1 : 0}|${rows.map((r) => r.event_uid).join(",")}`
    if (reported.current === key) return
    reported.current = key
    onSelectionChange(rows, allSelected)
  }, [selected, allSelected, loadedSelection, onSelectionChange])

  const jumpDay = (dir: 1 | -1) => {
    const pos = focusIndex ?? first
    const segs = stream.segments
    if (!segs.length) return
    let si = segs.findIndex((s, k) => pos >= s.start && (k === segs.length - 1 || pos < segs[k + 1].start))
    si = Math.max(0, Math.min(segs.length - 1, si + dir))
    virtualizer.scrollToIndex(segs[si].start, { align: "start" })
    setFocusIndex(segs[si].start + 1)
  }

  if (stream.status === "error") {
    return (
      <div role="alert" className="m-4 rounded border border-destructive/40 p-3 text-sm">
        <p>{stream.error}</p>
        <Button size="sm" variant="outline" className="mt-2" onClick={stream.reload}>
          Try again
        </Button>
      </div>
    )
  }

  return (
    <div data-stream-root className={cn("@container flex min-h-0 flex-1 flex-col", className)} onKeyDown={onKeyDown}>
      <div className={cn("flex flex-wrap items-center gap-3 border-b px-3 py-2 text-sm empty:hidden", inReader && selectionCount === 0 && copyState.kind === "idle" && !stream.notice && "sr-only")} data-testid="stream-toolbar">
        {!totalInHeader && (
          <span data-testid="stream-total" className="font-medium">
            {stream.index ? totalWords(stream, noun) : ""}
          </span>
        )}
        {!totalInHeader && !!stream.index?.no_time_count && (
          <span data-testid="stream-undated" className="text-muted-foreground">
            {undatedSentence(stream.index.no_time_count, noun, stream.index.no_time_position ?? "last")}
          </span>
        )}
        {stream.index && (stream.index.zone.mode ?? "case") === "case" ? (
          // "Times in" (pd-found D): the case's zone, or this person's own; a page with the phone header shows it there
          !zoneInHeader && <TimesIn caseId={caseId} className="ml-auto" />
        ) : (
          stream.index?.zone.note && <span className="text-muted-foreground">{stream.index.zone.note}</span>
        )}
        {selectionCount > 0 && (
          <>
            <span>{plural(selectionCount, noun)} selected</span>
            <Button size="sm" variant="outline" onClick={copy}>
              Copy {selectionCount.toLocaleString("en-US")}
            </Button>
          </>
        )}
        {copyState.kind === "preparing" && (
          <span role="status">
            Preparing {copyState.total.toLocaleString("en-US")} {noun.many} to copy ({copyState.done.toLocaleString("en-US")} ready)
          </span>
        )}
        {copyState.kind === "ready" && (
          <>
            <span role="status">{readyToCopySentence(copyState.n, noun.many)}</span>
            <Button
              size="sm"
              onClick={() => setCopyState(copyInGesture(copyState.payload) ? { kind: "copied", n: copyState.n } : { kind: "failed" })}
            >
              Copy now
            </Button>
          </>
        )}
        {copyState.kind === "copied" && <span role="status">Copied {plural(copyState.n, noun)}.</span>}
        {copyState.kind === "failed" && <span role="status">The browser did not allow copying. Select the text and press Ctrl+C.</span>}
        {copyState.kind === "load_failed" && <span role="alert">{copyState.message}</span>}
        {stream.notice && (
          <span role="status" className="text-muted-foreground">
            {stream.notice}
          </span>
        )}
      </div>
      {stream.index && !stream.index.complete && stream.index.limits.some((l) => !limitShownAbove?.(l)) && (
        <div className="border-b bg-status-review-soft px-3 py-1 text-xs" data-testid="stream-limits">
          {stream.index.limits.filter((l) => !limitShownAbove?.(l)).map((l) => (
            <p key={l.message}>{l.message}</p>
          ))}
        </div>
      )}
      {readingMarked && !inReader && !totalInHeader && (
        <p className="border-b px-3 py-1 text-xs text-muted-foreground" data-testid="reading-note">{READING_NOTE}</p>
      )}
      {rowAside && asideHeader}
      <div ref={listRef} className="min-h-0 flex-1 overflow-auto" data-testid="stream-scroll" tabIndex={0} aria-label="Messages">
        <div style={{ height: virtualizer.getTotalSize(), position: "relative" }} data-testid="stream-sizer">
          {virtualItems.map((v) => {
            const it = stream.item(v.index)
            const style = { position: "absolute" as const, top: 0, left: 0, width: "100%", transform: `translateY(${v.start}px)` }
            if (it.type === "header") {
              const s = stream.segments[it.segment]
              if (inReader) {
                return (
                  <div key={`h${it.segment}`} ref={virtualizer.measureElement} data-index={v.index} style={style} className="flex justify-center px-3 py-1" data-day={s.day ?? "none"}>
                    <span role="heading" aria-level={3} className="rounded-full border bg-muted px-3 py-0.5 text-xs font-semibold" title={s.day === null ? undefined : `${plural(s.count, noun)}${s.zoneLabel ? `, times in ${s.zoneLabel}` : ""}`}>
                      {s.day === null ? undatedWords(s.count, noun, stream.index?.no_time_position ?? "last") : formatDayLong(s.day)}
                    </span>
                  </div>
                )
              }
              return (
                <div key={`h${it.segment}`} ref={virtualizer.measureElement} data-index={v.index} style={style} className="flex flex-wrap items-center gap-x-2 gap-y-0.5 border-b bg-muted/60 px-3 py-2 text-sm" data-day={s.day ?? "none"}>
                  {s.day === null ? (
                    // 07 J-4: the undated rows are counted and their place is stated, never silently dropped.
                    <span role="heading" aria-level={3} className="font-semibold">
                      {undatedWords(s.count, noun, stream.index?.no_time_position ?? "last")}
                    </span>
                  ) : (
                    <>
                      <span role="heading" aria-level={3} className="font-semibold">
                        {s.header}
                        {s.zoneLabel ? `, ${s.zoneLabel}` : ""}
                      </span>
                      <span className="text-muted-foreground">({plural(s.count, noun)})</span>
                    </>
                  )}
                  <span className="ml-auto flex gap-1">
                    <Button size="sm" variant="ghost" onClick={() => jumpDay(-1)} aria-label="Previous day">
                      Previous day
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => jumpDay(1)} aria-label="Next day">
                      Next day
                    </Button>
                  </span>
                </div>
              )
            }
            if (it.state === "failed") {
              return (
                <div key={`f${it.windowKey}:${it.offset}`} ref={virtualizer.measureElement} data-index={v.index} style={style} className="border-b px-3 py-3 text-sm" data-window-failed>
                  {WINDOW_FAILED.replace(" Retry.", "")}{" "}
                  <Button size="sm" variant="outline" onClick={() => stream.retry(it.windowKey)}>
                    Retry
                  </Button>
                </div>
              )
            }
            if (!it.row) {
              return <div key={`p${it.segment}:${it.offset}`} data-index={v.index} style={{ ...style, height: ROW }} className="border-b px-3 py-2" aria-hidden data-placeholder />
            }
            const row = it.row
            const isSel = allSelected || selected.has(row.event_uid)
            const long = (row.body?.length ?? 0) > LONG_BODY && !expanded.has(row.event_uid)
            const bodyText = rowBody?.(row) ?? (row.body && (
              <p className="whitespace-pre-wrap break-words">
                {marked(long ? row.body.slice(0, LONG_BODY) : row.body, highlight)}
                {long && (
                  <Button size="sm" variant="link" onClick={() => setExpanded((p) => new Set(p).add(row.event_uid))}>
                    Show all {row.body.length.toLocaleString("en-US")} characters
                  </Button>
                )}
              </p>
            ))
            if (inReader) {
              const isCall = row.kind === "call"
              return (
                <div
                  key={row.event_uid}
                  ref={virtualizer.measureElement}
                  data-index={v.index}
                  data-event={row.event_uid}
                  {...corroAttrs("phone_record", row.record_uid, row.body ? row.body.slice(0, 120) : undefined)}
                  style={style}
                  data-layout="chat"
                  className={cn("group/row flex items-start gap-2 px-4 py-1 select-text", rowAside && "flex-wrap @3xl:flex-nowrap", focusIndex === v.index && "bg-accent/30", isSel && "bg-accent/40")}
                  onClick={() => setFocusIndex(v.index)}
                >
                  <input
                    type="checkbox"
                    // a touch screen has no pointer to show it: at phone width the box is left out and the messages take the width
                    className={cn("mt-3 h-4 w-4 shrink-0 max-md:hidden", !isSel && !allSelected && selectionCount === 0 && "opacity-0 focus:opacity-100 group-hover/row:opacity-100", isCall && "invisible")}
                    aria-label="Choose this message"
                    checked={isSel}
                    onChange={() => undefined}
                    onClick={(e) => {
                      e.stopPropagation()
                      toggle(row, v.index, e.shiftKey)
                    }}
                  />
                  <ReaderBubble
                    row={row}
                    caseId={caseId}
                    zone={zone}
                    zoneBasis={zoneBasis}
                    namedSenders={reader!.namedSenders}
                    showSource={showSource}
                    body={bodyText}
                    focused={focusIndex === v.index}
                    onGoToOriginal={onGoToOriginal}
                    translation={translationSlot?.(row)}
                    extra={rowExtra?.(row)}
                    onOpenRecord={onOpenRecord}
                    onOpenPicture={reader!.onOpenPicture}
                  />
                  {rowAside && (
                    <div className="min-w-0 basis-full border-t border-dashed pt-1 @3xl:basis-[42%] @3xl:shrink-0 @3xl:self-stretch @3xl:border-t-0 @3xl:border-l @3xl:border-solid @3xl:pl-3 @3xl:pt-1" data-testid="row-aside">
                      {rowAside(row)}
                    </div>
                  )}
                </div>
              )
            }
            if (layout === "chat") {
              return (
                <div
                  key={row.event_uid}
                  ref={virtualizer.measureElement}
                  data-index={v.index}
                  data-event={row.event_uid}
                  {...corroAttrs("phone_record", row.record_uid, row.body ? row.body.slice(0, 120) : undefined)}
                  style={style}
                  data-layout="chat"
                  className={cn("flex items-start gap-2 px-3 py-1.5 select-text", rowAside && "flex-wrap @3xl:flex-nowrap", focusIndex === v.index && "outline outline-2 outline-ring", isSel && "bg-accent/40")}
                  onClick={() => setFocusIndex(v.index)}
                >
                  <input
                    type="checkbox"
                    className="mt-5 shrink-0"
                    aria-label="Select this message"
                    checked={isSel}
                    onChange={() => undefined}
                    onClick={(e) => {
                      e.stopPropagation()
                      toggle(row, v.index, e.shiftKey)
                    }}
                  />
                  <ChatBubble
                    row={row}
                    caseId={caseId}
                    zone={zone}
                    zoneBasis={zoneBasis}
                    showSource={showSource}
                    body={bodyText}
                    onGoToOriginal={onGoToOriginal}
                    translation={translationSlot?.(row)}
                    extra={rowExtra?.(row)}
                    onOpenRecord={onOpenRecord}
                  />
                  {rowAside && (
                    <div className="min-w-0 basis-full border-t border-dashed pt-1 @3xl:basis-[42%] @3xl:shrink-0 @3xl:self-stretch @3xl:border-t-0 @3xl:border-l @3xl:border-solid @3xl:pt-5 @3xl:pl-3" data-testid="row-aside">
                      {rowAside(row)}
                    </div>
                  )}
                </div>
              )
            }
            const marks = rowMarks(row)
            return (
              <div
                key={row.event_uid}
                ref={virtualizer.measureElement}
                data-index={v.index}
                data-event={row.event_uid}
                {...corroAttrs("phone_record", row.record_uid, row.body ? row.body.slice(0, 120) : undefined)}
                style={style}
                data-density={density}
                className={cn("flex flex-wrap border-b px-3 select-text", rowAside ? "@3xl:flex-nowrap" : "@md:flex-nowrap", density === "compact" ? "gap-2 py-0.5 text-xs" : "gap-3 py-2 text-sm", focusIndex === v.index && "outline outline-2 outline-ring", isSel && "bg-accent/40")}
                onClick={() => setFocusIndex(v.index)}
              >
                <input
                  type="checkbox"
                  aria-label="Select this message"
                  checked={isSel}
                  onChange={() => undefined}
                  onClick={(e) => {
                    e.stopPropagation()
                    toggle(row, v.index, e.shiftKey)
                  }}
                />
                <TimeCell caseId={caseId} recordUid={row.record_uid} time={row.time} zone={zone} zoneBasis={zoneBasis} />
                {/* Under 28rem (a phone, or a column squeezed by the menus) the time sits above the message, which takes the row. */}
                <div className="min-w-0 flex-1 basis-full @md:basis-0" data-testid="message-body">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <span>
                      {rowPhones ? rowPhones(row) : <PhoneName caseId={caseId} id={row.phone.extraction_id} label={row.phone.label} className="text-xs" />}
                      {rowPhones || row.kind === "record" ? "" : ` · ${row.app ?? "app not named in the report"}`}
                    </span>
                    {marks.reading && <ReadingMark words={marks.reading} />}
                    <StateBadges badges={marks.badges} />
                    {row.kind !== "call" && <MentionMark caseId={caseId} recordUid={row.record_uid} />}
                  </div>
                  {row.kind !== "record" && <div className={density === "compact" ? "text-xs" : "text-sm"}>
                    <ParticipantMenu caseId={caseId} label={row.from} parties={row} />
                    <Arrow />
                    {row.to.length ? (
                      row.to.map((t, k) => (
                        <span key={`${t.identity_key}-${k}`}>
                          {k > 0 && ", "}
                          <ParticipantMenu caseId={caseId} label={t} parties={row} />
                        </span>
                      ))
                    ) : (
                      <span className="text-muted-foreground">(recipient not recorded)</span>
                    )}
                  </div>}
                  <ReplyBlock row={row} onGo={onGoToOriginal} />
                  {row.kind === "call" && <p>{row.call?.words}</p>}
                  {row.subject && <p className="font-semibold">{row.subject}</p>}
                  {bodyText}
                  {row.attachments.length > 0 && (
                    <p className="text-xs text-muted-foreground">
                      {row.attachments.map((a, k) => (
                        <span key={k}>[attachment: {a.filename ?? "file name not recorded"}{a.category ? `, ${a.category}` : ""}] </span>
                      ))}
                    </p>
                  )}
                  {translationSlot?.(row)}
                  {rowExtra?.(row)}
                </div>
                {onOpenRecord && (
                  <Button size="sm" variant="ghost" onClick={() => onOpenRecord(row)} aria-label="Open the record behind this">
                    Record
                  </Button>
                )}
                {rowAside && (
                  <div className="min-w-0 basis-full border-t border-dashed pt-1 @3xl:basis-[42%] @3xl:shrink-0 @3xl:border-t-0 @3xl:border-l @3xl:border-solid @3xl:pt-0 @3xl:pl-3" data-testid="row-aside">
                    {rowAside(row)}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

/** A body with a search's matches marked on the original characters (folded the same way as the search). */
function marked(text: string, highlight: { query: string; exact: boolean } | null | undefined): React.ReactNode {
  if (!highlight?.query.trim()) return text
  const ranges = matchRanges(text, highlight.query, highlight.exact)
  if (!ranges.length) return text
  const out: React.ReactNode[] = []
  let pos = 0
  ranges.forEach(([a, b], i) => {
    if (a > pos) out.push(text.slice(pos, a))
    out.push(
      <mark key={i} className="rounded-sm bg-status-review-soft px-0.5">
        {text.slice(a, b)}
      </mark>,
    )
    pos = b
  })
  if (pos < text.length) out.push(text.slice(pos))
  return out
}
