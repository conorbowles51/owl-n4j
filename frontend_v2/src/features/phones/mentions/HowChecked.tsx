import { useMutation } from "@tanstack/react-query"
import { useState } from "react"
import { Link } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/cn"
import { formatWhen } from "../common"
import { mentionsAPI, refPath, type MentionDetail, type MentionKind } from "./api"
import { Elsewhere } from "./Elsewhere"
import { outcomeHeadline, verdictText } from "./tones"

/**
 * How one mention was checked, opened inside its row: what Loupe read (with a person's correction beside it), the
 * outcome and why, each source's check with its records, what would test it, and the rest of the case. A person can
 * correct the reading here; Loupe's reading stays beside the correction.
 */

const KIND_ORDER: MentionKind[] = ["travel", "meeting", "at_place", "home_away", "plan", "money", "sent", "deleted"]
const KIND_LABELS: Record<MentionKind, string> = {
  travel: "Travel", meeting: "Meeting someone", at_place: "Being at a place", home_away: "Home, asleep, away",
  plan: "Plans and times", money: "Money", sent: "Sent or handed over", deleted: "Deleted",
}

export function HowChecked({ caseId, d, zone, onChanged }: { caseId: string; d: MentionDetail; zone: string; onChanged: () => void }) {
  const [editing, setEditing] = useState(false)
  const [kind, setKind] = useState<MentionKind>(d.kind)
  const [place, setPlace] = useState(d.where?.name ?? "")
  const decide = useMutation({
    mutationFn: (body: Parameters<typeof mentionsAPI.decide>[2]) => mentionsAPI.decide(caseId, d.id, body),
    onSuccess: () => { setEditing(false); onChanged() },
  })
  const chips = [
    `${d.kind_label}${d.where?.name ? `: ${d.where.name}` : ""}`,
    d.window?.label ? `When: ${d.window.label}` : null,
    d.how ? `How: ${d.how}` : null,
    d.who.length ? `About: ${d.who.join(", ")}` : null,
    d.with.length ? `With: ${d.with.join(", ")}` : null,
  ].filter(Boolean) as string[]
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-1.5">
        {chips.map((c) => <span key={c} className="rounded-full border bg-card px-2.5 py-1 text-xs">{c}</span>)}
        {d.corrected_fields.length > 0 && (
          <span className="text-xs text-muted-foreground">Corrected by {d.decided_by} (changed: {d.corrected_fields.join(", ")}); Loupe’s reading is kept.</span>
        )}
      </div>
      {d.window?.label && d.when?.assumed && <p className="text-xs text-muted-foreground">{d.when.assumed}.</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" aria-expanded={editing} onClick={() => setEditing((v) => !v)}>{editing ? "Close" : "Correct the reading"}</Button>
        {d.state !== "read" && <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => decide.mutate({ action: "restore" })}>Back to Loupe’s reading</Button>}
        <Link className="inline-flex h-8 items-center rounded-md border px-3 text-[13px] no-underline hover:bg-accent" to={refPath(caseId, `phone_record:${d.record_uid}`) ?? "#"}>Open the message</Link>
      </div>
      {editing && (
        <form className="flex flex-col gap-2 rounded-lg border bg-card p-3 text-xs" aria-label="Correct the reading"
          onSubmit={(e) => {
            e.preventDefault()
            const values: Record<string, unknown> = {}
            if (kind !== d.kind) values.kind = kind
            if (place !== (d.where?.name ?? "")) values.where = place ? { name: place } : null
            if (Object.keys(values).length) decide.mutate({ action: "correct", values })
          }}>
          <label className="flex flex-col gap-1">Kind
            <select className="rounded border bg-background px-2 py-1 text-sm" value={kind} onChange={(e) => setKind(e.target.value as MentionKind)}>
              {KIND_ORDER.map((k) => <option key={k} value={k}>{KIND_LABELS[k]}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1">Place, as named
            <input className="rounded border bg-background px-2 py-1 text-sm" value={place} onChange={(e) => setPlace(e.target.value)} />
          </label>
          <Button type="submit" size="sm" variant="outline" className="self-start" disabled={decide.isPending}>Save the correction</Button>
        </form>
      )}
      {decide.isError && <p role="alert" className="text-xs">{decide.error instanceof Error ? decide.error.message : "This could not be saved. Nothing changed."}</p>}

      <div className="rounded-lg border bg-card px-4 py-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div className={cn("text-base font-bold", outcomeHeadline(d.outcome))}>{d.outcome_label}</div>
          <div className="text-xs text-muted-foreground">{d.basis}</div>
        </div>
        <p className="mt-1 text-[13px] leading-relaxed">{d.why}</p>
        {d.would_test.length > 0 && (
          <div className="mt-2 text-xs text-muted-foreground">
            What would test it:
            <ul className="ml-4 list-disc">{d.would_test.map((w) => <li key={w}>{w}</li>)}</ul>
          </div>
        )}
      </div>

      <ul aria-label="Checks per source">
        {d.checks.map((c, i) => (
          <li key={i} className="flex flex-wrap items-start gap-x-2.5 gap-y-1 border-t py-2.5 sm:flex-nowrap">
            <span className="w-[92px] flex-none rounded-full bg-muted py-0.5 text-center text-[11px] font-semibold">{c.source_label}</span>
            <div className="order-last min-w-0 basis-full sm:order-none sm:basis-auto sm:flex-1">
              <p className="text-[13px] leading-snug">{c.text}</p>
              {c.note && <p className="mt-0.5 text-xs text-muted-foreground">{c.note}</p>}
              {c.refs.length > 0 && (
                <p className="mt-1 flex flex-wrap gap-1">
                  {c.refs.map((r) => {
                    const to = refPath(caseId, r.ref)
                    return to ? (
                      <Link key={r.ref} to={to} className="rounded border bg-muted px-1.5 font-mono text-[11px] no-underline hover:underline">{r.label}</Link>
                    ) : <span key={r.ref} className="rounded border px-1.5 font-mono text-[11px]">{r.label}</span>
                  })}
                  {c.refs_total > c.refs.length && <span className="text-[11px] text-muted-foreground">and {c.refs_total - c.refs.length} more</span>}
                </p>
              )}
            </div>
            <span className={cn("ml-auto flex-none text-xs font-semibold sm:ml-0", verdictText(c.verdict))}>{c.verdict_label}</span>
          </li>
        ))}
        {!d.checks.length && <li className="border-t py-2.5 text-[13px] text-muted-foreground">Nothing in the case could be read for this kind of mention yet.</li>}
      </ul>
      <Elsewhere caseId={caseId} d={d} />
      <p className="text-[11px] text-muted-foreground">{d.checked_at ? `Checked ${formatWhen(d.checked_at, zone)}, by rules from the case’s records.` : "Checked by rules from the case’s records."}</p>
    </div>
  )
}
