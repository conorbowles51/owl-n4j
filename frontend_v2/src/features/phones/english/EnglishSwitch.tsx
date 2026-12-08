import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { failureText } from "../api"
import { getRestOfThread, getTranslationSetting, setEnglishMode, translateRest, type EnglishMode } from "./api"
import { useEnglishMode, viewKey } from "./hooks"
import { progressWords, restShort, restWords } from "./words"

/**
 * The parts of a conversation that carry its English (pd-trans, design English). The conversation screen (pd-chat)
 * places them: the switch in its one-line header; the strip and the heading row above the first message when the
 * English is on; the footer line under the list. The switch is the header's only English part, so turning English
 * on or off moves nothing in the header (the footer line links to the Translations page).
 */

export function EnglishSwitch({ caseId, threadKey }: { caseId: string; threadKey: string | null | undefined }) {
  const qc = useQueryClient()
  const { mode, loading } = useEnglishMode(caseId, threadKey)
  const set = useMutation({
    mutationFn: (m: EnglishMode) => setEnglishMode(caseId, threadKey!, m),
    onSuccess: (v) => qc.setQueryData(viewKey(caseId, threadKey!), v),
  })
  if (!threadKey) return null
  return (
    <>
      <label htmlFor="english-mode" className="sr-only">
        English
      </label>
      <select
        id="english-mode"
        data-testid="english-mode"
        title="English beside the original, off, or in its place. The original is never changed."
        className={`h-8 rounded-md border px-2 text-sm ${mode !== "off" ? "border-ring bg-accent" : "bg-background"}`}
        value={mode}
        disabled={loading || set.isPending}
        onChange={(e) => set.mutate(e.target.value as EnglishMode)}
      >
        <option value="beside">English: beside</option>
        <option value="off">English: off</option>
        <option value="only">English: only</option>
      </select>
      {set.isError && (
        <span role="alert" className="text-xs">
          {failureText(set.error, "The choice could not be saved.")}
        </span>
      )}
    </>
  )
}

/** One line: how many messages have English, and (for someone who can edit) translating the rest after saying how
 * many, how long and the cost. Nothing starts without the press; "Not now" hides it for this visit. */
export function EnglishStrip({ caseId, threadKey, canEdit = true }: { caseId: string; threadKey: string; canEdit?: boolean }) {
  const qc = useQueryClient()
  const [hidden, setHidden] = useState<string | null>(null)
  const [queued, setQueued] = useState<number | null>(null)
  // read again every 5 s while lines of this conversation wait, so the count moves without a reload
  const q = useQuery({ queryKey: ["translation-rest", caseId, threadKey], queryFn: () => getRestOfThread(caseId, threadKey), staleTime: 15_000,
    refetchInterval: (query) => (query.state.data?.waiting ? 5000 : false) })
  const note = queued === null ? null : progressWords(q.data, queued)
  // each newly finished line shows its English: the lines are read again when the count of lines with English moves
  const done = q.data?.with_english
  useEffect(() => {
    if (queued !== null && done !== undefined) void qc.invalidateQueries({ queryKey: ["phone-translation", caseId] })
  }, [done, queued, qc, caseId])
  const go = useMutation({
    mutationFn: () => translateRest(caseId, threadKey),
    onSuccess: (got) => {
      setQueued(got.queued)
      void qc.invalidateQueries({ queryKey: ["translation-rest", caseId, threadKey] })
      void qc.invalidateQueries({ queryKey: ["phone-translation", caseId] })
    },
  })
  const words = restWords(q.data)
  if (hidden === threadKey || (!words && !note && !go.isError)) return null
  return (
    <div role="region" aria-label="English for this conversation" data-testid="english-strip" className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b bg-accent/40 px-3 py-1.5 text-sm sm:px-4">
      {note ? (
        <span className="min-w-0 flex-1">{note}</span>
      ) : (
        <>
          <span className="hidden min-w-0 flex-1 sm:inline">{words}</span>
          <span className="min-w-0 flex-1 sm:hidden">{restShort(q.data)}</span>
        </>
      )}
      {!note && canEdit && q.data && q.data.to_translate > 0 && (
        <Button size="sm" disabled={go.isPending} onClick={() => go.mutate()}>
          Translate the {q.data.to_translate.toLocaleString("en-US")}
        </Button>
      )}
      <Button size="sm" variant="outline" onClick={() => setHidden(threadKey)}>
        {note ? "Close" : "Not now"}
      </Button>
      {go.isError && (
        <span role="alert" className="w-full text-xs">
          {failureText(go.error, "The translation could not be asked for. Nothing was started.")}
        </span>
      )}
    </div>
  )
}

/** The heading row, once above the list: the original on the left, the English on the right. */
export function EnglishHeading({ mode }: { mode: EnglishMode }) {
  if (mode === "off") return null
  return (
    <div data-testid="english-heading" className="grid grid-cols-2 gap-3 border-b px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground sm:gap-7 sm:px-7 sm:py-1.5">
      {mode === "beside" ? (
        <>
          <span>
            Original<span className="hidden sm:inline">, as written</span>
          </span>
          <span>
            English<span className="hidden sm:inline"> · the machine's unless marked</span>
          </span>
        </>
      ) : (
        <span className="col-span-2">
          English in place of the original<span className="hidden sm:inline"> · the machine's unless marked · the original is unchanged</span>
        </span>
      )}
    </div>
  )
}

/** The footer line: what never changes, what exports and searches use, and the case's translation setting. */
export function EnglishFooter({ caseId }: { caseId: string }) {
  const q = useQuery({ queryKey: ["translation-setting", caseId], queryFn: () => getTranslationSetting(caseId), staleTime: 60_000 })
  const when = q.data ? (q.data.mode === "asked" ? "when someone asks" : "as each phone is read") : null
  return (
    <p className="border-t px-4 py-1.5 text-xs text-muted-foreground" data-testid="english-footer">
      The original is never changed. A correction keeps the machine's English visible beside it; only the corrected English is used in exports and searches.
      {when && <> This case translates Spanish to English {when}: </>}
      {when && (
        <Link className="underline" to={`/cases/${caseId}/phones/translations`}>
          fix translations or change this
        </Link>
      )}
      {when && "."}
    </p>
  )
}
