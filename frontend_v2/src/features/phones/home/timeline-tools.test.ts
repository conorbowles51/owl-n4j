import { describe, expect, it } from "vitest"
import { countsByPhone, formatApps, goToDay, parseApps, timeBounds, toggleApp, wallInstant } from "./timeline-tools"

describe("the phones timeline's controls", () => {
  it("reads a From and To time in the case's zone, to the end of the To minute", () => {
    expect(new Date(wallInstant("2024-05-03", "23:15", "America/New_York")).toISOString()).toBe("2024-05-04T03:15:00.000Z")
    expect(new Date(wallInstant("2024-01-03", "23:15", "America/New_York")).toISOString()).toBe("2024-01-04T04:15:00.000Z")
    expect(timeBounds({ from: "2024-05-03", to: "2024-05-04" }, "23:00", "04:00", "America/New_York")).toEqual({
      from_instant: "2024-05-04T03:00:00.000Z", to_instant: "2024-05-04T08:00:59.999Z",
    })
    expect(timeBounds({ from: "2024-05-03", to: "2024-05-04" }, null, "25:00", "UTC")).toEqual({ from_instant: null, to_instant: null })
    expect(timeBounds(null, "23:00", "04:00", "UTC")).toEqual({ from_instant: null, to_instant: null })
  })

  it("goes to the day asked for, else the next day with records, and says so", () => {
    const days = ["2024-05-01", "2024-05-03", "2024-05-09"]
    expect(goToDay(days, "2024-05-03")).toEqual({ day: "2024-05-03", words: null })
    expect(goToDay(days, "2024-05-04")).toEqual({ day: "2024-05-09", words: "Nothing on 2024-05-04. This is the next day with records, 2024-05-09." })
    expect(goToDay(days, "2025-01-01").day).toBe("2024-05-09")
    expect(goToDay([], "2025-01-01").day).toBeNull()
  })

  it("keeps the Apps choice in the address, with the app not named in the report", () => {
    const apps = toggleApp(toggleApp([], "WhatsApp"), null)
    expect(formatApps(apps)).toBe("WhatsApp,-")
    expect(parseApps(formatApps(apps))).toEqual(["WhatsApp", null])
    expect(parseApps(formatApps(["Facebook Messenger"]))).toEqual(["Facebook Messenger"])
    expect(formatApps(toggleApp(["WhatsApp"], "WhatsApp"))).toBeNull()
  })

  it("counts the rows shown under each phone from the index", () => {
    expect([...countsByPhone([{ key: "p1", count: 3 }, { key: "p2", count: 0 }])]).toEqual([["p1", 3], ["p2", 0]])
    expect(countsByPhone(undefined).size).toBe(0)
  })
})
