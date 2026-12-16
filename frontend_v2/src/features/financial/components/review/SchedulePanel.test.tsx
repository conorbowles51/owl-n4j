import { beforeEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { SchedulePanel } from "./SchedulePanel"
import type { Matter } from "../../lib/matters"

const fetchAPI = vi.fn()
const download = vi.fn()
vi.mock("@/lib/api-client", () => ({ fetchAPI: (...args: unknown[]) => fetchAPI(...args) }))
vi.mock("@/lib/protected-file", () => ({ downloadProtectedFile: (...args: unknown[]) => download(...args) }))
vi.mock("../LedgerSourceDialog", () => ({
  LedgerSourceDialog: ({ transactionId }: { transactionId: string }) => <div role="dialog">statement line {transactionId}</div>,
}))

const ln = (id: string, minor: number, description: string, extra = {}) => ({
  id, date: "2025-04-18", amount_minor: minor, currency: "USD", direction: "debit", description, account_label: "Example Bank 0451",
  proof_class: "p1", counted_minor: minor, why: null, decision: { reason: "No record", set_by: "A Person", label: "Unexplained", lines_changed: false }, ...extra,
})
const schedule = {
  title: "Payments reaching Tom Hale, or paid for them, from Ruth's money",
  authorised: "Whether any payment was authorised is outside the statements.",
  rule: "Each sum is counted once.", coverage: "Payments still open in Review are not.", ready: true,
  sections: [{ key: "reached", label: "Reached Tom" }, { key: "paid", label: "Paid to others from Ruth's money" }],
  lines: [
    { number: 1, section: "reached", title: "Transfers into Tom's account", note: null, count: 1, counted: { USD: 150000 }, p3: { count: 0, totals: {} },
      reasons: [{ reason: "No record", set_by: "A Person", payments: 1 }], first_date: "2025-04-18", last_date: "2025-04-18", changed: 1, ids: ["t1"], shown: 1,
      payments: [ln("t1", 150000, "ONLINE TRANSFER TO T HALE")] },
  ],
  total: { USD: 150000 }, p3: { count: 0, totals: {} }, payments: 1, marked: 2, left_owner: { USD: 150000 }, arrived: {},
  not_added: [ln("t2", 150000, "ONLINE TRANSFER FROM R LOWE", { direction: "credit", counted_minor: 0, in_line: 1, why: "Already counted in line 1: the same money." })],
  not_added_count: 1,
  put_back: { count: 1, totals: { USD: 1000 }, lines: [ln("t3", 1000, "TRANSFER FROM XXXX8812")] },
  explained: { payments: 9, marked: 18, totals: { USD: 360000 } }, needs_record: { payments: 0, marked: 0, totals: {} },
  pooled: [{ account_id: "p", label: "Third Bank 2201", currency: "USD", owners: ["A Client"], payments_minor: 5372520, put_back_minor: 1000000,
    short_minor: 4372520, date: "2025-12-31", agrees: true, words: "The payments in the schedule, less the money put back, equal the shortfall." }],
  pooled_words: null,
}
const matter = { id: "m1", revision: 3, accounts: [], roles: [] } as unknown as Matter
const show = (canEdit = true) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <SchedulePanel caseId="c1" matter={matter} canEdit={canEdit} />
    </QueryClientProvider>
  )

describe("The schedule (U8)", () => {
  beforeEach(() => {
    fetchAPI.mockReset()
    download.mockReset()
    fetchAPI.mockImplementation(async (url: string) =>
      url.includes("/payments") ? { total: 60, offset: 0, payments: [ln("n1", 500, "ACH DEBIT SHOP", { decision: null }), ln("t1", 150000, "ONLINE TRANSFER TO T HALE")] } : schedule
    )
  })

  it("shows the total, what adds 0 with its reason, and the shortfall with the money put back between", async () => {
    show()
    expect((await screen.findByTestId("schedule-total")).textContent).toContain("1,500.00")
    expect(screen.getByText(/outside the statements/)).toBeTruthy()
    expect(within(screen.getByTestId("schedule-adds-zero")).getByText(/Already counted in line 1/)).toBeTruthy()
    const bridge = screen.getByTestId("schedule-bridge").textContent ?? ""
    expect(bridge.indexOf("53,725.20")).toBeLessThan(bridge.indexOf("10,000.00"))
    expect(bridge.indexOf("10,000.00")).toBeLessThan(bridge.indexOf("43,725.20"))
    expect(screen.getByText(/Explained in Review, not in the total: 9 payments, 3,600.00/)).toBeTruthy()
    expect(screen.getByText(/1 payment corrected since marked/)).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/—/)
  })

  it("says when a corrected statement took payments out of the total, with the sum including them", async () => {
    const words = "1 payment, 1,501.37, is on a statement where a person corrected an amount. With it the total would be 1,501.37."
    fetchAPI.mockResolvedValue({ ...schedule, total: {}, p3: { count: 1, totals: { USD: 150137 } }, corrected_hold: { count: 1, totals: { USD: 150137 }, words } })
    show()
    expect((await screen.findByTestId("schedule-corrected")).textContent).toBe(words)
    expect(screen.getByText(/have not passed the check against their printed balances, 1,501.37/)).toBeTruthy()
  })

  it("opens a statement line and downloads the whole schedule", async () => {
    show()
    fireEvent.click(await screen.findByText("ONLINE TRANSFER TO T HALE"))
    expect(screen.getByRole("dialog").textContent).toBe("statement line t1")
    fireEvent.click(screen.getByText("Download the schedule"))
    await waitFor(() => expect(download).toHaveBeenCalledWith(expect.stringContaining("/m1/schedule/export"), "schedule.xlsx"))
  })

  it("takes a line out and adds a payment, each with a reason", async () => {
    show()
    fireEvent.click(await screen.findByText("Take out of the schedule"))
    fireEvent.change(screen.getByLabelText("Why it comes out"), { target: { value: "An invoice turned up" } })
    fireEvent.click(screen.getByText("Back on the open list"))
    await waitFor(() =>
      expect(fetchAPI).toHaveBeenCalledWith(expect.stringContaining("/schedule/decisions"),
        { method: "POST", body: { decision: "reopened", line_ids: ["t1"], reason: "An invoice turned up" } })
    )
    fireEvent.change(screen.getByLabelText("Find a payment"), { target: { value: "shop" } })
    fireEvent.click(screen.getByText("Find"))
    expect(await screen.findByText(/Showing 2 of 60 payments/)).toBeTruthy()
    expect((screen.getByLabelText(/Choose ONLINE TRANSFER/) as HTMLInputElement).disabled).toBe(true)   // already in it
    fireEvent.click(screen.getByLabelText(/Choose ACH DEBIT SHOP/))
    fireEvent.change(screen.getByLabelText("Why it is unexplained"), { target: { value: "No invoice" } })
    fireEvent.click(screen.getByText("Mark 1 payment unexplained"))
    await waitFor(() =>
      expect(fetchAPI).toHaveBeenCalledWith(expect.stringContaining("/schedule/decisions"),
        { method: "POST", body: { decision: "unexplained", line_ids: ["n1"], reason: "No invoice" } })
    )
  })

  it("offers no change to someone who can only view", async () => {
    show(false)
    await screen.findByTestId("schedule-total")
    expect(screen.queryByText("Take out of the schedule")).toBeNull()
    expect(screen.queryByText("Add a payment to the schedule")).toBeNull()
  })
})
