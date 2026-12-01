/** The address of a phone's chronology, day by day: one phone (or several, `phones`), a day, and a record to show. */
export function dayHref(caseId: string, extractionId: string, opts: { day?: string | null; record?: string | null; phones?: string[] } = {}) {
  const q = new URLSearchParams()
  if (opts.day) q.set("day", opts.day)
  if (opts.record) q.set("record", opts.record)
  const more = (opts.phones ?? []).filter((p) => p !== extractionId)
  if (more.length) q.set("with", more.join(","))
  const s = q.toString()
  return `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(extractionId)}/day${s ? `?${s}` : ""}`
}
