import { describe, expect, it } from "vitest"

import { evidenceKind } from "./evidence-kind"

const read = { processed: true, inFinancial: false }

describe("evidenceKind", () => {
  it("does not call a read settlement or witness statement a bank statement (m121415503312195)", () => {
    for (const name of [
      "abelard-settlement-statement-delacroix.pdf",
      "abelard-settlement-statements-2025.pdf",
      "Jayla's Statement.pdf",
      "2026.03.28 - (1) Opening statement for Monday.pdf",
    ]) {
      expect(evidenceKind(name, undefined, read)).toEqual({ kind: "Document", basis: "From the file type" })
    }
  })

  it("keeps bank statements the reader has not taken, by their account or period words", () => {
    for (const name of [
      "2025.03.31 - SB - Account Statement Q1 2025.pdf",
      "2024.12.31 - SB - Annual Statement 2024.pdf",
      "2026.03.19 - (1) Feb statement Wells Fargo.pdf",
      "2022.11.01 - Mr Cooper Mortgage Loan Statement - 3521 Gwynns Place.pdf",
      "Statement_2024-03.pdf",
      "Chase bank 2023.pdf",
    ]) {
      expect(evidenceKind(name, undefined, read)?.kind).toBe("Statements")
    }
  })

  it("follows the statement reader, and the name alone before a file is read", () => {
    expect(evidenceKind("scan-0042.pdf", undefined, { processed: true, inFinancial: true })).toEqual({
      kind: "Statements",
      basis: "The statement reader read this into Financial",
    })
    expect(evidenceKind("abelard-settlement-statement-delacroix.pdf", undefined, { processed: false })?.kind).toBe(
      "Statements",
    )
    expect(evidenceKind("statements")?.kind).toBe("Statements")
  })
})
