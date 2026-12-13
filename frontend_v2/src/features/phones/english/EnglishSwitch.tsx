import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { failureText, setMyEnglish } from "../api"
import { getRestOfThread, getTranslationSetting, setEnglishMode, translateRest, type EnglishMode } from "./api"
import { useEnglishMode, viewKey } from "./hooks"
import { progressWords, restShort, restWords } from "./words"

/**
 * The parts of a conversation that carry its English (pd-trans, design English). The conversation screen (pd-chat)
 * places them: the switch in its one-line header; the strip and the heading row above the first message when the
 * English is on; the footer line under the list. The switch is the header's only English part, so turning English
 * on or off moves nothing in the header (the footer line links to the Translations page).
 */

const MODE_WORDS: Record<EnglishMode, string> = { beside: "beside", off: "off", only: "only" }

/** The English choice in a chat's header (cf-trans C): this chat, or every chat of the case, for this person only.
 * "The case's default" goes back to what the case shows people who have not chosen. Nobody else's view changes. */
export function EnglishSwitch({ caseId, threadKey }: { caseId: string; threadKey: string | null | undefined }) {
  const qc = useQueryClient()
  const { mode, loading, view } = useEnglishMode(caseId, threadKey)
  const done = () => {
    void qc.invalidateQueries({ queryKey: ["translation-view", caseId] })
    void qc.invalidateQueries({ queryKey: ["translation-shown", caseId] })
  }
  const set = useMutation({
    mutationFn: async (v: string): Promise<unknown> =>
      v.startsWith("all:") ? setMyEnglish(caseId, v === "all:case" ? null : (v.slice(4) as EnglishMode)) : setEnglishMode(caseId, threadKey!, v as EnglishMode),
    onSuccess: (v, asked) => {
      if (!asked.startsWith("all:")) qc.setQueryData(viewKey(caseId, threadKey!), v)
      done()
    },
  })
  if (!threadKey) return null
  const caseMode = (view?.case?.mode ?? (view?.case?.shown ? "beside" : "off")) as EnglishMode
  const why = view?.basis === "conversation" ? "your choice for this chat" : view?.basis === "mine" ? "your choice for every chat" : "the case's default"
  return (
    <>
      <label htmlFor="english-mode" className="sr-only">
        English
      </label>
      <select
        id="english-mode"
        data-testid="english-mode"
        data-basis={view?.basis}
        title={`English beside the original, off, or in its place, for you only; now ${why}. The original is never changed.`}
        className={`h-8 rounded-md border px-2 text-sm ${mode !== "off" ? "border-ring bg-accent" : "bg-background"}`}
        value={mode}
        disabled={loading || set.isPending}
        onChange={(e) => set.mutate(e.target.value)}
      >
        <optgroup label="This chat, for me">
          <option value="beside">English: beside</option>
          <option value="off">English: off</option>
          <option value="only">English: only</option>
        </optgroup>
        <optgroup label="Every chat of this case, for me">
          <option value="all:beside">English beside in every chat</option>
          <option value="all:only">English only in every chat</option>
          <option value="all:off">English off in every chat</option>
          <option value="all:case">The case's default (English {MODE_WORDS[caseMode]})</option>
        </optgroup>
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

/** The heading row, once above the list: the original on the left, the English translation on the right. At phone
 * width the English sits under each original, so the row says that instead. */
export function EnglishHeading({ mode }: { mode: EnglishMode }) {
  if (mode === "off") return null
  return (
    <div data-testid="english-heading" className="@container border-b px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground sm:px-7 sm:py-1.5">
      {mode === "beside" ? (
        <>
          <div className="hidden grid-cols-2 gap-6 @3xl:grid">
            <span>Original</span>
            <span>English translation</span>
          </div>
          <span className="@3xl:hidden">Original, with the English translation under each message</span>
        </>
      ) : (
        <span>English translation, in place of the original</span>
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
      English translations are made by a translation model on this server. A pencil marks English a person corrected; the machine's English stays beside it, and only the corrected English is used in exports and searches. The original is never changed.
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
