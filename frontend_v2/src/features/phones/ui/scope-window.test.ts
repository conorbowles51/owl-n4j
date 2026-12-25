import { describe, expect, it } from "vitest"
import { paramsToScopeIds } from "./scope"

describe("Map, Timeline and Media dates from a link (live 25 Dec: /map?window=2024-03-13..2024-03-13 showed every position)", () => {
  it("reads the older window=from..to form", () => {
    expect(paramsToScopeIds("?window=2024-03-13..2024-03-13").window).toEqual({ from: "2024-03-13", to: "2024-03-13" })
  })
  it("prefers from and to, and reads nothing from a half-written window", () => {
    expect(paramsToScopeIds("?window=2024-03-13..2024-03-14&from=2024-01-02&to=2024-01-03").window).toEqual({ from: "2024-01-02", to: "2024-01-03" })
    expect(paramsToScopeIds("?window=2024-03-13").window).toBeNull()
  })
  it("the screens' own form round-trips", () => {
    expect(paramsToScopeIds("?from=2024-03-13&to=2024-03-14").window).toEqual({ from: "2024-03-13", to: "2024-03-14" })
  })
})
