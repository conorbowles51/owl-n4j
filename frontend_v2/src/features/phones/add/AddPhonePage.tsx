import { useRef, useState, type ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/cn"
import { fetchAPI } from "@/lib/api-client"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { evidenceAPI } from "@/features/evidence/api"
import { useJobs } from "@/features/evidence/hooks/use-jobs"
import { CANCEL_KEEPS } from "@/features/evidence/phone-readiness"
import { followReading, phoneReportRow, PHONE_ROW_WORDS } from "@/features/evidence/phone-report-row"
import { phoneReportsAPI, phoneReportsKey, type PhoneReport } from "@/features/evidence/phone-reports"
import { describeUploadProgress, formatBytes, type UploadProgress } from "@/features/evidence/upload-progress"
import { phonesQuery } from "../phones-query"
import { PhonePageHeader } from "../common/PhonePageHeader"
import { ReadByLoupe } from "../common/ReadByLoupe"
import { phonesHref } from "../home/phone-hrefs"
import { reportProgress } from "../home/report-progress"
import { addTermsWords, appliedWords, choicesBody, mentionsWaitingWords, type AddTerms, type AddedChoices } from "./add-words"

const REPORT = /\.(zip|ufdr)$/i
const MAX_BYTES = 8 * 1024 ** 3
const n = (x: number) => x.toLocaleString("en-US")
const DONE_STATES = ["captured", "captured_incomplete", "failed", "reconciliation_failed"]

function Step({ n: number, done, title, id, children, action }: { n: number; done: boolean; title: string; id: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3 rounded-xl border bg-card p-5">
      <div className="flex items-center gap-3">
        <span aria-hidden className={cn("flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold", done ? "bg-status-success-soft text-status-success" : "bg-muted text-foreground")}>{done ? "✓" : number}</span>
        <h2 id={id} className="text-base font-semibold">{title}</h2>
        <span className="flex-1" />
        {action}
      </div>
      {children}
    </section>
  )
}

/**
 * Add a phone report (pd-list B; design AddPhone): three steps. Choose the report; say what it is (its name and,
 * if known, whose it is, and whether to read people, places and money in its messages, with the measured time and
 * cost); then watch it read, in words with counts so far. The choices are stored with the upload the moment it is
 * sent and applied in this person's name once the report is read, so they can leave and come back
 * (``?file=<evidence file>``, then ``?report=<phone>``).
 */
export default function AddPhonePage() {
  const { id: caseId = "" } = useParams()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const kase = useCase(caseId)
  const { canUploadEvidence } = useCasePermissions(kase.data)
  const fileParam = params.get("file")
  const reportParam = params.get("report")
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [label, setLabel] = useState("")
  const [owner, setOwner] = useState("")
  const [newOwner, setNewOwner] = useState("")
  const [readMentions, setReadMentions] = useState(false)
  const [sending, setSending] = useState<UploadProgress | null>(null)
  const [failed, setFailed] = useState<string | null>(null)

  const watching = !!(fileParam || reportParam)
  const reports = useQuery({
    queryKey: phoneReportsKey(caseId), queryFn: () => phoneReportsAPI.list(caseId), enabled: !!caseId,
    refetchInterval: (q) => (watching && !(q.state.data ?? []).some((r) => (r.id === reportParam || r.evidence_files?.some((f) => f.evidence_file_id === fileParam)) && DONE_STATES.includes(r.capture_state)) ? 3000 : false),
  })
  const report: PhoneReport | undefined = reports.data?.find((r) => r.id === reportParam || (!!fileParam && r.evidence_files?.some((f) => f.evidence_file_id === fileParam)))
  const phones = useQuery({ ...phonesQuery(caseId), enabled: !!caseId, refetchInterval: (q) => (report && followReading([report], q.state.data?.phones, report.id) ? 5000 : false) })
  const jobs = useJobs(caseId, watching)
  const terms = useQuery({ queryKey: ["phone-add-terms"], queryFn: () => fetchAPI<AddTerms>("/api/phone-extractions/add-terms"), staleTime: 3_600_000 })
  const entry = report?.evidence_files?.find((f) => f.evidence_file_id === fileParam) ?? report?.evidence_files?.find((f) => f.first)
  const row = report && entry ? phoneReportRow(entry.evidence_file_id, caseId, reports.data, phones.data?.phones, jobs.data) : null
  const job = report?.engine_job_id ? jobs.data?.find((j) => j.id === report.engine_job_id) : undefined
  const progress = row?.state === "reading" ? reportProgress(job) : null
  const choices: AddedChoices | null = entry?.added_choices ?? null
  const people = [...new Set((phones.data?.phones ?? []).map((p) => (p.owner?.owner_basis === "manual" ? p.owner.name : null)).filter((x): x is string => !!x))].sort()

  const start = async () => {
    if (!file) return
    setFailed(null)
    const chosen = { label: label.trim() || null, owner_name: (owner === "__new" ? newOwner : owner).trim() || null, read_mentions: readMentions }
    try {
      setSending({ phase: "hashing", filesDone: 0, filesTotal: 1, bytesDone: 0, bytesTotal: file.size } as UploadProgress)
      const result = await evidenceAPI.upload(caseId, [file], { isFolder: true, isArchive: true, onProgress: setSending })
      const id = result.file_ids?.[0]
      if (!id) throw new Error(result.message || "The report was sent, but Loupe did not say which file it is. Find it in Evidence.")
      await fetchAPI(`/api/phone-extractions/add-choices`, { method: "PUT", body: { case_id: caseId, evidence_file_id: id, ...chosen } })
      void qc.invalidateQueries({ queryKey: phoneReportsKey(caseId) })
      setSending(null)
      setParams({ file: id }, { replace: true })
    } catch (e) {
      setSending(null)
      setFailed(e instanceof Error ? e.message : "The report could not be sent.")
    }
  }

  const stop = useMutation({
    mutationFn: () => fetchAPI<{ state: string }>(`/api/evidence/engine/jobs/${job!.id}/cancel?case_id=${encodeURIComponent(caseId)}`, { method: "POST" }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["evidence-jobs", caseId] }); void qc.invalidateQueries({ queryKey: phoneReportsKey(caseId) }) },
  })
  const startMentions = useMutation({
    mutationFn: () => fetchAPI(`/api/cases/${encodeURIComponent(caseId)}/phone-mentions/runs`, { method: "POST", body: { phone: report!.id, reader: "model" } }),
  })

  const chosenFile = file ? `${file.name}` : entry?.name ?? null
  const badFile = file && !REPORT.test(file.name) ? "Choose a .zip or .ufdr file." : file && file.size > MAX_BYTES ? "One file can be at most 8 GB. For a larger report, unpack it and add its folder from Evidence." : null
  const step3Title = watching ? (row ? (row.state === "reading" ? "Reading the report" : PHONE_ROW_WORDS[row.state]) : "Waiting for the report to be read") : sending ? "Sending the report" : "Reading the report"

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto">
      <PhonePageHeader caseId={caseId} page="Add a phone report" className="shrink-0" />
      <div className="flex max-w-3xl shrink-0 flex-col gap-4 px-4 pb-8 pt-5 md:px-8">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Add a phone report</h1>
          <p className="mt-1 text-sm text-muted-foreground">Three steps. You can leave once it starts reading: Phones shows the progress.</p>
        </div>
        {!canUploadEvidence && !kase.isLoading && <p role="alert" className="text-sm">You can view this case but not add evidence to it. Ask the case's owner to add the report.</p>}

        <Step n={1} done={!!chosenFile && !badFile} title="Choose the report" id="add-s1"
          action={!watching && !sending && <Button size="sm" variant="outline" onClick={() => input.current?.click()} disabled={!canUploadEvidence}>{file ? "Choose another" : "Choose a file"}</Button>}>
          <input ref={input} type="file" accept=".zip,.ufdr" className="sr-only" aria-label="Choose the phone report file" onChange={(e) => { setFile(e.currentTarget.files?.[0] ?? null); e.currentTarget.value = "" }} />
          {chosenFile ? (
            <p className="flex flex-wrap items-baseline gap-x-3 text-sm"><span className="font-mono">{chosenFile}</span>{file && <span className="text-muted-foreground">{formatBytes(file.size)}</span>}</p>
          ) : (
            <p className="text-sm text-muted-foreground">No report chosen yet.</p>
          )}
          {badFile && <p role="alert" className="text-sm">{badFile}</p>}
          <p className="text-xs text-muted-foreground">Loupe takes a Cellebrite report as one .zip or .ufdr file, up to 8 GB. A report kept as a folder is added from Evidence, as a folder.</p>
        </Step>

        <Step n={2} done={watching} title="Say what it is" id="add-s2">
          {watching ? (
            <p className="text-sm" data-testid="choices-given">{choicesBody(choices)}{choices?.applied && <span className="block text-muted-foreground">{appliedWords(choices.applied)}</span>}</p>
          ) : (
            <>
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="add-name" className="text-sm font-medium">Name it</label>
                  <input id="add-name" className="mt-1 h-9 w-full rounded-md border bg-background px-3 text-sm" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Leave empty to name it from the report" maxLength={200} />
                  <p className="mt-1 text-xs text-muted-foreground">It gets the next PH tag in this case. The owner's name is added once someone confirms it.</p>
                </div>
                <div>
                  <label htmlFor="add-owner" className="text-sm font-medium">Whose phone</label>
                  <select id="add-owner" className="mt-1 h-9 w-full rounded-md border bg-background px-2 text-sm" value={owner} onChange={(e) => setOwner(e.target.value)}>
                    <option value="">Not known yet</option>
                    {people.map((p) => <option key={p} value={p}>{p}</option>)}
                    <option value="__new">Someone new…</option>
                  </select>
                  {owner === "__new" && <input aria-label="The owner's name" className="mt-2 h-9 w-full rounded-md border bg-background px-3 text-sm" value={newOwner} onChange={(e) => setNewOwner(e.target.value)} maxLength={200} />}
                  <p className="mt-1 text-xs text-muted-foreground">Loupe also looks for clues: accounts on the phone, the name on messages it sent, and its device information.</p>
                </div>
              </div>
              <label className="flex items-start gap-2.5 text-sm">
                <input type="checkbox" className="mt-0.5 size-4" checked={readMentions} onChange={(e) => setReadMentions(e.target.checked)} />
                <span><span className="font-medium">Then read people, places and money named in messages.</span> {addTermsWords(terms.data)} <ReadByLoupe reading={{ state: "not_checked" }} /></span>
              </label>
            </>
          )}
        </Step>

        <Step n={3} done={!!row && row.state === "ready"} title={step3Title} id="add-s3"
          action={progress?.left && <span className="text-sm text-muted-foreground">{progress.left}</span>}>
          {!watching && !sending && (
            <>
              <p className="text-sm text-muted-foreground">Reading starts when you add the report. Phones shows its progress, and the phone's counts fill in as it reads.</p>
              <div><Button onClick={() => void start()} disabled={!file || !!badFile || !canUploadEvidence}
                disabledReason={!canUploadEvidence ? "You cannot add evidence to this case." : "Choose a .zip or .ufdr report first."}>Add it and start reading</Button></div>
              {failed && <p role="alert" className="text-sm">{failed} Nothing was added. Try again, or add it from Evidence.</p>}
            </>
          )}
          {sending && (
            <p role="status" className="text-sm">{describeUploadProgress(sending, Date.now())}. Keep this tab open until it is sent; after that you can leave.</p>
          )}
          {watching && !report && (reports.isLoading ? <p role="status" className="text-sm">Looking for the report.</p> : (
            <p role="status" className="text-sm">The report is in Evidence and waits for Loupe to start reading it. This page follows it. <Link className="underline" to={`/cases/${encodeURIComponent(caseId)}/evidence`}>See it in Evidence</Link></p>
          ))}
          {row && (
            <div className="flex flex-col gap-3" data-testid="add-progress" data-state={row.state}>
              {row.state === "reading" && progress?.done != null && progress.total ? (
                <div>
                  <div className="flex justify-between text-sm"><span>{n(progress.done)} of {n(progress.total)} MB read</span>{progress.records != null && <span className="font-mono">{n(progress.records)} records so far</span>}</div>
                  <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-label="Read so far" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.floor((progress.done / progress.total) * 100)}>
                    <div className="h-full bg-status-info" style={{ width: `${Math.min(100, (progress.done / progress.total) * 100)}%` }} />
                  </div>
                </div>
              ) : (
                <p className="text-sm"><span className="font-medium">{PHONE_ROW_WORDS[row.state]}.</span> {row.detail}</p>
              )}
              {row.state === "reading" && progress?.records != null && progress.files != null && <p className="font-mono text-xs">{n(progress.records)} records and {n(progress.files)} files read so far</p>}
              {row.elsewhere && <p className="text-sm text-muted-foreground">{row.elsewhere}</p>}
              {row.state === "reading" && <p className="text-xs text-muted-foreground">When it finishes, Loupe checks its counts against the report's own index. If anything was not read, the phone says so, says what is missing and offers to read it again.</p>}
              {choices?.applied?.mentions === "waiting" && (
                <div className="flex flex-wrap items-center gap-3 rounded-lg border p-3 text-sm">
                  <span className="min-w-0 flex-1">{mentionsWaitingWords(choices.applied.mentions_estimate)}</span>
                  {startMentions.isSuccess ? <span role="status">Started. What people said shows it as it reads.</span>
                    : <Button size="sm" onClick={() => startMentions.mutate()} disabled={startMentions.isPending}>Start reading the messages</Button>}
                  {startMentions.isError && <span role="alert">{(startMentions.error as Error).message}</span>}
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                {row.state === "reading" ? (
                  <Button asChild variant="outline"><Link to={phonesHref(caseId)}>Back to Phones while it reads</Link></Button>
                ) : (
                  <Button asChild><Link to={row.open.href}>{row.open.label}</Link></Button>
                )}
                {row.state === "reading" && job && (
                  <Button variant="outline" disabled={stop.isPending} onClick={() => { if (window.confirm(CANCEL_KEEPS)) stop.mutate() }}>Stop reading</Button>
                )}
                {row.state !== "reading" && <Button variant="outline" onClick={() => navigate({ search: "" })}>Add another report</Button>}
              </div>
              {stop.isError && <p role="alert" className="text-sm">{(stop.error as Error).message}</p>}
            </div>
          )}
        </Step>
      </div>
    </div>
  )
}
