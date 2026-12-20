import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ReactNode } from "react"
import { fetchAPI } from "@/lib/api-client"
import type { EvidenceJob } from "@/types/evidence.types"
import type { GuidanceSettings } from "./api"
import { announce, useNextSteps } from "./announce"
import { nextSteps } from "./next-steps"
import { NextStepsHost } from "./NextStepsHost"
import { startSteps } from "./start-steps"
import { START_TOUR, TourHost } from "./TourHost"
import { StartHere } from "./StartHere"
import { localDay } from "./settings"
import { findTarget, panelAreas, stepsOnScreen, tourArea, TOURS } from "./tours"
import { finishedBetween, processedFacts } from "./watchers"

vi.mock("@/lib/api-client", () => ({ fetchAPI: vi.fn() }))
const api = vi.mocked(fetchAPI)

const settings = (over: Partial<GuidanceSettings> = {}): GuidanceSettings => ({
  guidance: "on", source: "default", case_default: null, tips_off: [], tours: {}, history_collapsed: false, ...over,
})

/** A fake server for the guidance marks: what is saved stays saved across a "sign-out" (a new query client). */
function server(initial = settings()) {
  let saved = initial
  const calls: { endpoint: string; body?: unknown; method?: string }[] = []
  api.mockImplementation(async (endpoint: string, options: { method?: string; body?: unknown } = {}) => {
    calls.push({ endpoint, body: options.body, method: options.method })
    if (endpoint.startsWith("/api/guidance/me/tours/")) {
      const area = decodeURIComponent(endpoint.split("/").pop()!)
      const body = options.body as { state?: "done" | "skipped"; step?: number }
      saved = { ...saved, tours: { ...saved.tours, [area]: { ...saved.tours[area], ...(body.state ? { state: body.state } : {}), ...(body.step !== undefined ? { step: body.step } : {}) } } }
    } else if (endpoint === "/api/guidance/me" && options.method === "PUT") {
      saved = { ...saved, guidance: (options.body as { guidance: "on" | "off" }).guidance, source: "user" }
    } else if (endpoint === "/api/guidance/me/seen") {
      saved = { ...saved, seen: [...(saved.seen ?? []), (options.body as { kind: string }).kind] }
    } else if (endpoint === "/api/guidance/me/auto-day") {
      saved = { ...saved, auto_day: (options.body as { day: string }).day }
    } else if (endpoint.startsWith("/api/guidance/me/tips-off")) {
      saved = { ...saved, tips_off: [...saved.tips_off, (options.body as { kind: string }).kind] }
    }
    return saved as never
  })
  return { calls, get saved() { return saved } }
}

function Go({ to }: { to: string }) {
  const navigate = useNavigate()
  return <button onClick={() => navigate(to)}>go</button>
}

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}

function wrap(node: ReactNode, path = "/cases/c1/workspace", client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/cases/:id/*" element={<>{node}<Where /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  )
}

beforeEach(() => {
  api.mockReset()
  useNextSteps.setState({ cards: [] })
})
afterEach(() => vi.useRealTimers())

describe("next steps after an action", () => {
  it("finishing a document's processing gives the true counts and working links", () => {
    const card = nextSteps("c1", { kind: "document-processed", files: 1, names: 12, links: 30, fileName: "11 ARRENDO.pdf", evidenceId: "f9" })!
    expect(card.title).toBe("11 ARRENDO.pdf processed: 12 names and 30 links between them found.")
    expect(card.steps.map((s) => [s.label, s.to])).toEqual([
      ["Review the names", "/cases/c1/table"],
      ["Open the graph", "/cases/c1/graph"],
      ["See the timeline", "/cases/c1/timeline"],
      ["Ask the agent", "/cases/c1/agent"],
    ])
  })

  it("a step whose target has nothing is not shown, and an action with no step shows nothing", () => {
    const none = nextSteps("c1", { kind: "document-processed", files: 2, names: 0, links: 0 })
    expect(none).toBeNull()
    const noLinks = nextSteps("c1", { kind: "document-processed", files: 2, names: 3, links: 0 })!
    expect(noLinks.steps.map((s) => s.id)).not.toContain("graph")
    const statement = nextSteps("c1", { kind: "statement-imported", payments: 40, needsLook: 0 })!
    expect(statement.steps.map((s) => s.id)).toEqual(["payments", "follow", "how"])
    expect(nextSteps("c1", { kind: "export-done", fileName: "x.zip", href: null })).toBeNull()
    const notes = nextSteps("c1", { kind: "notes-imported", saved: 3, skipped: 1 })!
    expect(notes.title).toBe("3 notes saved to the case work, each linked to its payment. 1 note was there already.")
    expect(notes.steps.map((s) => s.to)).toEqual(["/cases/c1/workspace?view=casework"])
    expect(nextSteps("c1", { kind: "notes-imported", saved: 0, skipped: 4 })).toBeNull()
  })

  it("the card stays until a step is followed, and the step goes where it says", async () => {
    api.mockResolvedValue(settings() as never)
    wrap(<NextStepsHost caseId="c1" />)
    act(() => void announce("c1", { kind: "document-processed", files: 3, names: 12, links: 4 }))
    expect(await screen.findByText("3 files processed: 12 names and 4 links between them found.")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: /Open the graph/ }))
    expect(screen.getByTestId("where").textContent).toBe("/cases/c1/graph")
    expect(screen.queryByTestId("next-steps-card")).toBeNull()
  })

  it("keeps clear of the side rail, which covers the right 48 px of the page below 768 px wide", async () => {
    api.mockResolvedValue(settings() as never)
    wrap(<NextStepsHost caseId="c1" />)
    act(() => void announce("c1", { kind: "document-processed", files: 3, names: 12, links: 4 }))
    const card = await screen.findByTestId("next-steps-card")
    const host = card.closest("div[class*='absolute']") as HTMLElement
    expect(host.className).toMatch(/max-md:max-w-\[min\(26rem,calc\(100%-4\.5rem\)\)\]/)
  })

  it("a search's card waits behind the link on another screen, and a new search replaces it", async () => {
    server()
    window.history.replaceState(null, "", "/cases/c1/search")
    wrap(<><NextStepsHost caseId="c1" /><Go to="/cases/c1/chat" /></>, "/cases/c1/search")
    act(() => void announce("c1", { kind: "case-search-done", query: "tow truck", hits: 25, noun: "document" }))
    act(() => void announce("c1", { kind: "case-search-done", query: "Stowell", hits: 13, noun: "document" }))
    expect(await screen.findAllByTestId("next-steps-card")).toHaveLength(1)
    expect(screen.getByText(/Stowell/, { selector: "p" })).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "go" }))
    expect(screen.queryByTestId("next-steps-card")).toBeNull()
    expect(screen.getByRole("button", { name: "Next steps (1)" })).toBeTruthy()
    window.history.replaceState(null, "", "/")
  })

  it("with guidance off the card does not pop up but waits behind a quiet link", async () => {
    server(settings({ guidance: "off", source: "user" }))
    wrap(<NextStepsHost caseId="c1" />)
    act(() => void announce("c1", { kind: "merge-done", name: "Ann Lee", entityKey: "person:ann", merged: 2 }))
    const link = await screen.findByRole("button", { name: "Next steps (1)" })
    expect(screen.queryByTestId("next-steps-card")).toBeNull()
    fireEvent.click(link)
    expect(screen.getByText("2 entries merged into Ann Lee.")).toBeTruthy()
  })
})

/**
 * The controls a tour points at, drawn with a size (jsdom lays nothing out, a browser would): a tour step shows only
 * when its control is on screen.
 */
function drawScreen(html: string) {
  const host = document.createElement("div")
  host.setAttribute("data-testid", "screen")
  host.innerHTML = html
  document.body.appendChild(host)
  for (const el of Array.from(host.querySelectorAll<HTMLElement>("*")))
    el.getBoundingClientRect = () => ({ width: 80, height: 24, top: 0, left: 0, bottom: 24, right: 80, x: 0, y: 0, toJSON: () => ({}) })
  return host
}
afterEach(() => document.querySelectorAll('[data-testid="screen"]').forEach((e) => e.remove()))

describe("first-visit tours", () => {
  it("every area has 3 to 6 steps and every case screen maps to its area", () => {
    for (const tour of Object.values(TOURS)) expect(tour.steps.length).toBeGreaterThanOrEqual(3)
    for (const tour of Object.values(TOURS)) expect(tour.steps.length).toBeLessThanOrEqual(6)
    expect(tourArea("/cases/c1")).toBe("workspace")
    expect(tourArea("/cases/c1/phone-analyses/plans")).toBe("analyses")
    expect(tourArea("/cases/c1/phones/e1/records/conversations")).toBe("conversations")
    expect(tourArea("/cases/c1/phones/e1/records/calls")).toBe("phones")
    expect(tourArea("/cases/c1/evidence/f1/text")).toBe("text")
    expect(tourArea("/cases/c1/financial?view=overview")).toBe("financial")
    expect(tourArea("/cases/c1/settings")).toBe("settings")
    // the Corroborate page has its own tour at its own address
    expect(tourArea("/cases/c1/corroborate")).toBe("corropanel")
  })

  it("skips a step whose control is not on screen, and finds a panel tour by its open panel", () => {
    drawScreen('<button>Overview</button><button>Statements</button>')
    expect(stepsOnScreen(TOURS.financial).map((s) => s.title)).toEqual(["The money in the case", "Statements to check"])
    expect(panelAreas()).toEqual([])
    drawScreen('<div data-guide="corroborate-tray">Paste a list</div>')
    // the three buttons on every screen are not the open selection
    expect(panelAreas()).toEqual([])
    drawScreen('<div role="region" data-guide="corroborate-tray"><button data-guide="corroborate-run">Corroborate</button></div>')
    expect(panelAreas()).toEqual(["corroborate"])
  })

  it("draws an open theory's tour inside the theory, where it can be seen, clicked and reached by Tab", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    server()
    const screenEl = drawScreen(
      '<div role="dialog" data-guide-panel data-guide="theory-panel"><button data-guide="theory-reading">Reading &amp; analysis</button></div>'
    )
    wrap(<TourHost caseId="c1" />, "/cases/c1/workspace")
    await act(async () => void vi.advanceTimersByTime(2500))
    const popup = await screen.findByTestId("tour-popup")
    expect(popup).toHaveTextContent("Theory · 1 of")
    expect(screenEl.querySelector('[role="dialog"][data-guide-panel]')).toContainElement(popup)
  })

  it("does not open while none of its controls are drawn, and opens once they are", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    server()
    wrap(<TourHost caseId="c1" />, "/cases/c1/reports")
    await act(async () => void vi.advanceTimersByTime(1500))
    expect(screen.queryByTestId("tour-popup")).toBeNull()
    drawScreen('<a data-guide="reports-new">New financial report</a>')
    await act(async () => void vi.advanceTimersByTime(1200))
    expect(await screen.findByTestId("tour-popup")).toBeTruthy()
  })

  it("points at the first control on screen, by selector or by its words", () => {
    document.body.innerHTML = '<main><button>Upload files</button><button hidden-in-layout>Process</button></main>'
    // jsdom lays nothing out: give the first button a size, as a browser would; the second stays unlaid (hidden)
    const [upload] = Array.from(document.querySelectorAll("button"))
    upload.getBoundingClientRect = () => ({ width: 80, height: 24, top: 0, left: 0, bottom: 24, right: 80, x: 0, y: 0, toJSON: () => ({}) })
    expect(findTarget(["text=Process"])).toBeNull()
    const el = findTarget(['[data-guide="nope"]', "text=Upload"])
    expect(el?.textContent).toBe("Upload files")
    expect(findTarget(['[data-guide="nope"]'])).toBeNull()
    document.body.innerHTML = ""
  })

  it("opens by itself once, can be skipped, and the skip is kept for the next session", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const s = server()
    drawScreen("<canvas></canvas>")
    const first = wrap(<TourHost caseId="c1" />, "/cases/c1/graph")
    await act(async () => void vi.advanceTimersByTime(1500))
    expect(await screen.findByTestId("tour-popup")).toBeTruthy()
    expect(screen.getByText("Who is linked to whom")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Skip tour" }))
    await waitFor(() => expect(s.saved.tours.graph?.state).toBe("skipped"))
    first.unmount()
    // signed out and in again: a new client reads the saved marks; the tour stays closed
    wrap(<TourHost caseId="c1" />, "/cases/c1/graph")
    await act(async () => void vi.advanceTimersByTime(1500))
    expect(screen.queryByTestId("tour-popup")).toBeNull()
  })

  it("a tour left part way never opens by itself again; Guide opens it at any time (lx-guidequiet C)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    // saved by the old code: a step reached, no Done or Skip; it used to reopen on every visit
    server(settings({ tours: { financial: { step: 1 } } }))
    drawScreen("<button>Overview</button><button>Transactions</button><button>Follow the money</button><button>Statements</button>")
    wrap(<TourHost caseId="c1" />, "/cases/c1/financial")
    await act(async () => void vi.advanceTimersByTime(2500))
    expect(screen.queryByTestId("tour-popup")).toBeNull()
    act(() => void window.dispatchEvent(new CustomEvent(START_TOUR, { detail: "financial" })))
    expect(await screen.findByTestId("tour-popup")).toBeTruthy()
    expect(screen.getByText("Financial · 1 of 4")).toBeTruthy()
  })

  it("a tour that opened by itself is used up when the person moves to another screen", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const s = server()
    drawScreen("<canvas></canvas>")
    wrap(<><TourHost caseId="c1" /><Go to="/cases/c1/timeline" /></>, "/cases/c1/graph")
    await act(async () => void vi.advanceTimersByTime(1500))
    expect(await screen.findByTestId("tour-popup")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "go" }))
    await waitFor(() => expect(s.saved.tours.graph?.state).toBe("skipped"))
    expect(screen.queryByTestId("tour-popup")).toBeNull()
  })

  it("opens at most one tour by itself a day; the next day the next screen's tour may open", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const s = server()
    drawScreen('<canvas></canvas><button data-guide="evidence-upload">Upload</button>')
    const first = wrap(<TourHost caseId="c1" />, "/cases/c1/graph")
    await act(async () => void vi.advanceTimersByTime(1500))
    expect(await screen.findByTestId("tour-popup")).toBeTruthy()
    await waitFor(() => expect(s.saved.auto_day).toBe(localDay()))
    fireEvent.click(screen.getByRole("button", { name: "Skip tour" }))
    first.unmount()
    const second = wrap(<TourHost caseId="c1" />, "/cases/c1/evidence")
    await act(async () => void vi.advanceTimersByTime(2500))
    expect(screen.queryByTestId("tour-popup")).toBeNull()
    second.unmount()
    server(settings({ ...s.saved, auto_day: "2000-01-01" }))
    wrap(<TourHost caseId="c1" />, "/cases/c1/evidence")
    await act(async () => void vi.advanceTimersByTime(1500))
    expect(await screen.findByTestId("tour-popup")).toBeTruthy()
  })

  it("the step history tip shows in one tour, not in every tour after it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const s = server()
    drawScreen('<button data-guide="evidence-upload">Upload</button><div data-guide="history-strip"></div>')
    const first = wrap(<TourHost caseId="c1" />, "/cases/c1/evidence")
    await act(async () => void vi.advanceTimersByTime(1500))
    expect(await screen.findByText("Evidence · 1 of 3")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Next" }))
    fireEvent.click(screen.getByRole("button", { name: "Next" }))
    expect(screen.getByText("Your steps, one click back")).toBeTruthy()
    await waitFor(() => expect(s.saved.seen).toEqual(["history"]))
    fireEvent.click(screen.getByRole("button", { name: "Done" }))
    first.unmount()
    server(settings({ ...s.saved, auto_day: "2000-01-01" }))
    drawScreen('<canvas></canvas><div data-guide="history-strip"></div>')
    wrap(<TourHost caseId="c1" />, "/cases/c1/graph")
    await act(async () => void vi.advanceTimersByTime(1500))
    expect(await screen.findByText("Graph · 1 of 1")).toBeTruthy()
    expect(screen.queryByText("Your steps, one click back")).toBeNull()
  })

  it("steps aside while another dialog is open and comes back when it closes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    server()
    drawScreen('<button data-guide="evidence-upload">Upload</button>')
    wrap(<TourHost caseId="c1" />, "/cases/c1/evidence")
    await act(async () => void vi.advanceTimersByTime(1500))
    expect(await screen.findByTestId("tour-popup")).toBeTruthy()
    const other = document.createElement("div")
    other.setAttribute("role", "dialog")
    document.body.appendChild(other)
    await act(async () => void vi.advanceTimersByTime(600))
    expect(screen.queryByTestId("tour-popup")).toBeNull()
    other.remove()
    await act(async () => void vi.advanceTimersByTime(600))
    expect(screen.getByTestId("tour-popup")).toBeTruthy()
  })

  it("turning guidance off stops popups for that person across sessions", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const s = server()
    drawScreen('<div data-guide="map-canvas"></div><button>Draw</button><canvas></canvas><textarea></textarea>')
    const first = wrap(<TourHost caseId="c1" />, "/cases/c1/map")
    await act(async () => void vi.advanceTimersByTime(1500))
    fireEvent.click(await screen.findByRole("button", { name: "Turn guidance off" }))
    await waitFor(() => expect(s.saved.guidance).toBe("off"))
    expect(screen.queryByTestId("tour-popup")).toBeNull()
    first.unmount()
    for (const path of ["/cases/c1/map", "/cases/c1/timeline", "/cases/c1/agent"]) {
      const next = wrap(<TourHost caseId="c1" />, path)
      await act(async () => void vi.advanceTimersByTime(1500))
      expect(screen.queryByTestId("tour-popup")).toBeNull()
      next.unmount()
    }
    expect(s.calls.filter((c) => c.method === "PUT" && c.endpoint === "/api/guidance/me")).toHaveLength(1)
  })
})

describe("start here and processing watch", () => {
  it("offers only steps that lead somewhere", () => {
    const counts = { files: 4, unprocessed: 4, phones: 0, payments: 0, theories: 0, unavailable: [] }
    expect(startSteps("c1", counts).map((s) => s.id)).toEqual(["process", "theory"])
    expect(startSteps("c1", { ...counts, files: 0, unprocessed: 0 }).map((s) => s.id)).toEqual(["upload"])
    expect(startSteps("c1", { files: 9, unprocessed: 0, phones: 2, payments: 120, theories: 1, unavailable: [] }).map((s) => s.id)).toEqual(["money", "phones", "graph"])
  })

  it("tells the documents that finished since the last read, with their counts", () => {
    const job = (id: string, status: string, entities = 0, links = 0) =>
      ({ id, status, entity_count: entities, relationship_count: links, file_name: `${id}.pdf`, evidence_file_id: `e-${id}` }) as unknown as EvidenceJob
    const { done, failed } = finishedBetween(new Set(["a", "b", "c"]), [job("a", "completed", 5, 2), job("b", "failed"), job("c", "capturing"), job("d", "completed", 9, 9)])
    expect(done.map((j) => j.id)).toEqual(["a"])
    expect(failed.map((j) => j.id)).toEqual(["b"])
    expect(processedFacts(done, failed)).toEqual({ kind: "document-processed", files: 1, names: 5, links: 2, failed: 1, fileName: "a.pdf", evidenceId: "e-a" })
  })

  it("leaves out a statement's Financial reading, which finds payments, never names (task walk 8 Dec)", () => {
    const job = (id: string, job_type: string, entities: number) =>
      ({ id, status: "completed", job_type, entity_count: entities, relationship_count: 0, file_name: "bayview-statement-2024-01.pdf", evidence_file_id: `e-${id}` }) as unknown as EvidenceJob
    expect(finishedBetween(new Set(["copy"]), [job("copy", "pdf_review", 0)]).done).toEqual([])
    expect(finishedBetween(new Set(["read"]), [job("read", "ingestion", 12)]).done.map((j) => j.id)).toEqual(["read"])
  })
})

describe("next steps for the features added since the first guidance (lx-guidecover E)", () => {
  it("a Corroborate result, a no-link result, a deep investigation, a case search, a comparison and layers each lead on", () => {
    const corro = nextSteps("c1", { kind: "corroborate-done", level: "Probable link", items: 4, selectionId: "s1" })!
    expect(corro.title).toBe("4 items weighed: Probable link.")
    expect(corro.steps.map((s) => s.id)).toEqual(["result", "theory", "timeline", "how"])
    expect(corro.steps[3]).toMatchObject({ label: "Show me how", effect: { workflow: "corroborate" } })
    expect(corro.steps[0].to).toBe("/cases/c1/corroborate?q=s1")
    expect(nextSteps("c1", { kind: "corroborate-done", level: "x", items: 2, noLink: true })!.title).toContain("not proof that no link exists")
    const deep = nextSteps("c1", { kind: "agent-run-done", threadId: "t1", payments: 2, records: 0, deep: true })!
    expect(deep.title).toContain("deep investigation finished")
    expect(deep.steps[0]).toMatchObject({ id: "report", to: "/cases/c1/agent?thread=t1" })
    const found = nextSteps("c1", { kind: "case-search-done", query: "orden", hits: 1, noun: "payments" })!
    expect(found.title).toBe('1 payment match "orden". Tick hits to add them to a theory or dossier, or to Corroborate them.')
    expect(found.steps.map((s) => s.id)).toEqual(["agent", "keywords", "how"])
    expect(nextSteps("c1", { kind: "case-search-done", query: "x", hits: 0, noun: "payments" })).toBeNull()
    expect(nextSteps("c1", { kind: "phones-compared", title: "Two extractions of one phone", differences: 0 })!.steps.map((s) => s.id)).toEqual(["analyses"])
    const layers = nextSteps("c1", { kind: "layers-changed", on: 2, total: 5 })!
    expect(layers.title).toBe("2 of 5 phones on. Phones that are off are not drawn or counted on any phone screen.")
    expect(layers.steps.map((s) => s.id)).toEqual(["map", "conversations", "timeline", "how"])
  })

  it("changing phone layers again replaces the earlier card", () => {
    useNextSteps.setState({ cards: [] })
    announce("c1", { kind: "layers-changed", on: 2, total: 5 })
    announce("c1", { kind: "layers-changed", on: 3, total: 5 })
    expect(useNextSteps.getState().cards.map((c) => c.title)).toEqual(["3 of 5 phones on. Phones that are off are not drawn or counted on any phone screen."])
  })
})

describe("Start here on a narrow screen", () => {
  it("keeps clear of the side rail, which covers the right 48 px of the page below 768 px wide", async () => {
    api.mockImplementation(async (endpoint: string) => (endpoint.endsWith("/start")
      ? { files: 3, unprocessed: 0, phones: 1, payments: 3136, theories: 0, unavailable: [] }
      : settings()) as never)
    wrap(<StartHere caseId="c1" />)
    const card = (await screen.findByText("Start here")).closest("section, div[class*='absolute']") as HTMLElement
    expect(card.className).toMatch(/max-md:right-\[3\.75rem\]/)
    expect(card.className).toMatch(/max-md:w-\[min\(24rem,calc\(100%-4\.5rem\)\)\]/)
  })
})
