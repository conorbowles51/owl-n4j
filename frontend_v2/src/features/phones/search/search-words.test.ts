import { describe, expect, it } from "vitest"
import { hitWhenWords, usableInstant } from "./search-words"

/** A hit's date in words (pd-search, check 14: every hit shows its date). Invented data only. */
describe("a hit's date", () => {
  const fmt = (iso: string) => `at ${iso.slice(0, 10)}`
  it("shows a real date", () => {
    expect(hitWhenWords("2024-03-12T14:14:00Z", fmt)).toBe("at 2024-03-12")
  })
  it("never shows a report's year-1 placeholder as a date, and keeps what the report gave in view", () => {
    expect(usableInstant("0001-01-01T04:56:02Z")).toBe(false)
    expect(hitWhenWords("0001-01-01T04:56:02Z", fmt)).toBe("No usable date (the report gives 0001-01-01)")
  })
  it("says when no time is recorded", () => {
    expect(hitWhenWords(null, fmt)).toBe("No time recorded")
  })
})
