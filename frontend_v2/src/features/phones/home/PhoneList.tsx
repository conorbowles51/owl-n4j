import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { InfoTip } from "@/components/ui/info-tip"
import { cn } from "@/lib/cn"
import type { PhoneSummary } from "../schemas"
import { PhoneShape } from "../ui/PhoneChip"
import { ownerWords, readShort } from "./phone-list-words"

const n = (x: number) => x.toLocaleString("en-US")

/**
 * The Phones entry (lx-phoneopen D): one card per phone with its name, owner, device, counts and how whole the
 * reading is. Opening a card opens that phone's overview. Several phones together stay one choice away: tick them
 * and open them together, or open every phone at once (COMMON rule 4).
 */
export function PhoneList({ caseId, caseName, phones }: { caseId: string; caseName: string; phones: PhoneSummary[] }) {
  const navigate = useNavigate()
  const [chosen, setChosen] = useState<string[]>([])
  const base = `/cases/${encodeURIComponent(caseId)}`
  const together = (ids: string[]) => navigate(`${base}/phones?all=1${ids.length ? `&phones=${ids.map(encodeURIComponent).join(",")}` : ""}`)
  return (
    <div className="flex flex-col gap-4 px-4 pb-6 pt-5 md:px-7">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs text-muted-foreground">{caseName}</p>
          <h1 className="mt-0.5 text-2xl font-bold tracking-tight">Phones</h1>
          <p className="mt-1 text-sm text-muted-foreground">{n(phones.length)} {phones.length === 1 ? "phone" : "phones"} in this case. Open one to see whose it is and what it holds.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button asChild variant="outline" size="sm"><Link to={`${base}/evidence?add=phone`}>Add a phone</Link></Button>
          <Button size="sm" variant="outline" onClick={() => together(chosen)} disabled={chosen.length === 1}
            disabledReason="Tick a second phone, or clear the ticks to open every phone.">
            {chosen.length > 1 ? `Open the ${n(chosen.length)} ticked phones together` : "All phones together"}
          </Button>
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        "Suggested by Loupe" means the name comes from the phone's own records and nobody has checked it; nothing for you to do until you decide whose phone it is.
      </p>
      <ul className="grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(19rem,1fr))]" aria-label="Phones in this case">
        {phones.map((p, i) => {
          const own = ownerWords(p)
          const href = `${base}/phones/${encodeURIComponent(p.extraction_id)}`
          const ticked = chosen.includes(p.extraction_id)
          return (
            <li key={p.extraction_id} className={cn("flex flex-col gap-1.5 rounded-xl border bg-card p-4", ticked && "ring-2 ring-ring")} data-phone-card={p.extraction_id}>
              <div className="flex items-start justify-between gap-2">
                <Link to={href} className="flex min-w-0 items-start gap-2 text-base font-semibold hover:underline">
                  <PhoneShape index={i} className="mt-1.5 size-3 shrink-0" />
                  <span className="min-w-0">{p.label}</span>
                </Link>
                <label className="flex shrink-0 items-center gap-1 text-xs text-muted-foreground">
                  <input type="checkbox" checked={ticked} aria-label={`Tick ${p.label} to open with other phones`}
                    onChange={() => setChosen((c) => (ticked ? c.filter((x) => x !== p.extraction_id) : [...c, p.extraction_id]))} />
                  Tick
                </label>
              </div>
              <p className="text-sm">
                <span className="text-muted-foreground">Owner: </span>
                {own.name ?? "not set"}
                {own.name && <span className={cn("ml-1.5 rounded-sm px-1.5 py-0.5 text-xs", own.mark === "Set by a person" ? "bg-status-info-soft" : "bg-muted")}>{own.mark}</span>}
              </p>
              <p className="text-xs text-muted-foreground">{[[p.device.manufacturer, p.device.model].filter(Boolean).join(" "), p.device.os].filter(Boolean).join(" · ") || "Device not named in the report"}</p>
              <p className="font-mono text-xs tabular-nums">
                {n(p.counts.messages)} messages{p.counts.texts_apart ? ` + ${n(p.counts.texts_apart)} texts` : ""} · {n(p.counts.calls)} calls · {n(p.counts.files)} files · {n(p.counts.locations)} places
                {!!p.counts.texts_apart && <InfoTip text="Text and picture messages (SMS and MMS) are counted apart: Loupe does not show them in Conversations yet. The phone's overview opens them." />}
              </p>
              <p className="text-xs">{readShort(p)}</p>
              <Link to={href} className="mt-1 self-start text-sm underline underline-offset-2" aria-label={`Open ${p.label}`}>Open this phone</Link>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
