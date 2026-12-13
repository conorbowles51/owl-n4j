import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"
import PhoneAppsPage from "./PhoneAppsPage"
import { partsWords, rowWords, type ActivityRow } from "./apps-api"

const mocks = vi.hoisted(() => ({ list: vi.fn(), counts: vi.fn(), reveal: vi.fn() }))
vi.mock("./apps-api", async (orig) => ({
  ...(await orig<typeof import("./apps-api")>()),
  getActivity: mocks.list,
  getActivityCounts: mocks.counts,
  activityCountsQuery: (c: string, p: string) => ({ queryKey: ["counts", c, p], queryFn: () => mocks.counts(c, p) }),
}))
vi.mock("../api", () => ({ revealValue: mocks.reveal, failureText: (_e: unknown, w: string) => w }))
vi.mock("../common/PhonePageHeader", () => ({ PhonePageHeader: ({ page }: { page: string }) => <h1>{page}</h1> }))
vi.mock("../components/RecordPanel", () => ({ PhoneRecordPanel: ({ recordUid }: { recordUid: string | null }) => (recordUid ? <p>panel for {recordUid}</p> : null) }))
vi.mock("@/features/map/components/PlacesMap", () => ({ PlacesMap: ({ layers }: { layers: { pins: { features: unknown[] } } }) => <p>map with {layers.pins.features.length} pins</p> }))

const T = (row: string) => ({ instant: "2024-03-08T09:00:00Z", row, full: `Fri, Mar 8, 2024, ${row} UTC`, time_field: "StartTime" })
const base: ActivityRow = {
  record_uid: "r0", model_type: "AppsUsageLog", part: "app", deleted: false, copy: false, time: T("9:00:00 AM"), end: T("9:04:00 AM"),
  duration: "4 min", app: "Example Chat", app_id: "com.example.chat", app_from: "installed_apps", what: "Opened", state: null,
  account: null, source: "Biome", positions: [], corrected: {},
}
const page = (list: string, rows: ActivityRow[], over: Record<string, unknown> = {}) => ({
  list, label: list, extraction_id: "x1", zone: "UTC", total: rows.length, parts: [{ key: "app", label: "App opened or closed", count: rows.length }],
  rows, next_cursor: null, ...over,
})

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}
function Leave() {
  const navigate = useNavigate()
  return <button type="button" onClick={() => navigate("/cases/c1/phones/x1/apps/accounts")}>Go to accounts</button>
}

function show(path: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/cases/:id/phones/:extraction/apps/:list" element={<><PhoneAppsPage /><Where /><Leave /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  mocks.list.mockReset()
  mocks.reveal.mockReset()
  mocks.counts.mockReset().mockResolvedValue({ extraction_id: "x1", counts: { app_use: 3, navigation: 2, accounts: 1, passwords: 1 }, lists: [] })
})

describe("PhoneAppsPage", () => {
  it("lists app use in time order with the app, what happened and its source, and opens the record", async () => {
    mocks.list.mockResolvedValue(page("app_use", [base, { ...base, record_uid: "r1", part: "screen", model_type: "DeviceEvent", what: "Display on", app: null, end: null, duration: null }]))
    show("/cases/c1/phones/x1/apps/app-use")
    expect(await screen.findByText("Example Chat")).toBeInTheDocument()
    expect(screen.getByText("(name from installed apps)")).toBeInTheDocument()
    expect(screen.getByText("Opened, 4 min, until 9:04:00 AM")).toBeInTheDocument()
    expect(screen.getByText("Display on, from Biome")).toBeInTheDocument()
    expect(await screen.findByRole("link", { name: /Navigation\s*2/ })).toHaveAttribute("href", "/cases/c1/phones/x1/apps/navigation")
    fireEvent.click(screen.getByText("Example Chat"))
    expect(screen.getByText("panel for r0")).toBeInTheDocument()
  })

  it("closes the open record when another list is chosen, so it never covers that list", async () => {
    mocks.list.mockResolvedValue(page("app_use", [base]))
    show("/cases/c1/phones/x1/apps/app-use")
    fireEvent.click(await screen.findByText("Example Chat"))
    expect(screen.getByText("panel for r0")).toBeInTheDocument()
    mocks.list.mockResolvedValue(page("accounts", []))
    fireEvent.click(screen.getByText("Go to accounts"))
    await screen.findByText("The report holds no accounts or saved logins for this phone.")
    expect(screen.queryByText("panel for r0")).toBeNull()
  })

  it("asks for the chosen period and can leave screen events out", async () => {
    mocks.list.mockResolvedValue(page("app_use", [base]))
    show("/cases/c1/phones/x1/apps/app-use?from=2024-03-08T08:00&to=2024-03-08T10:00")
    await screen.findByText("Example Chat")
    expect(mocks.list).toHaveBeenLastCalledWith("c1", "x1", "app_use", { from: "2024-03-08T08:00", to: "2024-03-08T10:00", screen: true }, null)
    fireEvent.click(screen.getByLabelText("Screen, lock and power"))
    await waitFor(() => expect(mocks.list).toHaveBeenLastCalledWith("c1", "x1", "app_use", expect.objectContaining({ screen: false }), null))
    expect(screen.getByTestId("where").textContent).toContain("screen=off")
  })

  it("puts navigation records with a position on a map, numbered as the list", async () => {
    const trip = { ...base, record_uid: "t1", part: "trip", model_type: "Journey", what: "Synthetic trip", app: "Apple Maps",
      positions: [{ lat: 38.9, lon: -77.03, radius_m: null, role: "from" }, { lat: 38.95, lon: -77.1, radius_m: null, role: "to" }],
      legs: [{ role: "from" as const, record_uid: "l1", words: "Synthetic start", lat: 38.9, lon: -77.03 }, { role: "to" as const, record_uid: "l2", words: "Synthetic end", lat: 38.95, lon: -77.1 }] }
    const search = { ...base, record_uid: "s1", part: "search", model_type: "SearchedItem", what: "synthetic diner", app: "Waze", positions: [] }
    mocks.list.mockResolvedValue(page("navigation", [search, trip]))
    show("/cases/c1/phones/x1/apps/navigation")
    expect(await screen.findByText("map with 1 pins")).toBeInTheDocument()
    expect(screen.getByText("From Synthetic start · To Synthetic end")).toBeInTheDocument()
    expect(screen.getByText("Searched for in a maps app, in Waze, 4 min")).toBeInTheDocument()
  })

  it("groups accounts by app and searches them", async () => {
    mocks.list.mockResolvedValue(page("accounts", [{ ...base, record_uid: "a1", part: "account", model_type: "UserAccount", app: "Example Chat", account: "synthetic.user", what: "Account set up on the phone", also: ["uid-555"], time: null }], { not_listed: "User names saved inside contacts belong to those contacts." }))
    show("/cases/c1/phones/x1/apps/accounts")
    expect(await screen.findByRole("region", { name: "Example Chat" })).toBeInTheDocument()
    expect(screen.getByText("Account set up on the phone · also uid-555")).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText("Search apps, accounts and user names"), { target: { value: "uid" } })
    await waitFor(() => expect(mocks.list).toHaveBeenLastCalledWith("c1", "x1", "accounts", { q: "uid" }, null))
  })

  it("keeps a saved password hidden until Show, records who showed it, hides it again and on leaving", async () => {
    const secret = { ...base, record_uid: "p1", part: "secret", model_type: "Password", app: "example.com", account: "synthetic@example.com", what: "Password", secrets: [{ field: "Data", index: 0, masked: "••••" }] }
    mocks.list.mockResolvedValue(page("passwords", [secret], { shown: [], hidden_words: "Each value is hidden until you press Show." }))
    mocks.reveal.mockResolvedValue({ value: "synthetic-secret", logged: true })
    show("/cases/c1/phones/x1/apps/passwords")
    expect(await screen.findByLabelText("Hidden saved value")).toHaveTextContent("••••")
    expect(screen.queryByText("synthetic-secret")).toBeNull()
    expect(screen.getByText("No one has shown a saved value of this phone yet.")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Show the saved value of synthetic@example.com" }))
    expect(await screen.findByText("synthetic-secret")).toBeInTheDocument()
    expect(mocks.reveal).toHaveBeenCalledWith("c1", "p1", "Data", 0)
    fireEvent.click(screen.getByRole("button", { name: "Hide" }))
    expect(screen.queryByText("synthetic-secret")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Show the saved value of synthetic@example.com" }))
    expect(await screen.findByText("synthetic-secret")).toBeInTheDocument()
    mocks.list.mockResolvedValue(page("accounts", []))
    fireEvent.click(screen.getByText("Go to accounts"))
    await screen.findByText("The report holds no accounts or saved logins for this phone.")
    expect(screen.queryByText("synthetic-secret")).toBeNull()
  })
})

describe("words", () => {
  it("say a row and a count plainly", () => {
    expect(rowWords({ ...base, state: "Main window" })).toBe("Opened, 4 min, Main window")
    expect(partsWords({ total: 3, parts: [{ key: "app", label: "App opened or closed", count: 2 }, { key: "screen", label: "Screen, lock and power", count: 1 }] }))
      .toBe("3 records: 2 app opened or closed, 1 screen, lock and power")
  })
})
