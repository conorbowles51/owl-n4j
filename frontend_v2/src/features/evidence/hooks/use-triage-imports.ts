import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"

export type TriageImport = {
  id: string
  bundle: string
  status: "pending" | "running" | "completed" | "failed" | "stopped"
  started_at: string
  finished_at: string | null
  progress: { total: number; completed: number; failed: number }
  error: string | null
  message: string | null
  refused: { path: string; reason: string }[]
  sent: number | null
  processing_problems: string[]
}

export type TriageImports = { available: boolean; bundles: { name: string; made_at: string }[]; imports: TriageImport[] }

export const triageImportsKey = (caseId: string) => ["triage-imports", caseId]

/** Whether this installation imports from triage, what is waiting, and this case's imports. Follows a running one. */
export function useTriageImports(caseId: string, watching: boolean) {
  return useQuery({
    queryKey: triageImportsKey(caseId),
    queryFn: () => fetchAPI<TriageImports>(`/api/triage-import?${new URLSearchParams({ case_id: caseId })}`),
    staleTime: watching ? 0 : Infinity,
    retry: false,
    refetchInterval: (query) =>
      watching && query.state.data?.imports.some((i) => i.status === "pending" || i.status === "running") ? 2000 : false,
  })
}
