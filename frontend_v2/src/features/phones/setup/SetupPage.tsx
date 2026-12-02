import { useEffect, useMemo } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { useQueries, useQuery } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/cn"
import { useCase } from "@/features/cases/hooks/use-cases"
import { PhoneReadinessCard } from "@/features/evidence/components/PhoneReadinessCard"
import { useJobs } from "@/features/evidence/hooks/use-jobs"
import { phonesQuery } from "../phones-query"
import { phoneProfileQuery } from "../phone-queries"
import { readingsAPI, type Reading } from "../review/readings.api"
import { IdentityLinkGroup } from "../review/IdentityLinkGroup"
import { PeopleSuggestions } from "../review/PeopleSuggestions"
import { ReadingRechecks } from "../review/ReadingRechecks"
import type { Profile } from "../schemas"
import { PhoneSetup } from "../summary/PhoneSetup"
import { SetOwner } from "../summary/SetOwner"
import { PhoneShape } from "../ui/PhoneChip"
import { AutomaticReading } from "./AutomaticReading"
import { ReadingCheck } from "./ReadingCheck"
import { arrivalWords, investigatorNeeds, NEED_ACTION, NEED_ANCHOR, needTitle, phoneStatus, readingsMark, settleTitle, technicalNeeds, type PhoneStatus } from "./setup-words"
import { CaseZonePicker } from "../ui/CaseZonePicker"

/**
 * Phones › Set up (screen 6). For whoever can set the case up: every phone with how it arrived and what is left to
 * settle, the chosen phone's decisions (time zone, clock, owner) each with a reason and undo, and the check of how
 * the system read it. People who can only view the case see each phone's readings state as a plain mark.
 */
const EDIT_ROLES = ["owner", "editor", "admin_access"]

const PILL: Record<PhoneStatus["tone"], string> = {
  ready: "bg-status-success-soft text-status-success",
  todo: "bg-status-warning-soft text-status-warning",
  busy: "bg-status-info-soft text-status-info",
  held: "bg-status-neutral-soft text-foreground",
}

function go(anchor: string) {
  // the control may sit in a folded section (Settings for a phone, or the system owner's part): open it first
  let d = document.getElementById(anchor)?.closest("details")
  while (d) {
    d.open = true
    d = d.parentElement?.closest("details") ?? null
  }
  window.location.hash = anchor
  document.getElementById(anchor)?.scrollIntoView({ block: "start", behavior: "smooth" })
}

function PhoneRow({ label, index, owner, profile, readings, chosen, onChoose }: {
  label: string; index: number; owner: string | null; profile: Profile | undefined; readings: Reading[]; chosen: boolean; onChoose: () => void
}) {
  const status = profile ? phoneStatus(profile) : null
  const progress = profile?.phone.ingest_progress
  const mark = readingsMark(readings)
  return (
    <li>
      <button type="button" onClick={onChoose} aria-current={chosen ? "true" : undefined}
        className="flex w-full items-center gap-3 border-t px-1 py-3 text-left hover:bg-muted/60 aria-[current=true]:bg-muted/40 aria-[current=true]:shadow-[inset_3px_0_0_var(--color-foreground)]">
        <PhoneShape index={index} />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold">{label} <span className="font-normal text-muted-foreground">{owner ?? "owner not set yet"}</span></span>
          <span className="mt-0.5 block text-xs text-muted-foreground">{profile ? arrivalWords(profile) : "Loading this phone's summary. The first time after a change it can take up to half a minute."}</span>
          {profile?.verdict.word === "Still reading" && progress != null && (
            <span className="mt-2 block h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden><span className="block h-full bg-status-info" style={{ width: `${Math.round(progress * 100)}%` }} /></span>
          )}
          {!mark.checked && <span className="mt-0.5 block text-xs text-muted-foreground">{readings.filter((r) => r.status === "open").length.toLocaleString("en-US")} readings for the system owner to check. Nothing for investigators to do.</span>}
        </span>
        {status && <span className={cn("shrink-0 rounded-full px-2.5 py-1 text-xs font-semibold", PILL[status.tone])}>{status.word}</span>}
      </button>
    </li>
  )
}

type Need = Profile["needs"][number]

/** One item: what it is, what it means, what happens if it is left, and who settles it (setup_guide.py). */
function Item({ need, canEdit }: { need: Need; canEdit: boolean }) {
  return (
    <div className="flex items-start gap-3 border-t py-3" data-testid={`need-${need.kind}`}>
      <div className="flex-1">
        <p className="text-sm font-semibold">{needTitle(need.kind)}</p>
        <p className="mt-0.5 text-[13px] leading-relaxed">{need.words}</p>
        {need.means && <p className="mt-0.5 text-[13px] leading-relaxed text-muted-foreground">{need.means}</p>}
        {need.if_left && <p className="mt-0.5 text-[13px] leading-relaxed text-muted-foreground">{need.if_left}</p>}
        {need.who_words && <p className="mt-1 text-xs font-medium text-muted-foreground">{need.who_words}{need.waits ? "." : ". It can be left as it is."}</p>}
      </div>
      {NEED_ANCHOR[need.kind] && canEdit && (
        <Button variant="outline" onClick={() => go(NEED_ANCHOR[need.kind])}>{NEED_ACTION[need.kind]}</Button>
      )}
    </div>
  )
}

function Decisions({ caseId, extraction, label, profile, canEdit, clockWords }: { caseId: string; extraction: string; label: string; profile: Profile; canEdit: boolean; clockWords?: string }) {
  const needs = investigatorNeeds(profile.needs)
  const waiting = needs.filter((n) => n.waits !== false).length
  return (
    <section aria-label={`${label}: for investigators`} className="flex flex-[1_1_420px] flex-col gap-1 rounded-xl border bg-card p-[18px]">
      <h2 className="text-[15px] font-semibold">{settleTitle(label, waiting)}</h2>
      <p className="mb-2 text-[13px] text-muted-foreground">For investigators. These choices change what the evidence says, so each is recorded with who made it and why, and can be undone.</p>
      {needs.length === 0 && <p className="text-[13px] text-muted-foreground">Nothing on this phone waits for an investigator. The settings below can still be changed, each with a reason.</p>}
      {needs.map((n) => <Item key={n.kind} need={n} canEdit={canEdit} />)}
      {clockWords && (
        <div className="flex items-start gap-3 border-t py-3">
          <div className="flex-1">
            <p className="text-sm font-semibold">Is the clock right?</p>
            <p className="mt-0.5 text-[13px] leading-relaxed text-muted-foreground">{clockWords}</p>
            <p className="mt-1 text-xs font-medium text-muted-foreground">An investigator decides. It can be left as it is.</p>
          </div>
          {canEdit && <Button variant="outline" onClick={() => go("set-clock")}>Add an offset</Button>}
        </div>
      )}
      <details className="border-t pt-2 text-[13px]">
        <summary className="cursor-pointer py-1 font-medium">Settings for {label}</summary>
        <div className="text-[13px] [&_.text-xs]:text-[12px]">
          <PhoneSetup caseId={caseId} extraction={extraction} />
          {canEdit && <SetOwner caseId={caseId} extraction={extraction} owner={profile.owner} />}
        </div>
      </details>
    </section>
  )
}

export default function SetupPage() {
  const { id: caseId = "" } = useParams()
  const [params, setParams] = useSearchParams()
  const kase = useCase(caseId)
  const canEdit = !!kase.data?.user_role && EDIT_ROLES.includes(kase.data.user_role)
  const phones = useQuery({ ...phonesQuery(caseId), enabled: !!caseId })
  const list = useMemo(() => (phones.data?.phones ?? []).map((p, index) => ({ p, index })).filter(({ p }) => p.standing !== "superseded"), [phones.data])
  const profiles = useQueries({ queries: list.map(({ p }) => ({ ...phoneProfileQuery(caseId, p.extraction_id), enabled: !!caseId })) })
  const readings = useQuery({ queryKey: ["phone-readings", caseId], queryFn: () => readingsAPI.list(caseId), enabled: !!caseId })
  const jobs = useJobs(caseId, true)
  const reading = (jobs.data ?? []).filter((j) => j.job_type === "phone_capture" && j.status !== "completed")
  const items = readings.data?.items ?? []
  const byPhone = (ext: string) => items.filter((r) => r.extraction_id === ext)
  const firstToSettle = list.findIndex((_, i) => (profiles[i]?.data?.needs.length ?? 0) > 0)
  // a link from a record names one reading (?reading=<id>): open its phone on it
  const linked = items.find((r) => r.id === params.get("reading"))
  const chosenId = params.get("phone") ?? linked?.extraction_id ?? list[Math.max(0, firstToSettle)]?.p.extraction_id
  const ci = list.findIndex(({ p }) => p.extraction_id === chosenId)
  const chosen = ci >= 0 ? list[ci] : undefined
  const chosenProfile = ci >= 0 ? profiles[ci]?.data : undefined
  const setup = useQuery({
    queryKey: ["phone-setup", caseId, chosen?.p.extraction_id],
    queryFn: () => import("../api").then((m) => m.getPhoneSetup(caseId, chosen!.p.extraction_id)),
    enabled: !!chosen,
  })
  const clockWords = setup.data
    ? setup.data.clock.periods.length === 0
      ? "No offset has been recorded. Times are as the phone's clock gave them."
      : `${setup.data.clock.periods.length} clock ${setup.data.clock.periods.length === 1 ? "offset is" : "offsets are"} recorded, each by decision. See the settings below.`
    : undefined
  const identity = params.get("decision") === "link_phone_identity" ? params.get("identity") : null
  const people = params.get("panel") === "people"
  useEffect(() => { document.title = "Set up the phones · Loupe" }, [])
  const choose = (ext: string) => setParams((p) => { const n = new URLSearchParams(p); n.set("phone", ext); return n }, { replace: true })
  const base = `/cases/${encodeURIComponent(caseId)}`
  return (
    <div className="flex h-full flex-col gap-5 overflow-auto px-4 py-6 text-foreground sm:px-8">
      <div>
        <nav aria-label="Breadcrumb" className="text-xs text-muted-foreground"><Link className="underline-offset-2 hover:underline" to={`${base}/phones`}>Phones</Link> / Set up</nav>
        <h1 className="mt-1 text-2xl font-bold">Setting up the phones</h1>
        <p className="mt-1 text-[13px] text-muted-foreground">
          {canEdit
            ? "Decisions for investigators come first: they change what the evidence says and each is recorded. How Loupe read the reports is at the bottom, for the system owner; nothing there changes a message."
            : "You can view this case. Whoever owns or edits it makes these decisions. How Loupe read the reports is at the bottom, for the system owner."}
        </p>
        {caseId && <CaseZonePicker caseId={caseId} className="mt-2" />}
      </div>
      {phones.isError && <p role="alert" className="text-[13px]">The phones of this case could not be loaded. <Button size="sm" variant="outline" onClick={() => void phones.refetch()}>Try again</Button></p>}
      {readings.isError && <p role="alert" className="text-[13px]">The readings of this case could not be loaded, so the reading checks are not shown. <Button size="sm" variant="outline" onClick={() => void readings.refetch()}>Try again</Button></p>}
      <div className="flex flex-wrap gap-4">
        <section aria-label="Phones in this case" className="flex flex-[1_1_420px] flex-col gap-1 rounded-xl border bg-card p-[18px]">
          <div className="mb-2 flex items-center justify-between gap-2">
            <h2 className="text-[15px] font-semibold">Phones in this case</h2>
            {canEdit && <Button asChild><Link to={`${base}/evidence`}>Add a phone report</Link></Button>}
          </div>
          {phones.isLoading && <p role="status" className="text-[13px]">Loading the phones.</p>}
          {phones.data && list.length === 0 && <p className="text-[13px] text-muted-foreground">This case has no phone yet. Add a phone report from the evidence page; it shows here while it is read.</p>}
          <ul>
            {list.map(({ p, index }, i) => (
              <PhoneRow key={p.extraction_id} label={p.label} index={index} owner={p.owner?.name ?? null} profile={profiles[i]?.data}
                readings={byPhone(p.extraction_id)} chosen={p.extraction_id === chosen?.p.extraction_id} onChoose={() => choose(p.extraction_id)} />
            ))}
          </ul>
          {reading.length > 0 && (
            <div className="mt-2 flex flex-col gap-2 border-t pt-3">
              <h3 className="text-sm font-semibold">Reports being read</h3>
              {reading.map((j) => <PhoneReadinessCard key={j.id} job={j} />)}
            </div>
          )}
        </section>
        {chosen && chosenProfile && (
          <Decisions caseId={caseId} extraction={chosen.p.extraction_id} label={chosen.p.label} profile={chosenProfile} canEdit={canEdit} clockWords={clockWords} />
        )}
      </div>
      {canEdit && (
        <section aria-label="People the phones may share" className="flex flex-col gap-3 rounded-xl border bg-card p-5 text-[13px]">
          <nav aria-label="People" className="flex gap-3">
            {people ? <Link className="underline" to={`${base}/phones/set-up`}>Hide the people the phones may share</Link> : <Link className="underline" to={`${base}/phones/set-up?panel=people`}>People the phones may share</Link>}
          </nav>
          <p className="text-muted-foreground">For investigators. Whether two phones hold the same person changes whose messages are read together. An investigator decides; it can be left as it is.</p>
          {identity && <IdentityLinkGroup caseId={caseId} identityKey={identity} />}
          {people && <PeopleSuggestions caseId={caseId} />}
        </section>
      )}
      <details id="for-system-owner" className="rounded-xl border bg-card p-5 text-[13px]" open={!!linked || (params.get("panel") === "readings")}>
        <summary className="cursor-pointer text-[15px] font-semibold">For the system owner: how Loupe read the reports</summary>
        <p className="mt-1 text-muted-foreground">Readings, field mappings and re-reads. Nothing here changes what a message says; until a reading is checked, the records it touched carry a small mark. Investigators can leave this section.</p>
        {chosen && chosenProfile && technicalNeeds(chosenProfile.needs).map((n) => <Item key={n.kind} need={n} canEdit={canEdit} />)}
        <div className="mt-3 flex flex-col gap-4">
          <AutomaticReading caseId={caseId} extraction={chosen?.p.extraction_id ?? list[0]?.p.extraction_id} />
          {chosen && canEdit && readings.data && (
            <ReadingCheck caseId={caseId} extraction={chosen.p.extraction_id} label={chosen.p.label} items={items} initial={linked?.id} zone={phones.data?.case_zone.name ?? "UTC"} />
          )}
          {chosen && !canEdit && readings.data && (
            <section aria-label={`Readings of ${chosen.p.label}`} className="rounded-xl border p-5 text-[13px]">
              <h2 className="text-[15px] font-semibold">How the system read {chosen.p.label}</h2>
              <p className="mt-1">{readingsMark(byPhone(chosen.p.extraction_id)).words}</p>
            </section>
          )}
          {canEdit && <ReadingRechecks caseId={caseId} />}
        </div>
      </details>
    </div>
  )
}
