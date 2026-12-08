import { describe, expect, it } from "vitest"
import { legendAsksNothing } from "./legend-words"

describe("legendAsksNothing", () => {
  it("speaks of the colours only, and says nothing while a file failed or a phone report needs someone", () => {
    expect(legendAsksNothing([{ status: "processed" }, { status: "unprocessed" }], false)).toBe("The colours ask nothing of you.")
    expect(legendAsksNothing([{ status: "processed" }, { status: "failed" }], false)).toBeNull()
    expect(legendAsksNothing([{ status: "processed" }], true)).toBeNull()
  })
})
