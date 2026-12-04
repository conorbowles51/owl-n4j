import { useQuery } from "@tanstack/react-query"
import { phonesQuery } from "@/features/phones/phones-query"
import { useJobs } from "./use-jobs"
import { phoneReportsAPI, phoneReportsKey } from "../phone-reports"
import { phoneReportRow, type PhoneReportRow } from "../phone-report-row"

/**
 * The words of a phone report's Evidence row (pd-list C), kept live while it is read: the case's phone reports and
 * phones are asked again every 5 s while one is being read, and its progress comes from the job list (itself polled
 * while a job runs). Every row of a case shares the same three queries. ``isPhone`` false asks nothing.
 */
export function usePhoneReportRow(caseId: string, fileId: string, isPhone: boolean): PhoneReportRow | null {
  const reports = useQuery({
    queryKey: phoneReportsKey(caseId), queryFn: () => phoneReportsAPI.list(caseId), enabled: isPhone && !!caseId,
    refetchInterval: (q) => (q.state.data?.some((r) => !["captured", "captured_incomplete", "failed", "reconciliation_failed"].includes(r.capture_state)) ? 5000 : false),
  })
  const reading = !!reports.data?.some((r) => !["captured", "captured_incomplete", "failed", "reconciliation_failed"].includes(r.capture_state))
  const phones = useQuery({ ...phonesQuery(caseId), enabled: isPhone && !!caseId, refetchInterval: reading ? 5000 : false })
  const jobs = useJobs(isPhone && reading ? caseId : undefined, true)
  if (!isPhone) return null
  return phoneReportRow(fileId, caseId, reports.data, phones.data?.phones, jobs.data)
}
