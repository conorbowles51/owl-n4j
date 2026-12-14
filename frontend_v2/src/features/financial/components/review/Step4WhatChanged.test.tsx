import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { WhatChanged } from "./Step4WhatChanged"
import { beforeAfterResponse, money, dayWords, type BeforeAfter } from "../../lib/before-after"

vi.mock("../LedgerSourceDialog", () => ({
  LedgerSourceDialog: ({ transactionId }: { transactionId: string }) => <div>statement page for {transactionId}</div>,
}))

const fig = (ids: string[], total: string, notCounted = 0) => ({
  count: ids.length, total_minor: total, currency: "USD", currencies: ["USD"], not_counted: notCounted, ids,
})
const line = (id: string, date: string, description: string, amount: string, direction: "credit" | "debit" = "debit") => ({
  id, date, description, amount_minor: amount, direction, currency: "USD", account_id: "a1",
  account_label: "Edith Varga · 0451", proof_class: "p2",
})
const anchor = { key: "event:1", kind: "event" as const, date: "2025-06-01", label: "moved into care", source: { file: "admission-letter.pdf", page: 1 }, used: true }
const undocumented = { key: "start:2", kind: "start" as const, date: "2025-03-14", label: "Power of attorney signed", not_in_production: true, used: false, why_not_used: "Not used: no document is cited for this date." }
const pattern = (ids: string[], total: string) => ({ count: ids.length, per_month: 2, places: [{ place: "RIVERBEND MAIN ST", count: ids.length }],
  range: { smallest_minor: "6000", largest_minor: "8000" }, figure: fig(ids, total) })
const lines = {
  c1: line("c1", "2025-07-08", "ATM WITHDRAWAL TALLOWMERE FCU HADLEY 07", "40000"),
  c2: line("c2", "2025-08-08", "ATM WITHDRAWAL TALLOWMERE FCU HADLEY 12", "30000"),
  b1: line("b1", "2025-01-06", "ATM WITHDRAWAL RIVERBEND MAIN ST", "8000"),
  d1: line("d1", "2025-08-04", "CASH DEPOSIT HADLEY BRANCH", "60000", "credit"),
}
const data: BeforeAfter = beforeAfterResponse.parse({
  case_id: "case", matter_id: "m", matter_title: "Matter 1",
  people: { owner: ["Edith"], trusted: ["Dale"] },
  anchors: [undocumented, anchor],
  accounts: [{ account_id: "a1", account_label: "Edith Varga · 0451", kind: "owner", payments: 4 }],
  comparisons: [{ anchor, accounts: [{
    account_id: "a1", account_label: "Edith Varga · 0451", kind: "owner",
    window: { before_from: "2025-01-06", before_to: "2025-05-20", after_from: "2025-06-02", after_to: "2025-12-20" },
    cash: { before: pattern(["b1"], "8000"), after: { ...pattern(["c1", "c2"], "70000"), places: [{ place: "TALLOWMERE FCU HADLEY", count: 2 }] }, lead: "lead-cash" },
    new_payees: [], larger: [], new_kinds: [], own_moves: { figure: fig(["c2"], "30000"), words: "Moved between the owner's own accounts: shown, not counted as a use." },
    largest_uses: [],
  }] }],
  cash_months: [{ account_id: "a1", account_label: "Edith Varga · 0451", kind: "owner",
    months: [{ month: "2025-07", cash_in: fig([], "0"), cash_out: fig(["c1"], "40000") }],
    suggested_change: { month: "2025-06", words: "Loupe suggests a date to ask about: cash deposits fall.", fall_percent: 30 } }],
  deposits: [{ account_id: "a2", account_label: "Dale Prentiss · 8812", kind: "trusted_own",
    classes: [{ key: "cash", words: "Cash", figure: fig(["d1"], "60000") }, { key: "other", words: "No source in the records", figure: fig([], "0") }],
    no_source: fig(["d1"], "60000"), lead: "lead-dep" }],
  pooled: [], harm: [],
  addresses: [{ id: "s1", status: "open", summary: "From June 2025 the statements go to Dale's address.", resolved_by: null }],
  balances: [{ account_id: "a1", account_label: "Edith Varga · 0451", kind: "owner", currency: "USD", balance_kind: "asset",
    points: [{ at: "2025-01-01", balance_minor: "941236", basis: "opening", line: "b1" }] }],
  leads: [
    { id: "lead-cash", kind: "cash_after_event", check: "cash", title: "Cash after moved into care (1 Jun 2025)",
      reason: "Cash taken out of this account after moved into care.", limitation: "Who took the cash is not on the statement.",
      anchor: { key: anchor.key, date: anchor.date, label: anchor.label }, account_id: "a1", figure: fig(["c1", "c2"], "70000"),
      transaction_ids: ["c1", "c2"], lines: [lines.c1, lines.c2] },
    { id: "lead-dep", kind: "deposit_no_source", check: "no_source", title: "Deposits with no source", reason: "1 deposit in cash.",
      limitation: "A lead.", account_id: "a2", figure: fig(["d1"], "60000"), transaction_ids: ["d1"], lines: [lines.d1] },
  ],
  lines, payments: 4, limitation: "Every check here runs on every account in the case.",
})

describe("What changed", () => {
  it("shows the cash after the date as a red lead that opens its lines and their statement pages", () => {
    render(<WhatChanged caseId="case" data={data} />)
    expect(screen.getByText("What changed in Edith's accounts")).toBeTruthy()
    const lead = screen.getAllByRole("button", { name: /700\.00 USD/ })[0]
    expect(lead.className).toContain("text-status-error")
    fireEvent.click(lead)
    const dialog = screen.getByRole("dialog")
    expect(within(dialog).getByText("Who took the cash is not on the statement.")).toBeTruthy()
    fireEvent.click(within(dialog).getByText("ATM WITHDRAWAL TALLOWMERE FCU HADLEY 07"))
    expect(screen.getByText("statement page for c1")).toBeTruthy()
  })

  it("keeps the before pattern plain, the own moves grey and Loupe's suggestions dashed violet", () => {
    render(<WhatChanged caseId="case" data={data} />)
    expect(screen.getByRole("button", { name: /80\.00 USD/ }).className).toContain("text-foreground")
    expect(screen.getByRole("button", { name: /300\.00 USD/ }).className).toContain("text-muted-foreground")
    expect(screen.getByText("Loupe suggests a date to ask about: cash deposits fall.").className).toContain("border-dashed")
    expect(screen.getByText(/From June 2025 the statements go/).className).toContain("border-dashed")
    expect(screen.getByText("From admission-letter.pdf, page 1")).toBeTruthy()
    const grey = screen.getByText("Not used: no document is cited for this date.").parentElement as HTMLElement
    expect(grey.className).toContain("text-muted-foreground")
    expect(grey.tagName).toBe("DIV")
    expect(document.querySelector('[data-guide="embezzlement-before-after"]')).not.toBeNull()
  })

  it("says what to enter when no date is recorded, and still shows the other checks", () => {
    render(<WhatChanged caseId="case" data={{ ...data, anchors: [], comparisons: [] }} />)
    expect(screen.getByText(/No date is recorded on Who's who/)).toBeTruthy()
    expect(screen.getByText("Deposits into Dale's accounts")).toBeTruthy()
  })

  it("opens a figure that is not a lead on its own lines", () => {
    render(<WhatChanged caseId="case" data={data} />)
    fireEvent.click(screen.getByRole("button", { name: /400\.00 USD/ }))
    expect(within(screen.getByRole("dialog")).getByText("1 statement line. Open a line to see it on its statement page.")).toBeTruthy()
  })

  it("makes red only the lead's own lines when the cash after the date holds more than the lead", () => {
    const c3 = line("c3", "2025-09-08", "ATM WITHDRAWAL RIVERBEND MAIN ST", "9000")
    const section = data.comparisons[0].accounts[0]
    const wider = { ...section, cash: { ...section.cash, after: { ...section.cash.after, count: 3, figure: fig(["c1", "c2", "c3"], "79000") } } }
    render(<WhatChanged caseId="case" data={{ ...data, lines: { ...data.lines, c3 }, comparisons: [{ ...data.comparisons[0], accounts: [wider] }] }} />)
    expect(screen.getByRole("button", { name: /790\.00 USD/ }).className).toContain("text-foreground")
    const lead = screen.getByRole("button", { name: /700\.00 USD/ })
    expect(lead.className).toContain("text-status-error")
    expect(screen.getByText(/Ask about: Cash taken out of this account after moved into care\./)).toBeTruthy()
    fireEvent.click(lead)
    expect(within(screen.getByRole("dialog")).queryByText("ATM WITHDRAWAL RIVERBEND MAIN ST")).toBeNull()
  })

  it("writes amounts and dates exactly", () => {
    expect(money("123456789")).toBe("1,234,567.89")
    expect(money("-5")).toBe("-0.05")
    expect(dayWords("2025-03-14")).toBe("14 Mar 2025")
    expect(dayWords("2025-06")).toBe("Jun 2025")
  })
})
