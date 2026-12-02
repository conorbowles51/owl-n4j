import { describe, expect, it } from "vitest"
import type { StreamRow } from "../schemas"
import { offersTranslation } from "./translation-offer"

const row = (over: Partial<StreamRow>) => ({ kind: "message", body: "Y que ases", from: null, ...over }) as StreamRow
const system = { identity_key: "app:whatsapp:id:System Message", name: null, name_basis: "none", identifier: { kind: "app_user", display: "System Message" }, is_owner: false, owner_basis: null, case_names: [] }

describe("offersTranslation (lx-walkfix F)", () => {
  it("offers a translation for words a person wrote", () => {
    expect(offersTranslation(row({}))).toBe(true)
    expect(offersTranslation(row({ body: "Call me now" }))).toBe(true)
  })
  it("offers none for a call notice written as a message, a system line, a call or an empty message", () => {
    for (const body of ["Incoming Call", "Outgoing Call", "Missed video call", " missed voice call "]) expect(offersTranslation(row({ body }))).toBe(false)
    expect(offersTranslation(row({ from: system as unknown as StreamRow["from"] }))).toBe(false)
    expect(offersTranslation(row({ kind: "call", body: "Llamada" }))).toBe(false)
    expect(offersTranslation(row({ body: "  " }))).toBe(false)
  })
})
