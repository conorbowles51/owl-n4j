import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { describe, expect, it, vi, beforeEach } from "vitest"
import { TooltipProvider } from "@/components/ui/tooltip"

const ov = vi.hoisted(() => ({ getOverview: vi.fn(), getOverviewCounts: vi.fn(), renamePhone: vi.fn(), setPhoneOwner: vi.fn() }))
vi.mock("./overview-api", async (orig) => ({ ...(await orig<object>()), ...ov }))
const api = vi.hoisted(() => ({ getProfile: vi.fn() }))
vi.mock("../api", async (orig) => ({ ...(await orig<object>()), ...api }))
vi.mock("../check/PhoneCheck", () => ({ PhoneCheckLine: () => <p>Synthetic check line</p>, CellebriteTable: () => <p>Synthetic Reader table</p> }))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: { user_role: "editor" } }) }))
vi.mock("@/features/cases/hooks/use-case-permissions", () => ({ useCasePermissions: () => ({ canEdit: true }) }))

import PhoneSummaryPage from "./PhoneSummaryPage"
import { readWords } from "./overview-api"
import { OVERVIEW } from "./overview-fixture"

function page(at = "/cases/case-1/phones/e1") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[at]}>
          <Routes><Route path="/cases/:id/phones/:extraction" element={<PhoneSummaryPage />} /></Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

describe("Opening a phone (lx-phoneopen)", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    ov.getOverview.mockResolvedValue(OVERVIEW)
    ov.getOverviewCounts.mockResolvedValue(OVERVIEW.counts)
  })

  it("opens on the overview: name, owner marked as Loupe's suggestion, device, counts; no full summary until asked", async () => {
    page()
    expect(await screen.findByRole("heading", { level: 1, name: "iPhone 5s (A1533) · June 2019 extraction" })).toBeTruthy()
    const whose = screen.getByRole("region", { name: "Whose phone" })
    expect(within(whose).getByText("Synthetic Owner · +1 202-555-0100")).toBeTruthy()
    expect(within(whose).getByText("Suggested by Loupe")).toBeTruthy()
    expect(within(whose).getByText("synthetic.owner@example.com", { exact: false })).toBeTruthy()
    const device = screen.getByRole("region", { name: "Device and extraction" })
    expect(within(device).getByText("Cellebrite Physical Analyzer 7.17.1.1")).toBeTruthy()
    expect(within(device).getByText("Advanced Logical")).toBeTruthy()
    const holds = screen.getByRole("region", { name: "What it holds" })
    expect((await within(holds).findByRole("link", { name: "Text messages (SMS): 344" })).getAttribute("href")).toBe("/cases/case-1/phones/e1/records/SMS?placement=top")
    expect(within(holds).getByRole("link", { name: "Pictures: 1,200" }).getAttribute("href")).toBe("/cases/case-1/phones/e1/records/media?category=Image")
    expect(api.getProfile).not.toHaveBeenCalled()
    expect(screen.queryByTestId("phone-full-summary")).toBeNull()
  })

  it("places lx-phonecheck's line at once and its Reader comparison one click away", async () => {
    page()
    expect(await screen.findByText("Synthetic check line")).toBeTruthy()
    expect(screen.queryByText("Synthetic Reader table")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Show the counts beside Reader's" }))
    expect(await screen.findByText("Synthetic Reader table")).toBeTruthy()
  })

  it("renames in one step, in place", async () => {
    ov.renamePhone.mockResolvedValue({ decision_id: "d1", label: "Zeno's iPhone", before: null })
    page()
    fireEvent.click(await screen.findByRole("button", { name: "Rename" }))
    const box = screen.getByLabelText("Phone name")
    fireEvent.change(box, { target: { value: "Zeno's iPhone" } })
    fireEvent.submit(box.closest("form")!)
    await waitFor(() => expect(ov.renamePhone).toHaveBeenCalledWith("case-1", "e1", "Zeno's iPhone"))
  })

  it("Enter on an unchanged name closes the box without saving", async () => {
    page()
    fireEvent.click(await screen.findByRole("button", { name: "Rename" }))
    fireEvent.submit(screen.getByLabelText("Phone name").closest("form")!)
    expect(await screen.findByRole("heading", { level: 1, name: "iPhone 5s (A1533) · June 2019 extraction" })).toBeTruthy()
    expect(screen.queryByLabelText("Phone name")).toBeNull()
    expect(ov.renamePhone).not.toHaveBeenCalled()
  })

  it("sets the owner by name with a reason; the number is optional", async () => {
    ov.setPhoneOwner.mockResolvedValue({ decision_id: "d2", owner_identity_keys: [], owner_name: "Ana Synthetic" })
    page()
    fireEvent.click(await screen.findByRole("button", { name: "Set the owner" }))
    const form = screen.getByRole("form", { name: "Set the owner" })
    fireEvent.change(within(form).getByLabelText("Owner's name"), { target: { value: "Ana Synthetic" } })
    expect((within(form).getByRole("button", { name: "Save owner" }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(within(form).getByLabelText("How you know, in your own words"), { target: { value: "synthetic reason" } })
    fireEvent.submit(form)
    await waitFor(() => expect(ov.setPhoneOwner).toHaveBeenCalledWith("case-1", "e1", { name: "Ana Synthetic", identityKey: undefined }, "synthetic reason"))
  })

  it("shows who set the owner, and keeps Loupe's suggestion visible beside it", async () => {
    ov.getOverview.mockResolvedValue({ ...OVERVIEW, owner: { ...OVERVIEW.owner, set_by_person: { name: "Ana Synthetic", number: null, by: "Synthetic Reviewer", at: "Monday, December 1, 2026", reason: "synthetic" } } })
    page()
    const whose = await screen.findByRole("region", { name: "Whose phone" })
    expect(within(whose).getByText("Set by Synthetic Reviewer on Monday, December 1, 2026")).toBeTruthy()
    expect(within(whose).queryByText("Suggested by Loupe")).toBeNull()
    expect(within(whose).getByText("Loupe suggested Synthetic Owner · +1 202-555-0100.")).toBeTruthy()
  })

  it("a link to a summary control opens the full summary too", async () => {
    api.getProfile.mockReturnValue(new Promise(() => {}))
    page("/cases/case-1/phones/e1#set-zone")
    await screen.findByTestId("phone-overview")
    await waitFor(() => expect(api.getProfile).toHaveBeenCalled())
  })

  it("fits a phone-width screen: label and value stack until there is room, and no block is wider than its column", async () => {
    page()
    await screen.findByRole("region", { name: "Whose phone" })
    for (const name of ["Whose phone", "Device and extraction"]) {
      const dl = screen.getByRole("region", { name }).querySelector("dl")!
      expect(dl.className).toContain("grid-cols-1")
      expect(dl.className).toContain("sm:grid-cols-[minmax(0,9rem)_minmax(0,1fr)]")
    }
    expect(screen.getByRole("region", { name: "Whose phone" }).parentElement!.className).toContain("[&>*]:min-w-0")
    for (const dd of screen.getByRole("region", { name: "Whose phone" }).querySelectorAll("dd")) expect(dd.className).not.toContain("break-all")
  })

  it("points to Set up only when times wait for a zone", async () => {
    ov.getOverview.mockResolvedValue({ ...OVERVIEW, times_without_zone: 4069 })
    page()
    const line = await screen.findByTestId("phone-zone-wait")
    expect(line.textContent).toContain("4,069 times on this phone were written with no time zone")
    expect(within(line).getByRole("link", { name: "Choose it on Set up" }).getAttribute("href")).toBe("/cases/case-1/phones/set-up?phone=e1")
  })

  it("says nothing about zones when every time has one", async () => {
    ov.getOverview.mockResolvedValue({ ...OVERVIEW, times_without_zone: 0 })
    page()
    await screen.findByRole("region", { name: "Whose phone" })
    expect(screen.queryByTestId("phone-zone-wait")).toBeNull()
  })

  it("shows the name, owner and device at once while a large phone is still being counted", async () => {
    ov.getOverviewCounts.mockReturnValue(new Promise(() => {}))
    page()
    expect(await screen.findByRole("heading", { level: 1, name: "iPhone 5s (A1533) · June 2019 extraction" })).toBeTruthy()
    expect(within(screen.getByRole("region", { name: "Whose phone" })).getByText("Suggested by Loupe")).toBeTruthy()
    expect(within(screen.getByRole("region", { name: "What it holds" })).getByRole("status").textContent).toMatch(/^Counting what this phone holds/)
  })

  it("says plainly how whole the reading is", () => {
    expect(readWords({ state: "partial", reconciliation: null, reading_progress: null })).toMatch(/^Only part of this report could be read/)
    expect(readWords({ state: "ingested", reconciliation: "exact", reading_progress: null })).toBe("Read in full, and every part matches the report's own counts.")
    expect(readWords({ state: "reading", reconciliation: null, reading_progress: 0.42 })).toBe("Still being read: 42% done. Counts will grow.")
  })

  it("lists clues that point to a person first and folds the apps' own entries behind one line (lx-walkfix C)", async () => {
    ov.getOverview.mockResolvedValue({
      ...OVERVIEW,
      clues: { ...OVERVIEW.clues, accounts: [...OVERVIEW.clues.accounts, { what: "Instagram account", value: "synthetic_handle", where: "An account set up on the phone" }],
        accounts_total: 2, app_entries: ["FlurryAPIKey", "secretKey"], app_entries_total: 2 },
    })
    page()
    expect(await screen.findByText("synthetic_handle")).toBeInTheDocument()
    const fold = screen.getByTestId("clues-app-entries")
    expect(fold).not.toHaveAttribute("open")
    expect(within(fold).getByText(/^2 entries the phone's apps saved for themselves/)).toBeInTheDocument()
    expect(screen.getByText("FlurryAPIKey · secretKey")).not.toBeVisible()
  })
})
