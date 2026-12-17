import { useEffect, useLayoutEffect, useRef, useState } from "react"
import { otherDialogOpen } from "./other-dialog"
import { createPortal } from "react-dom"
import { useLocation } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { fieldTestDue, useFieldTest } from "./field-test/store"
import { useGuidance } from "./settings"
import { findTarget, stepsOnScreen, tourArea, TOURS, type TourArea, type TourStep } from "./tours"
import { usePanelArea } from "./panel-area"

/** Guide → "Take the tour of this screen" sends this, with the area in `detail`. */
export const START_TOUR = "loupe:start-tour"
/** The tip kind "Don't show tips like this" uses on a tour popup: no tour opens by itself again. */
export const TOUR_TIP = "tours"

const WAIT_MS = 1200
const W = 320

/**
 * The first-visit tour of the screen the person is on (lx-guide C, lx-guidequiet B and C). While guidance is on, a
 * tour opens by itself once per area and person, and at most one a day: a tour that opened by itself is used up
 * however it closes (Skip, Done, or moving to another screen), so it never comes back by itself. Steps several tours
 * share (the step history, Guide) show once. Guide opens any tour again at any time, guidance on or off.
 */
export function TourHost({ caseId }: { caseId: string }) {
  const { pathname } = useLocation()
  const routeArea = tourArea(pathname)
  const panel = usePanelArea(pathname)
  // a panel opened on this screen (Corroborate, a theory) has its own tour, which comes first while it is new
  const g = useGuidance(caseId)
  const panelDue = !!panel && !g.settings?.tours[panel]?.state
  const area = panelDue ? panel : routeArea
  const [open, setOpen] = useState<{ area: TourArea; step: number; auto: boolean } | null>(null)
  const [ready, setReady] = useState<string | null>(null)

  // a short wait after each screen change, so the screen's controls are drawn before the first popup points at one;
  // a tour that opened by itself closes when the person moves to another screen (it resumes there next time)
  const openRef = useRef(open)
  openRef.current = open
  const gRef = useRef(g)
  gRef.current = g
  // a tour that opened by itself and is closed without Skip or Done is still used up: it never reopens by itself
  const spend = (o: { area: TourArea; auto: boolean } | null) => {
    if (o?.auto) void gRef.current.tour(o.area, { state: "skipped" }).catch(() => undefined)
  }
  useEffect(() => {
    setReady(null)
    spend(openRef.current)
    setOpen((o) => (o?.auto ? null : o))
    const t = window.setTimeout(() => setReady(pathname), WAIT_MS)
    return () => window.clearTimeout(t)
  }, [pathname])

  useEffect(() => {
    const start = (e: Event) => {
      const wanted = ((e as CustomEvent).detail as TourArea | undefined) ?? area
      if (wanted) setOpen({ area: wanted, step: 0, auto: false })
    }
    window.addEventListener(START_TOUR, start)
    return () => window.removeEventListener(START_TOUR, start)
  }, [area])

  // another dialog open (an editor, a confirmation): the tour steps aside until it closes, never on top of it
  const covered = useOtherDialog(!!open)
  const saved = area ? g.settings?.tours[area] : undefined
  // a tour with any mark (a step reached, done, skipped) has been shown: it does not open by itself again
  // a field test tour assigned to this person comes first: two tours never open together
  const fieldTest = useFieldTest((s) => s.step !== null) || fieldTestDue(g.settings)
  const due = !fieldTest && !!area && g.on && ready === pathname && !g.tipHidden(TOUR_TIP) && !saved && !g.autoUsedToday
  // while a tour is due but none of its controls are drawn yet, look again each second
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (!due || open) return
    const t = window.setInterval(() => setTick((n) => n + 1), 1000)
    return () => window.clearInterval(t)
  }, [due, open])
  useEffect(() => {
    if (!due || !area || otherDialogOpen()) return
    // nothing of the tour on screen yet (a page still loading, an empty case): wait, so the tour is not used up
    if (stepsOnScreen(TOURS[area]).length === 0) return
    if (openRef.current) return
    setOpen({ area, step: 0, auto: true })
    void g.takeTodaysTour().catch(() => undefined)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- opens once when due; g changes on every save
  }, [due, area, tick])

  // a panel tour that opened by itself ends with its panel (it resumes when the panel opens again)
  useEffect(() => {
    const o = openRef.current
    if (o?.auto && TOURS[o.area].panel && o.area !== panel) {
      spend(o)
      setOpen(null)
    }
  }, [panel])

  if (!open || covered) return null
  return (
    <TourPopup
      key={`${open.area}-${open.auto ? "auto" : "asked"}`}
      area={open.area}
      first={open.step}
      skip={open.auto ? (g.settings?.seen ?? []) : []}
      onShared={(kind) => {
        if (!g.seen(kind)) void g.markSeen(kind).catch(() => undefined)
      }}
      onStep={(step) => void g.tour(open.area, { step }).catch(() => undefined)}
      onEnd={(state) => {
        setOpen(null)
        void g.tour(open.area, { state }).catch(() => undefined)
      }}
      onHideTours={() => {
        setOpen(null)
        void g.hideTip(TOUR_TIP).catch(() => undefined)
      }}
      onGuidanceOff={() => {
        setOpen(null)
        void g.turn("off").catch(() => undefined)
      }}
      guidanceOn={g.on}
    />
  )
}

/** Whether a dialog other than the tour is open; checked twice a second while the tour is open. */
function useOtherDialog(watch: boolean): boolean {
  const [covered, setCovered] = useState(false)
  useEffect(() => {
    if (!watch) return
    // a panel with its own tour (data-guide-panel) is what the tour explains, so it never pushes the tour aside
    const look = () => setCovered(otherDialogOpen())
    look()
    const t = window.setInterval(look, 500)
    return () => window.clearInterval(t)
  }, [watch])
  return watch && covered
}

interface Place {
  top: number
  left: number
  ring: { top: number; left: number; width: number; height: number } | null
}

function place(el: HTMLElement | null): Place {
  const vw = window.innerWidth
  const vh = window.innerHeight
  if (!el) return { top: Math.max(16, vh / 2 - 100), left: Math.max(8, vw / 2 - W / 2), ring: null }
  const r = el.getBoundingClientRect()
  const ring = { top: r.top - 4, left: r.left - 4, width: r.width + 8, height: r.height + 8 }
  const width = Math.min(W, vw - 16)
  const left = Math.min(Math.max(8, r.left), vw - width - 8)
  // below the control when there is room, otherwise above it; a control taller than the screen gets the middle
  const below = r.bottom + 12
  const top = below + 200 < vh ? below : r.top - 212 > 8 ? r.top - 212 : Math.max(16, vh / 2 - 100)
  return { top, left, ring: r.height < vh * 0.8 ? ring : null }
}

export function TourPopup({
  area,
  first,
  skip = [],
  onShared,
  onStep,
  onEnd,
  onHideTours,
  onGuidanceOff,
  guidanceOn,
}: {
  area: TourArea
  first: number
  /** Shared steps already shown once (left out of a tour that opened by itself). */
  skip?: string[]
  onShared?: (kind: string) => void
  onStep: (step: number) => void
  onEnd: (state: "done" | "skipped") => void
  onHideTours: () => void
  onGuidanceOff: () => void
  guidanceOn: boolean
}) {
  const tour = TOURS[area]
  // only the steps whose control is on screen when the tour opens: a missing control is skipped, never pointed at
  const [steps] = useState<TourStep[]>(() => {
    const shown = stepsOnScreen(tour).filter((s) => !s.shared || !skip.includes(s.shared))
    return shown.length ? shown : tour.steps.filter((s) => s.targets.includes("main"))
  })
  // `first` and the saved step count the tour's full list, so a resume lands on the same step whatever is on screen
  const [index, setIndex] = useState(() => {
    const at = steps.findIndex((s) => tour.steps.indexOf(s) >= first)
    return at < 0 ? Math.max(0, steps.length - 1) : at
  })
  const step = steps[index] ?? tour.steps[0]
  const [where, setWhere] = useState<Place>(() => place(null))
  useEffect(() => {
    if (step.shared) onShared?.(step.shared)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per step shown
  }, [step])
  useLayoutEffect(() => {
    const target = findTarget(step.targets.filter((t) => t !== "main"))
    target?.scrollIntoView?.({ block: "nearest" })
    const update = () => setWhere(place(target))
    update()
    window.addEventListener("resize", update)
    return () => window.removeEventListener("resize", update)
  }, [step])
  // A panel that is a modal dialog (an open theory) keeps clicks and keyboard focus inside itself and covers the rest
  // of the page, so its tour is drawn inside it, where it can be seen, clicked and reached by Tab.
  const [host] = useState<HTMLElement | null>(() =>
    tour.panel ? (document.querySelector(tour.panel)?.closest<HTMLElement>("[role='dialog']") ?? null) : null
  )
  const last = index >= steps.length - 1
  const move = (to: number) => {
    setIndex(to)
    onStep(Math.max(0, tour.steps.indexOf(steps[to])))
  }
  const drawn = (
    <>
      {where.ring && (
        <div
          aria-hidden="true"
          className="pointer-events-none fixed z-[45] rounded-md ring-2 ring-primary ring-offset-2 ring-offset-background"
          style={where.ring}
        />
      )}
      <section
        role="dialog"
        aria-modal="false"
        aria-label={`${tour.name} tour, step ${index + 1} of ${steps.length}`}
        data-testid="tour-popup"
        className="fixed z-[46] rounded-lg border border-primary/50 bg-card p-3 text-sm shadow-xl"
        style={{ top: where.top, left: where.left, width: Math.min(W, window.innerWidth - 16) }}
      >
        <p className="text-[11px] font-medium uppercase tracking-wide text-primary">
          {tour.name} · {index + 1} of {steps.length}
        </p>
        <h2 className="mt-1 font-semibold">{step.title}</h2>
        <p className="mt-1 text-muted-foreground">{step.body}</p>
        <div className="mt-3 flex items-center gap-2">
          <Button size="sm" variant="ghost" onClick={() => onEnd("skipped")}>
            Skip tour
          </Button>
          <span className="flex-1" />
          {index > 0 && (
            <Button size="sm" variant="outline" onClick={() => move(index - 1)}>
              Back
            </Button>
          )}
          <Button size="sm" onClick={() => (last ? onEnd("done") : move(index + 1))}>
            {last ? "Done" : "Next"}
          </Button>
        </div>
        {guidanceOn && (
          <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-border pt-2 text-xs">
            <Button size="sm" variant="outline" onClick={onGuidanceOff} data-testid="tour-guidance-off">
              Turn guidance off
            </Button>
            <button type="button" className="text-muted-foreground underline underline-offset-2" onClick={onHideTours}>
              No more tours
            </button>
            <span className="w-full text-[11px] text-muted-foreground">
              Off stops every tour and tip on every device. Guide, at the bottom right, turns it back on.
            </span>
          </div>
        )}
      </section>
    </>
  )
  return host ? createPortal(drawn, host) : drawn
}
