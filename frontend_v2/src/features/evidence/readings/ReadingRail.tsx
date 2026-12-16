import { useEffect, useMemo, useRef, useState } from "react"
import { useVirtualizer } from "@tanstack/react-virtual"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/cn"
import { momentUrl } from "./reading.api"
import { clock, gapsOf, GROUP_ORDER, GROUPS, type Group, type Reading, type Row } from "./reading"
import { GROUP_BORDER } from "./group-style"

const VIRTUAL_FROM = 150

/** Everything read from the file, in time order, beside it. Choosing a line goes to its place. */
export function ReadingRail({ evidenceId, reading, rows, chosen, now, onChoose, children }: {
  evidenceId: string
  reading: Reading
  rows: Row[]
  chosen: string | null
  /** where the recording is, in ms; null for a picture */
  now: number | null
  onChoose: (id: string) => void
  children?: React.ReactNode
}) {
  const [off, setOff] = useState<ReadonlySet<Group>>(new Set<Group>())
  const [find, setFind] = useState("")
  const scroll = useRef<HTMLDivElement>(null)
  const counts = useMemo(() => {
    const found = new Map<Group, number>()
    for (const row of rows) found.set(row.group, (found.get(row.group) ?? 0) + 1)
    return GROUP_ORDER.filter((group) => found.has(group)).map((group) => [group, found.get(group)!] as const)
  }, [rows])
  const shown = useMemo(() => {
    const wanted = find.trim().toLocaleLowerCase()
    return rows.filter((row) => !off.has(row.group) && (!wanted || row.words.toLocaleLowerCase().includes(wanted)))
  }, [rows, off, find])
  const virtual = shown.length > VIRTUAL_FROM
  const list = useVirtualizer({
    count: virtual ? shown.length : 0, getScrollElement: () => scroll.current, estimateSize: () => 44, overscan: 8,
    getItemKey: (index) => shown[index].key,
  })
  const at = shown.findIndex((row) => row.items.some((item) => item.id === chosen))
  useEffect(() => {
    if (at < 0) return
    if (virtual) list.scrollToIndex(at, { align: "auto" })
    else scroll.current?.querySelector(`[data-row="${at}"]`)?.scrollIntoView?.({ block: "nearest" })
    // follows the choice, not every change of the list
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chosen])
  // opened at a second, by a citation or a search: the list starts there too
  useEffect(() => {
    if (at >= 0 || !now) return
    const here = shown.filter((row) => row.start !== null && row.start <= now).at(-1)?.start
    const first = shown.findIndex((row) => row.start === here)
    if (first < 1) return
    if (virtual) list.scrollToIndex(first, { align: "start" })
    else if (scroll.current) scroll.current.scrollTop = scroll.current.querySelector<HTMLElement>(`[data-row="${first}"]`)?.offsetTop ?? 0
    // once, when the list is first shown
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const gaps = useMemo(() => gapsOf(reading), [reading])
  const failed = gaps.filter((gap) => gap.state !== "not_run")
  const notes = useMemo(() => [...new Set(reading.layers.flatMap((layer) => layer.notes ?? []))], [reading])

  const line = (row: Row, index: number) => {
    const on = now !== null && row.start !== null && now >= row.start && now < Math.max(row.end ?? 0, row.start + 500)
    const said = row.item.review
    return (
      <button
        type="button"
        data-row={index}
        data-group={row.group}
        aria-current={index === at ? "true" : undefined}
        onClick={() => onChoose(row.item.id)}
        className={cn(
          "flex w-full items-start gap-2 border-b border-l-4 px-2 py-2 text-left text-xs hover:bg-muted/60 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring",
          GROUP_BORDER[row.group], "border-b-border/60", on && "bg-muted/50", index === at && "bg-accent"
        )}
      >
        {row.start !== null && <span className="w-12 shrink-0 font-mono tabular-nums text-muted-foreground">{clock(row.start)}</span>}
        {row.group === "scenes" && row.start !== null && (
          <img src={momentUrl(evidenceId, row.item.anchor.frame_ms ?? row.start, 160)} alt="" loading="lazy" className="h-10 w-[72px] shrink-0 rounded-sm bg-muted object-cover" />
        )}
        <span className="min-w-0 flex-1">
          <span className="text-muted-foreground">{GROUPS[row.group].name}{row.item.speaker ? `, ${row.item.speaker}` : ""}</span>
          <span className="line-clamp-3 break-words text-foreground">{row.words}</span>
          {said && <span className="text-status-success">{said.verdict === "corrected" ? "Corrected" : "Confirmed"} by {said.by ?? "a person"}</span>}
        </span>
      </button>
    )
  }

  return (
    <aside aria-label="What was read from this file" className="flex shrink-0 flex-col gap-2 border-t bg-background p-3 lg:min-h-0 lg:shrink lg:border-l lg:border-t-0" data-tour="reading-rail">
      {children}
      <div className="flex flex-wrap gap-1" role="group" aria-label="Show in the list" data-tour="reading-filters">
        {counts.map(([group, count]) => (
          <button
            key={group}
            type="button"
            aria-pressed={!off.has(group)}
            onClick={() => setOff((before) => { const next = new Set(before); if (!next.delete(group)) next.add(group); return next })}
            className={cn("rounded-full border-2 px-2 py-0.5 text-xs", off.has(group) ? "border-border text-muted-foreground line-through" : cn(GROUP_BORDER[group], "text-foreground"))}
          >
            {GROUPS[group].name} <span className="tabular-nums">{count}</span>
          </button>
        ))}
      </div>
      <Input value={find} onChange={(event) => setFind(event.target.value)} className="h-8 text-xs" aria-label="Find in this file's reading" placeholder="Find words in this list" data-tour="reading-find" />
      {failed.length > 0 && (
        <div role="note" className="rounded-md border border-status-warning/40 bg-status-warning-soft px-2 py-1.5 text-xs">
          <p className="font-medium">Not everything in this file was read</p>
          {failed.map((gap) => <p key={gap.id} className="break-words">{gap.words}</p>)}
        </div>
      )}
      <div ref={scroll} className="relative h-[45vh] min-h-24 overflow-y-auto rounded-md border lg:h-auto lg:flex-1" data-testid="reading-list">
        {shown.length === 0 && <p className="p-3 text-xs text-muted-foreground">{rows.length === 0 ? "The readers found nothing in this file." : "Nothing in the list matches."}</p>}
        {virtual ? (
          <div className="relative w-full" style={{ height: list.getTotalSize() }}>
            {list.getVirtualItems().map((one) => (
              <div key={one.key} data-index={one.index} ref={list.measureElement} className="absolute left-0 top-0 w-full" style={{ transform: `translateY(${one.start}px)` }}>
                {line(shown[one.index], one.index)}
              </div>
            ))}
          </div>
        ) : shown.map((row, index) => <div key={row.key}>{line(row, index)}</div>)}
      </div>
      <details className="text-xs text-muted-foreground">
        <summary className="cursor-pointer">About this reading</summary>
        <div className="mt-1 max-h-40 space-y-1 overflow-y-auto">
          <p>Made by programs and models{reading.made_at ? ` on ${new Date(reading.made_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}` : ""}. Each line is a reading until a person confirms it.</p>
          {notes.map((note) => <p key={note}>{note}</p>)}
          {gaps.filter((gap) => gap.state === "not_run").map((gap) => <p key={gap.id}>{gap.words}</p>)}
          {reading.earlier_reviews.length > 0 && (
            <div>
              <p>Said about an earlier reading of this file, which this one does not hold:</p>
              <ul className="list-disc pl-4">
                {reading.earlier_reviews.map((one) => <li key={one.item.id}>{one.item.text ?? one.item.label ?? one.item.printed}: {one.review.verdict === "corrected" ? `corrected to "${one.review.words}"` : "confirmed"} by {one.review.by ?? "a person"}</li>)}
              </ul>
            </div>
          )}
        </div>
      </details>
    </aside>
  )
}
