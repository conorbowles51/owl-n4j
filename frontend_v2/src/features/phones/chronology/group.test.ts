import { describe, expect, it } from "vitest"
import { groupRows, runWords } from "./group"
import type { ChronoItem } from "./chrono-api"

function item(uid: string, kind: ChronoItem["kind"], row: string, what = "Location Home", phone = "p1"): ChronoItem {
  return {
    uid, record_uid: uid, source: kind === "messages" ? "comm" : "other", kind, kind_label: kind, phone: { extraction_id: phone, label: "Phone 1" },
    time: { instant: null, row, full: row, offset_present: true }, app: null, direction: null, who: null, what, thread: null,
    attachments: 0, deleted: false, model_type: null, where: null, on_case_timeline: null,
  }
}

describe("groupRows", () => {
  it("folds a run of three or more places on one phone and keeps every record once", () => {
    const items = [item("a", "messages", "9:00 AM"), item("b", "locations", "9:01 AM"), item("c", "locations", "9:02 AM"),
      item("d", "locations", "9:05 AM"), item("e", "navigation", "9:06 AM"), item("f", "locations", "9:07 AM")]
    const rows = groupRows(items)
    expect(rows.map((r) => r.type)).toEqual(["one", "run", "one", "one"])
    const uids = rows.flatMap((r) => (r.type === "one" ? [r.item.uid] : r.items.map((i) => i.uid)))
    expect(uids).toEqual(["a", "b", "c", "d", "e", "f"])
  })
  it("starts a new run when the phone changes", () => {
    const rows = groupRows([item("a", "locations", "1"), item("b", "locations", "2"), item("c", "locations", "3", "x", "p2")], 2)
    expect(rows.map((r) => r.type)).toEqual(["run", "one"])
  })
  it("says the place when every record names the same one", () => {
    const run = [item("a", "locations", "9:01 AM"), item("b", "locations", "9:40 AM")]
    expect(runWords(run)).toEqual({ title: "2 place records: Location Home", span: "9:01 AM to 9:40 AM" })
    expect(runWords([...run, item("c", "locations", "9:50 AM", "Location Work")]).title).toBe("3 place records")
  })
})
