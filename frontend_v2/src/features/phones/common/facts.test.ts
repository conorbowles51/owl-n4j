import { describe, expect, it, vi } from "vitest"

vi.mock("@/lib/api-client", () => ({ fetchAPI: vi.fn(async (url: string) => ({ url })) }))

import { factsTile, phoneFactsQuery, type PhoneFactsCounts } from "./facts"

describe("phone facts client", () => {
  it("asks the facts route for one section of one phone in its case", async () => {
    const q = phoneFactsQuery("case 1", "ext/2", "counts")
    expect(q.queryKey).toEqual(["phone-facts", "case 1", "ext/2", "counts"])
    expect(await q.queryFn()).toEqual({ url: "/api/phones/ext%2F2/facts/counts?case_id=case%201" })
  })
  it("finds a tile by its key", () => {
    const counts = { extraction_id: "x", state: "ingested", tiles: [{ key: "calls", label: "Calls", count: 3, link: null, list: null, parts: [], overlap: 0 }] } as PhoneFactsCounts
    expect(factsTile(counts, "calls")?.count).toBe(3)
    expect(factsTile(counts, "messages")).toBeUndefined()
  })
})
