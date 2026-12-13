import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { formatDate, formatDateSpan, formatDayLong, formatWhen, parseDayWords, parseReportStamp } from "@/lib/evidence-time"
import { dayWords } from "../summary/page-words"
import { extractedWords } from "../summary/extracted-words"
import { ParticipantLabel } from "../components/ParticipantLabel"
import { labelText, labelTextOnScreen } from "../lib/labels"
import { swapPhoneInPath } from "./header-path"
import { phoneTagText, switcherText, tagPhone } from "./phone-tag"
import { PhonePageHeader } from "./PhonePageHeader"
import { PhoneTag } from "./PhoneTag"
import { readByLoupeWords } from "./read-by-loupe"
import { ReadByLoupe } from "./ReadByLoupe"
import { READ_STATUS_WORDS, readStatusOf, readingProgressWords } from "./read-status"
import { StatusPill } from "./StatusPill"
import { timesInChoices } from "./times-in-words"

const api = vi.hoisted(() => ({ putOwnZone: vi.fn(), putSettings: vi.fn(), role: "viewer" }))
vi.mock("../api", async (orig) => ({ ...(await orig<typeof import("../api")>()), putOwnZone: api.putOwnZone, putSettings: api.putSettings }))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: { user_role: api.role } }) }))

const owner = (name: string | null, set = true) => ({ identity_key: null, name, name_basis: name ? (set ? "set_by_person" : "name_in_record") : "none", identifier: null, is_owner: true, owner_basis: name ? (set ? "manual" : "extracted") : null, case_names: [] }) as never
const phone = (id: string, n: number, name: string | null, extra: Record<string, unknown> = {}) => ({
  extraction_id: id, label: `iPhone (Phone PH${n}) · May 2024 extraction`, tag: `PH${n}`, tag_number: n, person_label: null,
  owner: owner(name), standing: "active", device: { manufacturer: "Apple", model: "iPhone 13", os: "iOS" }, ...extra,
})

describe("phone tag (pd-found A)", () => {
  it("names a phone by tag and owner, else a person's name for it, else says the owner is not known", () => {
    expect(phoneTagText("PH1", "Priya Halloran")).toBe("PH1 · Priya Halloran")
    expect(phoneTagText("PH3", null)).toBe("PH3 · owner not known")
    expect(tagPhone({ ...phone("a", 2, null), person_label: "Work phone" }).shortName).toBe("PH2 · Work phone")
    expect(tagPhone(phone("a", 4, null)).shortName).toBe("PH4 · owner not known")
  })
  it("never shows an owner no one has confirmed as fact: it carries a question mark and says why", () => {
    const suggested = tagPhone({ ...phone("a", 1, null), owner: owner("Priya Halloran", false) })
    expect(suggested.shortName).toBe("PH1 · Priya Halloran?")
    expect(switcherText(suggested)).toBe("PH1 · Priya Halloran? (iPhone 13)")
    render(<PhoneTag phone={suggested} />)
    expect(screen.getByText("Priya Halloran?")).toHaveAttribute("title", expect.stringMatching(/No one has confirmed/))
  })
  it("keeps the server's number, so a phone's tag does not move with the list order", () => {
    expect(tagPhone(phone("a", 7, "Nell Ashby"), 0).tag).toBe("PH7")
    expect(tagPhone({ ...phone("a", 7, "Nell Ashby"), tag: undefined, tag_number: undefined }, 2).tag).toBe("PH3")
  })
  it("writes the switcher as the design does", () => {
    expect(switcherText(tagPhone(phone("a", 1, "Priya Halloran")))).toBe("PH1 · Priya Halloran’s iPhone 13")
    expect(switcherText(tagPhone(phone("a", 1, "James")))).toBe("PH1 · James’ iPhone 13")
    expect(switcherText(tagPhone(phone("a", 4, null)))).toBe("PH4 · iPhone 13, owner not known")
    // never two tags in one name: a model named after a tag is left out
    const named = { ...phone("a", 2, "Marisol Teague"), device: { manufacturer: "Synthetic", model: "Phone PH3", os: "Android" } }
    expect(switcherText(tagPhone(named))).toBe("PH2 · Marisol Teague")
  })
  it("shows the tag in words beside its colour, with the full label on hover", () => {
    render(<PhoneTag phone={tagPhone(phone("a", 1, "Priya Halloran"))} />)
    const tag = screen.getByText("PH1").closest("[data-phone-tag]")!
    expect(tag).toHaveAttribute("title", "iPhone (Phone PH1) · May 2024 extraction")
    expect(tag.textContent).toBe("PH1Priya Halloran")
  })
})

describe("rows name the owner's phone by its tag (UXP-17)", () => {
  const ownerLabel = {
    identity_key: "phone:+17175550211", name: "Priya Halloran", name_basis: "name_in_record", is_owner: true, owner_basis: "extracted",
    identifier: { kind: "phone", display: "+1 717-555-0211" }, phone_label: "iPhone (Phone PH1) · May 2024 extraction", phone_tag: "PH1", case_names: [],
  } as never
  it("says 'Owner of PH1' on screen and keeps the full label for copy, export and the hover", () => {
    expect(labelTextOnScreen(ownerLabel)).toBe("Owner of PH1: Priya Halloran (+1 717-555-0211)")
    expect(labelText(ownerLabel)).toBe("Owner of iPhone (Phone PH1) · May 2024 extraction: Priya Halloran (+1 717-555-0211)")
    render(<ParticipantLabel label={ownerLabel} />)
    const row = screen.getByText("Owner of PH1: Priya Halloran (+1 717-555-0211)")
    expect(row.getAttribute("title")).toMatch(/^Owner of iPhone \(Phone PH1\) · May 2024 extraction/)
  })
})

describe("Read by Loupe (pd-found B)", () => {
  it("has one set of words, the same for exports", () => {
    expect(readByLoupeWords({ state: "not_checked" })).toBe("Read by Loupe · not checked")
    expect(readByLoupeWords({ state: "not_confirmed" })).toBe("Read by Loupe · not confirmed")
    expect(readByLoupeWords({ state: "confirmed", by: "Neil Byrne" })).toBe("Read by Loupe · confirmed by Neil Byrne")
  })
  it("explains itself on a tap, and never wears a verdict colour", () => {
    render(<ReadByLoupe reading={{ state: "not_checked" }} />)
    const mark = screen.getByRole("button", { name: /Read by Loupe · not checked/ })
    expect(mark.className).not.toMatch(/success|error|destructive|green|red/)
    expect(screen.queryByRole("note")).toBeNull()
    fireEvent.click(mark)
    expect(screen.getByRole("note").textContent).toMatch(/model read this.*No one has checked it yet/)
  })
})

describe("status pills (pd-found C)", () => {
  it("maps a phone's reading to one set of words, and says 'Read in full' only when the counts agree", () => {
    expect(readStatusOf({ state: "ingested", standing: "active", reconciliation: "exact" })).toBe("full")
    expect(readStatusOf({ state: "ingested", standing: "active", reconciliation: null })).toBe("unchecked")
    expect(readStatusOf({ state: "partial", standing: "active", reconciliation: "exact" })).toBe("partly")
    expect(readStatusOf({ state: "failed", standing: "active", capture_state: "reconciliation_failed" })).toBe("partly")
    expect(readStatusOf({ state: "interpreting", standing: "active" })).toBe("reading")
    expect(readStatusOf({ state: "failed", standing: "active", capture_state: "failed" })).toBe("not_read")
    expect(readStatusOf({ state: "ingested", standing: "active", reconciliation: "exact" }, { copy: true })).toBe("copy")
    expect(Object.values(READ_STATUS_WORDS).slice(0, 5)).toEqual(["Read in full", "Partly read", "Reading", "Copy", "Not read yet"])
  })
  it("writes reading progress in words", () => {
    expect(readingProgressWords({ done: 356, total: 869, unit: "MB", left: "about 6 minutes left" })).toBe("Reading: 356 of 869 MB, about 6 minutes left")
    expect(readingProgressWords({})).toBe("Reading")
    render(<StatusPill status="reading" progress={{ done: 356, total: 869, unit: "MB" }} />)
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "40")
  })
})

describe("times (pd-found D)", () => {
  it("writes one reading form, en-US as the server writes days (03 D-6): weekday, month, day, year, no seconds", () => {
    expect(formatWhen("2024-01-12T14:31:09Z", "America/New_York")).toBe("Fri, Jan 12, 2024, 9:31 AM")
    expect(formatWhen("2024-01-12T14:31:09Z", "UTC")).toBe("Fri, Jan 12, 2024, 2:31 PM")
    expect(formatWhen(null, "UTC")).toBe("No time recorded")
    expect(formatDayLong("2024-01-05")).toBe("Friday, January 5, 2024")
    expect(formatDate("2024-01-13T03:00:00Z", "America/New_York")).toBe("Jan 12, 2024")
    expect(formatDateSpan("2024-01-03", "2024-05-14")).toBe("Jan 3 to May 14, 2024")
    expect(formatDateSpan("2023-12-03", "2024-05-31")).toBe("Dec 3, 2023 to May 31, 2024")
    expect(formatDateSpan("2024-05-14", "2024-05-14")).toBe("May 14, 2024")
  })
  it("reads the server's day words with one function, and a screen writes them in the same form as its own dates", () => {
    // services/phone/time_display.format_day_header writes "Tuesday, March 14, 2023"
    expect(parseDayWords("Tuesday, March 14, 2023")).toBe("2023-03-14")
    expect(parseDayWords("2026-12-01T09:30:00Z")).toBe("2026-12-01")
    expect(parseDayWords("2026-12-01")).toBe("2026-12-01")
    expect(parseDayWords("Smarch 14, 2023")).toBeNull()
    expect(parseDayWords("not a day")).toBeNull()
    expect(parseDayWords(null)).toBeNull()
    expect(dayWords("Tuesday, March 14, 2023")).toBe(formatDate("2023-03-14"))
    expect(dayWords("Tuesday, March 14, 2023")).toBe("Mar 14, 2023")
    expect(dayWords("when the report was read")).toBe("when the report was read")
    expect(formatDayLong("2023-03-14")).toBe("Tuesday, March 14, 2023")
  })
  it("reads a report's raw stamp instead of printing it (UXP-27), and never guesses the order of day and month", () => {
    expect(parseReportStamp("05/20/2024 09:30:00 AM +00:00")).toBe("2024-05-20T09:30:00+00:00")
    expect(parseReportStamp("20/05/2024 21:30:00 +01:00")).toBe("2024-05-20T21:30:00+01:00")
    expect(parseReportStamp("2024-05-20 09:30:00 -0400")).toBe("2024-05-20T09:30:00-04:00")
    expect(parseReportStamp("05/06/2024 09:30:00 AM +00:00")).toBeNull()
    expect(parseReportStamp("05/20/2024 09:30:00 AM")).toBeNull()
    expect(extractedWords("05/20/2024 09:30:00 AM +00:00", "America/New_York")).toBe("Mon, May 20, 2024, 5:30 AM")
    expect(extractedWords("05/06/2024 09:30:00 AM +00:00", "UTC")).toBe("05/06/2024 09:30:00 AM +00:00")
  })
  it("offers the case's zone and other zones 'just for me'", () => {
    const c = timesInChoices("America/New_York", "case_setting", null)
    expect(c.caseWords).toBe("Eastern Time (the case’s)")
    expect(c.value).toBe("case")
    expect(c.mine.map((m) => m.label)).toContain("Pacific Time (just for me)")
    expect(c.mine.map((m) => m.label)).not.toContain("Eastern Time (just for me)")
    expect(timesInChoices("UTC", "utc_default", "America/Los_Angeles").value).toBe("me:America/Los_Angeles")
    // the call notes: "not confirmed" beside a zone was confusing; the words say where the zone came from instead
    expect(timesInChoices("UTC", "utc_default", null).caseWords).toBe("UTC (no case zone set yet)")
    expect(timesInChoices("America/New_York", "proposed_from_reports", null).caseWords).toBe("Eastern Time (from the phones’ reports)")
    for (const b of ["case_setting", "proposed_from_reports", "utc_default"]) expect(timesInChoices("UTC", b, null).caseWords).not.toMatch(/confirm/i)
  })
})

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>
}

function header(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(["phones", "c1"], { phones: [phone("p1", 1, "Priya Halloran"), phone("p2", 2, null)] })
  qc.setQueryData(["phone-settings", "c1"], {
    case_id: "c1", time_zone: "America/New_York", updated_at: null, updated_by: null, own_zone: null,
    effective: { name: "America/New_York", basis: "case_setting", note: null },
    case_effective: { name: "America/New_York", basis: "case_setting", note: null },
  })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/cases/:id/phones/:extraction/*" element={<><PhonePageHeader caseId="c1" extraction={path.split("/")[4]} page="Conversations" /><Where /></>} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("phone page header (pd-found E)", () => {
  beforeEach(() => {
    api.putOwnZone.mockReset().mockResolvedValue({})
    api.putSettings.mockReset().mockResolvedValue({})
    api.role = "viewer"
  })
  it("swaps the phone in place and keeps the rest of the path", () => {
    expect(swapPhoneInPath("/cases/c1/phones/p1/records/conversations", "p1", "p2")).toBe("/cases/c1/phones/p2/records/conversations")
  })
  it("is one line: the path with the phone switcher folded in, then Times in", async () => {
    header("/cases/c1/phones/p1/records/conversations")
    const bar = screen.getByTestId("phone-page-header")
    const where = within(bar).getByRole("navigation", { name: "Where you are" })
    expect(within(where).getByRole("link", { name: "Phones" })).toHaveAttribute("href", "/cases/c1/phones")
    const sw = within(where).getByRole("combobox", { name: "Phone" }) as HTMLSelectElement
    expect([...sw.options].map((o) => o.textContent)).toEqual(["PH1 · Priya Halloran’s iPhone 13", "PH2 · iPhone 13, owner not known", "Several phones together…"])
    expect(within(where).getByText("Conversations")).toHaveAttribute("aria-current", "page")
    fireEvent.change(sw, { target: { value: "p2" } })
    expect(screen.getByTestId("where").textContent).toBe("/cases/c1/phones/p2/records/conversations")
  })
  it("reaches Search every phone from every phone page (pd-search, UXP-18)", () => {
    header("/cases/c1/phones/p1/records/conversations")
    const bar = screen.getByTestId("phone-page-header")
    expect(within(bar).getByRole("link", { name: "Search every phone" })).toHaveAttribute("href", "/cases/c1/phones/search")
  })
  it("lets a viewer read the case in their own zone (UXP-12), without changing the case's", async () => {
    header("/cases/c1/phones/p1/records/conversations")
    const zone = (await screen.findByRole("combobox", { name: "Times in" })) as HTMLSelectElement
    expect(zone).not.toBeDisabled()
    expect(within(zone).queryByRole("group", { name: "For everyone in the case" })).toBeNull()
    fireEvent.change(zone, { target: { value: "me:America/Los_Angeles" } })
    await waitFor(() => expect(api.putOwnZone).toHaveBeenCalledWith("c1", "America/Los_Angeles"))
    expect(api.putSettings).not.toHaveBeenCalled()
  })
  it("lets someone who can edit the case change the case's zone, after asking", async () => {
    api.role = "owner"
    const ok = vi.spyOn(window, "confirm").mockReturnValue(true)
    header("/cases/c1/phones/p1")
    const zone = (await screen.findByRole("combobox", { name: "Times in" })) as HTMLSelectElement
    fireEvent.change(zone, { target: { value: "all:America/Chicago" } })
    await waitFor(() => expect(api.putSettings).toHaveBeenCalledWith("c1", "America/Chicago"))
    expect(ok).toHaveBeenCalled()
    ok.mockRestore()
  })
})
