import { useQuery } from "@tanstack/react-query"
import { getTranslations } from "../api"
import { translationKey } from "../lib/translation-key"
import { offersTranslation } from "../lib/translation-offer"
import type { StreamRow, Translation } from "../schemas"
import { getEnglishView, type EnglishMode } from "./api"

/** Hooks for English beside the original (pd-trans). */

export const waiting = (t: Translation | null | undefined) => t?.state === "queued" || t?.state === "running"

export function useRowTranslation(caseId: string, row: StreamRow) {
  return useQuery({
    queryKey: translationKey(caseId, row.event_uid, row.body),
    queryFn: async () => (await getTranslations(caseId, "message", [row.event_uid]))[row.event_uid] ?? null,
    initialData: row.translation ?? null,
    enabled: offersTranslation(row),
    staleTime: Infinity,
    refetchInterval: (query) => (waiting(query.state.data) ? 3000 : false),
  })
}

export const viewKey = (caseId: string, threadKey: string) => ["translation-view", caseId, threadKey]

/** "beside", "off" or "only" for this person in this conversation: their choice for it, else theirs for every
 * conversation, else the case's default. */
export function useEnglishMode(caseId: string, threadKey: string | null | undefined) {
  const q = useQuery({ queryKey: viewKey(caseId, threadKey ?? ""), queryFn: () => getEnglishView(caseId, threadKey ?? ""), enabled: !!caseId && !!threadKey, staleTime: 30_000 })
  return { mode: (q.data?.mode ?? "off") as EnglishMode, loading: q.isLoading, view: q.data }
}

