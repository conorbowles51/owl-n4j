import { Images } from "lucide-react"
import { Button } from "@/components/ui/button"
import { picturesPath } from "./pictures.api"
import type { Reading } from "./reading"

/** Opens the case's pictures closest to this one in a tab of its own, so the place here is kept. */
export function MoreLikeThis({ reading, caseId, evidenceId, ms, name }: { reading: Reading; caseId?: string; evidenceId: string; ms?: number; name: string }) {
  if (!caseId || !reading.layers.some((layer) => layer.kind === "embedding" && layer.items.length)) return null
  return (
    <Button asChild size="sm" variant="outline">
      <a href={picturesPath(caseId, { evidenceId, ms })} target="_blank" rel="noopener" data-tour="reading-more-like-this"><Images className="size-4" />{name}</a>
    </Button>
  )
}
