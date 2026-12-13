import { useInfiniteQuery, useQuery } from "@tanstack/react-query"
import { useVirtualizer } from "@tanstack/react-virtual"
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { corroAttrs } from "@/features/corroborate/item-target"
import { dayOf } from "@/lib/evidence-time"
import { PhonePageHeader, phoneFactsQuery, useKeptScroll, useViewZone } from "../common"
import type { FactsMediaKind } from "../common"
import type { MediaFilter, MediaItem, MediaSource } from "../api"
import { getMediaIndex } from "../api"
import { useUrlScope } from "../ui/use-phone-scope"
import { MediaMore } from "./MediaMore"
import { MediaViewer } from "./MediaViewer"
import { KIND_CATEGORIES, SOURCE_KEYS, CATEGORY_WORDS, badgesOf, gridRows, isAudio, isVideo, isVoiceNote, kindOf } from "./media-words"
import { mediaWindowQuery } from "./media-queries"
import { useMediaBlur } from "./use-media-blur"
import { useShownPictures } from "./shown-pictures"
import { useObjectUrl } from "./use-object-url"

export { DerivedTexts } from "./MediaReadings"

const n = (v: number) => v.toLocaleString("en-US")

/** One tile's words for a screen reader and the hover: what it is, where it came from and when. */
function tileLabel(it: MediaItem, zoneWhen: string | null) {
  const kind = isVideo(it) ? "Video" : isAudio(it) ? (isVoiceNote(it) ? "Voice note" : "Audio") : "Picture"
  const missing = it.missing ? ", named in the report but the file is not in it" : ""
  return `${kind} ${it.filename}${missing}. ${it.source_words ?? ""}${zoneWhen ? `, ${zoneWhen}` : ""}`
}

function Tile({ caseId, item, chosen, blurred, onChoose, label }: {
  caseId: string; item: MediaItem; chosen: boolean; blurred: boolean; onChoose: () => void; label: string
}) {
  const picture = !isAudio(item) && !isVideo(item) && !item.missing && item.category !== "Document"
  const shown = useObjectUrl(caseId, item.file_uid, picture, "thumbnail")
  const badges = badgesOf(item)
  return (
    <button type="button" onClick={onChoose} aria-label={label} title={label} aria-pressed={chosen}
      {...corroAttrs("media_file", item.file_uid, item.filename)}
      className={`relative aspect-square w-full overflow-hidden rounded-md bg-muted text-left ${chosen ? "ring-2 ring-primary" : "border"} focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring`}>
      {shown && "url" in shown ? (
        <img src={shown.url} alt="" draggable={false} className={`h-full w-full object-cover ${blurred ? "blur-md" : ""}`} />
      ) : (
        <span aria-hidden="true" className="flex h-full w-full items-center justify-center p-1 text-center text-[11px] text-muted-foreground">
          {item.missing ? "Not in the report" : isVideo(item) ? "▶" : isAudio(item) ? "♪" : shown && "error" in shown ? "Cannot be previewed" : ""}
        </span>
      )}
      {badges.length > 0 && (
        <span className="absolute bottom-1 left-1 right-1 flex flex-wrap gap-0.5">
          {badges.map((b) => <span key={b} className="rounded bg-black/70 px-1 text-[10px] font-semibold leading-4 text-white">{b}</span>)}
        </span>
      )}
    </button>
  )
}

function useColumns(ref: React.RefObject<HTMLDivElement | null>) {
  const [columns, setColumns] = useState(8)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const fit = () => setColumns(Math.max(3, Math.min(10, Math.floor((el.clientWidth - 40) / 96))))
    fit()
    if (typeof ResizeObserver === "undefined") return
    const ro = new ResizeObserver(fit)
    ro.observe(el)
    return () => ro.disconnect()
  }, [ref])
  return columns
}

/**
 * Pictures, video and audio on one phone (pd-media, design Media.dc.html): one line of controls (kind tabs with the
 * phone's counts, where from, deleted only, one search for words seen or said), the files by month as thumbnails with
 * badges, and the chosen file large beside them.
 */
export default function MediaPage() {
  const { id: caseId = "", extraction = "" } = useParams()
  const [params, setParams] = useSearchParams()
  const { zone } = useViewZone(caseId)
  const set = (changes: Record<string, string | null>) => setParams((p) => {
    const next = new URLSearchParams(p)
    for (const [k, v] of Object.entries(changes)) {
      if (v == null || v === "") next.delete(k)
      else next.set(k, v)
    }
    return next
  }, { replace: true })

  // the address is the state: links from the phone's counts, a chat's attachments and search hits land here
  const categories = (params.get("category") ?? "").split(",").map((c) => c.trim()).filter(Boolean)
  const kind = kindOf(categories)
  const linked = params.get("linked")
  // "source", not "from": the carried scope reads from and to as its dates
  const fromParam = params.get("source") as MediaSource | null
  const from = fromParam && SOURCE_KEYS.includes(fromParam) ? fromParam : linked === "1" ? "chats" : null
  const deletedOnly = params.get("deleted") === "only"
  const words = params.get("q") ?? ""
  const open = params.get("file")
  const thread = params.get("thread")
  const threadTitle = params.get("thread_title")
  const verification = params.get("verification")
  const position = params.get("position") === "1"
  const significant = params.get("significant") === "1"
  const carried = useUrlScope(caseId, { people: true, window: true, restore: false })
  const person = carried.scope.people[0] ?? null
  const window_ = carried.scope.window

  const filter: MediaFilter = {
    case_id: caseId,
    phones: [extraction],
    categories: categories.length ? categories : KIND_CATEGORIES.all,
    ...(from ? { sources: [from] } : {}),
    ...(linked === "0" && !from ? { linked_to_message: false } : {}),
    ...(deletedOnly ? { deleted: true } : {}),
    ...(words.trim() ? { words: words.trim() } : {}),
    ...(thread ? { thread_key: thread } : {}),
    ...(verification ? { verification: [verification] } : {}),
    ...(position ? { has_position: true } : {}),
    ...(significant ? { significant_only: true } : {}),
    ...(person ? { participants: [person.key] } : {}),
    ...(window_?.from ? { from_instant: window_.from } : {}),
    ...(window_?.to ? { to_instant: window_.to } : {}),
  }

  // chips: every narrowing the controls do not show, each removable, so nothing is narrowed unsaid
  const chips: { key: string; label: string; clear: () => void }[] = []
  if (categories.length && !kind) chips.push({ key: "cat", label: `Only ${categories.map((c) => CATEGORY_WORDS[c] ?? c).join(" and ")}`, clear: () => set({ category: null }) })
  if (linked === "0" && !from) chips.push({ key: "linked", label: "Not sent or received in a chat", clear: () => set({ linked: null }) })
  if (thread) chips.push({ key: "thread", label: `Files in the chat ${threadTitle ? `"${threadTitle}"` : "you came from"}`, clear: () => set({ thread: null, thread_title: null, back: null }) })
  if (verification) chips.push({ key: "ver", label: `Only files checked as ${verification}`, clear: () => set({ verification: null }) })
  if (position) chips.push({ key: "pos", label: "Only files whose own data names a place", clear: () => set({ position: null }) })
  if (significant) chips.push({ key: "sig", label: "Only files with significant people", clear: () => set({ significant: null }) })
  if (person) chips.push({ key: "person", label: `Only files in messages with ${person.label}`, clear: () => carried.apply({ ...carried.scope, people: [] }) })
  if (window_) chips.push({ key: "window", label: `Only files from ${window_.from.slice(0, 10)} to ${window_.to.slice(0, 10)}`, clear: () => carried.apply({ ...carried.scope, window: null }) })

  const facts = useQuery({ ...phoneFactsQuery(caseId, extraction, "counts"), enabled: !!caseId && !!extraction })
  const kinds: FactsMediaKind[] = facts.data?.media?.kinds ?? []
  const kindFacts = kinds.find((k) => k.key === (kind ?? "all"))
  const sourceFacts = from ? kindFacts?.sources.find((s) => s.key === from) : null
  const deletedCount = (sourceFacts ?? kindFacts)?.deleted.count

  const idx = useQuery({ queryKey: ["phone-media-index", { ...filter, months: true }], queryFn: () => getMediaIndex({ ...filter, months: true }), enabled: !!caseId })
  const pages = useInfiniteQuery({ ...mediaWindowQuery(filter), enabled: !!caseId })
  const items = useMemo(() => pages.data?.pages.flatMap((p) => p.items) ?? [], [pages.data])
  const total = idx.data?.total ?? null
  const months = useMemo(() => new Map((idx.data?.months ?? []).map((m) => [m.month, m.count])), [idx.data])

  const blur = useMediaBlur(caseId)
  // opening a picture shows it (03 section 8.3), except one the person blurred again: that stays blurred until Show
  const pictures = useShownPictures(caseId)
  const { show: showOpened } = pictures
  useEffect(() => {
    if (open) showOpened(open, true)
  }, [open, showOpened])

  const scroller = useRef<HTMLDivElement>(null)
  const keptScroll = useKeptScroll("media")
  const scrollerRef = useCallback((n: HTMLElement | null) => { scroller.current = n as HTMLDivElement | null; keptScroll(n) }, [keptScroll])
  const columns = useColumns(scroller)
  const rows = useMemo(() => gridRows(items, columns, zone, months, idx.data?.no_when ?? null), [items, columns, zone, months, idx.data])
  const tileSize = useRef(100)
  // eslint-disable-next-line react-hooks/incompatible-library
  const virt = useVirtualizer({
    count: rows.length + (pages.hasNextPage ? 1 : 0),
    getScrollElement: () => scroller.current,
    estimateSize: (i) => (rows[i]?.kind === "month" ? 34 : tileSize.current + 6),
    overscan: 6,
    initialRect: { width: 1100, height: 800 },
  })
  useLayoutEffect(() => {
    const el = scroller.current
    if (el) tileSize.current = Math.floor((el.clientWidth - 56 - (columns - 1) * 6) / columns)
    virt.measure()
  }, [columns, virt])
  const vItems = virt.getVirtualItems()
  const last = vItems[vItems.length - 1]
  useEffect(() => {
    if (last && last.index >= rows.length - 4 && pages.hasNextPage && !pages.isFetchingNextPage) void pages.fetchNextPage()
  }, [last, rows.length, pages])

  const at = open ? items.findIndex((it) => it.file_uid === open) : -1
  const choose = (uid: string | null) => set({ file: uid })
  const onPrev = at > 0 ? () => choose(items[at - 1].file_uid) : null
  const onNext = at >= 0 && at < items.length - 1 ? () => choose(items[at + 1].file_uid) : null

  const [draft, setDraft] = useState(words)
  useEffect(() => setDraft(words), [words])

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PhonePageHeader caseId={caseId} extraction={extraction} page="Pictures, video and audio" />
      <div className={`flex-wrap items-center gap-2 border-b px-3 py-2 md:gap-2.5 md:px-7 md:py-2.5 ${open ? "hidden md:flex" : "flex"}`} role="group" aria-label="Choose what to show">
        <div role="radiogroup" aria-label="Kind" className="flex rounded-lg border bg-muted/40 p-0.5">
          {(["all", "pictures", "video", "audio"] as const).map((k) => {
            const f = kinds.find((x) => x.key === k)
            const on = kind === k
            return (
              <button key={k} type="button" role="radio" aria-checked={on}
                onClick={() => set({ category: k === "all" ? null : KIND_CATEGORIES[k].join(","), source: null, linked: null, deleted: null })}
                className={`h-10 min-w-11 whitespace-nowrap rounded-md px-2 text-[13px] font-medium md:h-8 md:px-3 ${on ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"}`}>
                {f?.label ?? k[0].toUpperCase() + k.slice(1)}{f ? ` ${n(f.count)}` : ""}
              </button>
            )
          })}
        </div>
        <label className="sr-only" htmlFor="media-from">Where from</label>
        <select id="media-from" value={from ?? ""} onChange={(e) => set({ source: e.target.value || null, linked: null, deleted: null })}
          className="h-10 max-w-[55%] rounded-lg border bg-background px-2 text-[13px] md:h-8 md:max-w-none">
          <option value="">From anywhere</option>
          {(kindFacts?.sources ?? []).filter((s) => s.count > 0 || s.key === from).map((s) => (
            <option key={s.key} value={s.key}>{s.label} ({n(s.count)})</option>
          ))}
          {from && !kindFacts && <option value={from}>{from}</option>}
        </select>
        <label className="flex h-10 items-center gap-1.5 whitespace-nowrap text-[13px] md:h-8">
          <input type="checkbox" checked={deletedOnly} onChange={(e) => set({ deleted: e.target.checked ? "only" : null })}
            aria-label={`Deleted, recovered only${deletedCount != null ? ` (${n(deletedCount)})` : ""}`} />
          {/* a phone-width screen keeps the short word so the controls take three rows, not five */}
          <span aria-hidden="true"><span className="md:hidden">Deleted</span><span className="hidden md:inline">Deleted, recovered only</span>{deletedCount != null ? ` (${n(deletedCount)})` : ""}</span>
        </label>
        <form role="search" className="flex h-10 min-w-0 flex-[1_1_150px] items-center md:h-8 md:min-w-56 md:flex-[1_1_220px] gap-2 rounded-lg border bg-muted/40 px-2.5"
          onSubmit={(e) => { e.preventDefault(); set({ q: draft.trim() || null }) }}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true" className="text-muted-foreground"><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></svg>
          <label className="sr-only" htmlFor="media-words">Find words seen in pictures or said in audio</label>
          <input id="media-words" type="search" value={draft} onChange={(e) => { setDraft(e.target.value); if (!e.target.value) set({ q: null }) }}
            placeholder="Find words seen in pictures or said in audio" className="min-w-0 flex-1 bg-transparent text-[13px] outline-none" />
        </form>
        <MediaMore caseId={caseId} filter={filter} blur={blur} total={total} onOpen={(uid) => choose(uid)} />
      </div>
      {chips.length > 0 && (
        <div role="group" className="flex flex-wrap gap-1.5 border-b px-4 py-1.5 text-xs md:px-7" aria-label="Also narrowed by">
          {chips.map((c) => (
            <span key={c.key} className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5">
              {c.label}
              <button type="button" className="min-h-6 min-w-6 text-muted-foreground" aria-label={`Remove: ${c.label}`} onClick={c.clear}>×</button>
            </span>
          ))}
          {carried.notApplied.length > 0 && <span className="text-muted-foreground">Not applied here: {carried.notApplied.join("; ")}.</span>}
        </div>
      )}
      <div className="flex min-h-0 flex-1">
        <section ref={scrollerRef} aria-label="Pictures, video and audio, newest month last" className={`min-w-0 flex-1 overflow-auto px-4 py-3 md:px-7 ${open ? "hidden md:block" : ""}`}>
          {(words.trim() || chips.length > 0) && total != null && (
            <p role="status" className="mb-2 text-xs text-muted-foreground">
              {n(total)} {total === 1 ? "file" : "files"} {words.trim() ? `with "${words.trim()}" in the words read or written out from them` : "match"}.
              {words.trim() ? " Only files someone has had read are searched; the rest are not." : ""}
            </p>
          )}
          {pages.isError && <p role="alert" className="text-sm">The files could not be loaded. Reload the page to try again.</p>}
          {pages.isPending && !pages.isError && <p role="status" className="text-sm text-muted-foreground">Loading the files. A large phone can take up to half a minute.</p>}
          {!pages.isPending && !pages.isError && items.length === 0 && (
            <p className="text-sm">
              {deletedOnly || from || words.trim() || chips.length ? "No files match what is chosen. Clear a choice above to see more." : "This phone's report has no pictures, video or audio."}
            </p>
          )}
          <div style={{ height: virt.getTotalSize(), position: "relative" }}>
            {vItems.map((v) => {
              const row = rows[v.index]
              return (
                <div key={v.key} data-index={v.index} ref={virt.measureElement} style={{ position: "absolute", top: 0, left: 0, right: 0, transform: `translateY(${v.start}px)` }}>
                  {!row ? (
                    <p role="status" className="py-2 text-xs text-muted-foreground">Loading more files ({n(items.length)} of {total != null ? n(total) : "…"} shown).</p>
                  ) : row.kind === "month" ? (
                    <div className="flex items-baseline justify-between pb-2 pt-3">
                      <h2 className="text-sm font-bold">{row.title}</h2>
                      {row.count != null && <span className="text-xs text-muted-foreground">{n(row.count)}</span>}
                    </div>
                  ) : (
                    <ul className="grid gap-1.5 pb-1.5" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
                      {row.items.map((it) => (
                        <li key={it.file_uid}>
                          <Tile caseId={caseId} item={it} chosen={it.file_uid === open} onChoose={() => choose(it.file_uid)}
                            blurred={blur.on && !pictures.isShown(it.file_uid)}
                            label={tileLabel(it, it.when?.instant ? `${it.when.basis === "file_time" ? "saved on the phone" : "sent"} ${dayOf(it.when.instant, zone) ?? ""}` : null)} />
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )
            })}
          </div>
        </section>
        {open ? (
          <div className="flex min-h-0 w-full shrink-0 flex-col overflow-auto border-l bg-muted/20 md:w-[380px]">
            <MediaViewer caseId={caseId} fileUid={open} onClose={() => choose(null)} onPrev={onPrev} onNext={onNext}
              blurred={blur.on && !pictures.isShown(open)} onReveal={() => pictures.show(open)}
              onBlur={blur.on ? () => pictures.blur(open) : undefined} />
          </div>
        ) : (
          <aside aria-label="Chosen file" className="hidden w-[380px] shrink-0 border-l bg-muted/20 p-4 text-sm text-muted-foreground lg:block">
            Choose a picture, video or voice note to see it large, play it, see where it came from, and download it or add it to the case.
          </aside>
        )}
      </div>
      <p className={`border-t px-4 py-1.5 text-[11px] text-muted-foreground md:px-7 ${open ? "hidden md:block" : ""}`}>
        Files sent or received in a chat are placed by their message's time; the rest by the time the phone saved them.
        {facts.data?.partial_words ? ` ${facts.data.partial_words}` : ""}
        {" "}<Link className="underline" to={`/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(extraction)}/records/media/spread`}>The same file on other phones</Link>
      </p>
    </div>
  )
}

/** Media spread and older callers open one file in a side panel. */
export function Detail({ caseId, fileUid, onClose, onPrev = null, onNext = null }: {
  caseId: string; fileUid: string; onClose: () => void; onPrev?: (() => void) | null; onNext?: (() => void) | null; position?: { at: number; of: number }
}) {
  return (
    <div className="w-96 shrink-0 border-l">
      <MediaViewer caseId={caseId} fileUid={fileUid} onClose={onClose} onPrev={onPrev} onNext={onNext} />
    </div>
  )
}
