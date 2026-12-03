import { useParams } from "react-router-dom"
import { PhoneTag } from "./PhoneTag"
import { useCasePhoneTags } from "./use-phone-tags"

/**
 * A phone named in a row (pd-found A, UXP-17): its tag and owner, "PH1 · Priya Halloran", instead of the report's long
 * label, which stays in the hover. Until the case's phones have loaded it shows the label it was given.
 */
export function PhoneName({ id, label, caseId, tagOnly, className }: { id: string; label: string; caseId?: string; tagOnly?: boolean; className?: string }) {
  const params = useParams()
  const tags = useCasePhoneTags(caseId ?? params.id)
  const phone = tags.byId.get(id)
  if (!phone) return <span className={className}>{label}</span>
  return <PhoneTag phone={phone} tagOnly={tagOnly} className={className} />
}
