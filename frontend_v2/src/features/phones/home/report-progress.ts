import { observe, stepText } from "@/features/evidence/phone-readiness"
import { formatTimeLeft } from "@/features/evidence/upload-progress"
import type { EvidenceJob } from "@/types/evidence.types"

/**
 * How far a phone report's reading has got, from its engine job (the same counts the job tray shows): megabytes read
 * of the report's size, records so far, and time left from the rate measured in this browser. "Reading" alone when
 * the job says nothing measurable yet.
 */
export interface ReportProgress {
  /** "356 of 869 MB · about 6 min left", or the step in words ("Counting every element") */
  words: string
  done?: number
  total?: number
  unit?: "MB"
  left: string | null
  records: number | null
  files: number | null
  stage: string | null
}

const MB = 1024 * 1024
const n = (x: number) => x.toLocaleString("en-US")

export function reportProgress(job: Pick<EvidenceJob, "id" | "stage" | "counts" | "pipeline_state"> | undefined, now = Date.now()): ReportProgress | null {
  if (!job) return null
  const phone = job.pipeline_state?.phone
  const stage = job.stage || phone?.stage || null
  const counts = job.counts || phone?.counts
  // nothing counted yet is said as nothing, never as "0 records" while the report is being read
  const records = counts?.records || null
  const files = counts?.files || null
  const bytesRead = counts?.bytes_read
  const bytesTotal = counts?.bytes_total
  const seen = stage ? observe(job.id, stage, counts, now) : null
  const left = seen?.left != null ? formatTimeLeft(seen.left) : null
  if (stage === "capturing" && bytesRead != null && bytesTotal) {
    const done = Math.floor(bytesRead / MB)
    const total = Math.max(1, Math.ceil(bytesTotal / MB))
    return { words: [`${n(done)} of ${n(total)} MB`, left].filter(Boolean).join(" · "), done, total, unit: "MB", left, records, files, stage }
  }
  const step = stage ? stepText(stage, counts) : ""
  return { words: [step || "Starting", left].filter(Boolean).join(" · "), left, records, files, stage }
}
