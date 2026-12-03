import { formatWhen, parseReportStamp } from "@/lib/evidence-time"

/** The extraction time as people read it ("Mon 20 May 2024, 9:30 AM", UXP-27); the report's own text when it carries
 * no offset, since its instant is then unknown. */
export function extractedWords(raw: string | null | undefined, zone: string): string | null {
  if (!raw) return null
  const iso = parseReportStamp(raw)
  return iso ? formatWhen(iso, zone) : raw
}
