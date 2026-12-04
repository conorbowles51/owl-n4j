import { useQuery } from "@tanstack/react-query"
import { getDerivedTexts } from "../api"
import { transcriptInUse } from "../lib/transcript"
import { ReadByLoupe } from "../common"


/**
 * "What is said" under a voice note in the chat (pd-chat B): the words read from the recording on this server, marked
 * as a model's reading until a person confirms it. A person's correction is the text shown, and the machine's words
 * stay on the file's record. Fetched only when the bubble is drawn (the chat draws only the messages in view).
 */
export function VoiceTranscript({ caseId, fileUid }: { caseId: string; fileUid: string }) {
  const q = useQuery({ queryKey: ["phone-derived", caseId, fileUid], queryFn: () => getDerivedTexts(caseId, fileUid), staleTime: 60_000, retry: false })
  if (q.isPending) return null
  if (q.isError) return <p className="text-xs text-muted-foreground">What is said could not be loaded. Open the file's record to try again.</p>
  const t = transcriptInUse(q.data.items)
  const waiting = q.data.items.some((d) => d.kind === "transcript" && (d.state === "queued" || d.state === "running"))
  if (!t) {
    return (
      <p className="mt-1.5 border-t pt-1.5 text-xs text-muted-foreground" data-testid="voice-transcript-none">
        {waiting ? "What is said is being read on this server." : "What is said has not been read yet. Read it from Pictures, video and audio."}
      </p>
    )
  }
  const corrected = !!t.corrected_text
  const confirmed = !!t.confirmed_by && !corrected
  return (
    <div className="mt-1.5 border-t pt-1.5" data-testid="voice-transcript">
      <div className="mb-0.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span>What is said</span>
        {corrected ? (
          <span>corrected by {t.corrected_by ?? "a person"}</span>
        ) : (
          <ReadByLoupe reading={confirmed ? { state: "confirmed", by: t.confirmed_by ?? undefined } : { state: "not_checked" }} />
        )}
      </div>
      <p className="whitespace-pre-wrap text-[13px] leading-snug">{t.effective_text ?? t.corrected_text ?? t.text}</p>
    </div>
  )
}
