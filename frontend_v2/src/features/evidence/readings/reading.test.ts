import { describe, expect, it } from "vitest"
import { boxesAt, BOX_GROUPS, clock, gapsOf, itemAtBox, rowsOf, wordsNow, type Reading } from "./reading"
import { CLIP } from "./reading.fixture"

const all = new Set(BOX_GROUPS)

describe("the list", () => {
  it("is in time order, with one line for an object seen on stills next to each other", () => {
    const rows = rowsOf(CLIP)
    expect(rows.map((row) => row.start ?? -1)).toEqual([...rows.map((row) => row.start ?? -1)].sort((a, b) => a - b))
    const cars = rows.filter((row) => row.words === "car")
    expect(cars.map((row) => [row.start, row.end, row.items.length])).toEqual([[0, 10_000, 2], [40_000, 41_000, 1]])
    expect(cars[0].item.id).toBe("objects-1:2") // the surest
  })
  it("puts plates in a group of their own and leaves the search vectors out", () => {
    const groups = new Set(rowsOf(CLIP).map((row) => row.group))
    expect(groups.has("plates")).toBe(true)
    expect(rowsOf(CLIP).some((row) => row.layer.kind === "embedding")).toBe(false)
  })
})

describe("the boxes", () => {
  it("are drawn at the frame they were read from and not elsewhere, but the camera's own line stays", () => {
    const at = (ms: number) => boxesAt(CLIP, all, ms).map((box) => box.key).sort()
    expect(at(5_000)).toEqual(["objects-1:2", "ocr-1:1", "ocr-2:1"])
    expect(at(7_000)).toEqual(["ocr-1:1"])
  })
  it("follow a person by their sightings", () => {
    const box = boxesAt(CLIP, new Set(["people"] as const), 20_250)[0]
    expect(box.box).toEqual([0.2, 0.2, 0.3, 0.6])
  })
  it("can be switched off by group", () => {
    expect(boxesAt(CLIP, new Set(["ocr"] as const), 5_000).map((box) => box.group)).toEqual(["ocr"])
  })
  it("give the item of a search hit", () => {
    expect(itemAtBox(CLIP, [0.02, 0.93, 0.41, 0.98])).toBe("ocr-1:1")
    expect(itemAtBox(CLIP, [0.5, 0.5, 0.6, 0.6])).toBeNull()
  })
})

it("shows a person's words in the place of the reader's", () => {
  expect(wordsNow("ocr", { id: "a", anchor: {}, text: "12-D-1234", review: { verdict: "corrected", words: "12-D-1284", by: "A", at: null } })).toBe("12-D-1284")
  expect(wordsNow("ocr", { id: "a", anchor: {}, text: "12-D-1234", review: { verdict: "confirmed", words: null, by: "A", at: null } })).toBe("12-D-1234")
})

it("says what was not read", () => {
  expect(gapsOf(CLIP)).toEqual([{ id: "sound-1", state: "failed", words: "Sounds: The sound reader is not running." }])
  expect(gapsOf({ ...CLIP, layers: [] } as Reading)).toEqual([])
})

it("writes the time of day of the recording", () => {
  expect([clock(0), clock(75_400), clock(3_725_000)]).toEqual(["00:00", "01:15", "1:02:05"])
})
