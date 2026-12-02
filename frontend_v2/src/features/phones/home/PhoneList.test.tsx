import { fireEvent, render, screen } from "@testing-library/react"
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom"
import { describe, expect, it } from "vitest"
import { TooltipProvider } from "@/components/ui/tooltip"
import type { PhoneSummary } from "../schemas"
import { PhoneList } from "./PhoneList"
import { ownerWords, readShort } from "./phone-list-words"

const owner = (name: string | null, basis: string | null) => ({ identity_key: "phone:+12025550100", name, name_basis: "name_in_record" as const, identifier: null, is_owner: true, owner_basis: basis, case_names: [] })
const phone = (id: string, label: string, over: Partial<PhoneSummary> = {}): PhoneSummary => ({
  extraction_id: id, label, owner: owner("Synthetic Owner", "extracted"),
  device: { manufacturer: "Apple", model: "iPhone 5s", os: "iOS" }, state: "ingested", standing: "active", ingest_progress: null,
  device_zone: null, device_zone_basis: null, report_version: null, form: null, report_filename: null, ingested_at: null,
  counts: { messages: 14, calls: 93, emails: 0, locations: 5, files: 30, timeline_entries: 0, texts_apart: 350 }, reconciliation: "exact",
  ...over,
} as PhoneSummary)

function Where() { const l = useLocation(); return <p data-testid="at">{l.pathname}{l.search}</p> }

describe("The phones list (lx-phoneopen D)", () => {
  it("one card per phone: name, owner marked by who said so, device, counts with texts, completeness", () => {
    render(<TooltipProvider><MemoryRouter><PhoneList caseId="c1" caseName="Synthetic" phones={[
      phone("a", "iPhone 5s · June 2019 extraction"),
      phone("b", "Galaxy S5 · April 2018 extraction", { owner: owner("Ana Synthetic", "manual"), state: "partial" }),
    ]} /></MemoryRouter></TooltipProvider>)
    const cards = screen.getAllByRole("listitem")
    expect(cards).toHaveLength(2)
    expect(cards[0].textContent).toContain("Suggested by Loupe")
    expect(cards[0].textContent).toContain("14 messages + 350 texts · 93 calls")
    expect(cards[0].textContent).toContain("Read in full, counts match the report")
    expect(cards[1].textContent).toContain("Set by a person")
    expect(cards[1].textContent).toContain("Only part of the report was read")
    expect(screen.getByRole("link", { name: "Open iPhone 5s · June 2019 extraction" }).getAttribute("href")).toBe("/cases/c1/phones/a")
  })

  it("several phones together are one choice away", () => {
    render(<TooltipProvider><MemoryRouter initialEntries={["/cases/c1/phones"]}><Routes><Route path="*" element={<><PhoneList caseId="c1" caseName="S" phones={[phone("a", "A"), phone("b", "B"), phone("c", "C")]} /><Where /></>} /></Routes></MemoryRouter></TooltipProvider>)
    fireEvent.click(screen.getByLabelText("Tick A to open with other phones"))
    fireEvent.click(screen.getByLabelText("Tick C to open with other phones"))
    fireEvent.click(screen.getByRole("button", { name: "Open the 2 ticked phones together" }))
    expect(screen.getByTestId("at").textContent).toBe("/cases/c1/phones?all=1&phones=a,c")
  })

  it("words", () => {
    expect(ownerWords({ owner: owner(null, null) })).toEqual({ name: null, mark: "No owner yet" })
    expect(readShort({ state: "ingested", reconciliation: null, ingest_progress: null })).toBe("Read in full, counts not compared yet")
  })
})
