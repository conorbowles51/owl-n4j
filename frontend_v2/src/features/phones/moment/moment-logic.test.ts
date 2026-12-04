import { describe, expect, it } from "vitest"
import { instantOf, momentAddress, readAddress, timelineRecords, timeOf, windowOf } from "./moment-logic"

describe("Around a moment's address and window", () => {
  it("reads the moment and how long either side, and still opens the old from/to addresses on their middle", () => {
    expect(readAddress(new URLSearchParams("at=2024-01-12T14:31:00Z&either=30&phones=a,b&from_record=r9"))).toEqual({ at: "2024-01-12T14:31:00Z", either: "30", phones: ["a", "b"], fromRecord: "r9" })
    expect(readAddress(new URLSearchParams("from=2024-01-12T13:00:00Z&to=2024-01-12T15:00:00Z"))).toEqual({ at: "2024-01-12T14:00:00.000Z", either: "60", phones: [], fromRecord: null })
    expect(readAddress(new URLSearchParams("")).at).toBeNull()
    expect(readAddress(new URLSearchParams("at=nonsense")).at).toBeNull()
    expect(momentAddress("c1", { at: "2024-01-12T14:31:00Z", either: "day", phones: [], fromRecord: null })).toBe("/cases/c1/phones/moment?at=2024-01-12T14%3A31%3A00Z&either=day")
  })

  it("the whole day is the day in the zone shown; minutes are either side of the moment", () => {
    expect(windowOf("2024-01-12T14:31:00Z", "120", "UTC")).toEqual({ from: "2024-01-12T12:31:00.000Z", to: "2024-01-12T16:31:00.000Z" })
    expect(windowOf("2024-01-12T03:00:00Z", "day", "America/New_York")).toEqual({ from: "2024-01-11T05:00:00.000Z", to: "2024-01-12T05:00:00.000Z" })
  })

  it("the picker's day and time are read in the zone shown, both ways", () => {
    const at = instantOf("2024-01-12", "09:31", "America/New_York")
    expect(at).toBe("2024-01-12T14:31:00.000Z")
    expect(timeOf(at!, "America/New_York")).toBe("09:31")
    expect(timeOf("2024-01-12T23:05:00Z", "UTC")).toBe("23:05")
    expect(instantOf("", "09:31", "UTC")).toBeNull()
  })

  it("adds each message, call and place once, never a stretch of not recording", () => {
    const r = (kind: string, uids: string[]) => ({ kind, at: "x", on: [], app: null, who: null, text: "", deleted_on: [], record_uids: uids }) as never
    expect(timelineRecords([r("message", ["a", "b"]), r("place", ["c"]), r("not_recording", []), r("call", ["a"])])).toEqual(["a", "c"])
  })
})
