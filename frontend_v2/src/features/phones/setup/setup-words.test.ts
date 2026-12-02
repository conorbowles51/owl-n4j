import { describe, expect, it } from "vitest"
import type { Profile } from "../schemas"
import { investigatorNeeds, phoneStatus, technicalNeeds } from "./setup-words"

type Need = Profile["needs"][number]
const need = (kind: string, who: "investigator" | "system_owner", waits: boolean): Need => ({ kind, who, waits, words: kind, link: null } as unknown as Need)

describe("Set up separates investigators' decisions from the system owner's (users' notes, 1 Dec)", () => {
  const needs = [need("owner", "investigator", true), need("zone", "investigator", false), need("readings", "system_owner", false)]

  it("puts readings and mappings in the system owner's part and decisions about the evidence in the investigators'", () => {
    expect(investigatorNeeds(needs).map((n) => n.kind)).toEqual(["owner", "zone"])
    expect(technicalNeeds(needs).map((n) => n.kind)).toEqual(["readings"])
  })

  it("keeps an item with no owner named in the investigators' part, so nothing is hidden", () => {
    expect(investigatorNeeds([{ kind: "new", words: "x", link: null } as unknown as Need])).toHaveLength(1)
  })

  it("counts only what waits for an investigator in a phone's status", () => {
    const p = { verdict: { word: "Read in full" }, needs, needs_person: 1 } as unknown as Profile
    expect(phoneStatus(p)).toEqual({ word: "1 to settle", tone: "todo" })
    expect(phoneStatus({ ...p, needs_person: 0 } as Profile)).toEqual({ word: "Ready", tone: "ready" })
  })
})
