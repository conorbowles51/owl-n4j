import { describe, expect, it } from "vitest"
import { refitNeeded } from "./refit"

describe("refitNeeded", () => {
  it("refits when a filter leaves one item of many, and when the filter is cleared", () => {
    expect(refitNeeded(571, 1)).toBe(true)
    expect(refitNeeded(1, 571)).toBe(true)
  })
  it("leaves the view alone for a small change, an empty result and before the first fit", () => {
    expect(refitNeeded(571, 570)).toBe(false)
    expect(refitNeeded(10, 12)).toBe(false)
    expect(refitNeeded(571, 0)).toBe(false)
    expect(refitNeeded(0, 571)).toBe(false)
  })
})
