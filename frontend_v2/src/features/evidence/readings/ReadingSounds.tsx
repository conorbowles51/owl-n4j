import { useMemo } from "react"
import { useReading } from "./reading.api"
import { clock, gapsOf, rowsOf } from "./reading"

/** Sounds named in a recording, above its transcript. Choosing one plays from there. */
export default function ReadingSounds({ evidenceId, onPlay }: { evidenceId: string; onPlay: (seconds: number) => void }) {
  const reading = useReading(evidenceId).data
  const rows = useMemo(() => (reading ? rowsOf(reading).filter((row) => row.group === "sound" && row.start !== null) : []), [reading])
  const gaps = reading ? gapsOf(reading).filter((gap) => gap.state !== "not_run") : []
  const checks = reading?.layers.filter((layer) => layer.kind === "checks").flatMap((layer) => layer.items) ?? []
  if (!rows.length && !gaps.length && !checks.length) return null
  return (
    <details className="shrink-0 border-b px-4 py-2 text-xs" data-tour="reading-sounds" open>
      <summary className="cursor-pointer font-medium">Sounds heard <span className="tabular-nums text-muted-foreground">{rows.length}</span></summary>
      <p className="mt-1 text-muted-foreground">Named by the sound reader, not confirmed by a person.</p>
      {gaps.map((gap) => <p key={gap.id} className="mt-1 text-status-warning">{gap.words}</p>)}
      {checks.map((check) => <p key={check.id} className="mt-1 text-status-warning">{check.text}</p>)}
      <ul className="mt-1 flex max-h-24 flex-wrap gap-1 overflow-y-auto">
        {rows.map((row) => (
          <li key={row.key}>
            <button type="button" onClick={() => onPlay(row.start! / 1000)} aria-label={`Play ${row.words} at ${clock(row.start!)}`}
              className="rounded-full border px-2 py-0.5 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring">
              <span className="mr-1 font-mono tabular-nums text-muted-foreground">{clock(row.start!)}</span>
              {row.words}
            </button>
          </li>
        ))}
      </ul>
    </details>
  )
}
