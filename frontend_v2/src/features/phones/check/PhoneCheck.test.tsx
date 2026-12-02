import { render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { describe, expect, it, vi } from "vitest"

/** A phone's counts beside the report's under Reader's category names (backend tests/test_phone_cellebrite_check.py). Invented data only. */
const fetchAPI = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", () => ({ fetchAPI }))

import { CellebriteTable, PhoneCheckLine, type PhoneCheck } from "./PhoneCheck"

const base = "/cases/c1/phones/p1"
const CHECK: PhoneCheck = {
  case_id: "c1", extraction_id: "p1", whole: true, stopped_at_line: null, records_report: 1250, records_kept: 1250, differences: 0,
  line: "Every record (1,250) and every file (40) the report holds is in Loupe, type by type, but not all are in Conversations yet: 344 of 344 SMS. Each row below says why.",
  rows: [
    { model_type: "Call", reader_name: "Call log", section: "Personal information", name_from: "Reader 7.45 user guide, page 26", report: 93, kept: 93, deleted: 2, shown: 93, reason: "Same count. Each one is in Conversations.", link: `${base}/records/Call`, same: true },
    { model_type: "SMS", reader_name: "SMS", section: "Messaging items", name_from: "Reader 7.45 user guide, page 26", report: 344, kept: 344, deleted: 0, shown: 0, reason: "Same count. Each one is kept and opens from the link, but none is in Conversations yet.", link: `${base}/records/SMS`, same: true },
    { model_type: "Autofill", reader_name: "Autofill", section: "Other record types", name_from: "Cellebrite's record type name; the guide does not list it", report: 813, kept: 813, deleted: 0, shown: null, reason: "Same count. Each one opens from the link.", link: `${base}/records/Autofill`, same: true },
  ],
  files: { report: 40, kept: 40, same: true, link: `${base}/records/media`, rows: [
    { category: "Image", reader_name: "Images", name_from: "Reader 7.45 user guide, page 26", kept: 30, held: 28, link: `${base}/records/media` },
  ] },
}

function show(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><MemoryRouter>{ui}</MemoryRouter></QueryClientProvider>)
}

describe("the check against Cellebrite Reader", () => {
  it("the line says in one sentence whether the reading is complete", async () => {
    fetchAPI.mockResolvedValue(CHECK)
    show(<PhoneCheckLine caseId="c1" extraction="p1" />)
    expect(await screen.findByTestId("phone-check-line")).toHaveTextContent("but not all are in Conversations yet: 344 of 344 SMS")
    expect(fetchAPI).toHaveBeenCalledWith("/api/phone-extractions/p1/cellebrite-check", { read: true })
  })

  it("each Reader category has the report's count, Loupe's, a reason and a link that opens its records", async () => {
    fetchAPI.mockResolvedValue(CHECK)
    show(<CellebriteTable caseId="c1" extraction="p1" />)
    const sms = await screen.findByTestId("check-row-SMS")
    expect(within(sms).getAllByRole("cell").map((c) => c.textContent)).toEqual(["344", "344", "0", "0", CHECK.rows[1].reason, "Open 344"])
    expect(within(sms).getByRole("link", { name: "Open 344" })).toHaveAttribute("href", "/cases/c1/phones/p1/records/SMS")
    expect(within(screen.getByTestId("check-row-Autofill")).getByText("Not a conversation")).toBeInTheDocument()
    expect(screen.getByRole("rowheader", { name: "Call log" })).toBeInTheDocument()
    expect(within(screen.getByTestId("check-row-files")).getByRole("link", { name: "Open Media" })).toHaveAttribute("href", "/cases/c1/phones/p1/records/media")
    expect(screen.getByText("28 of 30 are held and open; the production does not include the other 2.")).toBeInTheDocument()
  })

  it("a report read part way says the numbers cover only the part read", async () => {
    fetchAPI.mockResolvedValue({ ...CHECK, whole: false })
    show(<CellebriteTable caseId="c1" extraction="p1" />)
    expect(await screen.findByText(/This report was read only part way, so these numbers cover only the part read/)).toBeInTheDocument()
  })
})
