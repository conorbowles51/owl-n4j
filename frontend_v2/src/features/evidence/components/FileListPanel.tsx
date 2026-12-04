import {
  useEvidenceMoves,
  EVIDENCE_DRAG_TYPE,
} from "../hooks/use-evidence-moves"
import { useRef, useState, useCallback, useEffect } from "react"
import { useQuery } from "@tanstack/react-query"
import { phoneReportsAPI, phoneReportsKey } from "../phone-reports"
import {
  Table,
  TableBody,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Checkbox } from "@/components/ui/checkbox"
import { Button } from "@/components/ui/button"
import { LoadProgress } from "@/features/financial/components/LoadProgress"
import {
  Upload,
  Play,
  ChevronLeft,
  ChevronRight,
  Pin,
} from "lucide-react"
import { EvidenceSortHeader } from "./EvidenceTableHeaders"
import {
  folderContentsParams,
  useFolderContents,
  useFilenameSearch,
} from "../hooks/use-folder-contents"
import { useEvidenceStore } from "../evidence.store"
import { useGuardedProcess } from "../hooks/use-guarded-process"
import { useRouteChecks } from "../hooks/use-route-checks"
import { useFileProvenance } from "../hooks/use-file-provenance"
import { numbersLine, useProductionNumbers } from "../production-numbers.api"
import { toast } from "sonner"
import { FolderBreadcrumbs } from "./FolderBreadcrumbs"
import { FileListToolbar } from "./FileListToolbar"
import { FileRow } from "./FileRow"
import { FolderRow } from "./FolderRow"
import { InlineDropZone } from "./InlineDropZone"
import { ProcessHoldDialog } from "./ProcessHoldDialog"
import { WaitingFilesBar } from "./WaitingFilesBar"
import type { EvidenceFile } from "@/types/evidence.types"
import { AddEvidenceToDossierDialog } from "@/features/dossiers/components/AddEvidenceToDossierDialog"
import { FileAddActions } from "./FileAddActions"
import { AddToEventDialog } from "@/features/timeline/components/AddToEventDialog"
import { AddToTimelineDialog } from "@/features/timeline/components/AddToTimelineDialog"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import {
  useBulkPinItems,
  usePinItem,
  usePinStatus,
  useUnpinItem,
} from "@/features/workspace/hooks/use-workspace"

import { FILE_PAGE_SIZE, foldersAPI } from "../folders.api"
import { readWholeResult } from "../select-all"
import { AddToTheory } from "@/features/theory/AddToTheory"
import { EVIDENCE_KIND_TONE } from "../utils/evidence-kind"

interface FileListPanelProps {
  caseId: string
  onCreateFolder: () => void
  onDeleteFiles: () => void
  onDeleteFile: (file: EvidenceFile) => void
}

export function FileListPanel({
  caseId,
  onCreateFolder,
  onDeleteFiles,
  onDeleteFile,
}: FileListPanelProps) {
  const moves = useEvidenceMoves()
  const {
    searchMode,
    sortBy,
    sortDirection,
    nameWidth,
    filePage,
    setFilePage,
    revealTargetFileId,
    finishReveal,
    currentFolderId,
    setCurrentFolder,
    selectedFileIds,
    selectAllFiles,
    clearSelection,
    fileSearchTerm,
    statusFilter,
    typeFilter,
  } = useEvidenceStore()

  const [debouncedSearch, setDebouncedSearch] = useState(fileSearchTerm)
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(fileSearchTerm), 250)
    return () => clearTimeout(timer)
  }, [fileSearchTerm])
  const searching = searchMode !== "text" && fileSearchTerm.length > 0
  const searchSettled = debouncedSearch === fileSearchTerm
  const params = folderContentsParams({ filePage, statusFilter, typeFilter, sortBy, sortDirection })
  const browse = useFolderContents(caseId, currentFolderId, params)
  const phoneReports = useQuery({ queryKey: phoneReportsKey(caseId), queryFn: () => phoneReportsAPI.list(caseId), enabled: !!caseId })
  const phoneNeedsSomeone = !!phoneReports.data?.some((r) => r.standing !== "superseded" && ["failed", "captured_incomplete", "reconciliation_failed"].includes(r.capture_state))
  const search = useFilenameSearch(
    caseId,
    fileSearchTerm,
    searchMode === "subtree" ? "subtree" : "case",
    currentFolderId,
    params,
    searching && searchSettled
  )
  const activeQuery = searching ? search : browse
  const contents = browse.data
  const browseFolderName = currentFolderId ? contents?.folder?.name ?? "Selected folder" : "Evidence root"
  const isLoading = activeQuery.isLoading || (searching && !searchSettled)
  const { isFetching, isError } = activeQuery
  const containerRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!revealTargetFileId || isLoading || isFetching) return
    const row = Array.from(
      containerRef.current?.querySelectorAll<HTMLElement>(
        "[data-evidence-file-id]"
      ) ?? []
    ).find((element) => element.dataset.evidenceFileId === revealTargetFileId)
    if (row) {
      row.scrollIntoView({ block: "center" })
      row.focus({ preventScroll: true })
    } else {
      toast.error(
        isError
          ? "Could not load the file's folder. Please try again."
          : "The file's location changed. Please open its location again."
      )
    }
    finishReveal()
  }, [
    contents,
    isLoading,
    isFetching,
    isError,
    revealTargetFileId,
    finishReveal,
  ])
  const [isDraggingExternal, setIsDraggingExternal] = useState(false)
  const [dossierFiles, setDossierFiles] = useState<
    Array<{ id: string; name: string }>
  >([])
  const [rowDialog, setRowDialog] = useState<{
    kind: "timeline" | "event"
    file: { id: string; name: string }
  } | null>(null)
  const caseQuery = useCase(caseId)
  const { canEdit } = useCasePermissions(caseQuery.data)

  // Kept whole as well as destructured, because the dialog takes the gate
  // rather than its pieces. See `ProcessGate`.
  const gate = useGuardedProcess(caseId)
  const { start: startProcess, isChecking, isProcessing } = gate

  const handleProcessSelected = async () => {
    if ((await startProcess({ fileIds: Array.from(selectedFileIds) })) !== "started") return
    // The selection is kept when a request is held, because the dialog that
    // offers to release part of it is about exactly these files.
    toast.success("Processing started")
    clearSelection()
  }

  const filteredFiles = activeQuery.data?.files ?? []
  const maxEntities = Math.max(
    0,
    ...filteredFiles.filter((file) => file.status === "processed").map((file) => file.entity_count ?? 0)
  )
  const filteredFolders = searching ? [] : (contents?.folders ?? [])
  const visibleFileIds = filteredFiles.map((file) => file.id)
  const pinStatusQuery = usePinStatus(caseId, visibleFileIds)
  const pinMutation = usePinItem(caseId)
  const bulkPinMutation = useBulkPinItems(caseId)
  const unpinMutation = useUnpinItem(caseId)
  const pinStatus = pinStatusQuery.data ?? {}
  const fileTotal = activeQuery.data?.file_total ?? 0
  const pageCount = Math.max(1, Math.ceil(fileTotal / FILE_PAGE_SIZE))
  const canPageBack = filePage > 0
  const canPageForward = filePage < pageCount - 1
  const pageStart = fileTotal === 0 ? 0 : filePage * FILE_PAGE_SIZE + 1
  const pageEnd = Math.min((filePage + 1) * FILE_PAGE_SIZE, fileTotal)

  useEffect(() => {
    if (
      activeQuery.isSuccess &&
      !isFetching &&
      !isLoading &&
      filePage >= pageCount
    )
      setFilePage(pageCount - 1)
  }, [
    activeQuery.isSuccess,
    isFetching,
    isLoading,
    filePage,
    pageCount,
    setFilePage,
  ])

  const allFileIds = filteredFiles?.map((f) => f.id) ?? []

  // One check for the page, not one per row. The hook splits it into as many
  // requests as the fifty-id server limit needs, and answers for a page of 250.
  const { routes } = useRouteChecks(caseId, allFileIds)
  // Uploaded by / in Financial (added by whom, when): one request for the page.
  const provenance = useFileProvenance(caseId, allFileIds)
  const productionNumbers = useProductionNumbers(caseId)

  const allSelected = allFileIds.length > 0 && selectedFileIds.size === allFileIds.length
  const someSelected = selectedFileIds.size > 0 && !allSelected

  const handleToggleAll = () => {
    if (allSelected) {
      clearSelection()
    } else {
      selectAllFiles(allFileIds)
    }
  }

  // Select all N: every page of the same filter, so the selection is the whole result and the count says so.
  const [selectingAll, setSelectingAll] = useState(false)
  const selectWholeResult = async () => {
    setSelectingAll(true)
    try {
      const read = await readWholeResult((offset, limit) =>
        searching
          ? foldersAPI.search(caseId, fileSearchTerm, searchMode === "subtree" ? "subtree" : "case", currentFolderId, { ...params, offset, limit })
          : foldersAPI.getContents(caseId, currentFolderId, { ...params, offset, limit }),
      )
      selectAllFiles(read.files.map((f) => f.id))
      toast.success(read.complete ? `All ${read.total.toLocaleString("en-US")} files selected` : `Only ${read.files.length.toLocaleString("en-US")} of ${read.total.toLocaleString("en-US")} files could be read; those are selected`)
    } catch (e) {
      toast.error(`The files could not all be read: ${e instanceof Error ? e.message : "it failed"}. Nothing was selected.`)
    } finally {
      setSelectingAll(false)
    }
  }

  const handleFolderNavigate = (folderId: string) => {
    setCurrentFolder(folderId)
    clearSelection()
  }

  // Track drag state for external file drops
  const dragCounterRef = useRef(0)

  const handleDragEnter = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    if (
      e.dataTransfer.types.includes("Files") &&
      !e.dataTransfer.types.includes(EVIDENCE_DRAG_TYPE)
    ) {
      dragCounterRef.current++
      setIsDraggingExternal(true)
    }
  }, [])

  const handleDragLeave = useCallback((e: React.DragEvent) => {
    if (!e.dataTransfer.types.includes("Files")) return
    e.preventDefault()
    dragCounterRef.current = Math.max(0, dragCounterRef.current - 1)
    if (dragCounterRef.current === 0) {
      setIsDraggingExternal(false)
    }
  }, [])

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault()
  }, [])

  const handleDrop = useCallback(() => {
    dragCounterRef.current = 0
    setIsDraggingExternal(false)
  }, [])

  const hasContent =
    (filteredFolders && filteredFolders.length > 0) ||
    (filteredFiles && filteredFiles.length > 0)

  return (
    <div
      ref={containerRef}
      className="relative flex h-full flex-col overflow-hidden"
      onDragEnter={handleDragEnter}
      onDragLeave={handleDragLeave}
      onDragOver={handleDragOver}
      onDrop={handleDrop}
    >
      <ProcessHoldDialog gate={gate} />
      {/* On a phone the controls above the list wrap to ~300 px: they and the list scroll together, and the list keeps
          at least 18rem, so a file can always be reached. Wide screens keep the fixed controls (md:contents). */}
      <div data-testid="file-list-scroller" className="flex min-h-0 flex-1 flex-col overflow-y-auto md:contents">
      <WaitingFilesBar caseId={caseId} canEdit={canEdit} gate={gate} />

      {/* Breadcrumbs */}
      <div className="border-b border-border px-4 py-2">
        <FolderBreadcrumbs
          breadcrumbs={contents?.breadcrumbs ?? []}
          currentFolder={contents?.folder ?? null}
          onNavigate={(id) => {
            setCurrentFolder(id)
            clearSelection()
          }}
        />
      </div>

      {/* Toolbar */}
      <FileListToolbar
        caseId={caseId}
        onCreateFolder={onCreateFolder}
        onDeleteFiles={onDeleteFiles}
      />

      {/* Inline drop zone overlay */}
      {isDraggingExternal && (
        <InlineDropZone
          caseId={caseId}
          folderId={currentFolderId}
          folderName={browseFolderName}
          onDropComplete={handleDrop}
        />
      )}

      <div className="flex flex-wrap items-center justify-between gap-1 border-b border-border px-4 py-1.5 text-xs text-muted-foreground">
        <span>
          {searching
            ? `${fileTotal.toLocaleString()} filename match${fileTotal === 1 ? "" : "es"}${searchMode === "subtree" ? " in this folder and subfolders" : " in this case"}`
            : `${fileTotal.toLocaleString()} files`}
          {isFetching && !isLoading ? " · Updating…" : ""}
        </span>
        <span
          className="min-w-0 truncate"
          title={browseFolderName}
        >
          Upload destination: {browseFolderName}
        </span>
      </div>
      {/* Content */}
      <div data-testid="file-list-content" className="flex-1 overflow-auto max-md:min-h-72 max-md:shrink-0">
        {isLoading ? (
          <div className="py-6">
            <LoadProgress caseId={caseId} page="case/evidence" />
          </div>
        ) : isError ? (
          <div role="alert" className="p-8 text-center text-sm">
            <p>
              Could not load {searching ? "search results" : "this folder"}.{" "}
              {activeQuery.error?.message}
            </p>
            <Button
              className="mt-3"
              variant="outline"
              onClick={() => void activeQuery.refetch()}
            >
              Try again
            </Button>
          </div>
        ) : !hasContent ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 px-8 text-center">
            <Upload className="size-10 text-muted-foreground/30" />
            <p className="text-sm font-medium text-muted-foreground">
              {searching
                ? "No matching filenames"
                : statusFilter !== "all" || typeFilter
                  ? "No files match these filters"
                  : "No files yet"}
            </p>
            <p className="text-xs text-muted-foreground">
              {searching
                ? "Try a different filename or search scope."
                : statusFilter !== "all" || typeFilter
                  ? "Change the status or type filter to see more files."
                  : "Drop files here or click Upload to get started"}
            </p>
          </div>
        ) : (
          <Table
            aria-label="Evidence files"
            className="table-fixed"
            style={{
              width: nameWidth === null ? "100%" : nameWidth + 624,
              minWidth: nameWidth === null ? 804 : nameWidth + 624,
            }}
          >
            <colgroup>
              <col style={{ width: 32 }} />
              <col
                style={nameWidth === null ? undefined : { width: nameWidth }}
              />
              <col style={{ width: 80 }} />
              <col style={{ width: 80 }} />
              <col style={{ width: 112 }} />
              <col style={{ width: 80 }} />
              <col style={{ width: 128 }} />
              <col style={{ width: 112 }} />
            </colgroup>
            <TableHeader>
              <TableRow>
                <TableHead className="w-8">
                  <Checkbox
                    aria-label="Select all files on this page"
                    checked={
                      allSelected
                        ? true
                        : someSelected
                          ? "indeterminate"
                          : false
                    }
                    onCheckedChange={handleToggleAll}
                  />
                </TableHead>
                <EvidenceSortHeader column="name">Name</EvidenceSortHeader>
                <TableHead className="w-20">Type</TableHead>
                <TableHead className="w-20">Size</TableHead>
                <TableHead className="w-28">Status</TableHead>
                <TableHead className="w-20">Entities</TableHead>
                <EvidenceSortHeader column="date">
                  Date added
                </EvidenceSortHeader>
                <TableHead className="w-24" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {filteredFolders.map((folder) => (
                <FolderRow
                  key={folder.id}
                  folder={folder}
                  onNavigate={handleFolderNavigate}
                />
              ))}
              {filteredFiles.map((file) => (
                <FileRow
                  key={file.id}
                  file={file}
                  dragSource={{
                    kind: "files",
                    files: selectedFileIds.has(file.id)
                      ? filteredFiles.filter((entry) =>
                          selectedFileIds.has(entry.id)
                        )
                      : [file],
                  }}
                  caseId={caseId}
                  route={routes.get(file.id)}
                  maxEntities={maxEntities}
                  provenance={provenance.data?.[file.id]}
                  productionLine={numbersLine(productionNumbers.data?.files[file.id])}
                  onDelete={onDeleteFile}
                  onAddToDossier={
                    canEdit
                      ? (file) =>
                          setDossierFiles([
                            { id: file.id, name: file.original_filename },
                          ])
                      : undefined
                  }
                  onAddToTimeline={
                    canEdit
                      ? (file) => setRowDialog({ kind: "timeline", file: { id: file.id, name: file.original_filename } })
                      : undefined
                  }
                  onAddToEvent={
                    canEdit
                      ? (file) => setRowDialog({ kind: "event", file: { id: file.id, name: file.original_filename } })
                      : undefined
                  }
                  isPinned={Boolean(pinStatus[file.id])}
                  pinId={pinStatus[file.id]}
                  onPin={
                    canEdit
                      ? (fileId) =>
                          pinMutation.mutate(
                            { itemType: "evidence", itemId: fileId },
                            {
                              onSuccess: () =>
                                toast.success("Pinned to workspace"),
                            }
                          )
                      : undefined
                  }
                  onUnpin={
                    canEdit
                      ? (pinId) =>
                          unpinMutation.mutate(pinId, {
                            onSuccess: () =>
                              toast.success("Removed from workspace"),
                          })
                      : undefined
                  }
                />
              ))}
            </TableBody>
          </Table>
        )}
      </div>

      <KindLegend phoneNeedsSomeone={phoneNeedsSomeone} />

      {fileTotal > FILE_PAGE_SIZE && (
        <div className="flex items-center justify-between border-t border-border px-4 py-1.5 text-xs text-muted-foreground">
          <span>
            Showing {pageStart}-{pageEnd} of {fileTotal.toLocaleString()} files
            {selectedFileIds.size !== fileTotal && (
              <button type="button" className="ml-2 underline" disabled={selectingAll} onClick={() => void selectWholeResult()}>
                {selectingAll ? "Reading every page…" : `Select all ${fileTotal.toLocaleString("en-US")} files`}
              </button>
            )}
          </span>
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Previous file page"
              disabled={!canPageBack}
              onClick={() => {
                setFilePage(filePage - 1)
                clearSelection()
              }}
            >
              <ChevronLeft className="size-3.5" />
            </Button>
            <span className="mx-2 tabular-nums">
              {filePage + 1} / {pageCount}
            </span>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Next file page"
              disabled={!canPageForward}
              onClick={() => {
                setFilePage(Math.min(pageCount - 1, filePage + 1))
                clearSelection()
              }}
            >
              <ChevronRight className="size-3.5" />
            </Button>
          </div>
        </div>
      )}
      </div>


      {/* Floating selection action bar */}
      {selectedFileIds.size > 0 && (
        <div className="absolute bottom-4 left-1/2 -translate-x-1/2 flex w-max max-w-[calc(100%-2rem)] flex-wrap justify-center items-center gap-3 rounded-lg border border-border bg-card px-4 py-2 shadow-lg">
          <span className="text-xs font-medium text-muted-foreground">
            {selectedFileIds.size} file{selectedFileIds.size !== 1 ? "s" : ""}{" "}
            selected
          </span>
          {(() => {
            // The selected files as one group for a theory, with the folder they were chosen in (lx-theorybuild A).
            const names = new Map(filteredFiles.map((f) => [f.id, f.original_filename]))
            const ids = Array.from(selectedFileIds)
            return ids.length === 1 ? (
              <AddToTheory caseId={caseId} surface="evidence" items={[{ target_type: "evidence", target_id: ids[0], target_label: names.get(ids[0]) }]} />
            ) : (
              <AddToTheory
                caseId={caseId}
                surface="evidence"
                group={{
                  group_type: "evidence_selection",
                  members: ids.map((id) => ({ type: "evidence" as const, id, label: names.get(id) })),
                  how: { folder: browseFolderName, ...(currentFolderId ? { folder_id: currentFolderId } : {}) },
                  words: `${ids.length} files chosen in ${browseFolderName}`,
                }}
              />
            )
          })()}
          {moves?.canMove && (
            <Button
              size="sm"
              variant="outline"
              onClick={() =>
                moves.openMove({
                  kind: "files",
                  files: filteredFiles.filter((file) =>
                    selectedFileIds.has(file.id)
                  ),
                })
              }
            >
              Move to…
            </Button>
          )}
          <Button size="sm" onClick={handleProcessSelected} disabled={isChecking || isProcessing}>
            <Play className="mr-1.5 size-3.5" />
            Process
          </Button>
          {canEdit ? (
            <Button
              size="sm"
              variant="outline"
              onClick={() =>
                bulkPinMutation.mutate(Array.from(selectedFileIds), {
                  onSuccess: (result) => {
                    toast.success(
                      result.created > 0
                        ? `${result.created} item${result.created === 1 ? "" : "s"} pinned to workspace`
                        : "All selected evidence is already pinned"
                    )
                  },
                })
              }
              disabled={bulkPinMutation.isPending}
            >
              <Pin className="mr-1.5 size-3.5" /> Pin to workspace
            </Button>
          ) : null}
          {canEdit ? (
            <FileAddActions
              caseId={caseId}
              files={filteredFiles
                .filter((file) => selectedFileIds.has(file.id))
                .map((file) => ({ id: file.id, name: file.original_filename }))}
              onDone={clearSelection}
            />
          ) : null}
          <Button size="sm" variant="ghost" onClick={clearSelection}>
            Clear
          </Button>
        </div>
      )}
      {rowDialog?.kind === "timeline" && (
        <AddToTimelineDialog
          caseId={caseId}
          ids={[rowDialog.file.id]}
          sourceKind="evidence_file"
          title={rowDialog.file.name}
          onClose={() => setRowDialog(null)}
        />
      )}
      {rowDialog?.kind === "event" && (
        <AddToEventDialog caseId={caseId} files={[rowDialog.file]} onClose={() => setRowDialog(null)} />
      )}
      <AddEvidenceToDossierDialog
        caseId={caseId}
        files={dossierFiles}
        open={dossierFiles.length > 0}
        onOpenChange={(value) => {
          if (!value) setDossierFiles([])
        }}
        onDone={clearSelection}
      />
    </div>
  )
}

/** One line naming the coloured edges on the rows (lx-guidequiet E): what each colour means, and that it asks nothing. */
function KindLegend({ phoneNeedsSomeone }: { phoneNeedsSomeone: boolean }) {
  return (
    <p data-testid="evidence-kind-legend" className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border px-4 py-1 text-[11px] text-muted-foreground">
      <span>Coloured edge: what a file or folder holds.</span>
      {(Object.keys(EVIDENCE_KIND_TONE) as (keyof typeof EVIDENCE_KIND_TONE)[]).map((k) => (
        <span key={k} className="inline-flex items-center gap-1">
          <span aria-hidden="true" className="inline-block h-3 w-1 rounded-sm" style={{ background: EVIDENCE_KIND_TONE[k].edge }} />
          {k === "Statements" ? "Bank statements" : k === "Phone" ? "Phones" : "Documents"}
        </span>
      ))}
      {/* never while a phone report failed or was only partly read (pd-list C): that row needs someone */}
      {!phoneNeedsSomeone && <span>Nothing for you to do.</span>}
    </p>
  )
}
