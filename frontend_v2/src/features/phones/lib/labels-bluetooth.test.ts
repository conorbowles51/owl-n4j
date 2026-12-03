import { describe, expect, it } from "vitest"
import { identifierText, labelText } from "./labels"

describe("Bluetooth identities in plain words", () => {
  it("says what the value is", () => {
    expect(identifierText({ kind: "other", subkind: "bluetooth_address", display: "0A:1B:2C:3D:4E:5F" } as never)).toBe(
      "Bluetooth address 0A:1B:2C:3D:4E:5F")
    expect(identifierText({ kind: "other", subkind: "bluetooth_name", display: "Synthetic Handset" } as never)).toBe(
      "Bluetooth name Synthetic Handset")
    expect(identifierText({ kind: "phone", subkind: null, display: "+1 202-555-0100" } as never)).toBe("+1 202-555-0100")
  })
})

describe("the app's system sender (lx-walkfix E)", () => {
  it("keeps the report's word and says what it is, as the server does", () => {
    expect(identifierText({ kind: "app_user", subkind: null, display: "System Message" } as never)).toBe("System Message (the app's own notices)")
  })
  it("names the sender once on a message line, never System Message (System Message (...))", () => {
    const sys = { kind: "app_user", subkind: null, display: "System Message" }
    expect(labelText({ name: "System Message", identifier: sys, is_owner: false } as never)).toBe("System Message (the app's own notices)")
    expect(labelText({ name: null, identifier: sys, is_owner: false } as never)).toBe("System Message (the app's own notices)")
    expect(labelText({ name: "Synthetic Ana", identifier: { kind: "app_user", subkind: null, display: "ana1" }, is_owner: false } as never)).toBe("Synthetic Ana (app id ana1)")
  })
})

describe("an app account names its app (lx-walkfix 3 Dec)", () => {
  it("reads the app from the account's key when the field word is only 'id', as the server does", () => {
    const id = { kind: "app_user", subkind: "id", app: "snapchat", display: "99999999-8888-4777-8666-555555555555" }
    expect(identifierText(id as never)).toBe("Snapchat id 99999999-8888-4777-8666-555555555555")
    expect(identifierText({ ...id, app: "unknown-app" } as never)).toBe("app id 99999999-8888-4777-8666-555555555555")
  })
})
