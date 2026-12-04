import { useQueries } from "@tanstack/react-query"
import { useMemo } from "react"
import { fetchAPI } from "@/lib/api-client"
import type { StreamRow } from "./schemas"
import type { UseStream } from "./hooks/use-stream"

/** 05 section 5.4: approach 2's badge per message ("Also on C2", "Only on this phone"), read from the case's latest
 * completed run of Messages across phones. A message the run did not judge has no badge. */
export interface AcrossBadge {
  kind: "both_sides" | "deleted_one_side" | "one_side_only" | "ambiguous_pair"
  other_phone: string | null
  other_record_uid: string | null
  tier: string | null
  words: string
  reasons: string[]
  result_id: string
}
export interface AcrossRun { id: string; finished_at: string | null; current: boolean }
interface AcrossPage { run: AcrossRun | null; items: Record<string, AcrossBadge[]> }

const BATCH = 500

export async function acrossBadges(caseId: string, uids: string[]): Promise<AcrossPage> {
  const out: AcrossPage = { run: null, items: {} }
  for (let i = 0; i < uids.length; i += BATCH) {
    const r = await fetchAPI<AcrossPage>("/api/phone-analysis/across-badges", { method: "POST", body: { case_id: caseId, record_uids: uids.slice(i, i + BATCH) } })
    out.run = r.run
    Object.assign(out.items, r.items)
  }
  return out
}

type Waiter = { ids: string[]; resolve: (page: AcrossPage) => void; reject: (e: unknown) => void }
const waiting = new Map<string, Waiter[]>()

/** One window's badges, asked together with every other window asked in the same moment: up to BATCH uids a
 * request instead of one request a window (followups 4 Dec: a 647-message chat over 173 days sent 173 requests).
 * Each window keeps its own query, so a window that arrives later never asks again for those already shown. */
export function acrossBadgesBatched(caseId: string, uids: string[]): Promise<AcrossPage> {
  return new Promise((resolve, reject) => {
    let q = waiting.get(caseId)
    if (!q) {
      waiting.set(caseId, (q = []))
      setTimeout(() => void sendWaiting(caseId), 0)
    }
    q.push({ ids: uids, resolve, reject })
  })
}

async function sendWaiting(caseId: string) {
  const q = waiting.get(caseId) ?? []
  waiting.delete(caseId)
  const groups: Waiter[][] = []
  let n = 0
  for (const w of q) {
    const g = groups[groups.length - 1]
    if (g && n + w.ids.length <= BATCH) {
      g.push(w)
      n += w.ids.length
    } else {
      groups.push([w])
      n = w.ids.length
    }
  }
  await Promise.all(
    groups.map(async (g) => {
      try {
        const page = await acrossBadges(caseId, Array.from(new Set(g.flatMap((w) => w.ids))))
        for (const w of g) {
          const items: Record<string, AcrossBadge[]> = {}
          for (const id of w.ids) if (page.items[id]) items[id] = page.items[id]
          w.resolve({ run: page.run, items })
        }
      } catch (e) {
        for (const w of g) w.reject(e)
      }
    }),
  )
}

/** The record uids of each loading window of the list once its rows have arrived (the list loads rows a window at
 * a time as they come into view); each window is asked once, copies included. */
export function loadedChunks(stream: Pick<UseStream, "count" | "item">): string[][] {
  const windows = new Map<string, { ids: string[]; complete: boolean }>()
  for (let i = 0; i < stream.count; i++) {
    const it = stream.item(i)
    if (it.type !== "row") continue
    let w = windows.get(it.windowKey)
    if (!w) windows.set(it.windowKey, (w = { ids: [], complete: true }))
    if (!it.row) { w.complete = false; continue }
    w.ids.push(it.row.record_uid, ...it.row.copies.record_uids)
  }
  return Array.from(windows.values()).filter((w) => w.complete && w.ids.length).map((w) => Array.from(new Set(w.ids)).sort())
}

export function useAcrossBadges(caseId: string | undefined, stream: Pick<UseStream, "count" | "item"> & Partial<Pick<UseStream, "rowsVersion">>) {
  // Every item of the list is read to find the loaded windows: done again only when the rows change (rowsVersion),
  // not on every render of the page; a stream without a version is read on every new stream object.
  const { count, item, rowsVersion } = stream
  const rowsKey = rowsVersion ?? stream
  const chunks = useMemo(() => {
    void rowsKey // `item` reads the rows as they are now; the key says when they changed
    return loadedChunks({ count, item })
  }, [count, item, rowsKey])
  const qs = useQueries({
    queries: chunks.map((ids) => ({
      queryKey: ["across-badges", caseId, ids.join(",")],
      queryFn: () => acrossBadgesBatched(caseId!, ids),
      enabled: !!caseId,
      staleTime: 60_000,
    })),
  })
  const items: Record<string, AcrossBadge[]> = {}
  let run: AcrossRun | null = null
  for (const q of qs) {
    if (!q.data) continue
    run = q.data.run ?? run
    Object.assign(items, q.data.items)
  }
  const forRow = (row: StreamRow): AcrossBadge[] => {
    const seen = new Set<string>()
    const out: AcrossBadge[] = []
    for (const uid of [row.record_uid, ...row.copies.record_uids]) {
      for (const b of items[uid] ?? []) if (!seen.has(b.words)) { seen.add(b.words); out.push(b) }
    }
    return out
  }
  return { run, forRow }
}
