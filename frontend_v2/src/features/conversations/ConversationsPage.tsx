import { CorroborateRows } from "@/features/corroborate/CorroborateRows"
import { zoneName as zoneDisplayName } from "@/lib/evidence-time"
import { PHONE_LIST_COLUMN, PHONE_LIST_SIZE } from "@/features/phones/lib/phone-list-size"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { Link, useLocation, useNavigate, useParams } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { ApiError } from "@/lib/api-client"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { installKeymap, register } from "@/lib/keymap"
import {
  failureText,
  freezeSelection,
  getSelection,
  getSavedView,
  saveView,
  getParticipants,
  getPhones,
  getThreads,
  markNotACopy,
  markReviewed,
  translateThread,
  getTranslationView,
  setMyEnglish,
  undoReviewed,
  type ThreadSort,
  StaleSnapshotError,
  streamLocate,
  streamIndex,
} from "@/features/phones/api"
import { liveCollectClient, undoCollect, type CollectLink, type CollectResult, type CollectTarget } from "@/features/phones/collect.api"
import { EnglishCell, EnglishPanelHeader } from "@/features/phones/components/EnglishPanel"
import { EnglishCell as EnglishRowCell } from "@/features/phones/english/EnglishCell"
import { EnglishFooter, EnglishHeading, EnglishStrip, EnglishSwitch } from "@/features/phones/english/EnglishSwitch"
import { useEnglishMode } from "@/features/phones/english/hooks"
import type { EnglishMode } from "@/features/phones/english/api"
import { offersTranslation } from "@/features/phones/lib/translation-offer"
import { LeadMark } from "@/features/leads/LeadMark"
import { AcrossBadges, AcrossBadgesSource } from "@/features/phones/AcrossBadges"
import { useAcrossBadges } from "@/features/phones/across-badges"
import { FindInResults } from "@/features/phones/components/FindInResults"
import { StreamList } from "@/features/phones/components/StreamList"
import { useCollectTargets, useUsedIn } from "@/features/phones/hooks/use-collect"
import { useStream } from "@/features/phones/hooks/use-stream"
import { phoneSettingsQuery, phoneThreadsQuery } from "@/features/phones/phone-queries"
import { ThreadList } from "./ThreadList"
import { ThreadReviewBar } from "./ThreadReviewBar"
import type { ReadRow } from "./use-reading-position"
import { ThreadAttachments } from "./ThreadAttachments"
import { PersonScope } from "./PersonScope"
import { ConversationFilters } from "./ConversationFilters"
import { useStreamDensity } from "@/features/phones/hooks/use-stream-density"
import { useMediaQuery } from "@/hooks/use-media-query"
import { useThreadMatches } from "./use-thread-matches"
import { AlsoElsewhereToggle, RowMarks, SavedNames } from "@/features/overlap/conversations/marks"
import { useAlsoElsewhere, useThreadMarks } from "@/features/overlap/conversations/use-also-elsewhere"
import { dayZoneOf, filterChipWords, filterWordsOf, hasFilters, NO_FILTERS, viewFromSearch, viewToFilter, viewToSearch, type ConversationView } from "@/features/phones/lib/filter-url"
import { rememberSpot } from "@/features/phones/lib/continue-reading"
import { translateWords } from "@/features/phones/lib/translate-words"
import { labelText } from "@/features/phones/lib/labels"
import type { ReplyTarget, StreamRow, ThreadRow } from "@/features/phones/schemas"
import { AddToMenu } from "@/features/phones/ui/AddToMenu"
import { fmt } from "@/features/phones/ui/count-sentence"
import { PhonePageHeader } from "@/features/phones/common/PhonePageHeader"
import { PhoneName } from "@/features/phones/common/PhoneName"
import { ScopeBar, type Scope } from "@/features/phones/ui/ScopeBar"
import { PhoneLayers } from "@/features/phones/ui/PhoneLayers"
import { layersOn as phonesOn, phoneLayersEnabled } from "@/features/phones/lib/phone-layers"
import { phoneTogetherEnabled } from "@/features/phones/together/enabled"
import { LazyTogetherPanel } from "@/features/phones/together/lazy"
import { SignificantNote } from "@/features/phones/ui/SignificantNote"
import { EMPTY_SCOPE, scopeWords } from "@/features/phones/ui/scope"
import { ScopeCrossings } from "@/features/phones/ui/ScopeCrossings"
import { useScopeMemory, useScopePresets } from "@/features/phones/ui/use-phone-scope"
import { useChatStore } from "@/features/chat/stores/chat.store"
import { useUIStore } from "@/stores/ui.store"
import { TimeStrip, type StripDay } from "@/features/phones/ui/TimeStrip"
import { GoToDate } from "@/features/phones/components/GoToDate"
import { useNotebookStore } from "@/features/notebook/notebook.store"
import { READING_NOTE, streamReadingMarked } from "@/features/phones/lib/chat-side"
import { TranslationPanelSlot } from "@/features/phones/components/translation-panel-slot"
import { useChatLayout } from "./use-chat-layout"
import { undatedSentence } from "@/features/phones/lib/stream-words"
import { ArrowLeft, Menu, MoreHorizontal, Search } from "lucide-react"
import { formatDateSpan, TimesIn } from "@/features/phones/common"
import { cn } from "@/lib/cn"
import { getRecordPlace, getThreadFiles, type ThreadFile } from "@/features/phones/api"
import { ChatFiles } from "./ChatFiles"
import { initialsOf } from "./chat-list-words"
import type { ListKind } from "@/features/phones/lib/filter-url"

// Opened by a press, so their code is not in the page's first-paint path (lx-convcost: 61 scripts vs 44 on the
// old build). Each mounts only once its surface is asked for.
const AlsoElsewherePanel = lazy(() => import("@/features/overlap/conversations/AlsoElsewherePanel"))
const PhoneRecordPanel = lazy(() => import("@/features/phones/components/RecordPanel").then((m) => ({ default: m.PhoneRecordPanel })))
const ExportDialog = lazy(() => import("./ExportDialog").then((m) => ({ default: m.ExportDialog })))
const SplitForReview = lazy(() => import("./SplitForReview").then((m) => ({ default: m.SplitForReview })))

/**
 * Conversations (03 section 6; 07 sections 5 and 6.1): the threads of the case's phones, or the people in them, on
 * the left; the chosen thread or person's messages in the one stream list on the right, with the scope in words,
 * the time strip and the record panel. Every filter lives in the URL (filter-url.ts), so any view is linkable and
 * Back returns to it. The first thread opens on arrival (D-38), so the keys act at once.
 *
 * Keys: j/k move, Space selects, r opens the record, a shows what else happened around the focused message, m marks
 * the thread reviewed (with Undo), c then d/w/n/t/l adds the selection to a dossier, finding, note, Timeline or
 * label. Ctrl/Cmd+A selects the whole result; Add to… then adds it as one frozen selection, so nothing in it is
 * silently left out.
 */

const SORT_WORDS: Record<ThreadSort, string> = {
  recent: "Most recent first",
  first: "Earliest first",
  volume: "Most messages first",
  unreviewed: "Not yet reviewed first",
  name: "By name",
}
const AROUND_MINUTES = 60
const SELECTION_AS_ONE = 500

/** Typed words this long are also looked for in every message of the chats; shorter ones match names only. */
const FIND_WORDS_MIN = 3

function daysOf(items: { day: string; count: number }[]): StripDay[] {
  if (!items.length) return []
  const sorted = [...items].sort((a, b) => a.day.localeCompare(b.day))
  const byDay = new Map(sorted.map((d) => [d.day, d.count]))
  const out: StripDay[] = []
  const end = new Date(`${sorted[sorted.length - 1].day}T00:00:00Z`)
  for (let d = new Date(`${sorted[0].day}T00:00:00Z`); d <= end; d.setUTCDate(d.getUTCDate() + 1)) {
    const key = d.toISOString().slice(0, 10)
    out.push({ date: key, count: byDay.get(key) ?? 0 })
    if (out.length > 3660) break // ten years of days; the index covers the rest
  }
  return out
}

/** At phone width every control in the chat is a 44 px touch target (the Narrow design). A message's time and a call
 *  line's buttons grow to 44 px tall with padding that a matching negative margin cancels, so the layout does not move. */
const NARROW_TOUCH = "[&_[data-time-cell]]:-my-3.5 [&_[data-time-cell]]:py-3.5 [&_[data-testid=call-line]]:min-h-11 [&_[data-testid=call-line]_button]:min-h-11 [&_[data-testid=call-line]_button]:min-w-11"

export function ConversationsPage() {
  const { id: caseId = "", extraction } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const fixedPhone = extraction ?? null
  const view = useMemo(() => viewFromSearch(location.search, fixedPhone), [location.search, fixedPhone])
  // Each change builds on the last one asked for, not on the last render: under load a second filter chosen before the
  // page has drawn the first would otherwise put the first back as it was.
  const latestView = useRef(view)
  useLayoutEffect(() => {
    latestView.current = view
  }, [view])
  const setView = useCallback(
    (patch: Partial<ConversationView> | ((v: ConversationView) => Partial<ConversationView>), replace = false) => {
      const next = { ...latestView.current, ...(typeof patch === "function" ? patch(latestView.current) : patch) }
      latestView.current = next
      navigate({ pathname: location.pathname, search: viewToSearch(next, fixedPhone) }, { replace })
    },
    [navigate, location.pathname, fixedPhone],
  )

  const caseQ = useCase(caseId)
  const savedQ = useQuery({
    queryKey: ["phone-selection", caseId, view.selection],
    queryFn: () => getSelection(caseId, view.selection!),
    enabled: !!caseId && !!view.selection,
    staleTime: Infinity,
    retry: false,
  })
  const phonesQ = useQuery({ queryKey: ["phones", caseId], queryFn: () => getPhones(caseId), enabled: !!caseId })
  const settingsQ = useQuery({ ...phoneSettingsQuery(caseId), enabled: !!caseId })
  const zoneName = settingsQ.data?.effective.name ?? "UTC"

  const listFilter = useMemo(() => viewToFilter(caseId, view, zoneName, false), [caseId, view, zoneName])
  const threadsQ = useQuery({
    ...phoneThreadsQuery(listFilter, view.threadSort),
    enabled: !!caseId && settingsQ.isSuccess,
  })
  const peopleQ = useQuery({
    queryKey: ["phone-people", listFilter],
    queryFn: () => getParticipants(listFilter),
    enabled: !!caseId && settingsQ.isSuccess && (view.tab === "people" || view.people.length > 0),
  })
  const allThreads = useMemo(() => threadsQ.data?.items ?? [], [threadsQ.data])
  // pd-chat A: Chats, Groups and Calls are separate tabs; the list and the thread opened on arrival are the tab's own
  const threads = useMemo(() => allThreads.filter((t) => (t.tab ?? "chats") === view.list), [allThreads, view.list])
  const narrowed = hasFilters(view)

  // 07 section 4.3: below 1440 px the thread list collapses to a 48 px rail, and picking a thread collapses it again
  const wide = useMediaQuery("(min-width: 1440px)")
  const [railOpen, setRailOpen] = useState(false)
  // pd-chat C: the chat's files open beside it and the chat list folds to a rail of initials
  const [filesOpen, setFilesOpen] = useState(false)
  const [chosenFile, setChosenFile] = useState<string | null>(null)
  const { density, setDensity, saveFailed } = useStreamDensity()
  // lx-chatreader A/B: one conversation reads as a chat; the filters and the less used actions fold to one line once
  // a conversation or a person is chosen, and open again on a click.
  const [layout, setLayout] = useChatLayout()
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [moreOpen, setMoreOpen] = useState(false)
  const narrow = useMediaQuery("(max-width: 767px)")
  // pd-chat D: at phone width the list and the conversation take the whole width in turn; Back shows the list
  const [listShown, setListShown] = useState(false)
  const [findOpen, setFindOpen] = useState(false)
  void findOpen
  const [stripShown, setStripShown] = useState(false)

  // D-38: the first thread opens on arrival, so j, r, m and c act at once (07 J-8b, J-12, J-13). A saved selection
  // opens whole: its frozen total and the list's total agree until a thread is picked.
  useEffect(() => {
    if (view.tab === "threads" && !view.thread && !view.record && !view.selection && threads.length) setView({ thread: threads[0].thread_key }, true)
  }, [view.tab, view.thread, view.record, view.selection, threads, setView])
  // A filter that leaves the open thread with no message moves to the first thread that has one; with none matching
  // the list says so. Only once the list of this filter has arrived, and never away from a thread opened with no filter.
  useEffect(() => {
    if (view.tab !== "threads" || !(narrowed || view.phones.length > 0 || view.from || view.to) || !view.thread || !threadsQ.isSuccess || threadsQ.isPlaceholderData) return
    if (allThreads.some((t) => t.thread_key === view.thread)) return
    setView({ thread: threads[0]?.thread_key ?? null, at: null }, true)
  }, [view.tab, view.thread, view.phones.length, view.from, view.to, narrowed, threads, allThreads, threadsQ.isSuccess, threadsQ.isPlaceholderData, setView])

  // A link to a message's record (Media's "Show it in the chat") opens that message inside its own chat, with the
  // record beside it; a record no conversation holds keeps the old reading of every message (pd-chat E).
  const placeQ = useQuery({
    queryKey: ["phone-record-place", caseId, view.record],
    queryFn: () => getRecordPlace(caseId, view.record!),
    enabled: !!caseId && !!view.record && !view.thread && view.tab === "threads" && !view.selection,
    retry: false,
    staleTime: Infinity,
  })
  useEffect(() => {
    if (placeQ.data && view.record && !view.thread) setView({ thread: placeQ.data.thread_key, at: placeQ.data.event_uid }, true)
  }, [placeQ.data, view.record, view.thread, setView])
  // A link to one record (?record=) reads every message of the phones in scope with that record open beside it; a
  // saved selection (?selection=) reads its frozen records.
  const ready = view.tab === "threads" ? !!view.thread || (!!view.record && !placeQ.isPending) || !!view.selection : view.people.length > 0
  const streamFilter = useMemo(() => (ready && settingsQ.isSuccess ? viewToFilter(caseId, view, zoneName, true) : null), [ready, settingsQ.isSuccess, caseId, view, zoneName])
  const stream = useStream(streamFilter)
  // The chat's files: the header's count and the panel read the same list (pd-chat C)
  const filesFilter = useMemo(() => (view.thread && view.tab === "threads" && settingsQ.isSuccess ? viewToFilter(caseId, { ...view, thread: null }, zoneName, false) : null), [view, caseId, zoneName, settingsQ.isSuccess])
  const filesQ = useQuery({
    queryKey: ["phone-thread-files", filesFilter, view.thread],
    queryFn: () => getThreadFiles(filesFilter!, view.thread!),
    enabled: !!filesFilter && !!view.thread,
    staleTime: 30_000,
  })
  // A scope can leave out the open thread: until the new thread list has answered, a count read from that thread says
  // 0 for a view the page is about to move off (07 4.5).
  const threadUnsure = view.tab === "threads" && !!view.thread && (narrowed || view.phones.length > 0 || !!view.from || !!view.to)
    && (!threadsQ.isSuccess || threadsQ.isPlaceholderData || !allThreads.some((t) => t.thread_key === view.thread))
  // the toggle states what it hides (07 XF-11): the same view without it, counted by the same index
  const allRecords = useQuery({
    queryKey: ["phone-stream-all", streamFilter],
    queryFn: () => streamIndex({ ...streamFilter!, significant_only: false }),
    enabled: !!streamFilter && view.significant,
  })
  const allCount = allRecords.data?.counts.events
  const significantHidden = view.significant && stream.index && allCount !== undefined
    ? `${fmt(Math.max(0, allCount - stream.total))} of ${fmt(allCount)} messages and calls in this view are hidden.`
    : null

  const [find, setFind] = useState("")
  // "A word in these chats" means any message, not only the last one shown (task walk 8 Dec, T08: "alternator" gave
  // "Showing 0 of 8" on Demo PH1, which holds it): the server's own text filter names the chats holding the words,
  // asked once typing pauses; a title, app or person still matches here at once.
  const [findWords, setFindWords] = useState("")
  useEffect(() => {
    const q = find.trim()
    const t = window.setTimeout(() => setFindWords(q.length >= FIND_WORDS_MIN ? q : ""), 400)
    return () => window.clearTimeout(t)
  }, [find])
  const wordThreadsQ = useQuery({
    ...phoneThreadsQuery({ ...listFilter, text: { query: findWords } }, view.threadSort),
    enabled: !!caseId && settingsQ.isSuccess && !!findWords,
  })
  const wordKeys = useMemo(() => new Set((findWords ? wordThreadsQ.data?.items ?? [] : []).map((t) => t.thread_key)), [findWords, wordThreadsQ.data])
  const findingWords = find.trim().length >= FIND_WORDS_MIN && (find.trim() !== findWords || wordThreadsQ.isPending)
  const shownThreads = useMemo(() => {
    const q = find.trim().toLowerCase()
    if (!q) return threads
    return threads.filter((t) => wordKeys.has(t.thread_key) ||
      `${t.title} ${t.app ?? ""} ${t.participants.map(labelText).join(" ")} ${t.last_text ?? ""}`.toLowerCase().includes(q))
  }, [threads, find, wordKeys])
  const multiPhone = new Set(threads.map((t) => t.phone.extraction_id)).size > 1
  const current: ThreadRow | undefined = allThreads.find((t) => t.thread_key === view.thread)
  // a link to a thread of another tab (a call log, a group) opens that tab
  useEffect(() => {
    if (current?.tab && current.tab !== view.list) setView({ list: current.tab }, true)
  }, [current, view.list, setView])
  // Continue reading on the Phone summary (07 J-15): the threads opened here, on this browser.
  useEffect(() => {
    if (current) rememberSpot(caseId, { thread: current.thread_key, extraction: current.phone.extraction_id, at: new Date().toISOString() })
  }, [caseId, current])

  // ---- record panel, focus, selection --------------------------------------------------------------------------
  const pickThread = useCallback((thread: string) => {
    setRailOpen(false); setFiltersOpen(false); setListShown(false); setChosenFile(null); setFindOpen(false)
    setView({ thread, record: null })
  }, [setView])
  const pickList = useCallback((list: ListKind) => setView({ list, thread: null, record: null, tab: "threads", people: [] }), [setView])
  // A link to a record opens its panel beside the chat; at phone width the panel would cover the chat, so the link
  // lands on the message, chosen, and "Open its record" is one press away (pd-media's "Show it in the chat")
  const [recordUid, setRecordUid] = useState<string | null>(narrow ? null : view.record)
  // a panel beside the chat (its files or a record) folds the chat list to its rail, so the chat keeps its width
  const railed = (filesOpen || recordUid != null || !wide) && !railOpen
  const [focused, setFocused] = useState<StreamRow | null>(null)
  const [selection, setSelection] = useState<{ rows: StreamRow[]; all: boolean }>({ rows: [], all: false })
  // Where the person is reading: the row they focused or, while scrolling, the top row. A ref, so reading never
  // re-renders the page; the bar reads it on its own beat (use-reading-position).
  const readRow = useRef<ReadRow | null>(null)
  const onReadRow = useCallback((row: StreamRow) => { readRow.current = { event_uid: row.event_uid, instant: row.time.instant ?? null } }, [])
  useEffect(() => { readRow.current = null }, [view.thread])
  const onFocusRead = useCallback((row: StreamRow | null) => { setFocused(row); if (row) onReadRow(row) }, [onReadRow])
  const onSelectionChange = useCallback((rows: StreamRow[], all: boolean) => setSelection({ rows, all }), [])
  // English beside the messages is a choice (lx-transview): the conversation's own switch, else the case setting, off
  // unless a person turns it on. Translating goes on in the background either way.
  const englishThread = view.thread ?? ""
  // In one chat the English follows pd-trans's switch: beside the original, off, or in its place. A list that mixes
  // chats keeps the case's setting and the English panel. (Its own key: pd-trans's chat choice uses "translation-view".)
  const englishQ = useQuery({ queryKey: ["translation-shown", caseId, englishThread], queryFn: () => getTranslationView(caseId, englishThread), enabled: !!caseId && !view.thread })
  const englishMode = useEnglishMode(caseId, view.thread).mode
  const showEnglish = view.thread ? englishMode === "beside" : (englishQ.data?.shown ?? false)
  // a person's own English in every conversation (cf-trans C): nobody else's view changes
  const setEnglish = useMutation({
    mutationFn: (mode: EnglishMode | "case") => setMyEnglish(caseId, mode === "case" ? null : mode),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["translation-shown", caseId] })
      void qc.invalidateQueries({ queryKey: ["translation-view", caseId] })
    },
  })
  const canEditCase = useCasePermissions(caseQ.data).canEdit
  const [exporting, setExporting] = useState(false)
  const [splitting, setSplitting] = useState(false)
  const [jump, setJump] = useState<{ day: string | null; seq: number; offset?: number } | null>(null)
  const [findHl, setFindHl] = useState<string | null>(null)
  const [goOpen, setGoOpen] = useState(false)
  const listRoot = useRef<HTMLDivElement>(null)

  // ---- a search hit: the whole thread, its matches marked, stepped through (03 S-8) -------------------------------
  const matches = useThreadMatches(view.hl && view.thread ? streamFilter : null, view.hl, view.hlExact)
  const [matchAt, setMatchAt] = useState(0)
  const goTo = useCallback(
    async (eventUid: string): Promise<boolean> => {
      if (!streamFilter || !stream.index) return false
      try {
        const loc = await streamLocate(streamFilter, stream.index.snapshot, eventUid)
        setJump({ day: loc.day, offset: loc.offset, seq: Date.now() })
        return true
      } catch {
        /* the message left the list (a stale snapshot re-reads it); the list stays where it is */
        return false
      }
    },
    [streamFilter, stream.index],
  )
  // A reply's original: in place when this list holds it, else in its own conversation with the filters cleared, and
  // the list says so. Back returns to the reply.
  const [originalNote, setOriginalNote] = useState<{ at: string | null; text: string } | null>(null)
  const goToOriginal = useCallback(
    async (target: ReplyTarget, row: StreamRow) => {
      setOriginalNote(null)
      if (streamFilter && stream.index) {
        try {
          const loc = await streamLocate(streamFilter, stream.index.snapshot, target.event_uid)
          setJump({ day: loc.day, offset: loc.offset, seq: Date.now() })
          return
        } catch (e) {
          // Only "not in this list" moves the reader; any other failure leaves the view and every filter as it is.
          if (e instanceof StaleSnapshotError) {
            stream.reload()
            setOriginalNote({ at: view.at, text: "The list changed while that was being found. It has been read again, so try once more." })
            return
          }
          if (!(e instanceof ApiError && e.status === 404)) {
            setOriginalNote({ at: view.at, text: failureText(e, "That message could not be found just now. Nothing was changed.") })
            return
          }
        }
      }
      const cleared = narrowed || view.significant
      setOriginalNote({ at: target.event_uid, text: `That message is not in this list, so it is shown in its own conversation${cleared ? " with the filters cleared" : ""}. Back returns you here.` })
      setView({ ...NO_FILTERS, significant: false, tab: "threads", people: [], record: null, selection: null, thread: target.thread_key ?? `none:${row.phone.extraction_id}`, at: target.event_uid })
    },
    [streamFilter, stream, narrowed, view.at, view.significant, setView],
  )
  const arrivedAt = useRef<string | null>(null)
  useEffect(() => {
    // open at the hit's message once the list is ready; going Back and to the same message again arrives again
    if (!view.at) arrivedAt.current = null
    if (!view.at || !streamFilter || !stream.index || arrivedAt.current === view.at) return
    const at = view.at
    // Right after a change of thread the index is still the last filter's and the server refuses it: this runs again
    // when the new index arrives, so only an answered ask counts as arrived.
    void goTo(at).then((ok) => {
      if (ok) arrivedAt.current = at
    })
  }, [view.at, streamFilter, stream.index, goTo])
  useEffect(() => {
    if (view.at && matches.data) setMatchAt(Math.max(0, matches.data.events.indexOf(view.at)))
  }, [view.at, matches.data])
  const stepMatch = (dir: 1 | -1) => {
    const ev = matches.data?.events ?? []
    if (!ev.length) return
    const next = (matchAt + dir + ev.length) % ev.length
    setMatchAt(next)
    void goTo(ev[next])
  }

  // ---- Add to… ---------------------------------------------------------------------------------------------------
  const targets = useCollectTargets(caseId)
  // the first 400 rows' marks, asked for once those rows have all arrived (a list arrives in many windows)
  const marked = useMemo(() => {
    const out: string[] = []
    let complete = stream.status === "ready"
    for (let i = 0, rowsSeen = 0; i < stream.count && rowsSeen < 400; i++) {
      const it = stream.item(i)
      if (it.type !== "row") continue
      rowsSeen++
      if (it.row) out.push(it.row.record_uid)
      else if (it.state === "loading") complete = false
    }
    return { ids: out, complete }
  }, [stream])
  const { usedIn, refresh: refreshUsedIn } = useUsedIn(caseId, marked.ids, marked.complete)
  const [alsoOn, setAlsoOn] = useAlsoElsewhere()
  const alsoMarks = useThreadMarks(caseId, current?.phone.extraction_id, current?.thread_key, alsoOn)
  const across = useAcrossBadges(caseId, stream)
  const chipWords = filterChipWords(view)
  const narrowWords = filterWordsOf(view)
  const filterWords = `${current ? `${current.title} on ${current.phone.label}` : view.people.length ? "Messages with the chosen people" : "Conversations"}${view.significant ? ", significant phone identities only" : ""}${narrowWords ? `, ${narrowWords}` : ""}`
  const freeze = useQuery({
    queryKey: ["phone-selection", streamFilter, selection.all],
    queryFn: () => freezeSelection(streamFilter!, `${filterWords}, every message`),
    enabled: !!streamFilter && selection.all && stream.total > SELECTION_AS_ONE,
    staleTime: Infinity,
    retry: false,
  })
  const links: CollectLink[] = useMemo(() => {
    if (selection.all && stream.total > SELECTION_AS_ONE) {
      return freeze.data ? [{ target_type: "phone_selection", target_id: freeze.data.id, label: freeze.data.words, source_anchor: { origin: "conversations" } }] : []
    }
    // Every copy of a row found more than once goes in, as the frozen selection does (review of 03-3).
    const out: CollectLink[] = []
    const seen = new Set<string>()
    for (const r of selection.rows) {
      for (const uid of [r.record_uid, ...r.copies.record_uids]) {
        if (seen.has(uid)) continue
        seen.add(uid)
        out.push({ target_type: "phone_record", target_id: uid, label: r.line, source_anchor: { event_uid: r.event_uid, thread_key: r.thread?.thread_key ?? null } })
      }
    }
    return out
  }, [selection, stream.total, freeze.data])
  // A message found more than once adds each copy as its own record, so the count then names records (review of D).
  // XF-10: the chat gets the open thread, the scope words and the selected record ids, never the messages' text
  const askAboutThese = () => {
    const ids: string[] = []
    for (const r of selection.rows) if (!ids.includes(r.record_uid)) ids.push(r.record_uid)
    useChatStore.getState().setPhoneContext({
      caseId, thread: view.thread, thread_title: current?.title ?? null, scope_words: chipWords ? `${scopeWords(scope)}, ${chipWords}` : scopeWords(scope),
      scope_total: stream.status === "ready" ? stream.total : null, record_ids: ids,
      // "select all" covers every message in scope, but only the rows loaded on screen have ids to send
      selected_total: selection.all && stream.status === "ready" ? stream.total : ids.length,
    })
    useUIStore.getState().expandGraphPanelTo("chat")
  }
  // CO-6: a note about the selected messages opens in the Notebook with them linked and pinned beside the composer
  const writeNote = () => {
    const ids: string[] = []
    for (const r of selection.rows) if (!ids.includes(r.record_uid)) ids.push(r.record_uid)
    const selected = selection.all && stream.status === "ready" ? stream.total : selection.rows.length
    const linked = links.length === 1 && links[0].target_type === "phone_selection" ? (freeze.data?.event_count ?? 0) : selection.rows.length
    useNotebookStore.getState().startDraft(
      // links here are phone messages; the narrowing is for the type a Search hit's link shares
      links.flatMap((l) => (l.target_type === "financial_transaction" ? [] : [{ target_type: l.target_type, target_id: l.target_id, target_label: l.label ?? null }])),
      { caseId, selected, linked, recordIds: ids },
    )
    useUIStore.getState().expandGraphPanelTo("notebook")
  }
  const addNoun = selection.all && stream.total > SELECTION_AS_ONE ? "selection" : links.length > selection.rows.length ? "records (messages and their copies)" : "messages"
  const addDisabled = selection.all && stream.total > SELECTION_AS_ONE && freeze.isError ? failureText(freeze.error, "The whole result could not be prepared for adding.") : undefined
  const onAdded = useCallback(() => void refreshUsedIn(), [refreshUsedIn])
  const [undoNote, setUndoNote] = useState<string | null>(null)
  const onUndoAdd = useCallback(
    (target: CollectTarget, result: CollectResult) => {
      setUndoNote("Undoing the add")
      undoCollect(caseId, target, result, (done, all) => setUndoNote(`Undoing the add: ${done.toLocaleString("en-US")} of ${all.toLocaleString("en-US")} removed. Stay on this page until it finishes.`))
        .then((n) => setUndoNote(`Undone: removed ${fmt(n)} ${n === 1 ? "link" : "links"} from ${target.label}.`))
        .catch((e) => setUndoNote(e instanceof Error ? e.message : "The undo failed. Nothing more was removed."))
        .finally(() => void refreshUsedIn())
    },
    [caseId, refreshUsedIn],
  )

  // ---- review marks ----------------------------------------------------------------------------------------------
  // 05 17.5: every message with text in this conversation is translated on the server, one translation each
  const [translateNote, setTranslateNote] = useState<{ thread: string; text: string } | null>(null)
  // ---- Save this view (07 section 6): the filter kept in a Workspace note; a saved view opens re-run live ---------
  const savedViewId = new URLSearchParams(location.search).get("saved_view")
  const savedView = useQuery({
    queryKey: ["phone-view", caseId, savedViewId],
    queryFn: () => getSavedView(caseId, savedViewId!),
    enabled: !!caseId && !!savedViewId,
    retry: false,
  })
  const saveThisView = useMutation({
    mutationFn: () => saveView(streamFilter!, `${location.pathname}?${viewToSearch({ ...view, at: null, record: null }, fixedPhone)}`, filterWords),
  })

  const translate = useMutation({
    mutationFn: (thread: string) => translateThread(caseId, thread),
    onSuccess: (c, thread) => {
      setTranslateNote({ thread, text: translateWords(c) })
      void qc.invalidateQueries({ queryKey: ["phone-translation", caseId] })
    },
    onError: (e, thread) => setTranslateNote({ thread, text: failureText(e, e instanceof Error && e.message ? e.message : "The translation could not be asked for.") }),
  })
  const [reviewNote, setReviewNote] = useState<{ thread: string; text: string } | null>(null)
  // A second m before the first answer would store two marks; the key waits for the answer (review of 03-3).
  const reviewBusy = useRef(false)
  const review = useMutation({
    onMutate: () => {
      reviewBusy.current = true
    },
    onSettled: () => {
      reviewBusy.current = false
    },
    mutationFn: async ({ thread, undo }: { thread: string; undo: boolean }): Promise<void> => {
      if (undo) await undoReviewed(caseId, thread)
      else await markReviewed(caseId, thread, { filter: viewToSearch(view, fixedPhone) })
    },
    onSuccess: (_r, v) => {
      setReviewNote(v.undo ? { thread: v.thread, text: "Review mark removed." } : { thread: v.thread, text: "Marked reviewed." })
      void qc.invalidateQueries({ queryKey: ["phone-threads"] })
    },
    onError: (e) => setReviewNote({ thread: view.thread ?? "", text: failureText(e, "The review mark could not be saved.") }),
  })

  // ---- Around this time -----------------------------------------------------------------------------------------
  const [around, setAround] = useState<StreamRow | null>(null)
  const aroundFilter = useMemo(() => {
    const at = around?.time.instant
    if (!at) return null
    const t = new Date(at).getTime()
    return {
      case_id: caseId,
      phones: view.phones.length ? view.phones : undefined,
      from_instant: new Date(t - AROUND_MINUTES * 60_000).toISOString(),
      to_instant: new Date(t + AROUND_MINUTES * 60_000).toISOString(),
      zone: { mode: view.zone, phone: null },
    }
  }, [around, caseId, view.phones, view.zone])
  const aroundQ = useQuery({ queryKey: ["phone-around", aroundFilter], queryFn: () => getThreads(aroundFilter!, "volume"), enabled: !!aroundFilter })

  // ---- Not a copy ------------------------------------------------------------------------------------------------
  const [copyRow, setCopyRow] = useState<StreamRow | null>(null)
  const [copyReason, setCopyReason] = useState("")
  const [copyNote, setCopyNote] = useState<{ recordUid: string; reason: string; text: string } | null>(null)
  const notCopy = useMutation({
    mutationFn: () => markNotACopy(caseId, copyRow!.record_uid, copyReason),
    onSuccess: () => {
      setCopyNote({ recordUid: copyRow!.record_uid, reason: copyReason, text: "Shown as its own message." })
      setCopyRow(null)
      setCopyReason("")
      stream.reload()
    },
  })
  const restoreCopy = useMutation({
    mutationFn: (n: { recordUid: string; reason: string }) => markNotACopy(caseId, n.recordUid, `Undo of: ${n.reason}`, true),
    onSuccess: () => {
      setCopyNote(null)
      stream.reload()
    },
    onError: (e) => setCopyNote((n) => (n ? { ...n, text: failureText(e, "The undo could not be saved.") } : n)),
  })

  // ---- keys ------------------------------------------------------------------------------------------------------
  const keyState = useRef({ focused, thread: view.thread, reviewed: !!current?.review })
  // Synced in the commit itself, so a key pressed right after a change acts on what is on screen.
  useLayoutEffect(() => {
    keyState.current = { focused, thread: view.thread, reviewed: !!current?.review }
  })
  useEffect(() => {
    installKeymap()
    return register("Conversations", [
      {
        key: "a",
        label: "Around this time",
        run: () => {
          const f = keyState.current.focused
          if (f?.time.instant) setAround(f)
        },
      },
      { key: "g", label: "Go to date", run: () => setGoOpen(true) },
      {
        key: "m",
        label: "Mark this thread reviewed",
        run: () => {
          const t = keyState.current.thread
          if (t && !reviewBusy.current) review.mutate({ thread: t, undo: false })
        },
      },
    ])
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the bindings read the latest state through keyState
  }, [])

  // ---- scope bar -------------------------------------------------------------------------------------------------
  const phones = useMemo(() => phonesQ.data?.phones ?? [], [phonesQ.data])
  const peopleByKey = useMemo(() => new Map((peopleQ.data?.items ?? []).map((p) => [p.label.identity_key ?? "", labelText(p.label)])), [peopleQ.data])
  const scope: Scope = {
    ...EMPTY_SCOPE,
    people: view.people.map((k) => ({ key: k, label: peopleByKey.get(k) ?? k })),
    mode: view.mode,
    phones: view.phones.map((id) => {
      const k = phones.findIndex((p) => p.extraction_id === id)
      return { id, label: phones[k]?.label ?? "A phone", index: Math.max(0, k) }
    }),
    window: view.from && view.to ? { from: view.from, to: view.to } : null,
    kinds: view.kinds,
  }
  const onScope = (s: Scope) =>
    setView({
      people: s.people.map((p) => p.key),
      mode: s.mode,
      phones: fixedPhone ? [fixedPhone] : s.phones.map((p) => p.id),
      from: s.window?.from ?? null,
      to: s.window?.to ?? null,
      kinds: s.kinds,
      thread: s.people.length ? null : view.thread,
      tab: s.people.length ? "people" : view.tab,
    })
  const { presets: scopePresets } = useScopePresets(caseId)
  // Phone layers (behind the phone_layers setting): every phone listed with its messages and calls under the other
  // filters, so a phone switched off still states its number. Counts are given only when the list is whole.
  const layersOn = phoneLayersEnabled() && !fixedPhone
  const layerCountsQ = useQuery({
    ...phoneThreadsQuery({ ...listFilter, phones: undefined }, view.threadSort),
    enabled: layersOn && !!caseId && settingsQ.isSuccess,
  })
  const layerCounts = useMemo(() => {
    if (!layerCountsQ.data) return layerCountsQ.isError ? null : undefined
    if (!layerCountsQ.data.complete) return null
    const out: Record<string, number> = Object.fromEntries(phones.map((p) => [p.extraction_id, 0]))
    for (const t of layerCountsQ.data.items) out[t.phone.extraction_id] = (out[t.phone.extraction_id] ?? 0) + t.event_count
    return out
  }, [layerCountsQ.data, layerCountsQ.isError, phones])
  // restored only on a plain arrival: a link that names a thread, record or filter is followed as it stands
  const scopeMemory = useScopeMemory(caseId, scope, onScope, !fixedPhone && !location.search)

  const counts = threadsQ.data?.counts
  const strip = useMemo(() => daysOf(stream.index?.items ?? []), [stream.index])
  // The reading marks' one explanation shows only when a message on screen carries one.
  const readingMarked = useMemo(() => streamReadingMarked(stream), [stream])
  const chosen = !!view.thread || view.people.length > 0 || !!view.record || !!view.selection
  // the filters wait behind More ("Change phone or filters"); a line says what narrows the view while one does
  const folded = !filtersOpen
  const narrowList = narrow && (listShown || !chosen)
  const fixedSummary = fixedPhone ? phones.find((p) => p.extraction_id === fixedPhone) : undefined
  const ownerName = fixedSummary?.person_label ?? (current ? phones.find((p) => p.extraction_id === current.phone.extraction_id)?.person_label : null)
  // "Times in" (pd-found D) for the chat: in the footer line on a wide screen (the phone header holds it on one phone's
  // page), behind More at phone width; the stream's own tool row, which held it, is hidden in the reader
  const zoneChoosable = (stream.index?.zone.mode ?? "case") === "case"
  const zoneInFooter = layout === "chat" && zoneChoosable && !narrow && !fixedPhone
  const sideWords = view.thread && layout === "chat" ? `${ownerName ? `${ownerName}'s` : "The phone owner's"} messages are on the right.` : null
  const footerWords = [
    zoneInFooter ? null : `Times in ${zoneDisplayName(stream.index?.zone.name ?? zoneName)}.`,
    stream.index?.no_time_count ? undatedSentence(stream.index.no_time_count, { one: "message", many: "messages" }, stream.index.no_time_position ?? "last") : null,
    readingMarked ? "A small ring by a time means Loupe read who sent it by rule; point at it for more." : null,
    "Point at a message to choose it, open its record, or see what Loupe read in it.",
  ].filter(Boolean).join(" ")
  const phoneWords = fixedPhone
    ? (fixedSummary?.short_name ?? fixedSummary?.label ?? "This phone")
    : scope.phones.length ? scope.phones.map((p) => p.label).join(", ") : "Every phone"

  if (phonesQ.isSuccess && phones.length === 0) {
    return (
      <div className="p-6">
        <h1 className="text-lg font-semibold">Conversations</h1>
        <p className="mt-2 text-sm">This case has no phone yet. Add a phone report from Evidence to read its conversations here.</p>
      </div>
    )
  }

  // English for this chat: pd-trans's one switch in the header (beside, off, or in place of the original)
  const englishSwitch = view.thread ? <EnglishSwitch caseId={caseId} threadKey={view.thread} /> : null
  // The header line names the person's number when it is not the title, the app, the count and the dates
  const other = current?.participants.find((p) => !p.is_owner)
  const headerWords = current
    ? [
        other?.identifier && !current.title.includes(other.identifier.display) ? other.identifier.display : null,
        current.app ?? "app not named in the report",
        `${fmt(current.event_count)} ${current.tab === "calls" ? (current.event_count === 1 ? "call" : "calls") : current.event_count === 1 ? "message" : "messages"}${current.first_instant ? `, ${formatDateSpan(current.first_instant, current.last_instant, zoneName)}` : ""}`,
        multiPhone || !fixedPhone ? (fixedSummary?.short_name ?? current.phone.label) : null,
      ].filter((w): w is string => !!w)
    : []
  // Every other action waits under More, so the messages start near the top (pd-chat B).
  const primaryActions = (
    <>
              <Button size="sm" variant="outline" disabled={!streamFilter} onClick={() => setExporting(true)}>
                Export…
              </Button>
              {view.thread && (
                <Button size="sm" variant="outline" disabled={translate.isPending} onClick={() => translate.mutate(view.thread!)}>
                  Translate this conversation
                </Button>
              )}
              {setEnglish.isError && <span role="alert" className="text-xs">{failureText(setEnglish.error, setEnglish.error instanceof Error && setEnglish.error.message ? setEnglish.error.message : "The choice could not be saved.")}</span>}
              <AddToMenu
                caseId={caseId}
                links={links}
                noun={addNoun}
                targets={targets.data ?? []}
                client={liveCollectClient}
                origin="Added from Conversations"
                onAdded={onAdded}
                onUndo={onUndoAdd}
                disabledReason={addDisabled}
              />
    </>
  )

  // On one phone they sit in the phone page header's line, so the messages start one line higher (pd-found E)
  const reviewControls = counts && (
    <>
      <p className="text-sm" data-testid="not-reviewed" data-guide="conversations-review">
        Not yet reviewed: {fmt(counts.not_reviewed ?? 0)} of {fmt(counts.threads ?? 0)} threads
      </p>
      <Button size="sm" variant="outline" onClick={() => setSplitting(true)}>
        Split for review…
      </Button>
    </>
  )

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* At phone width the chat's own header is the first line on the screen (the Narrow design): the page's name is
          said to screen readers, and review sits behind More */}
      {fixedPhone && !narrow && <PhonePageHeader caseId={caseId} extraction={fixedPhone} page={<h1 className="text-sm font-normal">Conversations</h1>} />}
      {narrow && <h1 className="sr-only">Conversations</h1>}
      <header className="flex flex-wrap items-baseline gap-3 border-b px-4 py-2 empty:hidden">
        {!fixedPhone && !narrow && <h1 className="text-lg font-semibold">Conversations</h1>}
        {view.selection && (
          // a saved link to a whole result opens on its frozen records, said as such (07 6.1)
          <p role="status" className="w-full text-sm" data-testid="saved-selection">
            {savedQ.isLoading && "Opening the saved selection"}
            {savedQ.isError && failureText(savedQ.error, "This saved selection could not be opened.")}
            {savedQ.data &&
              `Showing a saved selection: ${savedQ.data.words}. ${fmt(savedQ.data.event_count)} ${savedQ.data.event_count === 1 ? "message" : "messages"} as frozen${savedQ.data.created_at ? ` on ${new Date(savedQ.data.created_at).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" })}` : ""}; later messages are not added.`}{" "}
            {savedQ.data?.replaced && <span className="text-status-review">{savedQ.data.replaced}.</span>}{" "}
            <button type="button" className="underline underline-offset-2" onClick={() => setView({ selection: null })}>
              Show every message
            </button>
          </p>
        )}
        {savedViewId && (
          <p role="status" className="w-full text-sm" data-testid="saved-view">
            {savedView.isLoading && "Opening the saved view"}
            {savedView.isError && failureText(savedView.error, "This saved view could not be opened.")}
            {savedView.data && `${savedView.data.sentence} The list below is the view re-run now.`}{" "}
            {savedView.data?.replaced && <span className="text-status-review">{savedView.data.replaced}.</span>}
          </p>
        )}
        {!view.noTime && (
          // opened from a crossing that names days (07 XF-1, XF-4): records with no time cannot be placed on a day
          <p role="status" className="w-full text-sm" data-testid="dated-only">
            Showing only messages and calls with a time.{" "}
            <button type="button" className="underline underline-offset-2" onClick={() => setView({ noTime: true })}>
              Include those with no time
            </button>
          </p>
        )}
        {splitting && (
          <Suspense fallback={null}>
            <SplitForReview caseId={caseId} filter={listFilter} scopeWords={chipWords ? `${scopeWords(scope)}, ${chipWords}` : scopeWords(scope)} open={splitting} onClose={() => setSplitting(false)} />
          </Suspense>
        )}
        {reviewNote && (
          <p role="status" className="text-sm">
            {reviewNote.text}{" "}
            {reviewNote.text === "Marked reviewed." && (
              <button type="button" className="underline underline-offset-2" onClick={() => review.mutate({ thread: reviewNote.thread, undo: true })}>
                Undo
              </button>
            )}
          </p>
        )}
      </header>
      <div className="flex min-h-0 flex-1">
        {railed && !narrow && (
          <nav aria-label="Chats, folded" className="flex w-14 shrink-0 flex-col items-center gap-2 border-r bg-card py-2" data-testid="thread-rail">
            <Button size="icon" variant="outline" className="size-10" aria-label={`Show the list of ${view.tab === "people" ? "people" : view.list}`} aria-expanded={false} onClick={() => setRailOpen(true)}>
              <Menu className="size-4" aria-hidden />
            </Button>
            {view.tab === "threads" && shownThreads.slice(0, 12).map((t) => (
              <button key={t.thread_key} type="button" aria-label={t.title} title={t.title} aria-current={t.thread_key === view.thread}
                onClick={() => pickThread(t.thread_key)}
                className="flex size-9 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold text-muted-foreground aria-[current=true]:bg-primary/15 aria-[current=true]:ring-2 aria-[current=true]:ring-primary">
                {initialsOf(t.title)}
              </button>
            ))}
          </nav>
        )}
        {(!railed || narrow) && (!narrow || narrowList) && <nav aria-label="Conversations on this phone" className={`flex shrink-0 flex-col border-r bg-card ${narrow ? "w-full" : "w-[340px]"}`} data-guide="conversations-list">
          <div role="tablist" aria-label="Kind" className="flex items-center gap-5 border-b px-4">
            {(["chats", "groups", "calls"] as const).map((k) => {
              const n = threadsQ.data && !threadsQ.isPlaceholderData ? threadsQ.data.counts[`tab_${k}`] : undefined
              return (
                <button key={k} type="button" role="tab" aria-selected={view.tab === "threads" && view.list === k} onClick={() => pickList(k)}
                  className="min-h-11 border-b-2 border-transparent py-2.5 text-sm text-muted-foreground aria-selected:border-foreground aria-selected:font-medium aria-selected:text-foreground">
                  {{ chats: "Chats", groups: "Groups", calls: "Calls" }[k]}{n !== undefined ? ` ${fmt(n)}` : ""}
                </button>
              )
            })}
            {!wide && !narrow && (
              <Button size="sm" variant="ghost" className="ml-auto" aria-label="Fold the list" onClick={() => setRailOpen(false)}>
                Fold
              </Button>
            )}
          </div>
          {view.tab === "threads" ? (
            <>
              <div className="border-b px-3 py-2.5 text-sm">
                <label className="sr-only" htmlFor="thread-find">Find a chat</label>
                <input id="thread-find" type="search" className="h-10 w-full rounded-md border bg-background px-2.5" value={find} onChange={(e) => setFind(e.target.value)}
                  placeholder="Find a person or a word in these chats" />
                {threadsQ.data && (narrowed || shownThreads.length < threads.length) && (
                  <p className="mt-1 text-xs" data-testid="thread-count">
                    {narrowed && threadsQ.data.counts.threads_total !== undefined && shownThreads.length === threads.length ? `${fmt(threads.length)} here ${threads.length === 1 ? "has" : "have"} messages matching these filters` : `Showing ${fmt(shownThreads.length)} of ${fmt(threads.length)}`}
                    {findingWords ? `; looking for “${find.trim()}” in every message` : ""}
                    {!findingWords && wordThreadsQ.isError && findWords ? "; the messages could not be searched, so only names and last messages are matched" : ""}
                  </p>
                )}
                {!threadsQ.data && !threadsQ.isError && (
                  <p role="status" className="mt-1 text-xs text-muted-foreground" data-testid="thread-count">
                    Loading the list of chats. A large phone takes up to a minute.
                  </p>
                )}
                {threadsQ.data && !threadsQ.isPlaceholderData && threads.length === 0 && (
                  <p className="mt-1 text-xs text-muted-foreground">
                    {narrowed ? "None here matches the filters. Clear them under More." : `This phone has no ${view.list === "calls" ? "call logs" : view.list}.`}
                  </p>
                )}
              </div>
              {threadsQ.isError && (
                <div role="alert" className="p-2 text-sm">
                  {failureText(threadsQ.error, "The conversation list could not be loaded.")}{" "}
                  <Button size="sm" variant="outline" onClick={() => void threadsQ.refetch()}>
                    Try again
                  </Button>
                </div>
              )}
              <ThreadList threads={shownThreads} total={threads.length} open={view.thread} multiPhone={multiPhone} byName={view.threadSort === "name"} onPick={pickThread}
                zone={zoneName} noun={{ chats: "Chats", groups: "Groups", calls: "Calls" }[view.list]} />
            </>
          ) : (
            <ul role="listbox" aria-label={peopleQ.data ? `People (${fmt(peopleQ.data.items.length)})` : "People"} aria-busy={peopleQ.isPending} className="min-h-0 flex-1 overflow-auto">
              <li role="presentation" className="border-b px-3 py-1.5 text-xs text-muted-foreground">People in these conversations. Choose one to read every message with them.</li>
              {peopleQ.isPending && <li role="presentation" className="p-2 text-sm text-muted-foreground">Loading the people…</li>}
              {peopleQ.isError && <li role="alert" className="p-2 text-sm">{failureText(peopleQ.error, "The list of people could not be loaded.")}</li>}
              {(peopleQ.data?.items ?? []).map((p) => {
                const key = p.label.identity_key
                return (
                  <li key={key ?? labelText(p.label)} role="presentation">
                    <div
                      role="option"
                      tabIndex={0}
                      aria-selected={!!key && view.people.includes(key)}
                      aria-disabled={!key}
                      onClick={() => key && (setListShown(false), setView({ people: [key], thread: null, record: null }))}
                      onKeyDown={(e) => e.key === "Enter" && key && setView({ people: [key], thread: null, record: null })}
                      className="cursor-pointer border-b px-3 py-2 text-sm hover:bg-muted aria-selected:bg-accent"
                    >
                      <span className="block truncate font-medium">{labelText(p.label)}</span>
                      <span className="block text-xs text-muted-foreground">
                        {fmt(p.events)} {p.events === 1 ? "message" : "messages"} · {p.apps.join(", ") || "app not named in the report"}
                      </span>
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </nav>}
        {/* Below 768 px the filters and actions fill a phone screen: the pane scrolls as one column and the messages keep
            their own height, so a touch user scrolls past the filters to them (lx-corrorest 17 Nov, 390 wide). */}
        {!(narrow && narrowList) && <section aria-label={current ? `Conversation with ${current.title}` : "Conversation"} className={cn("flex min-w-0 flex-1 flex-col bg-background", PHONE_LIST_COLUMN, narrow && NARROW_TOUCH)} ref={listRoot}>
          {(filtersOpen || narrowed || view.significant || (!fixedPhone && view.phones.length > 0)) && (
            <div className="flex flex-wrap items-center gap-2 border-b bg-card px-3 py-1.5 text-sm" data-testid="filters-summary">
              <span className="min-w-0 truncate">
                <span className="font-medium">{phoneWords}</span>
                {" · "}
                {chipWords || (view.significant ? "significant phone identities only" : "no filters")}
              </span>
              <Button size="sm" variant="outline" className="h-7" aria-expanded={filtersOpen} aria-controls="conversation-filters" onClick={() => setFiltersOpen((o) => !o)}>
                {filtersOpen ? "Fold the filters" : "Change phone or filters"}
              </Button>
            </div>
          )}
          <div id="conversation-filters" data-folded={folded} className={folded ? "hidden" : "contents"}>
          {layersOn && (
            <PhoneLayers phones={phones.filter((p) => p.standing !== "superseded").map((p) => ({ id: p.extraction_id, label: p.label, index: phones.findIndex((x) => x.extraction_id === p.extraction_id) }))}
              chosen={view.phones} noun="records" counts={layerCounts}
              onChange={(ids) => setView({ phones: ids })} />
          )}
          {layersOn && phoneTogetherEnabled() && (
            <LazyTogetherPanel caseId={caseId} parts={["contacts", "relay"]}
              phoneIds={phonesOn(phones.filter((p) => p.standing !== "superseded").map((p) => p.extraction_id), view.phones)} />
          )}
          {phoneLayersEnabled() && fixedPhone && phones.length > 1 && (
            <p className="border-b bg-card px-3 py-1 text-sm">
              Showing this phone only.{" "}
              <Link className="underline" to={`/cases/${encodeURIComponent(caseId)}/conversations?${viewToSearch({ ...view, phones: [fixedPhone] })}`}>Add other phones</Link>
            </p>
          )}
          <ScopeBar scope={scope} onChange={onScope} narrowed={narrowed} presets={scopePresets} recent={scopeMemory.recent} restored={scopeMemory.restored}
            count={stream.status === "ready" && stream.index && !threadUnsure ? { shown: stream.total, total: stream.total, noun: "messages" } : null}>
            {view.people.length > 0 && (
              <PersonScope
                caseId={caseId}
                view={view}
                filter={streamFilter}
                names={scope.people.map((p) => p.label)}
                phonesTotal={phones.filter((p) => p.standing !== "superseded").length}
                counts={stream.index?.counts}
                setView={setView}
              />
            )}
            <SignificantNote caseId={caseId} on={view.significant} onChange={(on) => setView({ significant: on })} hiddenWords={significantHidden} />
            <ConversationFilters view={view} setView={setView} listFilter={listFilter} zoneWords={zoneDisplayName(dayZoneOf(view, zoneName))} threadCounts={threadsQ.data?.counts}
              phones={fixedPhone ? undefined : phones.map((p) => ({ id: p.extraction_id, label: p.label }))} />
            <ScopeCrossings caseId={caseId} scope={scope} here="conversations" />
          </ScopeBar>
          </div>
          <header className="flex h-14 shrink-0 items-center gap-2 border-b bg-card px-4 max-md:gap-1 max-md:px-1" data-testid="chat-header">
            {narrow && (
              <Button size="icon" variant="ghost" className="size-11 shrink-0" aria-label={view.tab === "people" ? "Back to the people" : "Back to the chats"} onClick={() => setListShown(true)}>
                <ArrowLeft className="size-5" aria-hidden />
              </Button>
            )}
            {current && !narrow && (
              <span aria-hidden className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold text-muted-foreground">{initialsOf(current.title)}</span>
            )}
            <div className={narrow ? "min-w-0 flex-1 leading-tight" : "min-w-0 flex-1 truncate"} data-testid="chat-title">
              {current ? (
                narrow ? (
                  <>
                    <div className="truncate text-[15px] font-bold">{current.title}</div>
                    <div className="truncate text-xs text-muted-foreground">{headerWords.join(" · ")}</div>
                  </>
                ) : (
                  <>
                    <h2 className="inline text-[15px] font-bold">{current.title}</h2>
                    <span className="text-[13px] text-muted-foreground">{headerWords.length ? ` · ${headerWords.join(" · ")}` : ""}</span>
                  </>
                )
              ) : view.tab === "people" ? (
                <span className="text-sm">{view.people.length ? `Every message with ${scope.people.map((p) => p.label).join(" and ")}` : "Pick a person to read every message with them."}</span>
              ) : view.selection || view.record ? (
                <span className="text-sm">{filterWords}</span>
              ) : null}
            </div>
            {streamFilter && (
              <FindInResults filter={streamFilter} snapshot={stream.index?.snapshot} onQuery={setFindHl} label={view.thread ? "Find in this chat" : "Find in these messages"}
                buttonContent={<><Search className="size-4" aria-hidden />{narrow ? null : "Find"}</>} buttonClassName={narrow ? "size-11 px-0" : "h-8"}
                onGo={(m) => setJump({ day: m.day, offset: m.offset, seq: Date.now() })} />
            )}
            {!narrow && stream.index && (
              <GoToDate days={stream.index.items} where={view.thread && !view.people.length ? "in this chat" : "in these results"} open={goOpen} onOpenChange={setGoOpen}
                onGo={(day) => { setGoOpen(false); setJump({ day, seq: Date.now() }) }} />
            )}
            {!narrow && view.thread && englishSwitch}
            {!narrow && current && (
              <Button size="sm" variant="outline" className="h-8" aria-pressed={filesOpen} aria-controls="chat-files" onClick={() => setFilesOpen((o) => !o)}>
                Files{filesQ.data ? ` ${fmt(filesQ.data.items.length)}` : ""}
              </Button>
            )}
            {selection.rows.length > 0 && !narrow && (
              <AddToMenu caseId={caseId} links={links} noun={addNoun} targets={targets.data ?? []} client={liveCollectClient} origin="Added from Conversations"
                onAdded={onAdded} onUndo={onUndoAdd} disabledReason={addDisabled} />
            )}
            <Button size="icon" variant="outline" className={narrow ? "size-11 shrink-0" : "size-8 shrink-0"} aria-label="More: export, add to the case, review, filters and view" data-guide="conversations-actions"
              aria-expanded={moreOpen} aria-controls="conversation-more" onClick={() => setMoreOpen((o) => !o)}>
              <MoreHorizontal className="size-4" aria-hidden />
            </Button>
          </header>
          <div className="flex flex-wrap items-center gap-2 px-3 text-sm empty:hidden [&:not(:empty)]:border-b [&:not(:empty)]:py-1.5">
            <span id="conversation-more" data-folded={!moreOpen}
              // at phone width every control in it is at least 44 px tall (the Narrow design)
              className={moreOpen ? cn("flex w-full flex-wrap items-center gap-1", narrow && "[&_button]:min-h-11 [&_select]:min-h-11") : "hidden"}>
              {primaryActions}
              {view.thread && (
                <Button size="sm" variant="outline" disabled={review.isPending} onClick={() => review.mutate({ thread: view.thread!, undo: false })}>
                  Mark reviewed <kbd className="ml-1 text-xs text-muted-foreground">m</kbd>
                </Button>
              )}
              {/* behind More on every width: the Chat design keeps the page header to one line (path and Times in), and
                  beside them the review line wrapped it to two, pushing the first message to 225 px (pd-walk) */}
              {reviewControls}
              <Button size="sm" variant="outline" aria-expanded={filtersOpen} aria-controls="conversation-filters" onClick={() => setFiltersOpen((o) => !o)}>
                {filtersOpen ? "Fold the filters" : "Change phone or filters"}
              </Button>
              <Button size="sm" variant="outline" aria-pressed={view.tab === "people"} onClick={() => (setListShown(true), setRailOpen(true), setView(view.tab === "people" ? { tab: "threads", people: [] } : { tab: "people", thread: null }))}>
                {view.tab === "people" ? "Back to the chats" : "Read by person"}
              </Button>
              <label className="inline-flex items-center gap-1 text-xs">
                Order of the list
                <select className="rounded border bg-card px-1 py-0.5" value={view.threadSort} onChange={(e) => setView({ threadSort: e.target.value as ThreadSort })}>
                  {(Object.keys(SORT_WORDS) as ThreadSort[]).map((k) => (
                    <option key={k} value={k}>
                      {SORT_WORDS[k]}
                    </option>
                  ))}
                </select>
              </label>
              <label className="inline-flex items-center gap-1 text-xs">
                <input type="checkbox" checked={stripShown} onChange={(e) => setStripShown(e.target.checked)} />
                Show the days strip
              </label>
              {current && (
                <ThreadAttachments caseId={caseId} extraction={current.phone.extraction_id} threadKey={current.thread_key} title={current.title}
                  back={`${location.pathname}?${viewToSearch({ ...view, at: focused?.event_uid ?? view.at }, fixedPhone)}`} />
              )}
              <label className="inline-flex items-center gap-1 text-xs">
                Show messages as
                <select className="rounded border bg-card px-1 py-0.5" value={layout} onChange={(e) => setLayout(e.target.value as "chat" | "rows")}>
                  <option value="chat">A conversation</option>
                  <option value="rows">Rows</option>
                </select>
              </label>
              <AlsoElsewhereToggle on={alsoOn} onChange={setAlsoOn} />
              <label className="inline-flex items-center gap-1 text-xs">
                <input type="checkbox" checked={view.everyCopy} onChange={(e) => setView({ everyCopy: e.target.checked })} />
                Show every copy
              </label>
              <label className="inline-flex items-center gap-1 text-xs">
                Density
                <select className="rounded border bg-card px-1 py-0.5" value={density} onChange={(e) => setDensity(e.target.value as "comfortable" | "compact")}>
                  <option value="comfortable">Comfortable</option>
                  <option value="compact">Compact</option>
                </select>
              </label>
              {saveFailed && <span role="alert" className="text-xs">The density could not be saved.</span>}
              <Button size="sm" variant="outline" disabled={!focused?.time.instant} disabledReason={!focused ? "Choose a message or call first." : !focused.time.instant ? "This message or call has no time, so nothing can be shown around it." : undefined} onClick={() => focused && setAround(focused)}>
                Around this time <kbd className="ml-1 text-xs text-muted-foreground">a</kbd>
              </Button>
              {focused?.time.instant && (
                <Button size="sm" variant="outline" asChild>
                  <Link to={`/cases/${encodeURIComponent(caseId)}/phone-analyses/incident-window?${new URLSearchParams({ at: focused.time.instant, label: "the selected message or call" }).toString()}`}>
                    Open the window around this
                  </Link>
                </Button>
              )}
              <Button size="sm" variant="outline" disabled={!streamFilter || selection.rows.length === 0} onClick={askAboutThese}
                title={selection.rows.length === 0 ? "Select messages to ask about them" : undefined}>
                {selection.rows.length === 0 ? "Select messages to ask about them" : "Ask about these messages"}
              </Button>
              <CorroborateRows caseId={caseId} screen="Conversations" words={filterWords}
                count={selection.all && stream.status === "ready" ? stream.total : selection.rows.length}
                read={async () => {
                  const rows = selection.all && stream.status === "ready" ? await stream.allRows() : selection.rows
                  const seen = new Set<string>()
                  return rows.flatMap((r) => (seen.has(r.record_uid) ? [] : (seen.add(r.record_uid), [{ type: "phone_record", id: r.record_uid, label: r.line }])))
                }} />
              <Button size="sm" variant="outline" disabled={links.length === 0} onClick={writeNote}
                title={selection.rows.length === 0 ? "Select messages to write a note about them" : undefined}>
                Write a note about these
              </Button>
              {streamFilter && (
                <Button size="sm" variant="outline" disabled={saveThisView.isPending} onClick={() => saveThisView.mutate()}>
                  Save this view
                </Button>
              )}
              {saveThisView.data && (
                <span role="status" className="text-xs">
                  Saved as a Workspace note ({fmt(saveThisView.data.event_count)} {saveThisView.data.event_count === 1 ? "message" : "messages"} now).{" "}
                  <Link className="underline underline-offset-2" to={`/cases/${encodeURIComponent(caseId)}/workspace?view=casework&entry=${encodeURIComponent(saveThisView.data.entry_id)}`}>
                    Open the note
                  </Link>
                </span>
              )}
              {saveThisView.isError && <span role="alert" className="text-xs">{failureText(saveThisView.error, "The view could not be saved.")}</span>}
            </span>
            {narrow && moreOpen && stream.index && (
              <GoToDate days={stream.index.items} where={view.thread ? "in this chat" : "in these results"} open={goOpen} onOpenChange={setGoOpen}
                onGo={(day) => { setGoOpen(false); setMoreOpen(false); setJump({ day, seq: Date.now() }) }} />
            )}
            {narrow && moreOpen && view.thread && englishSwitch}
            {narrow && moreOpen && zoneChoosable && layout === "chat" && <TimesIn caseId={caseId} className="w-full" />}
            {narrow && moreOpen && current && (
              <Button size="sm" variant="outline" onClick={() => (setFilesOpen(true), setMoreOpen(false))}>
                Files{filesQ.data ? ` ${fmt(filesQ.data.items.length)}` : ""}
              </Button>
            )}
            {(view.deleted === true || !!view.oneDeletion) && (
              // 07 J-11: a deletion state never carries a time; say what it does and does not establish.
              <span className="w-full text-xs">Deleted at some time between the message's own time and the extraction. The report does not record when.</span>
            )}
            {alsoOn && current && <SavedNames data={alsoMarks.data} />}
            {copyNote && (
              <p role="status" className="w-full text-xs">
                {copyNote.text}{" "}
                <button type="button" className="underline underline-offset-2" disabled={restoreCopy.isPending} onClick={() => restoreCopy.mutate(copyNote)}>
                  Undo
                </button>
              </p>
            )}
            {originalNote && originalNote.at === view.at && (
              <p role="status" className="w-full text-xs" data-testid="original-note">
                {originalNote.text}
              </p>
            )}
            {translateNote && translateNote.thread === view.thread && (
              <p role="status" className="w-full text-xs" data-testid="translate-note">
                {translateNote.text}
              </p>
            )}
            {undoNote && (
              <p role="status" className="w-full text-xs">
                {undoNote}
              </p>
            )}
            {selection.all && stream.total > SELECTION_AS_ONE && (
              <p role="status" className="w-full text-xs">
                {freeze.isLoading
                  ? `Preparing all ${fmt(stream.total)} messages to add as one selection`
                  : freeze.data
                    ? `All ${fmt(freeze.data.event_count)} messages (${fmt(freeze.data.record_count)} records, every copy included) will be added as one selection.`
                    : ""}
              </p>
            )}
          </div>
          {view.thread && <ThreadReviewBar caseId={caseId} threadKey={view.thread} extraction={current?.phone.extraction_id ?? null} readRow={readRow} onResume={(uid) => void goTo(uid)} />}
          {view.hl && view.thread && (
            <div className="flex flex-wrap items-center gap-2 border-b bg-status-review-soft px-3 py-1.5 text-xs">
              <p role="status">
                {matches.isLoading
                  ? "Showing the whole conversation. Counting the messages your search matched here."
                  : matches.data
                    ? `Showing the whole conversation. Your search matched ${fmt(matches.data.total)} ${matches.data.total === 1 ? "message" : "messages"} here.`
                    : "Showing the whole conversation. The matches could not be counted."}
              </p>
              {matches.data && matches.data.events.length > 1 && (
                <>
                  <Button size="sm" variant="outline" onClick={() => stepMatch(-1)}>
                    Previous match
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => stepMatch(1)}>
                    Next match
                  </Button>
                  <span>
                    Match {fmt(matchAt + 1)} of {fmt(matches.data.events.length)}
                  </span>
                </>
              )}
              <Button size="sm" variant="ghost" className="ml-auto" onClick={() => navigate(-1)}>
                Back to results
              </Button>
            </div>
          )}
          {alsoOn && <Suspense fallback={<p role="status" className="px-3 text-xs">Opening the list…</p>}><AlsoElsewherePanel caseId={caseId} /></Suspense>}
          {streamFilter && <AcrossBadgesSource run={across.run} />}
          {streamFilter && view.thread && englishMode !== "off" && (
            <>
              <EnglishStrip caseId={caseId} threadKey={view.thread} canEdit={canEditCase} />
              <EnglishHeading mode={englishMode} />
            </>
          )}
          {streamFilter ? (
            <StreamList
              zoneInHeader={!!fixedPhone || layout === "chat"}
              // A new thread, person or filter starts with nothing selected (review of 03-3: Select all carried over).
              key={JSON.stringify(streamFilter)}
              // at phone width the chat fills down to its footer: its controls sit behind More, not above it
              className={narrow && layout === "chat" ? "min-h-[60dvh] flex-1" : PHONE_LIST_SIZE}
              stream={stream}
              caseId={caseId}
              caseName={caseQ.data?.title ?? "This case"}
              filterWords={filterWords}
              zoneName={stream.index?.zone.name ?? zoneName}
              zone={stream.index?.zone.name ?? zoneName}
              zoneBasis={stream.index?.zone.basis}
              globalKeys
              jumpTo={jump}
              highlight={findHl ? { query: findHl, exact: false } : view.hl ? { query: view.hl, exact: view.hlExact } : null}
              onOpenRecord={(row) => setRecordUid(row.record_uid)}
              onFocusRow={onFocusRead}
              onTopRow={onReadRow}
              onSelectionChange={onSelectionChange}
              density={density}
              onGoToOriginal={(target, row) => void goToOriginal(target, row)}
              layout={layout}
              reader={{
                namedSenders: !current || current.tab !== "chats" || (current.participant_count ?? 0) > 2,
                onOpenPicture: current ? (fileUid) => { setChosenFile(fileUid); setFilesOpen(true) } : undefined,
              }}
              showSource={!view.thread}
              // beside: each message with text gets its English bubble (cf-trans A); calls, pictures with no words and the like get none
              rowAside={showEnglish ? (row) => (!offersTranslation(row) ? null : view.thread ? <EnglishRowCell caseId={caseId} row={row} canEdit={canEditCase} /> : <EnglishCell caseId={caseId} row={row} canEdit={canEditCase} />) : undefined}
              // English only: each message that has English shows it in place of its words; the original is unchanged
              rowBody={view.thread && englishMode === "only" ? (row) => (offersTranslation(row) ? <EnglishRowCell caseId={caseId} row={row} canEdit={canEditCase} only /> : undefined) : undefined}
              asideHeader={view.thread ? undefined : (
                <EnglishPanelHeader
                  caseId={caseId}
                  threadKey={view.thread ?? null}
                  mine={englishQ.data?.basis === "mine" && englishQ.data.mine ? englishQ.data.mine.mode : "case"}
                  onMine={(m) => setEnglish.mutate(m)}
                  selection={selection}
                  canEdit={canEditCase}
                />
              )}
              rowExtra={(row) => (
                <>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <LeadMark recordUid={row.record_uid} />
                  {usedIn[row.record_uid] && <span className="text-muted-foreground">{usedIn[row.record_uid]}</span>}
                  <AcrossBadges caseId={caseId} badges={across.forRow(row)} />
                  {alsoOn && <RowMarks data={alsoMarks.data} recordUid={row.record_uid} />}
                  {row.copies.count > 1 && !view.everyCopy && (
                    <>
                      <span>Found {fmt(row.copies.count)} times</span>
                      <Button size="sm" variant="link" className="h-auto p-0 text-xs" onClick={() => setCopyRow(row)}>
                        Not a copy
                      </Button>
                    </>
                  )}
                </div>
                </>
              )}
            />
          ) : (
            // While the list is still on its way, never say it is empty (lx-walkfix D: the screen said "No conversation
            // matches these filters" for 15 to 20 s while the case's time zone and the list loaded).
            <p className="p-4 text-sm text-muted-foreground" role="status" data-testid="conversations-empty">
              {threadsQ.isError ? "" : threadsQ.isPending || threadsQ.isPlaceholderData
                ? "Loading the conversations. A phone with many messages can take up to half a minute."
                : view.tab !== "threads" ? "" : threads.length === 0 ? "No conversation matches these filters." : "Choose a conversation from the list to read it."}
            </p>
          )}
          {streamFilter && (
            // the one footer line (pd-chat B): which side is whose, the zone, and what pointing at a message does
            <footer className="flex min-h-[30px] shrink-0 items-center border-t bg-card px-4 py-1 text-xs text-muted-foreground" data-testid="chat-footer">
              {zoneInFooter ? (
                <>
                  {sideWords && <span className="shrink-0">{sideWords}</span>}
                  <TimesIn caseId={caseId} className="mx-3 shrink-0 text-xs" />
                  <p className="min-w-0 truncate" title={readingMarked ? READING_NOTE : undefined}>{footerWords}</p>
                </>
              ) : (
                <p className="truncate" title={readingMarked ? READING_NOTE : undefined}>
                  {[sideWords, footerWords].filter(Boolean).join(" ")}
                </p>
              )}
            </footer>
          )}
          {streamFilter && view.thread && englishMode !== "off" && <EnglishFooter caseId={caseId} />}
          {stripShown && strip.length > 0 && (
            <div role="group" aria-label="Message density" data-guide="conversations-strip">
              <TimeStrip days={strip} zone={stream.index?.zone.label ?? zoneName} onPickDay={(day) => setJump({ day, seq: Date.now() })} />
            </div>
          )}
        </section>}
        {filesOpen && current && filesFilter && (
          <div id="chat-files" className="contents">
            <ChatFiles caseId={caseId} filter={filesFilter} threadKey={current.thread_key} zone={stream.index?.zone.name ?? zoneName}
              chosen={chosenFile} onClose={() => setFilesOpen(false)}
              onChoose={(f: ThreadFile, leave: boolean) => { if (f.file_uid) setChosenFile(f.file_uid); void goTo(f.event_uid); if (narrow && leave) setFilesOpen(false) }} />
          </div>
        )}
        {TranslationPanelSlot && view.thread && (
          <aside data-slot="translation-panel" aria-label="Translation" className="flex w-96 shrink-0 flex-col border-l bg-card max-lg:hidden">
            <TranslationPanelSlot caseId={caseId} threadKey={view.thread} />
          </aside>
        )}
        {around && (
          <aside role="region" aria-label="Around this time" className="flex w-80 shrink-0 flex-col gap-2 overflow-auto border-l bg-card p-3 text-sm">
            <div className="flex items-baseline justify-between">
              <h2 className="font-semibold">Around this time</h2>
              <Button size="sm" variant="ghost" onClick={() => setAround(null)}>
                Close
              </Button>
            </div>
            <p className="text-xs">
              {AROUND_MINUTES} minutes either side of {around.time.row}
              {view.phones.length ? "" : ", on every phone"}.
            </p>
            {aroundQ.isLoading && <p className="text-xs">Loading</p>}
            {aroundQ.isError && <p role="alert">{failureText(aroundQ.error, "What happened around this time could not be loaded.")}</p>}
            {aroundQ.data && (
              <>
                <p className="text-xs font-medium">
                  {fmt(aroundQ.data.items.reduce((s, t) => s + t.event_count, 0))} messages in {fmt(aroundQ.data.items.length)} {aroundQ.data.items.length === 1 ? "thread" : "threads"}
                </p>
                <ul className="flex flex-col gap-1">
                  {aroundQ.data.items.map((t) => (
                    <li key={t.thread_key}>
                      <button type="button" className="w-full rounded px-1 py-0.5 text-left hover:bg-muted" onClick={() => (setView({ tab: "threads", thread: t.thread_key, people: [] }), setAround(null))}>
                        {t.title} on <PhoneName caseId={caseId} id={t.phone.extraction_id} label={t.phone.label} />: {fmt(t.event_count)} {t.event_count === 1 ? "message" : "messages"}
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </aside>
        )}
        {recordUid != null && (
          <Suspense fallback={null}>
            <PhoneRecordPanel caseId={caseId} recordUid={recordUid} zone={stream.index?.zone.name} onClose={() => setRecordUid(null)} />
          </Suspense>
        )}
      </div>
      {streamFilter && exporting && (
        <Suspense fallback={null}>
          <ExportDialog caseId={caseId} filter={streamFilter} words={filterWords} open={exporting} onOpenChange={setExporting} />
        </Suspense>
      )}
      <Dialog open={!!copyRow} onOpenChange={(v) => !v && (setCopyRow(null), notCopy.reset())}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Not a copy</DialogTitle>
            <DialogDescription>
              This message was found {fmt(copyRow?.copies.count ?? 0)} times and is shown once. Say why it is a separate message. Your name, the time and the reason are kept, and it can be undone.
            </DialogDescription>
          </DialogHeader>
          <label className="flex flex-col gap-1 text-sm">
            Reason
            <textarea className="rounded border bg-background p-1" value={copyReason} onChange={(e) => setCopyReason(e.target.value)} />
          </label>
          {notCopy.isError && <p role="alert" className="text-sm">{failureText(notCopy.error, "The decision could not be saved.")}</p>}
          <DialogFooter>
            <Button variant="outline" onClick={() => setCopyRow(null)}>
              Cancel
            </Button>
            <Button disabled={!copyReason.trim() || notCopy.isPending} onClick={() => notCopy.mutate()}>
              Save
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

export default ConversationsPage
