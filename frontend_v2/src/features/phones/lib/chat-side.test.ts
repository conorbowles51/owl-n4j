import { describe, expect, it } from "vitest"
import type { StreamRow } from "../schemas"
import { attachmentKind, chatMarks, chatSide, READING_FLAGS } from "./chat-side"

const label = (is_owner: boolean) => ({ identity_key: is_owner ? "o" : "x", name: is_owner ? "Owner" : "Synthetic B", name_basis: "name_in_record" as const, identifier: null, is_owner, owner_basis: null, case_names: [] })
const row = (over: Partial<StreamRow> = {}): StreamRow =>
  ({
    event_uid: "ev1", record_uid: "r1", kind: "message", phone: { extraction_id: "e1", label: "C1" }, app: "WhatsApp", thread: null,
    direction: "unknown", time: { instant: null, row: "", full: "", offset_present: false }, from: null, to: [], body: "x", subject: null, call: null,
    attachments: [], flags: [], copies: { count: 1, record_uids: ["r1"], apps: ["WhatsApp"] }, owner_read: { date_read: null, date_played: null },
    interpretation_level: "applied_unconfirmed", line: "", ...over,
  }) as StreamRow

describe("chatSide", () => {
  it("follows the recorded direction", () => {
    expect(chatSide(row({ direction: "outgoing", from: label(false) }))).toBe("owner")
    expect(chatSide(row({ direction: "incoming", from: label(true) }))).toBe("other")
  })
  it("takes the side from the sender when the report records no direction (WhatsApp incoming)", () => {
    expect(chatSide(row({ direction: "unknown", from: label(false) }))).toBe("other")
    expect(chatSide(row({ direction: "unknown", from: label(true) }))).toBe("owner")
  })
  it("puts a message with neither in the middle", () => {
    expect(chatSide(row({ direction: "unknown", from: null }))).toBe("unknown")
  })
})

describe("chatMarks", () => {
  it("turns the reading label into one quiet mark, never a badge", () => {
    const m = chatMarks(row({ flags: ["Mapped by the system, not yet confirmed"] }))
    expect(m.reading).toBe(READING_FLAGS["Mapped by the system, not yet confirmed"])
    expect(m.badges.map((b) => b.words)).not.toContain("Mapped by the system, not yet confirmed")
  })
  it("marks a deleted message with a small mark explained in words", () => {
    const d = chatMarks(row({ flags: ["Deleted"] })).deleted
    expect(d?.mark).toBe("Deleted")
    expect(d?.words).toMatch(/^Deleted on the phone, recovered by the extraction\..*nothing for you to do/)
  })
  it("shows nothing for a deletion state the report leaves unknown (lx-walkfix B)", () => {
    const m = chatMarks(row({ flags: ["Deletion state unknown"] }))
    expect(m.deleted).toBeNull()
    expect(m.badges).toEqual([])
  })
  it("leaves file outcomes to the attachment and keeps other labels", () => {
    const m = chatMarks(row({ attachments: [{ file_uid: null, filename: "a.opus", category: "Audio", verification: "missing", mechanism: "x" }], copies: { count: 2, record_uids: ["r1", "r2"], apps: ["WhatsApp"] } }))
    expect(m.badges.map((b) => b.words)).toEqual(["Found 2 times"])
  })
})

describe("attachmentKind", () => {
  it("reads the kind from the category or the name", () => {
    expect(attachmentKind({ category: null, filename: "PTT-20240609-0001.opus" })).toBe("audio")
    expect(attachmentKind({ category: "Image", filename: null })).toBe("image")
    expect(attachmentKind({ category: null, filename: "clip.MP4" })).toBe("video")
    expect(attachmentKind({ category: null, filename: "contact.vcf" })).toBe("file")
  })
})
