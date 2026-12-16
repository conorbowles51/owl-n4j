import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import type { Reading, ReadingItem } from "./reading"

const BASE = "/api/evidence-readings"

export function momentUrl(evidenceId: string, ms: number, width: 160 | 320 | 960 = 320) {
  return `${BASE}/${evidenceId}/moment?${new URLSearchParams({ ms: String(Math.max(0, Math.round(ms))), width: String(width) })}`
}

export function useReading(evidenceId: string) {
  return useQuery({
    queryKey: ["evidence-reading", evidenceId],
    queryFn: ({ signal }) => fetchAPI<{ reading: Reading | null }>(`${BASE}/${evidenceId}`, { signal }),
    select: (answer) => answer.reading,
    staleTime: 60_000,
    retry: false,
  })
}

export interface ReviewNote {
  verdict: "confirmed" | "corrected" | "withdrawn"
  words: string | null
  by: string | null
  at: string | null
}

export function useItemHistory(evidenceId: string, itemId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["evidence-reading-history", evidenceId, itemId],
    enabled,
    queryFn: ({ signal }) =>
      fetchAPI<{ reviews: ReviewNote[] }>(`${BASE}/${evidenceId}/items/${encodeURIComponent(itemId)}/history`, { signal }),
    retry: false,
  })
}

export function useReviewItem(evidenceId: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ itemId, verdict, words }: { itemId: string; verdict: "confirm" | "correct" | "withdraw"; words?: string }) =>
      fetchAPI<{ item: ReadingItem }>(`${BASE}/${evidenceId}/items/${encodeURIComponent(itemId)}/review`, {
        method: "POST",
        body: { verdict, words },
      }),
    onSuccess: () => {
      // a correction changes what search finds
      for (const key of ["evidence-reading", "evidence-reading-history", "evidence-text-search", "evidence-text-matches"])
        void client.invalidateQueries({ queryKey: [key] })
    },
  })
}
