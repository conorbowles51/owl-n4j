import { describe, expect, it } from "vitest"
import { citationHrefs, citationsAsWords, docHref, entityPath, parseCitation, placeWords } from "./citations"

const ID = "0b6c2a1e-7d4f-4c1a-9e2b-5f3a8c9d0e11"

describe("one citation parser", () => {
  it("reads doc:// by id and page, and never turns a missing page into page 1", () => {
    expect(parseCitation(`doc://${ID}/4`)).toMatchObject({ scheme: "doc", target: ID, byName: false, page: 4 })
    expect(parseCitation(`doc://${ID}`)).toMatchObject({ scheme: "doc", byName: false, page: undefined })
    expect(parseCitation("doc://March%20statement.pdf/12")).toMatchObject({ target: "March statement.pdf", byName: true, page: 12 })
    expect(parseCitation("doc://March%20statement.pdf")).toMatchObject({ byName: true, page: undefined })
    expect(parseCitation("doc://report.pdf/0")).toMatchObject({ target: "report.pdf", page: undefined })
    expect(parseCitation("evidence://100%report.pdf")).toMatchObject({ target: "100%report.pdf", legacy: true })
  })

  it("reads a moment of a recording, and writes it", () => {
    expect(parseCitation(`doc://${ID}/t75`)).toMatchObject({ scheme: "doc", target: ID, atSeconds: 75, page: undefined })
    expect(parseCitation("doc://clip.mp4/t12.5")).toMatchObject({ target: "clip.mp4", byName: true, atSeconds: 12.5 })
    expect(docHref(ID, null, 0)).toBe(`doc://${ID}/t0`)
    expect([placeWords(4), placeWords(undefined, 75), placeWords(undefined, 3725), placeWords()]).toEqual([", p.4", ", 01:15", ", 1:02:05", ""])
  })

  it("reads txn://, the old Financial page payment link and rec://", () => {
    expect(parseCitation(`txn://${ID}`)).toMatchObject({ scheme: "txn", target: ID, legacy: false })
    expect(parseCitation(`/cases/c-1/financial?view=transactions&payment=${ID}`)).toBeNull() // a case id is a uuid
    const caseId = "9a9a9a9a-1b1b-4c1c-8d1d-2e2e2e2e2e2e"
    expect(parseCitation(`/cases/${caseId}/financial?view=transactions&payment=${ID}`)).toMatchObject({
      scheme: "txn", target: ID, legacy: true, linkedCaseId: caseId })
    expect(parseCitation(`rec://${ID}#Body`)).toMatchObject({ scheme: "rec", target: ID, field: "Body" })
    expect(parseCitation("txn://nope")).toBeNull()
    expect(parseCitation("https://example.com")).toBeNull()
    expect(parseCitation("javascript:alert(1)")).toBeNull()
  })

  it("lists each citation of a text once", () => {
    expect(citationHrefs(`[a](txn://${ID}) [b](txn://${ID}) [c](doc://x.pdf/2) [w](https://example.com)\n\n[d]: doc://${ID}/3`))
      .toEqual([`txn://${ID}`, "doc://x.pdf/2", `doc://${ID}/3`])
  })

  it("reads entity://<graph key> and opens it on the Graph page", () => {
    expect(parseCitation("entity://harold-vint")).toEqual({ scheme: "entity", href: "entity://harold-vint", target: "harold-vint" })
    expect(parseCitation("entity://Harold%20Vint")?.target).toBe("Harold Vint")
    expect(parseCitation("entity://")).toBeNull()
    expect(citationHrefs("[Vint](entity://harold-vint)")).toEqual(["entity://harold-vint"])
    expect(entityPath("c1", "Harold Vint")).toBe("/cases/c1/graph?entity=Harold+Vint")
  })
})

describe("citations as words", () => {
  it("shows a summary's citation links as their words in a one-line preview", () => {
    const summary = "Night guard on duty ([marsh-police-interview-2024-06-12.pdf, p.1](doc://marsh-police-interview-2024-06-12.pdf/1))."
    expect(citationsAsWords(summary)).toBe("Night guard on duty (marsh-police-interview-2024-06-12.pdf, p.1).")
    expect(citationsAsWords("Paid [txn](txn://5c1a2b3c-0000-4000-8000-000000000001) and [site](https://x.org)"))
      .toBe("Paid txn and [site](https://x.org)")
  })
})
