import { useQuery } from "@tanstack/react-query"
import { streamIndex, streamWindow, type StreamFilter } from "@/features/phones/api"

/**
 * The messages of the open thread that a search matched (03 S-8), in list order: the same filter with the search's
 * text, read in full (a thread's matches, 1,000 per request). The list itself stays unfiltered; these are only
 * marked and stepped through.
 */
export function useThreadMatches(filter: StreamFilter | null, query: string, exact: boolean) {
  return useQuery({
    queryKey: ["thread-matches", filter, query, exact],
    enabled: !!filter && !!query.trim(),
    staleTime: 60_000,
    retry: false,
    queryFn: async ({ signal }) => {
      const f: StreamFilter = { ...filter!, text: { query, exact_characters: exact } }
      const idx = await streamIndex(f, signal)
      const days: { day: string | null; count: number }[] = idx.items.map((d) => ({ day: d.day, count: d.count }))
      if (idx.no_time_count) days.push({ day: null, count: idx.no_time_count })
      const events: string[] = []
      const oneDay = async (d: { day: string | null; count: number }) => {
        for (let off = 0; off < d.count; off += 1000) {
          const w = await streamWindow(f, idx.snapshot, d.day, off, Math.min(1000, d.count - off), signal)
          events.push(...w.items.map((r) => r.event_uid))
        }
      }
      // Dated days in runs of up to 1,000 rows, one request a run; a run that does not add up is read a day at a time.
      let run: { day: string; count: number }[] = []
      let runRows = 0
      const flush = async () => {
        const r = run
        run = []
        runRows = 0
        if (r.length === 1) return oneDay(r[0])
        if (!r.length) return
        const want = r.reduce((n, d) => n + d.count, 0)
        const w = await streamWindow(f, idx.snapshot, r[0].day, 0, want, signal, r[r.length - 1].day)
        if (w.items.length === want) events.push(...w.items.map((x) => x.event_uid))
        else for (const d of r) await oneDay(d)
      }
      for (const d of days) {
        if (d.day && d.count <= 1000) {
          if (runRows + d.count > 1000) await flush()
          run.push({ day: d.day, count: d.count })
          runRows += d.count
          continue
        }
        await flush()
        await oneDay(d)
      }
      await flush()
      return { total: idx.counts.events ?? events.length, events }
    },
  })
}
