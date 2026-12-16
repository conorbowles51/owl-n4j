import { citationHref } from "./judgements"

export function evidenceUrl(caseId: string, matterId: string, extra = "") {
  return `/api/financial/evidence-parts${extra}?case_id=${encodeURIComponent(caseId)}&matter_id=${encodeURIComponent(matterId)}`
}

export function hrefFor(caseId: string, cite: string | null) {
  if (!cite) return null
  if (cite.startsWith("/")) return cite
  return citationHref(caseId, cite)
}

export function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error)
}
