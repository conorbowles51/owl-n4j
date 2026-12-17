import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from "react"
import { useLocation, useNavigate } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { otherDialogOpen } from "../other-dialog"
import { useGuidance } from "../settings"
import { findTarget } from "../tours"
import { addressOf, onScreen, servesWords, STEPS } from "./steps"
import { FIELD_TEST, fieldTestCases, fieldTestDue, useFieldTest } from "./store"

const FieldTestList = lazy(() => import("./FieldTestList"))
const W = 340
/** How long a screen may take to draw the step's control before the step says it is not there. */
const GIVE_UP_MS = 60_000

/**
 * The field test's tour (lx-adam-fieldtest C), shown only to a person it is assigned to. It opens by itself until it is
 * finished or skipped and resumes at the step it was left on. Unlike a screen's own tour it crosses screens: Next opens
 * the next step's screen. On any other screen it folds to one line, so a person can stop and work, then come back.
 */
export function FieldTestHost({ caseId }: { caseId: string | null }) {
  const g = useGuidance(caseId)
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const { step, list } = useFieldTest()
  const cases = fieldTestCases(g.settings)
  const saved = g.settings?.tours[FIELD_TEST]?.step ?? 0
  const due = g.on && fieldTestDue(g.settings)
  useEffect(() => {
    const now = useFieldTest.getState()
    if (due && !now.ended && now.step === null) useFieldTest.setState({ step: Math.min(saved, STEPS.length - 1) })
  }, [due, saved])
  // This is the day's tour: no screen's own tour opens by itself when it ends.
  const dayTaken = useRef(false)
  const takeDay = step !== null && g.loaded && !g.autoUsedToday
  const { takeTodaysTour } = g
  useEffect(() => {
    if (!takeDay || dayTaken.current) return
    dayTaken.current = true
    void takeTodaysTour().catch(() => undefined)
  }, [takeDay, takeTodaysTour])
  if (!cases) return null
  const go = (to: number) => {
    const at = addressOf(STEPS[to].path, STEPS[to].case, cases)
    useFieldTest.setState({ step: to, ended: false })
    void g.tour(FIELD_TEST, { step: to }).catch(() => undefined)
    if (at && !onScreen(STEPS[to], cases, pathname)) navigate(at)
    else if (at?.includes("?")) navigate(at)
  }
  const end = (state: "done" | "skipped") => {
    useFieldTest.setState({ step: null, ended: true })
    void g.tour(FIELD_TEST, { state }).catch(() => undefined)
  }
  return (
    <>
      {step !== null && (onScreen(STEPS[step], cases, pathname)
        ? <StepPopup key={STEPS[step].id} index={step} onMove={go} onEnd={end} />
        : <Folded index={step} onBack={() => go(step)} onEnd={() => end("skipped")} />)}
      {list && (
        <Suspense fallback={null}>
          <FieldTestList cases={cases} onClose={() => useFieldTest.setState({ list: false })} onTour={() => {
            useFieldTest.setState({ list: false })
            go(0)
          }} />
        </Suspense>
      )}
    </>
  )
}

function Folded({ index, onBack, onEnd }: { index: number; onBack: () => void; onEnd: () => void }) {
  return (
    <div data-testid="field-test-folded" className="fixed bottom-9 left-1/2 z-[44] flex max-w-[calc(100vw-1rem)] -translate-x-1/2 items-center gap-2 rounded-full border border-primary/50 bg-card py-1 pl-3 pr-1 text-xs shadow-lg">
      <span className="truncate">Field test tour, step {index + 1} of {STEPS.length}</span>
      <Button size="sm" className="h-6 px-2 text-xs" onClick={onBack}>Back to the tour</Button>
      <Button size="sm" variant="ghost" className="h-6 px-2 text-xs" onClick={onEnd}>End</Button>
    </div>
  )
}

interface Spot { top: number; left: number; ring: { top: number; left: number; width: number; height: number } | null }

function spotFor(el: HTMLElement | null, height: number): Spot {
  const vw = window.innerWidth
  const vh = window.innerHeight
  const width = Math.min(W, vw - 16)
  if (!el) return { top: Math.max(8, vh / 2 - height / 2), left: Math.max(8, vw / 2 - width / 2), ring: null }
  const r = el.getBoundingClientRect()
  const left = Math.min(Math.max(8, r.left), vw - width - 8)
  const fits = (top: number) => top >= 8 && top + height <= vh - 8
  // below the control, else above it, else low on the screen over it: always whole, never off an edge
  const top = fits(r.bottom + 12) ? r.bottom + 12 : fits(r.top - 12 - height) ? r.top - 12 - height : Math.max(8, vh - height - 40)
  return { top, left, ring: { top: r.top - 4, left: r.left - 4, width: r.width + 8, height: r.height + 8 } }
}

function StepPopup({ index, onMove, onEnd }: { index: number; onMove: (to: number) => void; onEnd: (state: "done" | "skipped") => void }) {
  const step = STEPS[index]
  const box = useRef<HTMLElement>(null)
  const [spot, setSpot] = useState<Spot>(() => spotFor(null, 260))
  const [state, setState] = useState<"waiting" | "found" | "missing">("waiting")
  const [covered, setCovered] = useState(false)
  // the screen loads after the step opens and can move its control later, so the control is looked for twice a second
  useLayoutEffect(() => {
    const from = Date.now()
    let shown = false
    const look = () => {
      const el = findTarget([`[data-tour="${step.target}"]`])
      if (el && !shown) {
        shown = true
        el.scrollIntoView?.({ block: "nearest", inline: "nearest" })
      }
      setCovered(otherDialogOpen())
      setState(el ? "found" : Date.now() - from > GIVE_UP_MS ? "missing" : "waiting")
      const next = spotFor(el, box.current?.offsetHeight || 260)
      setSpot((was) => (JSON.stringify(was) === JSON.stringify(next) ? was : next))
    }
    look()
    const t = window.setInterval(look, 500)
    window.addEventListener("resize", look)
    return () => {
      window.clearInterval(t)
      window.removeEventListener("resize", look)
    }
  }, [step])
  const last = index === STEPS.length - 1
  if (covered) return null
  return (
    <>
      {spot.ring && (
        <div aria-hidden="true" className="pointer-events-none fixed z-[45] rounded-md ring-2 ring-primary ring-offset-2 ring-offset-background" style={spot.ring} />
      )}
      <section
        ref={box}
        role="dialog"
        aria-modal="false"
        aria-label={`Field test tour, step ${index + 1} of ${STEPS.length}`}
        data-testid="tour-popup"
        data-field-test-step={step.id}
        data-target-state={state}
        className="fixed z-[46] rounded-lg border border-primary/50 bg-card p-3 text-sm shadow-xl"
        style={{ top: spot.top, left: spot.left, width: Math.min(W, window.innerWidth - 16) }}
      >
        <p className="text-[11px] font-medium uppercase tracking-wide text-primary">Field test · {index + 1} of {STEPS.length}</p>
        <h2 className="mt-1 font-semibold">{step.title}</h2>
        <p className="mt-1 text-muted-foreground">{step.body}</p>
        <p className="mt-2 text-xs"><span className="text-muted-foreground">{step.case ? "Use it for: " : "First needed for: "}</span>{servesWords(step)}</p>
        {state === "missing" && <p role="status" className="mt-2 text-xs">This part of the screen did not load. Reload the page, or press {last ? "Done" : "Next"}.</p>}
        <div className="mt-3 flex items-center gap-2">
          <Button size="sm" variant="ghost" onClick={() => onEnd("skipped")}>End tour</Button>
          <span className="flex-1" />
          {index > 0 && <Button size="sm" variant="outline" onClick={() => onMove(index - 1)}>Back</Button>}
          <Button size="sm" onClick={() => (last ? onEnd("done") : onMove(index + 1))}>{last ? "Done" : "Next"}</Button>
        </div>
        <p className="mt-2 border-t border-border pt-2 text-[11px] text-muted-foreground">You can use the screen while this is open. Guide, at the bottom right of a case, lists every objective.</p>
      </section>
    </>
  )
}
