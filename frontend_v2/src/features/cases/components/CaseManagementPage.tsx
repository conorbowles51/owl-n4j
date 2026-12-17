import { lazy, Suspense, useState } from "react"
import {
  ResizablePanelGroup,
  ResizablePanel,
  ResizableHandle,
} from "@/components/ui/resizable"
import { useMediaQuery } from "@/hooks/use-media-query"
import { CaseListSidebar } from "./CaseListSidebar"
import { CaseDetailPanel } from "./CaseDetailPanel"
import { DeleteCaseDialog } from "./DeleteCaseDialog"
import { ErrorBoundary } from "@/components/ui/error-boundary"
import type { Case } from "@/types/case.types"

// a tour made for one person can start on the case list; everyone else loads a few lines and sees nothing
const FieldTestHost = lazy(() => import("@/features/guidance/field-test/FieldTestHost").then((m) => ({ default: m.FieldTestHost })))

export function CaseManagementPage() {
  const [deleteTarget, setDeleteTarget] = useState<Case | null>(null)
  const stacked = useMediaQuery("(max-width: 639px)")

  return (
    <div className="h-full">
      <ResizablePanelGroup orientation={stacked ? "vertical" : "horizontal"}>
        <ResizablePanel
          id="case-list"
          order={1}
          defaultSize={stacked ? "38" : "30"}
          minSize="20"
          maxSize="50"
          className="bg-panel"
        >
          <CaseListSidebar onDeleteCase={setDeleteTarget} />
        </ResizablePanel>

        <ResizableHandle withHandle />

        <ResizablePanel
          id="case-detail"
          order={2}
          defaultSize={stacked ? "62" : "70"}
          minSize="40"
          className="bg-background"
        >
          <CaseDetailPanel />
        </ResizablePanel>
      </ResizablePanelGroup>

      <ErrorBoundary fallback={<></>}>
        <Suspense fallback={null}><FieldTestHost caseId={null} /></Suspense>
      </ErrorBoundary>

      <DeleteCaseDialog
        open={!!deleteTarget}
        onOpenChange={(open) => !open && setDeleteTarget(null)}
        caseToDelete={deleteTarget}
      />
    </div>
  )
}
