import { describe, expect, it } from "vitest"
import { whoseMoney } from "./reaching"

const owner = (name: string) => ({ owners: [name], accounts: [] }) as unknown as Parameters<typeof whoseMoney>[0]

describe("whoseMoney", () => {
  it("gives a person's first name and keeps a business name", () => {
    expect(whoseMoney(owner("Edith Varga (synthetic)"))).toBe("Edith's")
    expect(whoseMoney(owner("Harrow Lane Dental Supply LLC"))).toBe("Harrow Lane Dental Supply LLC's")
  })

  it("keeps a description typed for the owner whole", () => {
    expect(whoseMoney(owner("her clients"))).toBe("her clients'")
    expect(whoseMoney(owner("her late husband"))).toBe("her late husband's")
  })
})
