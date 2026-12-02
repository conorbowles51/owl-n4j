import { useQuery } from "@tanstack/react-query"
import { Loader2 } from "lucide-react"
import { fetchAPI } from "@/lib/api-client"
import { EvidencePdfDocument } from "./evidence-pdf-document"

type ViewCopyState = { state: "ready" | "preparing" | "failed" | "not_office"; detail: string | null }

const viewCopyUrl = (evidenceId: string) => `/api/evidence/${encodeURIComponent(evidenceId)}/view-copy`

export function OfficeViewCopy({
  evidenceId,
  page,
  onPageCount,
  onVisiblePageChange,
}: {
  evidenceId: string
  page: number
  onPageCount: (fileId: string, count: number) => void
  onVisiblePageChange: (page: number) => void
}) {
  const copy = useQuery({
    queryKey: ["evidence-view-copy", evidenceId],
    queryFn: () => fetchAPI<ViewCopyState>(viewCopyUrl(evidenceId)),
    // The first copy of a large file takes minutes (measured up to 193 s); ask again every 5 s until it is ready.
    refetchInterval: (query) => (query.state.data?.state === "preparing" ? 5000 : false),
    retry: false,
    staleTime: 0,
  })
  if (copy.data?.state === "ready")
    return (
      <EvidencePdfDocument
        key={evidenceId}
        evidenceId={evidenceId}
        page={page}
        onPageCount={onPageCount}
        onVisiblePageChange={onVisiblePageChange}
      />
    )
  const failed = copy.isError || copy.data?.state === "failed" || copy.data?.state === "not_office"
  return (
    <div className="flex h-full items-center justify-center p-6" role="status">
      <div className="flex max-w-md flex-col items-center gap-3 text-center text-sm text-muted-foreground">
        {!failed && <Loader2 className="size-8 animate-spin" />}
        <p>
          {failed
            ? `${copy.data?.detail ?? "This file could not be shown here."} Download the original to read it.`
            : "Making a copy of this file to read here. A large file takes a few minutes the first time; after that it opens at once."}
        </p>
      </div>
    </div>
  )
}
