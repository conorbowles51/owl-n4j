import { useQuery } from "@tanstack/react-query"
import { useKeptScroll } from "@/features/phones/common/use-kept-scroll"
import { lazy, Suspense, useState } from "react"
import { Link, Navigate, useLocation, useParams } from "react-router-dom"
import { failureText, getMediaDetail, getRecord, getSavedView } from "@/features/phones/api"
import { Button } from "@/components/ui/button"
import { ComparePhones } from "@/features/phones/components/ComparePhones"
import { phoneQueryTarget } from "./phone-query"
import { phonesQuery } from "@/features/phones/phones-query"
import { RecordListPage } from "@/features/phones/records/RecordListPage"
import { FirstPhoneCard } from "@/features/phones/summary/FirstPhoneCard"
import { AddPhoneReport } from "@/features/phones/AddPhoneReport"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { PhoneList } from "@/features/phones/home/PhoneList"
import { PhoneOverview } from "@/features/phones/summary/PhoneOverview"

const PhonesHome = lazy(() => import("@/features/phones/home/PhonesHome").then((m) => ({ default: m.PhonesHome })))

/**
 * The phone addresses Workspace, dossiers and Notebook links use (07 section 4.13; phone-links.ts). Each one lands
 * on the screen that shows the item: a thread or record opens Conversations at it, a person opens Conversations on
 * the people tab with that person chosen.
 */

function ReplacedReports({ caseId, replaced }: { caseId: string; replaced: { extraction_id: string; label: string }[] }) {
  return (
    <section aria-label="Replaced reports" className="flex flex-col gap-1 border-t px-4 py-3 text-sm md:px-7">
      <h2 className="font-medium">Replaced reports</h2>
      <p className="text-muted-foreground">Retired by a newer report of the same phone. Their records stay readable and are not counted.</p>
      <ul className="flex flex-col gap-1">
        {replaced.map((p) => (
          <li key={p.extraction_id}>
            <Link className="underline underline-offset-2" to={`/cases/${caseId}/phones/${p.extraction_id}`}>Replaced report: {p.label}</Link>
          </li>
        ))}
      </ul>
    </section>
  )
}

export function PhonesIndexPage() {
  const { id: caseId = "" } = useParams()
  const location = useLocation()
  const keptScroll = useKeptScroll("phones")
  const target = phoneQueryTarget(caseId, location.search)
  const q = new URLSearchParams(location.search)
  const fileUid = q.get("file")
  // a saved phone_file link opens the file on its phone's Media screen
  const file = useQuery({ queryKey: ["phone-file-home", caseId, fileUid], queryFn: () => getMediaDetail(caseId, fileUid!), enabled: !!caseId && !!fileUid && !target, retry: false })
  // a saved phone_view link (07 section 6) re-opens the screen it was saved from, re-run live
  const viewId = q.get("view")
  const saved = useQuery({ queryKey: ["phone-view", caseId, viewId], queryFn: () => getSavedView(caseId, viewId!), enabled: !!caseId && !!viewId && !target, retry: false })
  const phones = useQuery({ ...phonesQuery(caseId), enabled: !!caseId && !target })
  const caseQ = useCase(caseId)
  const { canEdit } = useCasePermissions(caseQ.data)
  // a dossier's "Compare phones" names the two phones and the person (07 J-16)
  const comparePair = (q.get("compare") ?? "").split(",").filter(Boolean)
  const comparePerson = q.get("person")
  const [comparing, setComparing] = useState(comparePair.length === 2)
  if (target) return <Navigate to={target} replace />
  if (saved.data && saved.data.location.startsWith(`/cases/${caseId}/`)) {
    const at = saved.data.location
    return <Navigate to={`${at}${at.includes("?") ? "&" : "?"}saved_view=${encodeURIComponent(saved.data.id)}`} replace />
  }
  if (file.data)
    return <Navigate to={`/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(file.data.extraction_id)}/records/media?file=${encodeURIComponent(fileUid!)}`} replace />
  // a report retired by Replace stays readable but is listed apart, so two reports of one phone never share a name
  const active = (phones.data?.phones ?? []).filter((p) => p.standing !== "superseded")
  const replaced = (phones.data?.phones ?? []).filter((p) => p.standing === "superseded")
  const opening = (viewId && !saved.isError) || (fileUid && !file.isError)
  // The Phones entry starts plain (lx-phoneopen A, D; COMMON rule 4): one phone opens on its overview, several on
  // a list of cards. Every phone together is one choice away (?all=1); any address carrying a filter or a scope
  // (?what=, ?q=, ?phones=, ...) still opens the stream across phones, so existing links land where they did.
  const plain = !location.search || location.search === "?"
  if (phones.data && active.length > 0 && !opening && plain && !comparing)
    return (
      <div ref={keptScroll} className="flex h-full min-h-0 flex-col overflow-y-auto" data-testid="phones-page-scroll">
        <div className="px-4 pt-3 md:px-7 empty:hidden"><FirstPhoneCard caseId={caseId} /></div>
        {active.length === 1 ? (
          <div className="px-4 pb-6 pt-3 md:px-7">
            <p className="text-xs text-muted-foreground">{caseQ.data?.title ?? "This case"} · Phones</p>
            <PhoneOverview caseId={caseId} extraction={active[0].extraction_id} canEdit={canEdit}>
              <Link className="self-start text-sm underline underline-offset-2" to={`/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(active[0].extraction_id)}?full=1`}>More about this phone: the full summary</Link>
              <Link className="self-start text-sm underline underline-offset-2" to={`/cases/${encodeURIComponent(caseId)}/phones?all=1&phones=${encodeURIComponent(active[0].extraction_id)}`}>Timeline of this phone</Link>
            </PhoneOverview>
          </div>
        ) : (
          <PhoneList caseId={caseId} caseName={caseQ.data?.title ?? "This case"} phones={active} />
        )}
        {replaced.length > 0 && <ReplacedReports caseId={caseId} replaced={replaced} />}
      </div>
    )
  if (phones.data && active.length > 0 && !opening)
    return (
      // The case layout clips rather than scrolls: this box bounds the page and scrolls it when it is taller.
      <div ref={keptScroll} className="flex h-full min-h-0 flex-col overflow-y-auto" data-testid="phones-page-scroll">
        <div className="px-4 pt-3 md:px-7 empty:hidden">
          <FirstPhoneCard caseId={caseId} />
          {viewId && saved.isError && <p role="alert">{failureText(saved.error, "This saved view is not in this case.")}</p>}
          {fileUid && file.isError && <p role="alert">{failureText(file.error, "This file is not in this case.")}</p>}
          {comparing && <ComparePhones caseId={caseId} phones={active} first={comparePair[0]} second={comparePair[1]} person={comparePerson} />}
          {comparing && <Button size="sm" variant="outline" className="mt-2" onClick={() => setComparing(false)}>Close the comparison</Button>}
        </div>
        <Suspense fallback={<p role="status" className="p-6 text-sm">Loading the phones</p>}>
          <PhonesHome caseId={caseId} caseName={caseQ.data?.title ?? "This case"} />
        </Suspense>
        {replaced.length > 0 && <ReplacedReports caseId={caseId} replaced={replaced} />}
      </div>
    )
  return (
    <div className="flex flex-col gap-3 p-6">
      <h1 className="text-lg font-semibold">Phones</h1>
      {viewId && saved.isLoading && <p role="status" className="text-sm">Opening the saved view</p>}
      {viewId && saved.isError && <p role="alert">{failureText(saved.error, "This saved view is not in this case.")}</p>}
      {fileUid && file.isLoading && <p role="status" className="text-sm">Opening the file</p>}
      {fileUid && file.isError && <p role="alert">{failureText(file.error, "This file is not in this case.")}</p>}
      {phones.isLoading && <p className="text-sm">Loading the phones</p>}
      {phones.isError && <p role="alert">{failureText(phones.error, "The phones could not be loaded.")} Reload the page to try again.</p>}
      {phones.data && phones.data.phones.length === 0 && <AddPhoneReport caseId={caseId} />}
      {phones.data && phones.data.phones.length > 0 && active.length === 0 && <p className="text-sm">Every phone report in this case has been replaced; the replaced reports are listed below.</p>}
      {replaced.length > 0 && (
        <section aria-label="Replaced reports" className="flex flex-col gap-1 text-sm">
          <h2 className="font-medium">Replaced reports</h2>
          <ul className="flex flex-col gap-1">
            {replaced.map((p) => (
              <li key={p.extraction_id}>
                <Link className="underline underline-offset-2" to={`/cases/${caseId}/phones/${p.extraction_id}`}>Replaced report: {p.label}</Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

/** /phones/:extraction/records/:recordType is the list for that record type (03 section 7.5). With ?record= it is a
 * saved link to one record, which opens in Conversations at the record, as those links always have. */
export function PhoneRecordsRoute() {
  const { id: caseId = "", extraction = "", recordType = "" } = useParams()
  const location = useLocation()
  const record = new URLSearchParams(location.search).get("record")
  const base = `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(extraction)}/records/conversations`
  if (record) return <Navigate to={`${base}?record=${encodeURIComponent(record)}`} replace />
  return <RecordListPage key={`${caseId}:${recordType}`} caseId={caseId} extraction={extraction} modelType={recordType} />
}


/** /records/:recordUid : one phone record by id (rec:// citations, search hits). Finds the record's phone and opens
 * Conversations with the record beside it; says so plainly when the record is not in this case. */
export function RecordByIdRoute() {
  const { id: caseId = "", recordUid = "" } = useParams()
  const q = useQuery({ queryKey: ["phone-record", caseId, recordUid], queryFn: () => getRecord(caseId, recordUid), enabled: !!caseId && !!recordUid, retry: false })
  if (q.isLoading) return <p className="p-6 text-sm">Opening the record</p>
  if (q.isError || !q.data)
    return (
      <div role="alert" className="p-6 text-sm">
        {failureText(q.error, "This record is not in this case, or it could not be read.")}
      </div>
    )
  const base = `/cases/${encodeURIComponent(caseId)}/phones/${encodeURIComponent(q.data.extraction.id)}/records/conversations`
  return <Navigate to={`${base}?record=${encodeURIComponent(recordUid)}`} replace />
}
