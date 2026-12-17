/// <reference types="node" />
import { readFileSync } from "node:fs"
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { fetchAPI } from "@/lib/api-client"
import type { GuidanceSettings } from "../api"
import { GuideMenu } from "../GuideMenu"
import { TourHost } from "../TourHost"
import { FieldTestHost } from "./FieldTestHost"
import { LEVELS, OBJECTIVES } from "./objectives"
import { addressOf, STEPS } from "./steps"
import { useFieldTest } from "./store"

vi.mock("@/lib/api-client", () => ({ fetchAPI: vi.fn() }))
const api = vi.mocked(fetchAPI)
const CASES = { main: "copy-1", money: "copy-2" }

function server(over: Partial<GuidanceSettings> = {}) {
  let saved: GuidanceSettings = { guidance: "on", source: "default", case_default: null, tips_off: [], tours: {}, history_collapsed: false, ...over }
  api.mockImplementation(async (endpoint: string, options: { method?: string; body?: unknown } = {}) => {
    if (endpoint.startsWith("/api/guidance/me/tours/")) {
      const area = endpoint.split("/").pop()!
      const body = options.body as { state?: "done" | "skipped"; step?: number }
      saved = { ...saved, tours: { ...saved.tours, [area]: { ...saved.tours[area], ...(body.state ? { state: body.state } : {}), ...(body.step !== undefined ? { step: body.step } : {}) } } }
    }
    return saved as never
  })
  return { get saved() { return saved } }
}

const Where = () => {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}

/** Each screen draws its own step's control, with a size (jsdom lays nothing out). */
function Screens() {
  const { pathname } = useLocation()
  return <>{STEPS.filter((s) => addressOf(s.path, s.case, CASES)!.split("?")[0] === pathname).map((s) => <div key={s.id} data-tour={s.target} />)}</>
}

function open(path: string) {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({ top: 40, left: 40, right: 240, bottom: 80, width: 200, height: 40, x: 40, y: 40, toJSON: () => ({}) })
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Screens /><Where />
        <Routes>
          <Route path="/cases" element={<FieldTestHost caseId={null} />} />
          <Route path="/cases/:id/*" element={<><TourHost caseId="copy-1" /><FieldTestHost caseId="copy-1" /><GuideMenu caseId="copy-1" /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

beforeEach(() => {
  api.mockReset()
  useFieldTest.setState({ step: null, list: false, ended: false })
})

describe("the field test tour", () => {
  it("each step's control is in the component its screen draws, and each objective it names exists", () => {
    for (const step of STEPS) {
      const source = readFileSync(`src/features/${step.component}`, "utf8")
      const tab = /^financial-tab-(.+)$/.exec(step.target)
      if (tab) {
        expect(source, step.id).toContain("data-tour={`financial-tab-${key}`}")
        expect(source, step.id).toContain(`["${tab[1]}", `)
      } else expect(source, step.id).toContain(`data-tour="${step.target}"`)
      expect(step.serves.length, step.id).toBeGreaterThan(0)
      for (const id of step.serves) expect(OBJECTIVES[id], id).toBeTruthy()
    }
  })

  it("every objective opens a screen the app has", () => {
    const routes = readFileSync("src/app/routes.tsx", "utf8")
    expect(LEVELS.flatMap((l) => l.items)).toHaveLength(36)
    for (const { path } of [...LEVELS.flatMap((l) => l.items), ...STEPS]) {
      const screen = path.split("?")[0]
      expect(routes, path).toContain(`path="${screen}"`)
    }
  })

  it("is not shown to anyone it is not assigned to", async () => {
    server()
    open("/cases/copy-1/phones")
    await waitFor(() => expect(api).toHaveBeenCalled())
    await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
    expect(screen.queryByTestId("tour-popup")).toBeNull()
    expect(screen.queryByTestId("field-test-folded")).toBeNull()
    fireEvent.pointerDown(screen.getByRole("button", { name: "Guide" }), { button: 0 })
    expect(screen.queryByText("Field test: objectives and tour")).toBeNull()
  })

  it("runs from the case list to its end with every control found, and does not open again", async () => {
    const s = server({ assigned: { "field-test": CASES } })
    open("/cases")
    for (const [i, step] of STEPS.entries()) {
      const box = await screen.findByRole("dialog", { name: `Field test tour, step ${i + 1} of ${STEPS.length}` })
      expect(box.dataset.fieldTestStep).toBe(step.id)
      expect(box.dataset.targetState, step.id).toBe("found")
      expect(screen.getByTestId("where").textContent).toBe(addressOf(step.path, step.case, CASES))
      fireEvent.click(within(box).getByRole("button", { name: i === STEPS.length - 1 ? "Done" : "Next" }))
    }
    await waitFor(() => expect(s.saved.tours["field-test"].state).toBe("done"))
    expect(screen.queryByTestId("tour-popup")).toBeNull()
  })

  it("counts as the day's tour, so a screen's own tour does not open when it ends", async () => {
    server({ assigned: { "field-test": CASES }, tours: { "field-test": { step: 9 } } })
    open("/cases/copy-1/agent")
    fireEvent.click(within(await screen.findByTestId("tour-popup")).getByRole("button", { name: "End tour" }))
    await act(async () => { await new Promise((r) => setTimeout(r, 50)) })
    expect(api.mock.calls.filter(([url]) => url === "/api/guidance/me/auto-day")).toHaveLength(1)
  })

  it("ended while a step is still being saved, it stays ended", async () => {
    const base: GuidanceSettings = { guidance: "on", source: "default", case_default: null, tips_off: [], tours: { "field-test": { step: 9 } }, history_collapsed: false, assigned: { "field-test": CASES } }
    let late = () => {}
    api.mockImplementation((async (endpoint: string, options: { body?: { state?: string; step?: number } } = {}) => {
      if (!endpoint.includes("/tours/")) return base
      if (options.body?.state) return new Promise(() => {}) // the end is not saved yet
      return new Promise((resolve) => { late = () => resolve({ ...base, tours: { "field-test": { step: 10 } } }) })
    }) as never)
    open("/cases/copy-1/agent")
    fireEvent.click(within(await screen.findByTestId("tour-popup")).getByRole("button", { name: "Next" }))
    fireEvent.click(within(await screen.findByTestId("tour-popup")).getByRole("button", { name: "End tour" }))
    await act(async () => { late(); await new Promise((r) => setTimeout(r, 50)) })
    expect(screen.queryByTestId("tour-popup")).toBeNull()
    expect(screen.queryByTestId("field-test-folded")).toBeNull()
  })

  it("on another screen it folds to one line and comes back to its step", async () => {
    server({ assigned: { "field-test": CASES }, tours: { "field-test": { step: 4 } } })
    open("/cases/copy-1/evidence")
    const line = await screen.findByTestId("field-test-folded")
    expect(line.textContent).toContain("step 5 of 11")
    fireEvent.click(within(line).getByRole("button", { name: "Back to the tour" }))
    expect((await screen.findByTestId("tour-popup")).dataset.fieldTestStep).toBe("timeline")
    expect(screen.getByTestId("where").textContent).toBe("/cases/copy-1/timeline")
  })

  it("Guide lists every objective with where to start and opens its screen in the copy", async () => {
    server({ assigned: { "field-test": CASES }, tours: { "field-test": { state: "done" } } })
    open("/cases/copy-1/phones")
    await waitFor(() => expect(api).toHaveBeenCalled())
    await act(async () => { await new Promise((r) => setTimeout(r, 20)) })
    fireEvent.pointerDown(screen.getByRole("button", { name: "Guide" }), { button: 0 })
    fireEvent.click(await screen.findByText("Field test: objectives and tour"))
    const list = await screen.findByTestId("field-test-list", undefined, { timeout: 10_000 })
    expect(list.querySelectorAll("[data-objective]")).toHaveLength(36)
    fireEvent.click(within(list).getByRole("button", { name: "Open the screen for Direct transfers" }))
    expect(screen.getByTestId("where").textContent).toBe("/cases/copy-2/financial?view=embezzlement")
  })

  it("the file the browser gets holds no answers", () => {
    const text = readFileSync("src/features/guidance/field-test/objectives.ts", "utf8")
    for (const answer of ["$9,900", "28,200", "10,800", "Fallowby", "Garza.", "E-7:", "14 of the 16"]) expect(text).not.toContain(answer)
  })
})
