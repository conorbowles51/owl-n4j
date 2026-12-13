import { fetchAPI } from "@/lib/api-client"

/** A phone's App use, Navigation, Accounts and Saved passwords lists (cf-phoneapps; server app_activity.py). */
export const APP_LISTS = ["app_use", "navigation", "accounts", "passwords"] as const
export type AppList = (typeof APP_LISTS)[number]

/** The address segment of each list, and back. */
export const LIST_PATH: Record<AppList, string> = { app_use: "app-use", navigation: "navigation", accounts: "accounts", passwords: "passwords" }
export function listOfPath(seg: string | undefined): AppList {
  const hit = (Object.entries(LIST_PATH) as [AppList, string][]).find(([, p]) => p === seg)
  return hit ? hit[0] : "app_use"
}
export const LIST_WORDS: Record<AppList, string> = {
  app_use: "App use", navigation: "Navigation", accounts: "Accounts and user names", passwords: "Saved passwords",
}

export interface TimeBlock { instant: string | null; row: string; full: string; time_field?: string | null }
export interface Position { lat: number; lon: number; radius_m: number | null; role: string }
export interface Leg { role: "from" | "via" | "to"; record_uid: string; words: string | null; lat?: number; lon?: number; radius_m?: number | null }
export interface Secret { field: string; index: number; masked: string }

export interface ActivityRow {
  record_uid: string
  model_type: string
  part: string
  deleted: boolean
  copy: boolean
  time: TimeBlock | null
  end: TimeBlock | null
  duration: string | null
  app: string | null
  app_id: string | null
  app_from: "report" | "installed_apps" | null
  what: string | null
  state: string | null
  account: string | null
  source: string | null
  positions: Position[]
  corrected: Record<string, string>
  legs?: Leg[]
  also?: string[]
  secrets?: Secret[]
}

export interface Shown { record_uid: string; field: string; index: number; by: string | null; email: string | null; at: string; at_words: string }

export interface ActivityPage {
  list: AppList
  label: string
  extraction_id: string
  zone: string
  total: number
  all?: number
  parts: { key: string; label: string; count: number }[]
  rows: ActivityRow[]
  next_cursor: string | null
  from?: string | null
  to?: string | null
  q?: string | null
  apps?: { app: string; count: number }[]
  not_listed?: string
  shown?: Shown[]
  shown_total?: number
  hidden_words?: string
}

export interface ActivityFilter { from?: string; to?: string; screen?: boolean; q?: string }

export function getActivity(caseId: string, phone: string, list: AppList, f: ActivityFilter, cursor: string | null) {
  const p = new URLSearchParams({ case_id: caseId, phone })
  if (f.from) p.set("from", f.from)
  if (f.to) p.set("to", f.to)
  if (f.screen === false) p.set("screen", "false")
  if (f.q) p.set("q", f.q)
  if (cursor) p.set("cursor", cursor)
  return fetchAPI<ActivityPage>(`/api/phones/activity/${list}?${p}`)
}

export interface ActivityCounts { extraction_id: string; counts: Record<AppList, number>; lists: { key: AppList; label: string; count: number }[] }

export function getActivityCounts(caseId: string, phone: string) {
  return fetchAPI<ActivityCounts>(`/api/phones/activity?${new URLSearchParams({ case_id: caseId, phone })}`)
}

export const activityCountsQuery = (caseId: string, phone: string) => ({
  queryKey: ["phone-activity-counts", caseId, phone] as const,
  queryFn: () => getActivityCounts(caseId, phone),
  enabled: !!caseId && !!phone,
  staleTime: 60_000,
})

/** "Opened, 4 min" style second line of a row; the report's own words where it has them. */
export function rowWords(r: ActivityRow): string {
  const bits = [r.what, r.duration && r.part !== "summary" ? r.duration : null, r.state].filter(Boolean)
  return bits.join(", ")
}

/** "1,234 records: 1,000 app opened or closed, 234 screen, lock and power" */
export function partsWords(page: Pick<ActivityPage, "total" | "parts">): string {
  const n = (x: number) => x.toLocaleString("en-US")
  const parts = page.parts.filter((p) => p.count > 0).map((p) => `${n(p.count)} ${p.label.charAt(0).toLowerCase()}${p.label.slice(1)}`)
  const head = `${n(page.total)} record${page.total === 1 ? "" : "s"}`
  return parts.length > 1 ? `${head}: ${parts.join(", ")}` : head
}
