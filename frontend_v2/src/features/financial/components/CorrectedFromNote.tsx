import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import type { LedgerTransaction } from "../api"
import { correctedLine, type CorrectedFrom } from "../lib/card-edit"

/**
 * A corrected payment's statement reading, in its opened Details: an edit replaces the row and keeps the old one,
 * so the value the statement printed stays visible beside the corrected one. Same read and cache key as the
 * payment card's line (PaymentNamingPanel), so opening both costs one request.
 */
export function CorrectedFromNote({ caseId, row }: { caseId: string; row: LedgerTransaction }) {
  const history = useQuery({
    queryKey: ["ledger-source", caseId, row.key, "corrected-from"],
    staleTime: 60_000,
    retry: false,
    queryFn: ({ signal }) =>
      fetchAPI<{ corrected_from?: CorrectedFrom }>(
        `/api/financial/ledger/${encodeURIComponent(row.key)}/source?${new URLSearchParams({ case_id: caseId })}`,
        { signal }
      ),
  })
  const from = history.data?.corrected_from
  if (!from) return null
  const line = correctedLine(row, from)
  if (!line) return null
  const times = from.corrections.length
  return (
    <p role="note" aria-label="Corrected payment" data-testid="details-corrected">
      {line}
      {times > 1 ? ` · corrected ${times} times` : ""}
    </p>
  )
}
