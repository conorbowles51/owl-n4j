import { useQuery } from "@tanstack/react-query"
import { useEffect, useState, type RefObject } from "react"
import { getDerivedTexts } from "../api"
import { transcriptInUse } from "../lib/transcript"
import { ReadByLoupe } from "../common"


/**
 * "What is said" under a voice note in the chat (pd-chat B): the words read from the recording on this server, marked
 * as a model's reading until a person confirms it. A person's correction is the text that counts, with Loupe's own
 * reading kept beneath it. While the note plays, the line being said is marked. Fetched only when the bubble is drawn (the chat draws only the messages in view).
 */
export function VoiceTranscript({ caseId, fileUid, player }: { caseId: string; fileUid: string; player?: RefObject<HTMLElement | null> }) {
  const at = usePlayingAt(player)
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
      {!corrected && timed(t.segments).length > 0 ? (
        // Loupe's own reading keeps its timings: while the note plays, the line being said is marked
        <p className="whitespace-pre-wrap text-[13px] leading-snug" data-testid="voice-transcript-lines">
          {timed(t.segments).map((g, i) => {
            const now = at !== null && at >= g.start && at < g.end
            return (
              <span key={i} aria-current={now ? "true" : undefined} className={now ? "rounded-sm bg-primary/15" : undefined}>
                {g.text.trim()}{" "}
              </span>
            )
          })}
        </p>
      ) : (
        <p className="whitespace-pre-wrap text-[13px] leading-snug">{t.effective_text ?? t.corrected_text ?? t.text}</p>
      )}
      {corrected && t.text != null && (
        // the correction is what counts; Loupe's own reading stays in sight beside it
        <p className="mt-0.5 text-xs text-muted-foreground" data-testid="voice-transcript-original">
          As Loupe read it: <span className="italic">{t.text}</span>
        </p>
      )}
    </div>
  )
}

function timed(segments: { start?: number | null; end?: number | null; text: string }[] | undefined) {
  return (segments ?? []).filter((g): g is { start: number; end: number; text: string } => typeof g.start === "number" && typeof g.end === "number" && !!g.text.trim())
}

/** Where the player inside `box` is, in seconds, while it plays; null when stopped. Media events do not bubble, so
 * the box listens in the capture phase and hears the player's own element, whichever copy it is playing. */
function usePlayingAt(box: RefObject<HTMLElement | null> | undefined): number | null {
  const [at, setAt] = useState<number | null>(null)
  useEffect(() => {
    const el = box?.current
    if (!el) return
    const tick = (e: Event) => {
      const m = e.target as HTMLMediaElement
      setAt(m.paused || m.ended ? null : m.currentTime)
    }
    for (const k of ["timeupdate", "pause", "ended", "seeked"]) el.addEventListener(k, tick, true)
    return () => {
      for (const k of ["timeupdate", "pause", "ended", "seeked"]) el.removeEventListener(k, tick, true)
    }
  }, [box])
  return at
}
