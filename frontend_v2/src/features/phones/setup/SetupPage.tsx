import { useEffect, useMemo, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/cn"
import { useCase } from "@/features/cases/hooks/use-cases"
import { PhoneReadinessCard } from "@/features/evidence/components/PhoneReadinessCard"
import { useJobs } from "@/features/evidence/hooks/use-jobs"
import { failureText, getSettings, putSettings, setOwner } from "../api"
import { PhoneTag, useCasePhoneTags } from "../common"
import { phoneProfileQuery } from "../phone-queries"
import { readingsAPI } from "../review/readings.api"
import { identitiesAPI } from "../review/identities.api"
import { IdentityLinkGroup } from "../review/IdentityLinkGroup"
import { PeopleSuggestions } from "../review/PeopleSuggestions"
import { ReadingRechecks } from "../review/ReadingRechecks"
import { PhoneSetup } from "../summary/PhoneSetup"
import { SetOwner } from "../summary/SetOwner"
import { CaseZonePicker } from "../ui/CaseZonePicker"
import { zoneOptionLabel } from "../ui/zone-choice"
import { AutomaticReading } from "./AutomaticReading"
import { ReadingCheck } from "./ReadingCheck"
import { confirmReason, deviceWords, setupPageQuery, type OwnerRow, type SameRow, type SetupPageData } from "./setup-page.api"
import { TranslationSetting } from "./TranslationSetting"

/**
 * Set up the phones (pd-trust D; design Setup.dc.html). It opens with the count of decisions for investigators and
 * of things for the system owner. For investigators: whose phone each one is (Loupe's suggestion marked as one, its
 * clues with their sources, a one-click confirm), the case time zone with its reason, and "Are these the same
 * person?". Beside them the case's settings (translations) and the system owner's section, holding only real
 * problems; how Loupe read each report waits behind "Show the checks". Counts and words come from the server.
 */
const EDIT_ROLES = ["owner", "editor", "admin_access"]

function Card({ id, title, aside, children, className }: { id: string; title: string; aside?: string; children: React.ReactNode; className?: string }) {
  return (
    <section aria-labelledby={id} className={cn("rounded-xl border bg-card p-4", className)}>
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 id={id} className="text-[15px] font-semibold">{title}</h2>
        {aside && <span className="text-xs text-muted-foreground">{aside}</span>}
      </div>
      {children}
    </section>
  )
}

function OwnerItem({ caseId, o, canEdit }: { caseId: string; o: OwnerRow; canEdit: boolean }) {
  const qc = useQueryClient()
  const tags = useCasePhoneTags(caseId)
  const [other, setOther] = useState(false)
  const profile = useQuery({ ...phoneProfileQuery(caseId, o.extraction_id), enabled: other })
  const confirm = useMutation({
    mutationFn: () => setOwner(caseId, o.extraction_id, o.identity_key!, confirmReason(o)),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["phone-set-up-page", caseId] })
      void qc.invalidateQueries({ queryKey: ["phones", caseId] })
      void qc.invalidateQueries({ queryKey: ["phone-profile", caseId, o.extraction_id] })
    },
  })
  const tag = tags.byId.get(o.extraction_id)
  const device = deviceWords(o.device)
  return (
    <div className="flex flex-wrap items-start gap-3 border-t py-3 first:border-t-0" data-testid={`owner-${o.tag}`}>
      <span className="pt-0.5">{tag ? <PhoneTag phone={tag} tagOnly /> : <span className="text-sm font-semibold">{o.tag}</span>}</span>
      <div className="min-w-0 flex-[1_1_300px]">
        {device && <p className="text-xs text-muted-foreground">{device}</p>}
        <p className="text-sm">
          <span className="font-semibold">{o.who}</span>
          {o.suggested && <span className="ml-2 text-xs text-muted-foreground">Loupe's suggestion. Nobody on the case has confirmed it.</span>}
        </p>
        {o.clues.length > 0 && (
          <ul className="mt-1 list-disc pl-5 text-[13px] leading-relaxed">
            {o.clues.map((c, i) => <li key={i}>{c.what}{c.value ? ` ${c.value}` : ""} <span className="text-muted-foreground">({c.source})</span></li>)}
          </ul>
        )}
        {(o.clues_more ?? 0) > 0 && <p className="text-xs text-muted-foreground">{o.clues_more!.toLocaleString("en-US")} more clues on the phone's page.</p>}
        {o.state === "unknown" && o.clues.length === 0 && <p className="mt-1 text-[13px] text-muted-foreground">The report holds nothing that names the owner. Choose the owner if you know who it is.</p>}
        {other && profile.data && <SetOwner caseId={caseId} extraction={o.extraction_id} owner={profile.data.owner} />}
        {other && profile.isLoading && <p role="status" className="text-xs">Loading this phone's numbers</p>}
        {confirm.isError && <p role="alert" className="text-xs">{failureText(confirm.error, "The owner could not be saved.")}</p>}
      </div>
      {canEdit && (o.state === "suggested" || o.state === "unknown") && (
        <div className="flex shrink-0 flex-wrap gap-2">
          {o.state === "suggested" && o.identity_key && (
            <Button onClick={() => confirm.mutate()} disabled={confirm.isPending}>Confirm {o.who}</Button>
          )}
          <Button variant="outline" onClick={() => setOther((v) => !v)} aria-expanded={other}>
            {o.state === "suggested" ? "Someone else…" : "Choose the owner…"}
          </Button>
        </div>
      )}
    </div>
  )
}

function ZoneCard({ caseId, zone, canEdit }: { caseId: string; zone: SetupPageData["zone"]; canEdit: boolean }) {
  const qc = useQueryClient()
  const [choose, setChoose] = useState(false)
  const use = useMutation({
    mutationFn: () => putSettings(caseId, zone.name),
    onSuccess: () => void qc.invalidateQueries(),
  })
  const label = zoneOptionLabel(zone.name)
  return (
    <Card id="setup-zone" title="2. Which time zone should the case read in?">
      <div className="flex flex-wrap items-start gap-3" data-testid="setup-zone">
        <p className="min-w-0 flex-[1_1_320px] text-[13px] leading-relaxed">
          <span className="font-semibold">{zone.state === "unset" ? "No case zone set yet" : label}</span>{" "}
          {zone.state === "proposed" && <span className="mr-1 rounded bg-status-info-soft px-1.5 py-0.5 text-xs">From the phones’ reports</span>}
          {zone.state === "chosen" ? "Chosen for this case." : zone.note}{" "}
          This changes only how times are shown. The phones' own records stay as they were.
        </p>
        {canEdit && (
          <div className="flex shrink-0 flex-wrap gap-2">
            {zone.state === "proposed" && <Button onClick={() => use.mutate()} disabled={use.isPending}>Use {label}</Button>}
            <Button variant="outline" onClick={() => setChoose((v) => !v)} aria-expanded={choose}>Choose another</Button>
          </div>
        )}
      </div>
      {choose && <CaseZonePicker caseId={caseId} className="mt-2" />}
      {use.isError && <p role="alert" className="text-xs">{failureText(use.error, "The time zone was not saved. Try again.")}</p>}
      <p className="mt-2 text-xs text-muted-foreground">Anyone on the case can still choose a zone for their own view, from “Times in” at the top of any phone screen. That changes nothing for anyone else.</p>
    </Card>
  )
}

function SameItem({ caseId, s, canEdit }: { caseId: string; s: SameRow; canEdit: boolean }) {
  const qc = useQueryClient()
  const [done, setDone] = useState<string | null>(null)
  const decide = useMutation({
    mutationFn: (join: boolean) => {
      if (join) {
        return identitiesAPI.decide(caseId, {
          decision: "link_phone_identity", identity_keys: s.identity_keys,
          ...(s.dossier_id ? { dossier_id: s.dossier_id } : { new_person_name: s.new_person_name ?? s.who }),
          reasons_shown: s.reasons.map((reason) => ({ reason })), origin: "review", expected_revision: s.expected_revision,
        })
      }
      const [first, ...rest] = s.identity_keys
      return identitiesAPI.decide(caseId, {
        decision: "reject_phone_identity_link", identity_keys: [first],
        ...(s.dossier_id ? { dossier_id: s.dossier_id } : rest[0] ? { target_identity_key: rest[0] } : {}),
        expected_revision: s.expected_revision,
      })
    },
    onSuccess: (_d, join) => {
      setDone(join ? "Joined: they show as one person in search and in “Between two people”." : "Kept apart. Loupe will not suggest it again.")
      void qc.invalidateQueries({ queryKey: ["phone-set-up-page", caseId] })
      void qc.invalidateQueries({ queryKey: ["phone-identity-suggestions", caseId] })
    },
  })
  return (
    <div className="flex flex-wrap items-start gap-3 border-t py-3 first:border-t-0" data-testid="same-person">
      <div className="min-w-0 flex-[1_1_320px]">
        <p className="text-sm font-semibold">{s.who}</p>
        <p className="mt-0.5 text-[13px] leading-relaxed text-muted-foreground">{s.why}</p>
        {done && <p role="status" className="mt-1 text-xs">{done}</p>}
        {decide.isError && <p role="alert" className="mt-1 text-xs">{failureText(decide.error, "That could not be saved. Reload and try again.")}</p>}
      </div>
      {canEdit && !done && (
        <div className="flex shrink-0 flex-wrap gap-2">
          <Button onClick={() => decide.mutate(true)} disabled={decide.isPending}>Treat as one person</Button>
          <Button variant="outline" onClick={() => decide.mutate(false)} disabled={decide.isPending}>Keep apart</Button>
        </div>
      )}
    </div>
  )
}

function OnePhoneSettings({ caseId }: { caseId: string }) {
  const tags = useCasePhoneTags(caseId)
  const [ext, setExt] = useState("")
  const chosen = ext || tags.active[0]?.id || ""
  return (
    <details className="rounded-xl border bg-card p-4 text-[13px]">
      <summary className="cursor-pointer font-medium">One phone's own settings: a clock that was wrong, or a phone in another zone</summary>
      <p className="mt-1 text-muted-foreground">Rarely needed. Each change is recorded with who made it and why, and can be undone.</p>
      <label className="mt-2 flex items-center gap-2 text-xs">
        Phone
        <select className="rounded border bg-background px-2 py-1" value={chosen} onChange={(e) => setExt(e.target.value)}>
          {tags.active.map((p) => <option key={p.id} value={p.id}>{p.tag} · {p.name ?? p.label}</option>)}
        </select>
      </label>
      {chosen && <PhoneSetup caseId={caseId} extraction={chosen} />}
    </details>
  )
}

function SystemOwner({ caseId, data, canEdit, open }: { caseId: string; data: SetupPageData; canEdit: boolean; open: boolean }) {
  const [show, setShow] = useState(open)
  const tags = useCasePhoneTags(caseId)
  const [params] = useSearchParams()
  const readings = useQuery({ queryKey: ["phone-readings", caseId], queryFn: () => readingsAPI.list(caseId), enabled: !!caseId })
  const settings = useQuery({ queryKey: ["phone-settings", caseId], queryFn: () => getSettings(caseId), enabled: !!caseId, staleTime: 60_000 })
  const items = readings.data?.items ?? []
  const linked = items.find((r) => r.id === params.get("reading"))
  const [ext, setExt] = useState("")
  const chosen = ext || linked?.extraction_id || tags.active[0]?.id || ""
  const open_ = items.filter((r) => r.status === "open").length
  return (
    <div id="for-system-owner" className="flex flex-col gap-3">
      <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">For your system owner</p>
      {data.problems.map((p) => (
        <section key={`${p.kind}-${p.extraction_id}`} aria-labelledby={`so-${p.extraction_id}`} className="rounded-xl border border-l-4 border-l-status-error bg-card p-4" data-testid="system-owner-problem">
          <h2 id={`so-${p.extraction_id}`} className="text-[15px] font-semibold">{p.title}</h2>
          <p className="mt-1 text-[13px] leading-relaxed">{p.words}</p>
          {p.link && <Link className="mt-1 inline-block text-sm underline underline-offset-2" to={p.link}>Open the check</Link>}
        </section>
      ))}
      <section aria-labelledby="so-rest" className="rounded-xl border bg-card p-4">
        <h2 id="so-rest" className="text-[15px] font-semibold">{data.problems.length ? "Everything else read cleanly" : "Every report read cleanly"}</h2>
        <p className="mt-1 text-[13px] text-muted-foreground">
          {readings.data
            ? `${items.length.toLocaleString("en-US")} checks on how Loupe read the ${data.phones === 1 ? "report" : "reports"}${open_ ? `, ${open_.toLocaleString("en-US")} not looked at yet` : ""}. None needs an investigator: until one is checked, the records it touched carry “Read by Loupe”.`
            : "Loading the checks on how Loupe read the reports."}
        </p>
        <Button variant="outline" size="sm" className="mt-2" onClick={() => setShow((v) => !v)} aria-expanded={show}>
          {show ? "Hide the checks" : `Show the ${items.length.toLocaleString("en-US")} checks`}
        </Button>
        {show && (
          <div className="mt-3 flex flex-col gap-4 text-[13px]">
            <label className="flex items-center gap-2 text-xs">
              Phone
              <select className="rounded border bg-background px-2 py-1" value={chosen} onChange={(e) => setExt(e.target.value)}>
                {tags.active.map((p) => <option key={p.id} value={p.id}>{p.tag} · {p.name ?? p.label}</option>)}
              </select>
            </label>
            <AutomaticReading caseId={caseId} extraction={chosen} />
            {chosen && canEdit && readings.data && (
              <ReadingCheck caseId={caseId} extraction={chosen} label={tags.byId.get(chosen)?.tag ?? "this phone"} items={items} initial={linked?.id} zone={settings.data?.case_effective?.name ?? settings.data?.effective.name ?? "UTC"} />
            )}
            {canEdit && <ReadingRechecks caseId={caseId} />}
          </div>
        )}
      </section>
    </div>
  )
}

export default function SetupPage() {
  const { id: caseId = "" } = useParams()
  const [params] = useSearchParams()
  const kase = useCase(caseId)
  const canEdit = !!kase.data?.user_role && EDIT_ROLES.includes(kase.data.user_role)
  const q = useQuery({ ...setupPageQuery(caseId), enabled: !!caseId })
  const jobs = useJobs(caseId, true)
  const reading = (jobs.data ?? []).filter((j) => j.job_type === "phone_capture" && j.status !== "completed")
  const people = params.get("panel") === "people"
  const identity = params.get("decision") === "link_phone_identity" ? params.get("identity") : null
  const openChecks = !!params.get("reading") || params.get("panel") === "readings"
  useEffect(() => { document.title = "Set up the phones · Loupe" }, [])
  useEffect(() => {
    if (q.data && window.location.hash) document.getElementById(window.location.hash.slice(1))?.scrollIntoView({ block: "start" })
  }, [q.data])
  const owners = useMemo(() => q.data?.owners ?? [], [q.data])
  const base = `/cases/${encodeURIComponent(caseId)}`
  return (
    <div className="flex h-full flex-col overflow-auto px-4 py-5 text-foreground sm:px-6">
      <nav aria-label="Breadcrumb" className="text-xs text-muted-foreground"><Link className="underline-offset-2 hover:underline" to={`${base}/phones`}>Phones</Link> / Set up</nav>
      <h1 className="mt-1 text-2xl font-bold">Set up the phones</h1>
      {q.data && <p className="mt-0.5 text-[15px]" data-testid="setup-count">{q.data.count_words}</p>}
      {q.isLoading && <p role="status" className="mt-1 text-[13px] text-muted-foreground">Gathering the decisions. The first time on a large case it can take up to a minute.</p>}
      {q.isError && <p role="alert" className="mt-1 text-[13px]">The decisions could not be loaded. {failureText(q.error, "")} <Button size="sm" variant="outline" onClick={() => void q.refetch()}>Try again</Button></p>}
      {!canEdit && kase.data && <p className="mt-1 text-[13px] text-muted-foreground">You can view this case. Whoever owns or edits it makes these decisions.</p>}
      {q.data && (
        <div className="mt-4 flex flex-wrap items-start gap-5">
          <div className="flex min-w-0 flex-[2_1_560px] flex-col gap-4">
            <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">For investigators</p>
            <Card id="setup-owners" title="1. Whose phone is each one?" aside="Confirming a name puts it on the phone everywhere">
              {owners.length === 0 && <p className="text-[13px] text-muted-foreground">A person has confirmed the owner of every phone.</p>}
              {owners.map((o) => <OwnerItem key={o.extraction_id} caseId={caseId} o={o} canEdit={canEdit} />)}
              {q.data.confirmed.length > 0 && (
                <p className="mt-2 border-t pt-2 text-xs text-muted-foreground">Confirmed: {q.data.confirmed.map((o) => `${o.tag} ${o.who}${o.by ? ` (by ${o.by})` : ""}`).join("; ")}.</p>
              )}
              {reading.length > 0 && <div className="mt-2 flex flex-col gap-2 border-t pt-2">{reading.map((j) => <PhoneReadinessCard key={j.id} job={j} />)}</div>}
            </Card>
            <ZoneCard caseId={caseId} zone={q.data.zone} canEdit={canEdit} />
            <Card id="setup-same" title="3. Are these the same person?" aside="Joined people show as one in search and in “Between two people”">
              {q.data.same.length === 0 && <p className="text-[13px] text-muted-foreground">Loupe has no strong suggestion that two names on the phones are one person.</p>}
              {q.data.same.map((s) => <SameItem key={s.id} caseId={caseId} s={s} canEdit={canEdit} />)}
              {q.data.same_faint > 0 && (
                <p className="mt-2 border-t pt-2 text-xs text-muted-foreground">
                  {q.data.same_faint.toLocaleString("en-US")} weaker suggestions rest on less (a shared name, or a single link).{" "}
                  {people ? <Link className="underline" to={`${base}/phones/set-up`}>Hide them</Link> : <Link className="underline" to={`${base}/phones/set-up?panel=people`}>Look through them</Link>}
                </p>
              )}
              {identity && <IdentityLinkGroup caseId={caseId} identityKey={identity} />}
              {people && canEdit && <div className="mt-2"><PeopleSuggestions caseId={caseId} /></div>}
            </Card>
            <OnePhoneSettings caseId={caseId} />
          </div>
          <div className="flex min-w-0 flex-[1_1_340px] flex-col gap-4">
            <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Settings for this case</p>
            <TranslationSetting caseId={caseId} canEdit={canEdit} />
            <SystemOwner caseId={caseId} data={q.data} canEdit={canEdit} open={openChecks} />
          </div>
        </div>
      )}
    </div>
  )
}
