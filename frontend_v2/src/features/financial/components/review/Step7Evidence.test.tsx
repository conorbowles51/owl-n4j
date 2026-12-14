import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { Step7Evidence, type EvidenceHit, type EvidenceView } from "./Step7Evidence"

const posted: { url: string; body: unknown }[] = []

const hit = (id: string, parts: number[], words: string): EvidenceHit => ({
  id, kind: "document", kind_label: "Document", title: "power-of-attorney.pdf", page: 2, cite: `doc://file-1/2`,
  opens: "the document, page 2", words, record_label: null, read_by: null, parts,
  rules: parts.map((p) => ({ rule: `r${p}`, part: p, label: p === 1 ? "Names an appointment" : "Says what was allowed" })),
  matched: [{ search_id: "s1", search: "Tomas Hale", origin: "person", form: "tomas hale", how: "full name" }],
})
const page = (hits: EvidenceHit[], count = hits.length) => ({ count, shown: hits.length, offset: 0, hits, by_kind: hits.length ? [{ kind: "document", label: "Document", count }] : [] })
const both = {
  ...hit("h1", [1, 4], "I appoint Tomas Hale. Gifts of the kind I made before are allowed."),
  graph_facts: [{ id: "g1", title: "APPOINTED", words: "Tomas Hale was appointed attorney.", read_by: "Read by a model, not confirmed by a person" }],
}
const view: EvidenceView = {
  searches: [
    { id: "s1", origin: "person", label: "Tomas Hale", forms: [{ form: "tomas hale", how: "full name" }], why: "Tomas Hale: trusted with it", hits: 1 },
    { id: "s2", origin: "brief", label: "9,000.00", forms: [{ form: "9,000.00", how: "amount" }], why: 'From your brief: "about $9,000"', hits: 0 },
  ],
  searches_from_brief: 1,
  parts: [
    { part: 1, heading: "Trusted with it", ...page([both]) },
    { part: 2, heading: "Belonged to someone else", ...page([]), empty: "Nothing found for this part. No phones in this case." },
    { part: 3, heading: "Taken as their own", ...page([{ ...hit("h3", [3], "paid invoice 1"), kind: "graph", kind_label: "Graph fact", read_by: "Read by a model, not confirmed by a person" }], 3) },
    { part: 4, heading: "Without permission and on purpose", ...page([both]) },
  ],
  not_filed: page([hit("h9", [], "Tomas Hale came to lunch.")]),
  total: 3,
  kinds: [
    { kind: "document", label: "Document", items: 2, searched: 1, matched: 3, not_read: ["policy.pdf"] },
    { kind: "phone", label: "Phone record", items: 0, searched: 0, matched: 0, not_read: [], missing: "No phones in this case." },
    { kind: "graph", label: "Graph fact", items: 40, searched: 40, matched: 2, not_read: [], grouped: 1 },
  ],
  rules: [{ rule: "appointment", part: 1, label: "Names an appointment" }],
  readings: {
    limitation: "Loupe's reading of the document's words, not confirmed.",
    counts: { open: 1 },
    items: [{ key: "k".repeat(64), rule: "doc_gifts", rule_label: "A gift clause in a document", summary: "Gifts allowed of the kind the owner made before (power-of-attorney.pdf, page 2)",
      quote: "gifts of the kind i made before", file: "power-of-attorney.pdf", page: 2, cite: "doc://file-1/2", complete: true, read_from: null, status: "open" }],
  },
  notes: ["36 statement files are read by the money checks (Follow the money, What changed, Review), not searched here."],
  note: "Every search runs on the whole case, whatever the brief says.",
}

vi.mock("@/lib/api-client", () => ({
  fetchAPI: async (url: string, options?: { body?: unknown; method?: string }) => {
    if (options?.method === "POST") {
      posted.push({ url, body: options.body })
      return { status: "confirmed" }
    }
    if (url.includes("part=3")) return { ...view, parts: view.parts.map((p) => (p.part === 3 ? { ...p, hits: [hit("h4", [3], "paid invoice 2"), hit("h5", [3], "paid invoice 3")], shown: 2, offset: 1 } : p)) }
    return view
  },
}))

function show(canEdit = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <Step7Evidence caseId="case-1" matter={{ id: "m1" }} canEdit={canEdit} />
    </QueryClientProvider>,
  )
}

describe("Step7Evidence", () => {
  it("files each item under its parts as one item, opens its source and says which form matched", async () => {
    show()
    const one = await screen.findByTestId("evidence-part-1")
    expect(within(one).getByText("Trusted with it")).toBeTruthy()
    expect(within(screen.getByTestId("evidence-part-4")).getAllByTestId("evidence-hit")).toHaveLength(1)
    expect(within(one).getByText(/"tomas hale" \(full name\)/)).toBeTruthy()
    const link = within(one).getByText("Open the document, page 2").closest("a")
    expect(link?.getAttribute("href")).toBe("/cases/case-1/evidence?file=file-1&page=2")
    expect(within(screen.getByTestId("evidence-part-2")).getByText(/No phones in this case/)).toBeTruthy()
  })

  it("shows a graph fact under the page it was read from, dashed as a model's reading", async () => {
    show()
    const one = await screen.findByTestId("evidence-part-1")
    const facts = within(one).getByTestId("evidence-graph-facts")
    expect(facts.className).toContain("border-dashed")
    expect(within(facts).getByText("1 graph fact read from this page")).toBeTruthy()
    expect(within(facts).getByText(/Tomas Hale was appointed attorney\./)).toBeTruthy()
    expect(within(facts).getByText("Read by a model, not confirmed by a person")).toBeTruthy()
    expect(screen.getByText(/2 found\. 1 is shown under the document page it was read from\./)).toBeTruthy()
  })

  it("shows an item read by a model dashed, with who read it", async () => {
    show()
    const three = await screen.findByTestId("evidence-part-3")
    const card = within(three).getByText("Read by a model, not confirmed by a person").closest("li") as HTMLElement
    expect(card.className).toContain("border-dashed")
    expect(within(screen.getByTestId("evidence-part-1")).getAllByTestId("evidence-hit")[0].className).not.toContain("border-dashed")
  })

  it("counts what is not filed, pages a part, and lists what was not read", async () => {
    show()
    expect(await screen.findByText(/Not filed under a part: 1 item/)).toBeTruthy()
    expect(screen.getByText(/Not read yet, so not searched: policy.pdf/)).toBeTruthy()
    const three = screen.getByTestId("evidence-part-3")
    expect(within(three).getByText("Showing 1 of 3.")).toBeTruthy()
    fireEvent.click(within(three).getByText("Show more"))
    await waitFor(() => expect(within(three).getAllByTestId("evidence-hit")).toHaveLength(3))
  })

  it("shows a reading as Loupe's, not confirmed, and sends it only when a person confirms", async () => {
    show()
    const card = await screen.findByTestId("evidence-reading")
    expect(within(card).getByText(/Loupe's reading, not confirmed/)).toBeTruthy()
    expect(card.className).toContain("border-dashed")
    expect(posted).toHaveLength(0)
    fireEvent.click(within(card).getByText("Confirm"))
    await waitFor(() => expect(posted).toHaveLength(1))
    expect(posted[0].url).toContain("/readings/confirm?case_id=case-1")
    expect(posted[0].body).toEqual({ key: "k".repeat(64), matter_id: "m1" })
  })

  it("offers no decision to a person who can only view", async () => {
    show(false)
    const card = await screen.findByTestId("evidence-reading")
    expect(within(card).queryByText("Confirm")).toBeNull()
  })

  it("lists every search, those from the brief marked", async () => {
    show()
    fireEvent.click(await screen.findByText(/What was looked for: 2 searches/))
    expect(screen.getByText("From your brief")).toBeTruthy()
    expect(screen.getByText(/"9,000.00": 0 found/)).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/—|embezzlement is|element/i)
  })
})
