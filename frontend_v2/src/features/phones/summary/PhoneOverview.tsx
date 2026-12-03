import { lazy, Suspense, useState, type ComponentType } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { InfoTip } from "@/components/ui/info-tip"
import { failureText } from "../api"
import { extractedWords } from "./extracted-words"
import { PhoneTag } from "../common/PhoneTag"
import { useCasePhoneTags } from "../common/use-phone-tags"
import { useViewZone } from "../common/use-view-zone"
import { folderWords, getOverview, getOverviewCounts, readWords, renamePhone, setPhoneOwner, zoneWaitWords, type Overview } from "./overview-api"

const n = (x: number) => x.toLocaleString("en-US")
/** lx-phonechrono's day-by-day view of one phone, linked once it is in this build (its page lives at .../day). */
const HAS_DAY = Object.keys(import.meta.glob("/src/features/phones/chronology/day-link.ts")).length > 0

/** lx-phonecheck's completeness line and Cellebrite comparison, placed here once they are in this build (agreed by
 * tell.sh on 1 Dec: features/phones/check/PhoneCheck.tsx exports PhoneCheckLine and CellebriteTable). */
type CheckPart = ComponentType<{ caseId: string; extraction: string }>
const CHECK = import.meta.glob<Record<string, CheckPart>>("/src/features/phones/check/PhoneCheck.tsx")
const checkLoader = Object.values(CHECK)[0]
const PhoneCheckLine = checkLoader ? lazy(() => checkLoader().then((m) => ({ default: m.PhoneCheckLine }))) : null
const CellebriteTable = checkLoader ? lazy(() => checkLoader().then((m) => ({ default: m.CellebriteTable }))) : null

function RenameInPlace({ caseId, extraction, label, canEdit }: { caseId: string; extraction: string; label: string; canEdit: boolean }) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(label)
  const save = useMutation({
    mutationFn: () => renamePhone(caseId, extraction, name.trim()),
    onSuccess: () => {
      setEditing(false)
      void qc.invalidateQueries({ queryKey: ["phone-overview", caseId] })
      void qc.invalidateQueries({ queryKey: ["phone-profile", caseId] })
      void qc.invalidateQueries({ queryKey: ["phones", caseId] })
    },
  })
  if (!editing)
    return (
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold tracking-tight">{label}</h1>
        <Button size="sm" variant="outline" onClick={() => { setName(label); setEditing(true) }} disabled={!canEdit}
          disabledReason="A case member who can edit can rename a phone.">Rename</Button>
      </div>
    )
  return (
    <form aria-label="Rename this phone" className="flex flex-wrap items-center gap-2"
      onSubmit={(e) => { e.preventDefault(); if (name.trim() === label) setEditing(false); else if (name.trim()) save.mutate() }}>
      <label htmlFor="phone-name" className="sr-only">Phone name</label>
      <input id="phone-name" autoFocus maxLength={40} value={name} onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Escape") setEditing(false) }}
        className="min-w-[16rem] rounded border bg-background px-2 py-1 text-lg font-semibold" />
      <Button type="submit" size="sm" disabled={!name.trim() || save.isPending}>Save name</Button>
      <Button type="button" size="sm" variant="outline" onClick={() => setEditing(false)}>Cancel</Button>
      {save.isPending && <span role="status" className="text-xs">Saving</span>}
      {save.isError && <p role="alert" className="w-full text-xs">{failureText(save.error, "The name could not be saved. Try again.")}</p>}
      <p className="w-full text-xs text-muted-foreground">Every screen, conversation and export uses the new name. Up to 40 characters.</p>
    </form>
  )
}

function SetOwnerForm({ caseId, extraction, o, onDone }: { caseId: string; extraction: string; o: Overview; onDone: () => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState(o.owner.set_by_person?.name ?? "")
  const [useNumber, setUseNumber] = useState(false)
  const [reason, setReason] = useState("")
  const num = o.owner.suggested_number
  const save = useMutation({
    mutationFn: () => setPhoneOwner(caseId, extraction, { name: name.trim() || undefined, identityKey: useNumber && num ? num.identity_key : undefined }, reason.trim()),
    onSuccess: () => {
      onDone()
      void qc.invalidateQueries({ queryKey: ["phone-overview", caseId] })
      void qc.invalidateQueries({ queryKey: ["phone-profile", caseId] })
      void qc.invalidateQueries({ queryKey: ["phones", caseId] })
    },
  })
  const ready = (name.trim() || useNumber) && reason.trim()
  return (
    <form aria-label="Set the owner" className="mt-2 flex flex-col gap-2 rounded border bg-background p-3 text-sm"
      onSubmit={(e) => { e.preventDefault(); if (ready) save.mutate() }}>
      <label className="flex flex-col gap-0.5">
        <span className="font-medium">Owner's name</span>
        <input className="rounded border bg-background px-2 py-1" maxLength={120} value={name} onChange={(e) => setName(e.target.value)}
          placeholder={o.owner.suggested ? `For example ${o.owner.suggested.name}` : "The person this phone belongs to"} />
      </label>
      {num && (
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={useNumber} onChange={(e) => setUseNumber(e.target.checked)} />
          <span>The owner's number is {num.text}</span>
        </label>
      )}
      <label className="flex flex-col gap-0.5">
        <span className="font-medium">How you know, in your own words</span>
        <textarea className="rounded border bg-background px-2 py-1" rows={2} value={reason} onChange={(e) => setReason(e.target.value)}
          placeholder="For example: the Apple ID and the folder label both name this person" />
      </label>
      <span className="flex items-center gap-2">
        <Button type="submit" size="sm" disabled={!ready || save.isPending}
          disabledReason={!(name.trim() || useNumber) ? "Type the owner's name or tick the number." : !reason.trim() ? "Say how you know." : undefined}>Save owner</Button>
        <Button type="button" size="sm" variant="outline" onClick={onDone}>Cancel</Button>
        {save.isPending && <span role="status" className="text-xs">Saving</span>}
      </span>
      {save.isError && <p role="alert" className="text-xs">{failureText(save.error, "The owner could not be saved. Try again.")}</p>}
    </form>
  )
}

function WhoseBlock({ caseId, extraction, o, canEdit }: { caseId: string; extraction: string; o: Overview; canEdit: boolean }) {
  const [setting, setSetting] = useState(false)
  const person = o.owner.set_by_person
  const sug = o.owner.suggested
  const c = o.clues
  return (
    <section aria-label="Whose phone" className="rounded-lg border bg-card p-4 text-sm">
      <h2 className="mb-2 font-semibold">Whose phone</h2>
      {person ? (
        <p>
          <span className="text-base font-medium">{[person.name, person.number].filter(Boolean).join(" · ")}</span>
          <span className="ml-2 rounded-sm bg-muted px-1.5 py-0.5 text-xs">Set by {person.by ?? "a person"}{person.at ? ` on ${person.at}` : ""}</span>
          {person.reason && <InfoTip text={`Reason given: ${person.reason}`} />}
        </p>
      ) : sug || o.owner.suggested_number ? (
        <p>
          <span className="text-base font-medium">{[sug?.name, o.owner.suggested_number?.text].filter(Boolean).join(" · ")}</span>
          <span className="ml-2 rounded-sm bg-muted px-1.5 py-0.5 text-xs">Suggested by Loupe</span>
          <InfoTip text={[sug?.words, o.owner.suggested_number ? `Number: ${o.owner.suggested_number.words}` : null].filter(Boolean).join(" ")} />
        </p>
      ) : (
        <p className="text-base">No owner yet. Nothing on the phone names one: use the clues below.</p>
      )}
      {!person && (sug || o.owner.suggested_number) && (
        <p className="mt-1 text-xs text-muted-foreground">A suggestion comes from the phone's own records and is not a check. Weigh the clues below, then set the owner.</p>
      )}
      {person && (sug || o.owner.suggested_number) && (
        <p className="mt-1 text-xs text-muted-foreground">Loupe suggested {[sug?.name, o.owner.suggested_number?.text].filter(Boolean).join(" · ")}.</p>
      )}
      {!setting && (
        <Button size="sm" variant="outline" className="mt-2" onClick={() => setSetting(true)} disabled={!canEdit}
          disabledReason="A case member who can edit can set the owner.">{person ? "Change the owner" : "Set the owner"}</Button>
      )}
      {setting && <SetOwnerForm caseId={caseId} extraction={extraction} o={o} onDone={() => setSetting(false)} />}

      <h3 className="mb-1 mt-4 text-xs font-semibold uppercase tracking-wider text-muted-foreground">Clues on the phone</h3>
      <dl className="grid grid-cols-1 gap-x-3 gap-y-1 text-[13px] sm:grid-cols-[minmax(0,9rem)_minmax(0,1fr)]">
        {c.accounts.map((a) => (
          <div key={`${a.what}:${a.value}`} className="contents">
            <dt className="text-muted-foreground">{a.what}</dt>
            <dd className="[overflow-wrap:anywhere]">{a.value} <span className="text-xs text-muted-foreground">({a.where})</span></dd>
          </div>
        ))}
        {c.accounts_total > c.accounts.length && (
          <><dt /><dd className="text-xs text-muted-foreground">{n(c.accounts_total - c.accounts.length)} more accounts are in the full summary.</dd></>
        )}
        {c.device_names.map((d) => (
          <div key={`${d.what}:${d.value}`} className="contents"><dt className="text-muted-foreground">{d.what}</dt><dd className="[overflow-wrap:anywhere]">{d.value}</dd></div>
        ))}
        {c.numbers.length > 0 && <><dt className="text-muted-foreground">Numbers in the device information</dt><dd>{c.numbers.join(", ")}</dd></>}
        {c.imei.length > 0 && <><dt className="text-muted-foreground">IMEI</dt><dd>{c.imei.join(", ")}</dd></>}
        {c.file_name && <><dt className="text-muted-foreground">File name as received</dt><dd className="[overflow-wrap:anywhere]">{c.file_name}</dd></>}
        <dt className="text-muted-foreground">Production folder</dt><dd className="[overflow-wrap:anywhere]">{folderWords(o)}</dd>
        {c.accounts.length + c.device_names.length + c.numbers.length === 0 && (
          <><dt /><dd className="text-muted-foreground">The report names no account, device name or number for this phone.</dd></>
        )}
      </dl>
      {(c.app_entries_total ?? 0) > 0 && (
        <details className="mt-2 text-xs text-muted-foreground" data-testid="clues-app-entries">
          <summary className="cursor-pointer">
            {n(c.app_entries_total ?? 0)} {c.app_entries_total === 1 ? "entry" : "entries"} the phone's apps saved for themselves (keys, tokens, Wi-Fi and device names). They rarely point to a person.
          </summary>
          <p className="mt-1 [overflow-wrap:anywhere]">
            {(c.app_entries ?? []).join(" · ")}
            {(c.app_entries_total ?? 0) > (c.app_entries ?? []).length ? ` · and ${n((c.app_entries_total ?? 0) - (c.app_entries ?? []).length)} more` : ""}
          </p>
        </details>
      )}
    </section>
  )
}

function DeviceBlock({ o, zone }: { o: Overview; zone: string }) {
  const d = o.device
  const rows: [string, string | null][] = [
    ["Device", [d.make, d.model].filter(Boolean).join(" ") || null],
    ["System", d.os],
    ["Extraction type", d.extraction_types.join("; ") || null],
    ["Extracted", extractedWords(d.extraction_start, zone) ?? d.extraction_month],
    ["Tool and version", d.tool.join("; ") || null],
    ["Report file", d.report_file],
    ["Received as", d.received_as],
    ["Production folder", folderWords(o)],
  ]
  return (
    <section aria-label="Device and extraction" className="rounded-lg border bg-card p-4 text-sm">
      <h2 className="mb-2 font-semibold">Device and extraction</h2>
      <dl className="grid grid-cols-1 gap-x-3 gap-y-1 text-[13px] sm:grid-cols-[minmax(0,9rem)_minmax(0,1fr)]">
        {rows.map(([k, v]) => (
          <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="[overflow-wrap:anywhere]">{v ?? "Not in the report"}</dd></div>
        ))}
      </dl>
    </section>
  )
}

function HoldsBlock({ caseId, extraction }: { caseId: string; extraction: string }) {
  const q = useQuery({ queryKey: ["phone-overview", caseId, extraction, "counts"], queryFn: () => getOverviewCounts(caseId, extraction), enabled: !!caseId && !!extraction })
  const counts = q.data
  return (
    <section aria-label="What it holds" className="rounded-lg border bg-card p-4 text-sm">
      <h2 className="mb-2 font-semibold">What it holds</h2>
      {q.isPending && <p role="status" className="text-muted-foreground">Counting what this phone holds. A large phone takes up to a minute the first time it is opened.</p>}
      {q.isError && <p role="alert">{failureText(q.error, "The counts could not be read. Reload the page to try again.")}</p>}
      {counts && <ul className="flex flex-col gap-0.5">
        {counts.map((c) => (
          <li key={c.key} className={c.part ? "pl-4 text-[13px]" : undefined}>
            <Link className="flex justify-between gap-3 rounded px-1 py-0.5 hover:bg-muted" to={c.link} aria-label={`${c.words}: ${n(c.count)}`}>
              <span className="underline-offset-2 hover:underline">{c.words}</span>
              <span className="font-mono tabular-nums">{n(c.count)}</span>
            </Link>
            {c.note && <p className="px-1 text-xs text-muted-foreground" data-testid={`count-note-${c.key}`}>{c.note}</p>}
          </li>
        ))}
      </ul>}
      {counts?.some((c) => c.apart) && (
        <p className="mt-2 text-xs text-muted-foreground">Text and picture messages are listed apart: Loupe does not show them in Conversations yet. Each count opens the messages themselves.</p>
      )}
    </section>
  )
}

/** lx-phonecheck's comparison with Cellebrite Reader, one click away: a long table is a detail a person chooses. */
function CompareWithReader({ caseId, extraction }: { caseId: string; extraction: string }) {
  const [open, setOpen] = useState(false)
  if (!CellebriteTable) return null
  return (
    <section aria-label="Compare with Cellebrite Reader" className="rounded-lg border bg-card p-4 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">Compare with Cellebrite Reader</h2>
        <Button size="sm" variant="outline" aria-expanded={open} onClick={() => setOpen((v) => !v)}>{open ? "Hide the comparison" : "Show the counts beside Reader's"}</Button>
      </div>
      {open && <div className="mt-3"><Suspense fallback={<p role="status">Loading the comparison</p>}><CellebriteTable caseId={caseId} extraction={extraction} /></Suspense></div>}
    </section>
  )
}

/** The overview of one phone (lx-phoneopen A): name, whose it is, the device and extraction, and what it holds.
 * Everything else comes after a choice: Conversations, Media, and the full summary. */
export function PhoneOverview({ caseId, extraction, canEdit, children }: { caseId: string; extraction: string; canEdit: boolean; children?: React.ReactNode }) {
  const q = useQuery({ queryKey: ["phone-overview", caseId, extraction], queryFn: () => getOverview(caseId, extraction), enabled: !!caseId && !!extraction })
  const { zone } = useViewZone(caseId)
  const tag = useCasePhoneTags(caseId).byId.get(extraction)
  if (q.isPending) return <p role="status" className="p-4 text-sm">Loading the phone</p>
  if (q.isError || !q.data)
    return (
      <div role="alert" className="p-4 text-sm">
        <p>{failureText(q.error, "This phone could not be loaded.")}</p>
        <Button size="sm" variant="outline" className="mt-2" onClick={() => void q.refetch()}>Try again</Button>
      </div>
    )
  const o = q.data
  const phone = `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(extraction)}`
  return (
    <div className="flex flex-col gap-3" data-testid="phone-overview">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {tag && <PhoneTag phone={tag} className="text-base" />}
        <RenameInPlace caseId={caseId} extraction={extraction} label={o.name.label ?? "This phone"} canEdit={canEdit} />
        <p className="basis-full text-xs text-muted-foreground">
          {o.name.set_by_person ? `Named by ${o.name.by ?? "a person"}${o.name.at ? ` on ${o.name.at}` : ""}.` : "Named from the report: the device model and when it was extracted."}
        </p>
      </div>
      <div className="text-sm" data-testid="phone-read-line">
        {PhoneCheckLine ? <Suspense fallback={<p>{readWords(o)}</p>}><PhoneCheckLine caseId={caseId} extraction={extraction} /></Suspense> : <p>{readWords(o)}</p>}
      </div>
      {zoneWaitWords(o.times_without_zone) && (
        <p className="text-sm" data-testid="phone-zone-wait">
          {zoneWaitWords(o.times_without_zone)}{" "}
          <Link className="underline" to={`/cases/${encodeURIComponent(caseId)}/phones/set-up?phone=${encodeURIComponent(extraction)}`}>Choose it on Set up</Link>
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button asChild size="sm"><Link to={`${phone}/records/conversations`}>Read the conversations</Link></Button>
        <Button asChild size="sm" variant="outline"><Link to={`${phone}/records/media`}>Pictures and files</Link></Button>
        {HAS_DAY && <Button asChild size="sm" variant="outline"><Link to={`${phone}/day`}>Day by day</Link></Button>}
        <Button asChild size="sm" variant="outline"><Link to={`/cases/${encodeURIComponent(caseId)}/phones?all=1`}>All phones together</Link></Button>
      </div>
      <div className="grid gap-3 lg:grid-cols-3 [&>*]:min-w-0">
        <WhoseBlock caseId={caseId} extraction={extraction} o={o} canEdit={canEdit} />
        <DeviceBlock o={o} zone={zone} />
        <HoldsBlock caseId={caseId} extraction={extraction} />
      </div>
      {CellebriteTable && <CompareWithReader caseId={caseId} extraction={extraction} />}
      {children}
    </div>
  )
}
