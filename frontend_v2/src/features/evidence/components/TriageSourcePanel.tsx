import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { fetchAPI } from "@/lib/api-client"
import { Button } from "@/components/ui/button"

type Time = { source: string; field?: string; utc?: string | null; printed?: string | null }
type Place = {
  image_name: string
  image_sha256: string
  partition?: string
  fs_address?: string
  path: string
  original_path?: string
  locator?: string
  deleted: boolean
  parent?: { path?: string } | null
  times?: Time[]
}
type Made = { model?: string; model_digest?: string; prompt_version?: string }
type Judged = Made & { rank?: number; group: "fits" | "against" | "outside" | "none"; reason?: string; quote?: string }
type Reading = Made & { kind: string; made_by: string; text?: string; extractor?: string }
type TriageDetail = {
  sha256: string
  places: Place[]
  judged: Judged[]
  readings: Reading[]
  own: { derived?: boolean; error?: string; device?: string; lat?: number; lon?: number; place_source?: string }
}

const GROUPS = { fits: "Fits the brief", against: "Against the brief", outside: "Outside the brief", none: "Not picked by the model" }
const KINDS: Record<string, string> = {
  description: "Description",
  transcript: "Transcript",
  image_text: "Text in the image",
  ocr: "Text in the image",
  summary: "Summary",
  judgement: "First look by the model",
  document: "Text Loupe read",
}
const LONG = 400

function LongText({ text }: { text: string }) {
  const [open, setOpen] = useState(false)
  const long = text.length > LONG
  return (
    <>
      <p className="whitespace-pre-wrap break-words">{long && !open ? `${text.slice(0, LONG)}…` : text}</p>
      {long && (
        <Button size="sm" variant="ghost" className="h-6 px-1 text-xs" onClick={() => setOpen(!open)}>
          {open ? "Show less" : "Show all"}
        </Button>
      )}
    </>
  )
}

function MadeBy({ made, program }: { made: Made; program?: string }) {
  return (
    <p className="break-words text-muted-foreground" title={[made.model_digest, made.prompt_version].filter(Boolean).join(" ")}>
      Read by {made.model ?? program ?? "a program"} · not confirmed
    </p>
  )
}

const CARD = "min-w-0 space-y-1 rounded border border-dashed border-status-model p-2"

/** Where a file picked in triage was found, why, and what was read in it. Nothing for any other file. */
export function TriageSourcePanel({ fileId }: { fileId: string }) {
  const query = useQuery({
    queryKey: ["evidence-triage", fileId],
    queryFn: () => fetchAPI<TriageDetail>(`/api/evidence/${fileId}/triage`),
  })
  if (query.error) return <p role="alert" className="text-xs text-destructive">Where this file was found could not be loaded.</p>
  const detail = query.data
  if (!detail?.places.length) return null
  const { own } = detail
  return (
    <section aria-label="From triage" className="min-w-0 space-y-2 rounded-lg border p-3 text-xs" data-tour="evidence-triage-source">
      <p className="font-medium">From triage</p>
      {own.derived && <p>Written by the triage tool from a database on the drive.</p>}
      {own.error && <p className="break-words text-status-warning">{own.error}</p>}
      <ul className="space-y-2">
        {detail.places.map((place, index) => (
          <li key={index} className="min-w-0">
            <p className="break-all">{place.path}</p>
            <p className="break-words text-muted-foreground">
              {[place.image_name, place.partition && `partition ${place.partition}`, place.fs_address && `address ${place.fs_address}`,
                place.locator, place.deleted && "deleted on the drive"].filter(Boolean).join(" · ")}
            </p>
            {place.original_path && <p className="break-all text-muted-foreground">Originally {place.original_path}</p>}
            {!!place.times?.length && (
              <details>
                <summary className="cursor-pointer text-muted-foreground">Times</summary>
                <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3">
                  {place.times.map((time, n) => (
                    <div key={n} className="contents">
                      <dt className="break-words text-muted-foreground">{[time.source, time.field].filter(Boolean).join(" ")}</dt>
                      <dd className="break-words">{time.utc ? `${time.utc.replace("T", " ").replace("Z", "")} UTC` : `${time.printed} (time zone not recorded)`}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            )}
          </li>
        ))}
      </ul>
      <details>
        <summary className="cursor-pointer text-muted-foreground">Hashes</summary>
        <p className="mt-1 break-all">File SHA-256 {detail.sha256}</p>
        {[...new Map(detail.places.map((p) => [p.image_sha256, p.image_name]))].map(([sha, name]) => (
          <p key={sha} className="break-all">{name} SHA-256 {sha}</p>
        ))}
      </details>
      {detail.judged.map((judged, index) => (
        <div key={index} className={CARD} data-testid="triage-reading">
          <p className="font-medium">
            {GROUPS[judged.group]}
            {judged.rank && <span className="font-normal"> · number {judged.rank.toLocaleString()} in triage</span>}
          </p>
          {judged.reason && <p className="break-words">{judged.reason}</p>}
          {judged.quote && <blockquote className="break-words border-l-2 pl-2">{judged.quote}</blockquote>}
          <MadeBy made={judged} />
        </div>
      ))}
      {detail.readings.map((reading, index) => (
        <div key={index} className={CARD} data-testid="triage-reading">
          <p className="font-medium">{KINDS[reading.kind] ?? "Reading"}</p>
          <LongText text={reading.text || "Nothing found."} />
          <MadeBy made={reading} program={reading.extractor} />
        </div>
      ))}
    </section>
  )
}
