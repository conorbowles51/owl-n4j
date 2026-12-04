import { describe, expect, it } from "vitest"
import { partlyReadWords, weekNotRead } from "./together-api"

describe("a partly read phone on Several phones together", () => {
  const stop = { last_read_instant: "2024-03-02T15:00:00Z", last_read_day: "Saturday 2 March 2024", words: null, means: null }
  it("says where reading stopped without claiming nothing happened after it", () => {
    expect(partlyReadWords("PH2", stop)).toBe("PH2 is only partly read. The latest record Loupe read from it is from Saturday 2 March 2024, so later records may be missing.")
    expect(partlyReadWords("PH2", null)).toBe("PH2 is only partly read, so some of its records are not here.")
  })
  it("stripes only the weeks that start after the last record read", () => {
    expect(weekNotRead("2024-02-26T00:00:00", stop)).toBe(false) // the week holding 2 March
    expect(weekNotRead("2024-03-04T00:00:00", stop)).toBe(true)
    expect(weekNotRead("2024-03-04T00:00:00", null)).toBe(false)
  })
})
