const DAY = /^\d{4}-\d{2}-\d{2}/

/** The phones timeline (Phones page, every phone in time order) for the Timeline's dates when both are set. */
export function phonesTimelineHref(caseId: string, from: string | null, to: string | null): string {
  const q = new URLSearchParams({ all: "1" })
  if (from && to && DAY.test(from) && DAY.test(to)) {
    q.set("from", from.slice(0, 10))
    q.set("to", to.slice(0, 10))
  }
  return `/cases/${encodeURIComponent(caseId)}/phones?${q.toString()}`
}
