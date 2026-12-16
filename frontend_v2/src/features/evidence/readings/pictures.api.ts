import { useInfiniteQuery, useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"

const BASE = "/api/evidence-readings/pictures"
export const PICTURES_A_PAGE = 48

export interface PictureHit {
  evidence_id: string
  name: string
  /** the still of a video, in ms; null for a photograph */
  ms: number | null
  closeness: number
  moments: number[]
}

export interface PictureHits {
  results: PictureHit[]
  total: number
  compared: number
  not_compared: number
  like_ms?: number | null
}

export interface CopyGroup {
  files: { evidence_id: string; name: string }[]
  same_bytes: boolean
  differ: { name: string; values: { evidence_id: string; printed: string | null }[] }[]
}

export type Asked = { q: string } | { like: string; ms?: number }

/** How many pictures and stills of the case can be searched. */
export function usePictureStatus(caseId: string | undefined) {
  return useQuery({
    queryKey: ["picture-search-status", caseId],
    enabled: !!caseId,
    queryFn: ({ signal }) => fetchAPI<{ pictures: number; files: number; by_words: boolean }>(`${BASE}/status?${new URLSearchParams({ case_id: caseId! })}`, { signal }),
    staleTime: 60_000,
    retry: false,
  })
}

export function usePictures(caseId: string, asked: Asked | null) {
  return useInfiniteQuery({
    queryKey: ["picture-search", caseId, asked],
    enabled: !!asked,
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) => {
      const params = new URLSearchParams({ case_id: caseId, limit: String(PICTURES_A_PAGE), offset: String(pageParam) })
      if (asked && "q" in asked) params.set("q", asked.q)
      else if (asked) {
        params.set("like", asked.like)
        if (asked.ms !== undefined) params.set("ms", String(Math.round(asked.ms)))
      }
      return fetchAPI<PictureHits>(`${BASE}/search?${params}`, { signal })
    },
    getNextPageParam: (last, pages) => {
      const shown = pages.reduce((sum, page) => sum + page.results.length, 0)
      return last.results.length && shown < last.total ? shown : undefined
    },
    staleTime: 60_000,
    retry: false,
  })
}

export function useCopies(caseId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["picture-copies", caseId],
    enabled,
    queryFn: ({ signal }) => fetchAPI<{ groups: CopyGroup[]; compared: number; clipped: boolean }>(`${BASE}/copies?${new URLSearchParams({ case_id: caseId })}`, { signal }),
    staleTime: 60_000,
    retry: false,
  })
}

export function picturesPath(caseId: string, like?: { evidenceId: string; ms?: number | null }) {
  const path = `/cases/${encodeURIComponent(caseId)}/evidence/pictures`
  if (!like) return path
  return `${path}?${new URLSearchParams({ like: like.evidenceId, ...(like.ms != null ? { ms: String(Math.round(like.ms)) } : {}) })}`
}
