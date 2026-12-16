import { describe, expect, it } from "vitest"
import { partyOf, readSchedule, waysInUrl } from "./ways-in"

describe("ways in", () => {
  it("reads a copied schedule and hands back every line it could not read", () => {
    const read = readSchedule("a. Transfers to Dale\t28,200.00\nPayments, March to December 2025\n\nCash $500\nChecks 1250.5")
    expect(read.lines).toEqual([
      { text: "a. Transfers to Dale", amount: "28,200.00" },
      { text: "Cash", amount: "500" },
      { text: "Checks", amount: "1250.5" },
    ])
    expect(read.without).toEqual(["Payments, March to December 2025"])
  })

  it("names a linked person by id and everyone else by the printed name", () => {
    expect(partyOf("party:p1", "Dale")).toEqual({ party_id: "p1" })
    expect(partyOf("party:p1 + party:p2", "Dale and Edith")).toEqual({ name: "Dale and Edith" })
    expect(partyOf("name:dale", "Dale")).toEqual({ name: "Dale" })
  })

  it("leaves empty parameters out of the address", () => {
    expect(waysInUrl("c1", "person", { party_id: null, name: "A & B" })).toBe("/api/financial/ways-in/person?case_id=c1&name=A+%26+B")
  })
})
