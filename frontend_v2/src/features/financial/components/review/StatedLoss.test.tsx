import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import type { Matter } from "../../lib/matters"
import { totalsText } from "../../lib/stated-loss"
import { StatedLoss } from "./StatedLoss"

const state = vi.hoisted(() => ({ result: null as unknown, fail: false, urls: [] as string[] }))
vi.mock("@/lib/api-client", () => ({
  fetchAPI: async (url: string) => {
    state.urls.push(url)
    if (state.fail) throw new Error("The server did not answer.")
    return state.result
  },
}))
vi.mock("../LedgerSourceDialog", () => ({
  LedgerSourceDialog: ({ transactionId }: { transactionId: string }) => <div role="dialog">statement {transactionId}</div>,
}))

const pay = (id: string, amount_minor: number) => ({
  id, date: "2025-04-18", description: `TRANSFER ${id}`, amount_minor, currency: "USD", direction: "debit", account_label: "Fernhill Bank 1100", proof_class: "p0",
})
const part = (over: Record<string, unknown>) => ({
  verdict: "supported", label: "Supported by the statements", tone: "ask", reason: "Arrived with Glen.", amount_minor: 150000, currency: "USD",
  count: 1, lines: [pay("t1", 150000)], lines_shown: 1, also_lines: [], source: null, settled_by: null, suggested: false, ...over,
})
const figure = (totals: Record<string, number>, lines: unknown[]) => ({ count: lines.length, totals, not_counted: 0, in_part: 0, lines, lines_shown: lines.length })
const view = (over: Record<string, unknown> = {}) => ({
  lines: [
    {
      stated_id: "s1", line: "a", text: "Transfers to Glen", amount_minor: 190000, currency: "USD", looked_for: "money going to 4400", notes: ["A note."],
      parts: [
        part({}),
        part({ verdict: "explained_document", label: "Explained by a document", tone: "suggests", suggested: true, reason: "Agreed pay.", amount_minor: 40000,
          lines: [pay("t2", 40000)], source: { evidence_file_id: "f1", page: 2, file: "care.pdf" } }),
      ],
    },
  ],
  stated: { USD: 190000 },
  verdicts: [{ verdict: "supported", label: "Supported by the statements", tone: "ask", totals: { USD: 150000 } }],
  omitted: { unexplained: figure({ USD: 12998 }, [pay("t3", 12998)]), unexplained_groups: [{ title: "Games", ...figure({ USD: 12998 }, [pay("t3", 12998)]) }],
    open_leads: [], words: "Each counted once." },
  shortfalls: [], trusted: "Glen", whose: "Ruth's", note: "No verdict is a finding.", ...over,
})
const matter = { id: "m1", revision: 4, stated: [{ id: "s1", source: { evidence_file_id: "f9", page: 1, file: "schedule.pdf" } }] } as unknown as Matter
const show = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <StatedLoss caseId="c1" matter={matter} />
    </QueryClientProvider>
  )

afterEach(() => {
  cleanup()
  state.fail = false
  state.urls = []
})

it("shows each part of a line with its verdict, reason, document and statement lines", async () => {
  state.result = view()
  show()
  expect(await screen.findByText("Arrived with Glen.")).toBeTruthy()
  expect(state.urls[0]).toContain("/m1/stated-loss")
  expect(screen.getByText("Transfers to Glen")).toBeTruthy()
  expect(screen.getByText("· Loupe suggests")).toBeTruthy()
  expect(screen.getByRole("link", { name: "care.pdf, page 2" }).getAttribute("href")).toContain("file=f1&page=2")
  expect(screen.getByRole("link", { name: "schedule.pdf, page 1" })).toBeTruthy()
  expect(screen.getByText("No verdict is a finding.")).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: /TRANSFER t1/, hidden: true }))
  expect(screen.getByRole("dialog").textContent).toBe("statement t1")
})

it("shows the money the lines leave out", async () => {
  state.result = view()
  show()
  expect((await screen.findByRole("region", { name: "Money the lines leave out" })).textContent).toContain("129.98 marked unexplained")
})

it("says when a long list is cut, and that the amount counts every payment", async () => {
  state.result = view({ lines: [{ ...view().lines[0], parts: [part({ count: 900 })] }] })
  show()
  expect(await screen.findByText(/The first 1 of 900 payments are listed/)).toBeTruthy()
})

it("says so when nothing is stated, and when the test fails", async () => {
  state.result = view({ lines: [] })
  show()
  expect(await screen.findByText(/No stated loss is entered/)).toBeTruthy()
  cleanup()
  state.fail = true
  show()
  expect((await screen.findByRole("alert")).textContent).toContain("The server did not answer.")
})

it("never adds two currencies", () => {
  expect(totalsText({ USD: 100, EUR: 250 })).toBe("2.50 EUR and 1.00 USD")
})
