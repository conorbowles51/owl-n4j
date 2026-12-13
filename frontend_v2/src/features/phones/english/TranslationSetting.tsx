import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { failureText, getTranslationView, setCaseEnglishMode } from "../api"
import { getTranslationSetting, setTranslationSetting } from "./api"

/**
 * The case's translation setting (pd-trans F; pd-trust places it on Set up): every Spanish message as each phone is
 * read, or only when someone asks, with the time and cost of the messages not translated yet.
 */
/** The case's default English for everyone who has not chosen for themselves (cf-trans C). Each person still chooses
 * for themselves in any chat; this only sets what they start with. */
function CaseEnglishDefault({ caseId, canEdit }: { caseId: string; canEdit: boolean }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ["translation-shown", caseId, ""], queryFn: () => getTranslationView(caseId, "") })
  const set = useMutation({
    mutationFn: (mode: "beside" | "off" | "only") => setCaseEnglishMode(caseId, mode),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["translation-shown", caseId] })
      void qc.invalidateQueries({ queryKey: ["translation-view", caseId] })
    },
  })
  const mode = q.data?.case?.mode ?? (q.data?.case?.shown ? "beside" : "off")
  return (
    <fieldset className="flex flex-col gap-1 text-sm" data-testid="english-default" disabled={!canEdit || set.isPending || !q.data}>
      <legend className="font-semibold">English shown in chats</legend>
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {([["beside", "Beside the original"], ["only", "In place of the original"], ["off", "Off"]] as const).map(([m, words]) => (
          <label key={m} className="flex items-center gap-1">
            <input type="radio" name={`english-default-${caseId}`} checked={mode === m} onChange={() => set.mutate(m)} /> {words}
          </label>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">
        What people on this case see until they choose for themselves; each person can change it for their own view in any chat.
        {q.data?.case?.set_by ? ` Set by ${q.data.case.set_by}.` : ""}
        {!canEdit && " Only people who can edit this case change this."}
      </p>
      {set.isError && <p role="alert" className="text-xs">{failureText(set.error, "The choice could not be saved. Nothing changed.")}</p>}
    </fieldset>
  )
}

export function TranslationSettingCard({ caseId, canEdit = true }: { caseId: string; canEdit?: boolean }) {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ["translation-setting", caseId], queryFn: () => getTranslationSetting(caseId) })
  const set = useMutation({
    mutationFn: (mode: "every" | "asked") => setTranslationSetting(caseId, mode),
    onSuccess: (s) => qc.setQueryData(["translation-setting", caseId], s),
  })
  const s = q.data
  if (q.isError) return <p role="alert" className="text-sm">{failureText(q.error, "The translation setting could not be read. Reload the page to try again.")}</p>
  if (!s) return <p className="text-sm text-muted-foreground">Reading the translation setting.</p>
  const left = s.untranslated.messages
  const leftWords = left
    ? `${left.toLocaleString("en-US")} Spanish ${left === 1 ? "message has" : "messages have"} no English yet. Translating ${left === 1 ? "it" : "them"} takes ${s.estimate.words} on this server, at no charge.`
    : "Every Spanish message read so far has English."
  return (
    <div className="flex flex-col gap-4">
    <fieldset className="flex flex-col gap-2 text-sm" data-testid="translation-setting" disabled={!canEdit || set.isPending}>
      <legend className="font-semibold">Spanish to English</legend>
      {s.choices.map((c) => (
        <label key={c.mode} className="flex items-start gap-2">
          <input type="radio" name={`translate-${caseId}`} className="mt-1" checked={s.mode === c.mode} onChange={() => set.mutate(c.mode)} />
          <span>
            {c.words}
            {c.mode === "every" && <span className="block text-xs text-muted-foreground">{leftWords}</span>}
            {c.mode === "asked" && <span className="block text-xs text-muted-foreground">A person asks for one message or the rest of a chat; each says how many and how long first.</span>}
          </span>
        </label>
      ))}
      <p className="text-xs text-muted-foreground">
        {s.set_by ? `Set by ${s.set_by}.` : "Not set for this case yet: every message is translated as each phone is read."}
        {!canEdit && " Only people who can edit this case change this."}
      </p>
      {set.isError && (
        <p role="alert" className="text-xs">
          {failureText(set.error, "The setting could not be saved. Nothing changed.")}
        </p>
      )}
    </fieldset>
    <CaseEnglishDefault caseId={caseId} canEdit={canEdit} />
    </div>
  )
}
