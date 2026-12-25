import { beforeEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { Step7Case, type CaseItem, type CaseView } from "./Step7Case"
import type { EvidenceHit, Reading } from "./Step7Evidence"
import step7 from "./Step7Case.tsx?raw"
import evidence from "./Step7Evidence.tsx?raw"

const calls: { url: string; body?: unknown }[] = []
const asked: Record<string, unknown>[] = []
const saved: string[] = []

const hit = (id: string, parts: number[], words: string, more: Partial<EvidenceHit> = {}): EvidenceHit => ({
  id, kind: "document", kind_label: "Document", title: "power-of-attorney.pdf", page: 2, cite: "doc://file-1/2",
  opens: "the document, page 2", words, record_label: null, read_by: null, parts,
  rules: parts.map((p) => ({ rule: `r${p}`, part: p, label: p === 1 ? "Names an appointment" : "Says what was allowed" })),
  matched: [{ search_id: "s1", search: "Tomas Hale", origin: "person", form: "tomas hale", how: "full name" }], ...more,
})
const reading: Reading = {
  key: "k".repeat(64), rule: "doc_gifts", rule_label: "A gift clause in a document", summary: "Gifts allowed of the kind the owner made before (power-of-attorney.pdf, page 2)",
  quote: "gifts of the kind i made before", file: "power-of-attorney.pdf", page: 2, cite: "doc://file-1/2", complete: true, read_from: null, status: "open",
}
const line = (id: string, direction: string) => ({ id, date: "2025-04-02", description: `TRANSFER ${id}`, amount_minor: "30000", currency: "USD", direction, account_label: "Bank 0451" })
const item = (id: string, parts: number[], more: Partial<CaseItem> = {}): CaseItem => ({
  id, parts, kind: "statement", kind_label: "Statement lines", colour: "ask", title: `Item ${id}`, words: "1 payment, 300.00", line_count: 0, group: "from", ...more,
})
const items: CaseItem[] = [
  item("both", [3, 4], { lines: [line("t1", "debit"), line("t2", "credit")], line_count: 2, payment_ids: ["t1", "t2"], arrival_ids: ["t2"], first_date: "2025-04-02", last_date: "2025-04-02", group: "against", group_why: "Before the date your brief gives",
    found_by: [{ lead_id: "L1", check: "reaching", label: "Money reaching the trusted person", title: "x", why: "y" }] }),
  item("role", [1], { kind: "entry", kind_label: "Who's who", colour: "entered", title: "Tomas Hale", words: "Trusted with it.", sources: [{ cite: "doc://file-9/1", label: "the first statement" }], dossiers: [{ id: "d1", name: "Tomas Hale" }] }),
  item("gift", [4], { kind: "document", colour: "suggested", reading }),
  item("addr", [4], { colour: "suggested", title: "Statements go to a new address", opens_who: true }),
  ...[1, 2, 3, 4].map((n) => item(`m${n}`, [3], { group: "outside" })),
  item("loss", [3], { kind: "stated", kind_label: "Stated loss", colour: "not_counted", title: "Stated: cash, 900.00", words: "Not found in the records: 900.00.", group: "from", opens_total: true }),
]
const poa = hit("h1", [1, 4], "I appoint Tomas Hale. Gifts of the kind I made before are allowed.", {
  group: "from", graph_facts: [{ id: "g1", title: "APPOINTED", words: "Tomas Hale was appointed attorney.", read_by: "Read by a model, not confirmed by a person" }],
})
const column = (part: number, heading: string, hits: { group: string; count: number; hits: EvidenceHit[] }[], words = "Evidence found") => ({
  part, heading, status: { key: "found" as const, words, total: 1, by_kind: [{ label: "Document", count: 1 }], against: [], suggested: 0 },
  look_for: [] as CaseView["parts"][number]["look_for"], item_ids: items.filter((i) => i.parts.includes(part)).map((i) => i.id), evidence_count: 1, evidence: hits,
})
const base: CaseView = {
  groups: { from: "From your brief", outside: "Found outside your brief", against: "Against your brief" },
  parts: [
    column(1, "Trusted with it", [{ group: "from", count: 1, hits: [poa] }]),
    { ...column(2, "Belonged to someone else", []), status: { key: "nothing", words: "Nothing yet: look for the account opening forms", total: 0, by_kind: [], against: [], suggested: 0 },
      look_for: [{ id: "c1", text: "Nobody is recorded as the person the money belonged to.", record: "the account opening forms", searches: ["account holder", "no such words"], from_brief: true, quote: null, payment_ids: [], account_ids: ["a1"], date_from: "2025-01-01", date_to: "2025-02-01" }] },
    column(3, "Taken as their own", [{ group: "from", count: 2, hits: [hit("h3", [3], "paid invoice 1", { group: "from" })] }]),
    column(4, "Without permission and on purpose", [{ group: "from", count: 1, hits: [poa] }]),
  ],
  items: Object.fromEntries(items.map((i) => [i.id, i])),
  unplaced: [], not_filed: { count: 1, hits: [hit("h9", [], "Tomas Hale came to lunch.")] }, rejected_readings: [],
  searches: [{ id: "s1", origin: "person", label: "Tomas Hale", forms: [{ form: "tomas hale", how: "full name" }], why: "Tomas Hale: trusted with it", hits: 1 }],
  kinds: [
    { kind: "document", label: "Document", items: 2, searched: 1, matched: 3, not_read: ["policy.pdf"] },
    { kind: "phone", label: "Phone record", items: 12, searched: 12, matched: 0, not_read: [] },
  ],
  rules: [{ rule: "appointment", part: 1, label: "Names an appointment" }], total: 3,
  notes: ["36 statement files are read by the money checks, not searched here."],
  sentence: "Whether any use of the money was allowed is for the documents and the witnesses.",
}
let view = base

vi.mock("@/lib/api-client", () => ({
  fetchAPI: async (url: string, options?: { body?: unknown; method?: string }) => {
    calls.push({ url, body: options?.body })
    if (url.startsWith("/api/search"))
      return { query: "", folded_query: "", exact: false, complete: true, limits: [], short: null, not_searched: [], groups: url.includes("account+holder") ? [{ group: "documents", total: 4, items: [], next_cursor: null }] : [] }
    if (url.includes("/case/evidence")) return { count: 2, hits: [hit("h4", [3], "paid invoice 2", { group: "from" })] }
    return view
  },
}))
vi.mock("@/lib/protected-file", () => ({ downloadProtectedFile: async (url: string) => void saved.push(url) }))
vi.mock("@/features/leads/open", () => ({ openCorroborate: (r: Record<string, unknown>) => void asked.push(r) }))
vi.mock("../LedgerSourceDialog", () => ({ LedgerSourceDialog: ({ transactionId }: { transactionId: string }) => <div role="dialog">statement line {transactionId}</div> }))

const steps: string[] = []
function show(canEdit = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <Step7Case caseId="case-1" matter={{ id: "m1" } as never} canEdit={canEdit} onStep={(s) => void steps.push(s)} />
    </QueryClientProvider>,
  )
}
const part = (n: number) => screen.findByTestId(`case-part-${n}`)

beforeEach(() => {
  view = base
  for (const list of [calls, asked, saved, steps]) list.length = 0
})

describe("Step7Case", () => {
  it("shows four columns in order, and an item in two parts as one item that names the other part", async () => {
    show()
    await part(1)
    expect(screen.getAllByRole("heading", { level: 4 }).slice(0, 4).map((h) => h.textContent)).toEqual([
      "Trusted with it", "Belonged to someone else", "Taken as their own", "Without permission and on purpose",
    ])
    const three = within(await part(3)).getByText("Item both").closest("li")!
    const four = within(await part(4)).getByText("Item both").closest("li")!
    expect(three.dataset.item).toBe(four.dataset.item)
    expect(within(three).getByText("Also under: Without permission and on purpose")).toBeTruthy()
    expect(within(four).getByText("Also under: Taken as their own")).toBeTruthy()
  })

  it("groups each part against the brief, and shows one list with no marks when there is no brief", async () => {
    show()
    const three = await part(3)
    expect(within(three).getByText("From your brief (3)")).toBeTruthy()
    expect(within(three).getByText("Found outside your brief (4)")).toBeTruthy()
    expect(within(within(three).getByTestId("case-part-3-against")).getByText("Item both")).toBeTruthy()
    document.body.innerHTML = ""
    view = { ...base, groups: null, items: Object.fromEntries(items.map((i) => [i.id, { ...i, group: null, group_why: null }])), parts: base.parts.map((p) => ({ ...p, evidence: p.evidence.map((e) => ({ ...e, group: null })) })) }
    show()
    const plain = await part(3)
    expect(within(plain).queryByText(/your brief/i)).toBeNull()
    expect(within(plain).getByTestId("case-part-3-all")).toBeTruthy()
  })

  it("opens the statement line, marks where the money arrived, and asks Corroborate with the payments only", async () => {
    show()
    const card = within(await part(3)).getByText("Item both").closest("li")!
    fireEvent.click(within(card).getByText("Show 2 statement lines"))
    expect(within(card).getAllByText(/Where the money arrived, not added again/)).toHaveLength(1)
    fireEvent.click(within(card).getAllByTestId("case-line")[0])
    expect(await screen.findByText("statement line t1")).toBeTruthy()
    fireEvent.click(within(card).getByText("Ask Corroborate"))
    expect(asked[0]).toMatchObject({ members: [{ type: "financial_transaction", id: "t1" }], scope: { from: "2025-04-02", to: "2025-04-02" } })
  })

  it("shows what is missing with its record, counts each search and links it, and asks Corroborate with the accounts", async () => {
    show()
    const two = await part(2)
    expect(within(two).getByText("Nothing yet: look for the account opening forms")).toBeTruthy()
    const card = within(two).getByTestId("case-look-for")
    expect(card.className).toContain("border-dashed")
    expect(within(card).getByText(/your brief asks this/)).toBeTruthy()
    fireEvent.click(within(card).getByText("Search for it"))
    const link = await within(card).findByText("Documents and transcripts: 4")
    expect(link.getAttribute("href")).toBe("/cases/case-1/search?q=account%20holder&group=documents")
    expect(await within(card).findByText(/nothing found/)).toBeTruthy()
    expect(within(card).getByText("Messages on those dates").getAttribute("href")).toBe("/cases/case-1/conversations?from=2025-01-01&to=2025-02-01")
    fireEvent.click(within(card).getByText("Ask Corroborate"))
    expect(asked[0]).toMatchObject({ members: [{ type: "financial_account", id: "a1" }], scope: { from: "2025-01-01", to: "2025-02-01" } })
  })

  it("opens a role's source and dossier, and sends a suggestion to Who's who", async () => {
    show()
    const one = await part(1)
    expect(within(one).getByText("Open the first statement").getAttribute("href")).toBe("/cases/case-1/evidence?file=file-9&page=1")
    expect(within(one).getAllByText("Tomas Hale").find((e) => e.tagName === "A")?.getAttribute("href")).toBe("/cases/case-1/dossiers?dossier=d1")
    const facts = within(one).getByTestId("evidence-graph-facts")
    expect(within(facts).getByText("Read by a model, not confirmed by a person")).toBeTruthy()
    fireEvent.click(within(await part(4)).getByText("Decide on Who's who"))
    fireEvent.click(within(await part(3)).getByText("Open on The total"))
    expect(steps).toEqual(["who", "total"])
  })

  it("confirms a reading of a document, and offers nothing to a viewer who cannot edit", async () => {
    show()
    fireEvent.click(within(await part(4)).getByText("Confirm"))
    await waitFor(() => expect(calls.some((c) => c.url.includes("/readings/confirm") && (c.body as { matter_id: string }).matter_id === "m1")).toBe(true))
    document.body.innerHTML = ""
    show(false)
    await part(4)
    expect(screen.queryByText("Confirm")).toBeNull()
    expect(screen.queryByText("Decide on Who's who")).toBeNull()
  })

  it("reads more items of one group from the server", async () => {
    show()
    const three = await part(3)
    expect(within(three).getByText("Showing 1 of 2.")).toBeTruthy()
    fireEvent.click(within(three).getByText("Show more"))
    expect(await within(three).findByText("paid invoice 2")).toBeTruthy()
    expect(calls.at(-1)?.url).toContain("part=3&offset=1&group=from")
    fireEvent.click(within(three).getByText("Show all"))
    expect(within(three).getByText("Item m4")).toBeTruthy()
  })

  it("exports the four columns as a PDF or a workbook, and names what was not read", async () => {
    show()
    await part(1)
    fireEvent.click(screen.getByText("Export PDF"))
    await waitFor(() => expect(saved[0]).toBe("/api/financial/evidence-parts/case/export?case_id=case-1&matter_id=m1&format=pdf"))
    expect(screen.getByText(/Not read yet, so not searched: policy\.pdf/)).toBeTruthy()
    fireEvent.click(screen.getByText(/Not filed under a part: 1 item/))
    expect(await screen.findByText("Tomas Hale came to lunch.")).toBeTruthy()
  })

  it("stacks the columns at a phone's width", async () => {
    show()
    expect((await part(1)).parentElement?.className).toMatch(/grid-cols-1 .*md:grid-cols-2 xl:grid-cols-4/)
  })

  it("defines nothing and names no legal element", () => {
    const words = (step7 + evidence).replace(/Embezzlement review/g, "").toLowerCase()
    for (const banned of ["embezzl", "legal element", "fiduciary", "misappropriat", "theft", "steal", "stole", "guilt", "crime", "proved", "proven", "entrust", "conversion of", "—"])
      expect(words.includes(banned), banned).toBe(false)
  })
})
