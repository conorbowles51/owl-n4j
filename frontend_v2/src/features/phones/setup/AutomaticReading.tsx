import { useQuery } from "@tanstack/react-query"
import { Link } from "react-router-dom"
import { getAutomaticReading } from "../api"
import { transcriptionWords, translationWords } from "./automatic-words"

/** Phones › Set up: what the automatic pass has done for this case (lx-mediaauto). True counts from the server; the
 * time left is worked out from the pace of the last hour on this server. */
export function AutomaticReading({ caseId, extraction }: { caseId: string; extraction?: string }) {
  const q = useQuery({ queryKey: ["phone-automatic-reading", caseId], queryFn: () => getAutomaticReading(caseId), refetchInterval: 60_000 })
  const base = `/cases/${encodeURIComponent(caseId)}`
  return (
    <section aria-label="Transcripts and translations" className="flex flex-col gap-1 rounded-xl border bg-card p-5 text-[13px]">
      <h2 className="text-[15px] font-semibold">Transcripts and translations, made by themselves</h2>
      <p className="text-muted-foreground">Every voice note and video is transcribed, and every text not in English is translated, on this server. Nothing is sent anywhere.</p>
      {q.isLoading && <p role="status">Loading the counts.</p>}
      {q.isError && <p role="alert">The counts could not be loaded.</p>}
      {q.data && (
        <>
          {transcriptionWords(q.data.transcription).map((w) => <p key={w}>{w}</p>)}
          {translationWords(q.data.translation).map((w) => <p key={w}>{w}</p>)}
          <p className="text-muted-foreground">
            Each one is marked Read by Loupe · not confirmed until a person confirms it. Open one on{" "}
            {extraction ? <Link className="underline" to={`${base}/phones/${encodeURIComponent(extraction)}/records/media`}>Media</Link> : "Media"}{" "}
            or in its conversation to confirm or correct it, or to run it again.
          </p>
        </>
      )}
    </section>
  )
}
