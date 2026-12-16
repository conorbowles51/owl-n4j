import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"

/** Loupe's suggestions are read (and rebuilt if the case changed) before a person's or an account's page is, so both
 * show the same ones. */
export function useSuggestionsReady(caseId: string) {
  const q = useQuery({
    queryKey: ["financial-matters", caseId, "suggestions-ready"],
    queryFn: async () => {
      await fetchAPI(`/api/financial/matters/suggestions?${new URLSearchParams({ case_id: caseId })}`)
      return true
    },
    staleTime: 60_000,
    retry: false,
  })
  return { ready: q.isFetched, failed: q.isError }
}
