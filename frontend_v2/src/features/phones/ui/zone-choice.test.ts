import { describe, expect, it } from "vitest"
import { COMMON_ZONES, otherZones, zoneExplanation, zoneMark, zoneOptionLabel, zoneState } from "./zone-choice"

describe("the case time zone control (users' notes, 1 Dec: times were shown in UTC)", () => {
  it("lists the common US zones first, Eastern first, then UTC", () => {
    expect(COMMON_ZONES.map((z) => z.label).slice(0, 2)).toEqual(["Eastern Time", "Central Time"])
    expect(COMMON_ZONES.at(-1)?.zone).toBe("UTC")
    expect(otherZones(["America/New_York", "Europe/London", "America/Detroit"], "America/Detroit")).toEqual(["America/Detroit", "Europe/London"])
  })

  it("names a zone the way the screen does, with the city when it is not the usual one", () => {
    expect(zoneOptionLabel("America/New_York")).toBe("Eastern Time")
    expect(zoneOptionLabel("America/Detroit")).toBe("Eastern Time (Detroit)")
    expect(zoneOptionLabel("Europe/Madrid")).toBe("Madrid time")
  })

  it("marks a proposed zone until a person confirms it, and says where it came from", () => {
    const proposed = { name: "America/New_York", basis: "proposed_from_reports", note: "Proposed from the phones' reports: 4 of 7 phones state Eastern Time; 3 state no time zone. Confirm it or choose another." }
    expect(zoneState(proposed)).toBe("proposed")
    expect(zoneMark(proposed)).toBe("From the phones’ reports")
    expect(zoneExplanation(proposed, null, null, true)).toBe(proposed.note)
    expect(zoneExplanation(proposed, null, null, false)).toMatch(/Someone who can edit this case can set it, on the phones’ Set up page\.$/)
    const chosen = { name: "America/New_York", basis: "case_setting", note: null }
    expect(zoneMark(chosen)).toBeNull()
    expect(zoneExplanation(chosen, "Ana Ruiz", "2026-12-01T10:00:00Z", true)).toBe("Chosen for this case by Ana Ruiz on 2026-12-01. Every phone screen, export and the case timeline use it.")
    expect(zoneMark({ name: "UTC", basis: "utc_default", note: null })).toBe("No case zone set yet")
    expect(zoneExplanation({ name: "UTC", basis: "utc_default", note: null }, null, null, true)).toBe("No time zone has been chosen for this case, so times are shown in UTC.")
  })

  it("has no em dash in any word it shows", () => {
    const all = [...COMMON_ZONES.map((z) => z.label), zoneExplanation({ name: "UTC", basis: "utc_default", note: null }, null, null, false)]
    for (const w of all) expect(w).not.toMatch(/\u2014/)
  })
})
