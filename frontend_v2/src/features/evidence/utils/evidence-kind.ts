/**
 * What a folder or file holds, for its colour on the Evidence list (lx-style, Neil 2 Nov: mock2 #11). The word is
 * always shown beside the colour. A file the bank-file check calls a bank file is "Statements"; otherwise the kind
 * comes from the folder's or file's own name, and the tag says so on hover. Nothing here changes how a file is
 * processed.
 */
import type { FileRoute } from "../hooks/use-route-checks"

export type EvidenceKind = "Statements" | "Phone" | "Document"

export const EVIDENCE_KIND_TONE: Record<EvidenceKind, { text: string; edge: string; border: string }> = {
  Statements: { text: "text-source-1", edge: "hsl(var(--source-1))", border: "border-source-1" },
  Phone: { text: "text-source-4", edge: "hsl(var(--source-4))", border: "border-source-4" },
  Document: { text: "text-source-3", edge: "hsl(var(--source-3))", border: "border-source-3" },
}

/** The hover text of a kind's coloured edge or icon: what the colour means (lx-guidequiet E). */
export function kindHover(kind: { kind: EvidenceKind; basis: string }): string {
  return `${kind.kind}: the edge colour shows what this holds (${kind.basis.toLowerCase()}). Nothing for you to do.`
}

const STATEMENTS = /(^|[^a-z])(bank|statements?|statm|financial)([^a-z]|$)/i
// "Statement" alone also names witness, opening and settlement statements. Once a file has been read and the
// statement reader did not take it, the word counts only beside an account or period word, or a year and month.
const BANK_WORDS = /(^|[^a-z])(bank|statm|financial)([^a-z]|$)/i
const STATEMENT_WORD = /(^|[^a-z])(e-?)?statements?([^a-z]|$)/i
const STATEMENT_CONTEXT =
  /(^|[^a-z])(accounts?|annual|monthly|quarterly|q[1-4]|checking|savings|card|credit|loan|mortgage|ira|401k|brokerage|investment|retirement|jan|january|feb|february|mar|march|apr|april|may|jun|june|jul|july|aug|august|sep|sept|september|oct|october|nov|november|dec|december)([^a-z]|$)/i
const STATEMENT_YEAR_MONTH = /statements?[ _.-]*\d{4}[ _.-]?\d{2}|\d{4}[ _.-]?\d{2}([ _.-]?\d{2})?[ _.-]*statements?/i

function namesAStatementAfterReading(name: string): boolean {
  return (
    BANK_WORDS.test(name) ||
    (STATEMENT_WORD.test(name) && (STATEMENT_CONTEXT.test(name) || STATEMENT_YEAR_MONTH.test(name)))
  )
}

/** What the file's reading says, when the list has it: whether it was read, and whether the statement reader took
 * it into Financial. */
export interface FileReading {
  processed: boolean
  inFinancial?: boolean
}
const PHONE = /(messages|phone|device|cellebrite|ufdr|extraction)/i
const DOCUMENT = /\.(pdf|docx?|rtf|odt|txt)$/i

export function evidenceKind(
  name: string,
  route?: FileRoute,
  reading?: FileReading,
): { kind: EvidenceKind; basis: string } | null {
  if (route?.outcome === "native") return { kind: "Statements", basis: "The bank-file check reads this as a bank file" }
  if (reading?.inFinancial) return { kind: "Statements", basis: "The statement reader read this into Financial" }
  const statementName = reading?.processed && reading.inFinancial === false
    ? namesAStatementAfterReading(name)
    : STATEMENTS.test(name)
  if (statementName) return { kind: "Statements", basis: "From the name" }
  if (PHONE.test(name)) return { kind: "Phone", basis: "From the name" }
  if (DOCUMENT.test(name)) return { kind: "Document", basis: "From the file type" }
  return null
}
