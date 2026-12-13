import { describe, expect, it } from "vitest"
import { lookedUpFromWords, pointKind, splitByKind } from "./point-kind"

describe("map point kinds (cf-map)", () => {
  it("never calls an unstamped graph pin recorded; an unstamped photo pin is recorded", () => {
    expect(pointKind({})).toBe("looked_up")
    expect(pointKind({ point_kind: "something else" })).toBe("looked_up")
    expect(pointKind({ evidence_file_id: "f1" })).toBe("recorded")
    expect(pointKind({ point_kind: "placed_by_person" })).toBe("placed_by_person")
  })

  it("keeps recorded and person-placed points apart from looked-up ones", () => {
    const { shown, lookedUp } = splitByKind([{ point_kind: "recorded" }, { point_kind: "looked_up" }, { point_kind: "placed_by_person" }, {}])
    expect(shown.map((p) => p.point_kind)).toEqual(["recorded", "placed_by_person"])
    expect(lookedUp).toHaveLength(2)
  })

  it("says the words a place was looked up from, unchanged, and where they are", () => {
    expect(lookedUpFromWords({ words: "CHANTI st", files: [{ name: "a.pdf", page: 4 }, { name: "b.pdf" }], files_total: 3 }))
      .toBe('From the words "CHANTI st" in a.pdf (page 4), b.pdf and 1 other file.')
    expect(lookedUpFromWords({ words: "12 Main St", files: [] })).toBe('From the words "12 Main St".')
    expect(lookedUpFromWords({ words: null, files: [{ name: "a.pdf" }] })).toBe("The words it was looked up from were not kept. They were read from a file: a.pdf.")
  })
})
