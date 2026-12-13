import { describe, expect, it } from "vitest"
import { phonesTimelineHref } from "./phones-timeline-href"

describe("the case Timeline's link to the phones timeline (cf-phonetime)", () => {
  it("opens every phone, for the Timeline's dates when both are set", () => {
    expect(phonesTimelineHref("c 1", null, null)).toBe("/cases/c%201/phones?all=1")
    expect(phonesTimelineHref("c1", "2024-05-01", "2024-05-03T23:59")).toBe("/cases/c1/phones?all=1&from=2024-05-01&to=2024-05-03")
    expect(phonesTimelineHref("c1", "2024-05-01", null)).toBe("/cases/c1/phones?all=1")
  })
})
