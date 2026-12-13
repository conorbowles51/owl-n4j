import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { WhoseMoney } from "./WhoseMoney"
import { minorText, parseMinor } from "../lib/matters"

const calls = vi.hoisted(() => ({ list: [] as { url: string; body?: unknown }[], matters: [] as unknown[] }))
const choices = {
  relationships: { care: "An elderly or vulnerable person (power of attorney, guardian, carer or payee)", other: "Other" },
  roles: { owner: "Whose money it was", trusted: "Trusted with it", beneficiary: "Who else benefited" },
  account_kinds: { owner: "The owner's account", pooled: "Holds several owners' money" },
  authority_kinds: { dates: "Dates of authority", allowed_gifts: "Gifts allowed" },
  life_events: { moved_into_care: "Moved into care" },
  cadences: { monthly: "a month" },
}
const suggestion = {
  id: "s1",
  rule_id: "payee_holds_account",
  rule: "A payee who holds another account in the case",
  status: "open",
  summary: "Mara Quill, who holds Example Bank 4321, is paid from Ruth Lowe's account Example Bank 1111: 2 payments, 1,200.00.",
  evidence: {
    reasons: ["2 payments out of Example Bank 1111 name Mara Quill as payee, by the initial and surname only."],
    lines: [
      { id: "t1", date: "2025-03-03", amount_minor: 50000, currency: "USD", direction: "debit", description: "ONLINE TRANSFER TO M QUILL XXXX4321" },
    ],
    line_count: 2,
    lines_shown: 1,
    totals: { USD: 120000 },
    pages: [],
    proposal: { kind: "role", role: "trusted", choices: ["trusted", "beneficiary"] },
  },
}
vi.mock("@/lib/api-client", () => ({
  fetchAPI: async (url: string, options?: { body?: unknown }) => {
    calls.list.push({ url, body: options?.body })
    if (url.includes("/suggestions")) {
      return { suggestions: [suggestion], counts: { open: 1 }, limitation: "Loupe's suggestion.", build: { built_at: null, payments: 2, note: null } }
    }
    if (url.includes("/files")) return { files: [], total: 0, shown: 0 }
    if (url.includes("/parties")) return { case_id: "c", parties: [] }
    return {
      case_id: "c",
      matters: calls.matters,
      choices,
      case_accounts: { accounts: [{ id: "a1", label: "Ruth Lowe · Example Bank · 1111" }], total: 1, shown: 1 },
    }
  },
}))
vi.mock("../hooks/use-financial-access", () => ({ useFinancialAccess: () => ({ canEdit: true }) }))

afterEach(() => {
  cleanup()
  calls.list = []
  calls.matters = []
})

function draw() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <WhoseMoney caseId="c" />
    </QueryClientProvider>
  )
}

it("shows a suggestion as Loupe's, with its lines, and cannot confirm it before a matter exists", async () => {
  draw()
  expect(await screen.findByText(/Mara Quill, who holds Example Bank 4321/)).toBeTruthy()
  expect(screen.getByText(/not counted until you confirm/)).toBeTruthy()
  expect(screen.getByText("Start a matter to confirm suggestions.")).toBeTruthy()
  expect((screen.getByRole("button", { name: "Confirm" }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole("button", { name: /Show the 2 lines/ }))
  expect(screen.getByText("Showing the first 1 of 2 lines.")).toBeTruthy()
})

it("starts a matter with the chosen relationship", async () => {
  draw()
  fireEvent.change(await screen.findByLabelText("Relationship"), { target: { value: "care" } })
  fireEvent.click(screen.getByRole("button", { name: "Start a matter" }))
  await vi.waitFor(() => expect(calls.list.some((c) => c.body && (c.body as { relationship?: string }).relationship === "care")).toBe(true))
})

it("shows an authority item with no document as not in the production, and what each test needs", async () => {
  calls.matters = [
    {
      id: "m1",
      revision: 2,
      title: "Matter 1",
      relationship: { kind: "care", set_by: "Investigator", set_at: "2026-12-13T10:00:00Z" },
      relationship_label: choices.relationships.care,
      roles: [],
      accounts: [],
      authority: [{ id: "x", kind: "allowed_gifts", habit_before_date: true, not_in_production: true, set_by: "Investigator" }],
      connections: [],
      tests: {
        relationship: "care",
        note: "Each test lists what it needs from this matter.",
        tests: [{ key: "gifts", label: "Gifts against the owner's habit before the date", group: "relationship", needs: [], missing: ["the gifts allowed"], ready: false }],
      },
      history: [],
    },
  ]
  draw()
  const marks = await screen.findAllByText("Not in the production")
  expect(marks.some((e) => e.tagName === "SPAN")).toBe(true)
  expect(screen.getByText(/Needs the gifts allowed/)).toBeTruthy()
  expect((screen.getByRole("button", { name: "Confirm" }) as HTMLButtonElement).disabled).toBe(false)
  // The case's accounts come with the matters, so each can be given a kind before any profile is opened.
  expect(screen.getByText("Ruth Lowe · Example Bank · 1111")).toBeTruthy()
  // The people list is not read with the page.
  expect(calls.list.some((c) => c.url.includes("/parties"))).toBe(false)
})

it("reads and prints money as whole minor units", () => {
  expect(parseMinor("1,200.5")).toBe(120050)
  expect(parseMinor("400")).toBe(40000)
  expect(parseMinor("4.001")).toBeNull()
  expect(minorText(120050, "USD")).toBe("1,200.50 USD")
  expect(minorText(-5)).toBe("-0.05")
})
