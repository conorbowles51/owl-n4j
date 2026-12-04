import type { ReactNode } from "react"
import { Search } from "lucide-react"
import { Link, useLocation, useNavigate } from "react-router-dom"
import { cn } from "@/lib/cn"
import { swapPhoneInPath, TOGETHER } from "./header-path"
import { switcherText } from "./phone-tag"
import { TimesIn } from "./TimesIn"
import { useCasePhoneTags } from "./use-phone-tags"

/**
 * The phone page header (pd-found E): one line, 52 px. On the left the page path, with the phone choice folded into
 * it as a switcher: "Phones / PH1 · Priya Halloran’s iPhone 13 ▾ / Conversations". On the right "Times in". Every
 * phone screen uses it, so no screen spends a second line on which phone or which zone.
 *
 * - ``extraction``: the phone on screen; leave it out on pages about every phone (the Phones list, Search every phone).
 * - ``page``: the screen's name after the phone ("Conversations"); leave it out on the phone's own page.
 * - ``togetherHref``: where "Several phones together" goes (pd-multi's screen); "All phones together" (phones?all=1) until pd-multi gives its own.
 * - ``onPhone``: replaces the default switch (the same screen on the chosen phone, keeping the query).
 * - ``actions``: a few controls of the screen's own, placed before "Times in". Keep it to one line.
 * - ``search``: the "Search every phone" link, on by default so every phone page reaches it (pd-search); off on the
 *   search page itself.
 */
export function PhonePageHeader({ caseId, extraction, page, togetherHref, onPhone, actions, search = true, className }: {
  caseId: string
  extraction?: string
  page?: ReactNode
  togetherHref?: string
  onPhone?: (id: string) => void
  actions?: ReactNode
  search?: boolean
  className?: string
}) {
  const tags = useCasePhoneTags(caseId)
  const navigate = useNavigate()
  const location = useLocation()
  const current = extraction ? tags.byId.get(extraction) : undefined
  const choices = tags.active.some((p) => p.id === extraction) || !current ? tags.active : [...tags.active, current]
  const choose = (id: string) => {
    if (id === TOGETHER) return navigate(togetherHref ?? `/cases/${caseId}/phones?all=1`)
    if (onPhone) return onPhone(id)
    if (extraction) navigate({ pathname: swapPhoneInPath(location.pathname, extraction, id), search: location.search })
    else navigate(`/cases/${caseId}/phones/${id}`)
  }
  return (
    <div className={cn("flex min-h-[52px] flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b px-4 py-2 sm:px-5", className)} data-testid="phone-page-header">
      <nav aria-label="Where you are" className="flex min-w-0 items-center gap-2 text-sm text-muted-foreground">
        <Link to={`/cases/${caseId}/phones`} className="shrink-0 hover:text-foreground hover:underline">Phones</Link>
        {extraction && (
          <>
            <span aria-hidden>/</span>
            {choices.length ? (
              <select
                aria-label="Phone"
                className="h-8 min-w-0 max-w-[22rem] truncate rounded-md border bg-background px-2 text-sm font-semibold text-foreground"
                value={extraction}
                onChange={(e) => choose(e.target.value)}
              >
                {choices.map((p) => <option key={p.id} value={p.id}>{switcherText(p)}{p.active ? "" : " (replaced report)"}</option>)}
                {tags.active.length > 1 && <option value={TOGETHER}>Several phones together…</option>}
              </select>
            ) : (
              <span className="font-semibold text-foreground">{tags.loading ? "Loading the phone" : "This phone is not in this case"}</span>
            )}
          </>
        )}
        {page && (
          <>
            <span aria-hidden>/</span>
            <span className="min-w-0 truncate text-foreground" aria-current="page">{page}</span>
          </>
        )}
      </nav>
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        {actions}
        {search && (
          <Link to={`/cases/${caseId}/phones/search`} className="inline-flex h-8 items-center gap-1.5 rounded-md px-2 text-sm text-muted-foreground hover:bg-accent hover:text-foreground">
            <Search className="size-4" aria-hidden />
            Search every phone
          </Link>
        )}
        <TimesIn caseId={caseId} />
      </div>
    </div>
  )
}
