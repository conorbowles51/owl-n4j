// A phone's counts under Cellebrite Reader's category names with Loupe's beside each, so a person can check the
// reading against Reader (backend services/phone/cellebrite_check.py, GET /api/phone-extractions/<id>/cellebrite-check).
// PhoneCheckLine is the one plain completeness sentence; CellebriteTable is the table. The phone overview mounts both.
import { useQuery } from "@tanstack/react-query"
import { Link } from "react-router-dom"
import { fetchAPI } from "@/lib/api-client"

export interface CheckRow {
  model_type: string
  reader_name: string
  section: string
  name_from: string
  report: number
  kept: number
  deleted: number
  shown: number | null
  reason: string
  link: string
  same: boolean
}

export interface CheckFileRow { category: string | null; reader_name: string; name_from: string; kept: number; held: number; link: string }

export interface PhoneCheck {
  case_id: string
  extraction_id: string
  whole: boolean
  stopped_at_line: number | null
  rows: CheckRow[]
  files: { report: number; kept: number; same: boolean; rows: CheckFileRow[]; link: string }
  records_report: number
  records_kept: number
  differences: number
  line: string
}

const n = (x: number) => x.toLocaleString("en-US")

function phoneCheckQuery(extraction: string) {
  return {
    queryKey: ["phone-cellebrite-check", extraction],
    queryFn: () => fetchAPI<PhoneCheck>(`/api/phone-extractions/${encodeURIComponent(extraction)}/cellebrite-check`, { read: true }),
    staleTime: 60_000,
  }
}

export function PhoneCheckLine({ extraction }: { caseId: string; extraction: string }) {
  const q = useQuery({ ...phoneCheckQuery(extraction), enabled: !!extraction })
  if (q.isError) return <p role="alert" className="text-sm">The check against the report could not be loaded. Reload the page to try again.</p>
  if (!q.data) return <p className="text-sm text-muted-foreground" role="status">Checking this phone against its report</p>
  const ok = q.data.whole && q.data.differences === 0
  return (
    <p className={ok ? "text-sm" : "text-sm font-medium"} data-testid="phone-check-line">
      {q.data.line}{" "}
      <Link className="whitespace-nowrap font-normal underline underline-offset-2" to={`/cases/${encodeURIComponent(q.data.case_id)}/phones/${encodeURIComponent(extraction)}/complete`}>Is it complete?</Link>
    </p>
  )
}

export function CellebriteTable({ extraction }: { caseId: string; extraction: string }) {
  const q = useQuery({ ...phoneCheckQuery(extraction), enabled: !!extraction })
  if (q.isError) return <p role="alert" className="text-sm">The check against the report could not be loaded. Reload the page to try again.</p>
  if (!q.data) return <p className="text-sm text-muted-foreground" role="status">Counting</p>
  const t = q.data
  const sections = [...new Set(t.rows.map((r) => r.section))]
  return (
    <div className="flex flex-col gap-3" data-testid="cellebrite-table">
      <p className="text-xs text-muted-foreground">
        Each row is a category as Cellebrite Reader names it. "In the report" is the number the report holds, counted from the report itself; Reader shows its count in brackets beside the category, and deleted items in red.
        {t.whole ? "" : " This report was read only part way, so these numbers cover only the part read."}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <caption className="sr-only">This phone's counts beside the report's, by Reader category</caption>
          <thead>
            <tr className="border-b text-left text-xs text-muted-foreground">
              <th scope="col" className="py-1.5 pr-3 font-medium">In Reader</th>
              <th scope="col" className="py-1.5 pr-3 text-right font-medium">In the report</th>
              <th scope="col" className="py-1.5 pr-3 text-right font-medium">In Loupe</th>
              <th scope="col" className="py-1.5 pr-3 text-right font-medium">Of them deleted</th>
              <th scope="col" className="py-1.5 pr-3 text-right font-medium">In Conversations</th>
              <th scope="col" className="py-1.5 pr-3 font-medium">Why the counts are as they are</th>
              <th scope="col" className="py-1.5 font-medium"><span className="sr-only">Open</span></th>
            </tr>
          </thead>
          {sections.map((s) => (
            <tbody key={s}>
              <tr><th scope="rowgroup" colSpan={7} className="pt-3 pb-1 text-left text-xs font-semibold uppercase tracking-wider text-muted-foreground">{s}</th></tr>
              {t.rows.filter((r) => r.section === s).map((r) => (
                <tr key={r.model_type} className="border-b align-top" data-testid={`check-row-${r.model_type}`}>
                  <th scope="row" className="py-1.5 pr-3 text-left font-normal"><span title={r.name_from}>{r.reader_name}</span></th>
                  <td className="py-1.5 pr-3 text-right tabular-nums">{n(r.report)}</td>
                  <td className={r.same ? "py-1.5 pr-3 text-right tabular-nums" : "py-1.5 pr-3 text-right font-semibold tabular-nums"}>{n(r.kept)}</td>
                  <td className="py-1.5 pr-3 text-right tabular-nums">{n(r.deleted)}</td>
                  <td className="py-1.5 pr-3 text-right tabular-nums">{r.shown === null ? <span className="text-muted-foreground" title="Not a message, call or email">Not a conversation</span> : n(r.shown)}</td>
                  <td className="py-1.5 pr-3 text-xs leading-snug">{r.reason}</td>
                  <td className="py-1.5"><Link className="whitespace-nowrap underline" to={r.link}>Open {n(r.kept)}</Link></td>
                </tr>
              ))}
            </tbody>
          ))}
          <tbody>
            <tr><th scope="rowgroup" colSpan={7} className="pt-3 pb-1 text-left text-xs font-semibold uppercase tracking-wider text-muted-foreground">Files (media items and data files)</th></tr>
            <tr className="border-b align-top" data-testid="check-row-files">
              <th scope="row" className="py-1.5 pr-3 text-left font-normal">Every file</th>
              <td className="py-1.5 pr-3 text-right tabular-nums">{n(t.files.report)}</td>
              <td className={t.files.same ? "py-1.5 pr-3 text-right tabular-nums" : "py-1.5 pr-3 text-right font-semibold tabular-nums"}>{n(t.files.kept)}</td>
              <td className="py-1.5 pr-3" />
              <td className="py-1.5 pr-3" />
              <td className="py-1.5 pr-3 text-xs leading-snug">{t.files.same ? "Same count." : `The report lists ${n(t.files.report)} files; Loupe holds ${n(t.files.kept)}. This is a fault: tell support.`}</td>
              <td className="py-1.5"><Link className="whitespace-nowrap underline" to={t.files.link}>Open Media</Link></td>
            </tr>
            {t.files.rows.map((f) => (
              <tr key={f.category ?? "none"} className="border-b align-top">
                <th scope="row" className="py-1.5 pl-4 pr-3 text-left font-normal"><span title={f.name_from}>{f.reader_name}</span></th>
                <td className="py-1.5 pr-3" />
                <td className="py-1.5 pr-3 text-right tabular-nums">{n(f.kept)}</td>
                <td className="py-1.5 pr-3" />
                <td className="py-1.5 pr-3" />
                <td className="py-1.5 pr-3 text-xs leading-snug">{f.held === f.kept ? "Each one is held and opens." : `${n(f.held)} of ${n(f.kept)} are held and open; the production does not include the other ${n(f.kept - f.held)}.`}</td>
                <td className="py-1.5"><Link className="whitespace-nowrap underline" to={f.link}>Open Media</Link></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
