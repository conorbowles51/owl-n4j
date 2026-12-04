import { describe, expect, it } from "vitest"
import { buildMonths, levelOf, openingDay, spanWords, type PhoneShape } from "./day-calendar"

const d = (day: string, count: number) => ({ day, header: day, count, by_kind: {}, link: "" })

describe("Day by day's calendar", () => {
  it("has a cell for every day from the first to the last, across months, and leaves the rest blank", () => {
    const m = buildMonths([d("2024-01-30", 2), d("2024-02-02", 8)], "2024-01-30", "2024-02-02")
    expect(m.map((x) => x.key)).toEqual(["2024-01", "2024-02"])
    expect(m[0].cells.filter((c) => c.day).map((c) => c.day)).toEqual(["2024-01-30", "2024-01-31"])
    expect(m[1].cells.filter((c) => c.day).map((c) => c.day)).toEqual(["2024-02-01", "2024-02-02"])
    expect(m[1].cells[1]).toMatchObject({ day: "2024-02-02", n: 8, level: 4, label: "Feb 2, 2024: 8 records" })
    expect(m[1].cells[0]).toMatchObject({ n: 0, level: 0, label: "Feb 1, 2024: nothing recorded" })
    // February 29, 2024 exists, 30 February never does
    const feb = buildMonths([], "2024-02-01", "2024-02-29")[0]
    expect(feb.cells[28].day).toBe("2024-02-29")
    expect(feb.cells[29].level).toBe(-1)
  })

  it("shades by quarters of the busiest day", () => {
    expect([0, 1, 26, 51, 76, 100].map((n) => levelOf(n, 100))).toEqual([0, 1, 2, 3, 4, 4])
  })

  it("names an empty stretch in a few words", () => {
    expect(spanWords("2024-03-18", "2024-03-26")).toBe("March 18 to 26")
    expect(spanWords("2024-02-28", "2024-03-03")).toBe("Feb 28 to Mar 3")
    expect(spanWords("2023-12-30", "2024-01-02")).toBe("Dec 30, 2023 to Jan 2, 2024")
  })

  it("opens on the day asked for, else the busiest", () => {
    const shape = { busiest_days: [d("2024-02-02", 8)] } as unknown as PhoneShape
    expect(openingDay(null, shape, "2024-01-30")).toBe("2024-02-02")
    expect(openingDay("2024-01-31", shape, "2024-01-30")).toBe("2024-01-31")
    expect(openingDay(null, undefined, "2024-01-30")).toBe("2024-01-30")
  })
})
