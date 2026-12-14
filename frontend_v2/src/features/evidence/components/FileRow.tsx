import { InfoTip } from "@/components/ui/info-tip"
import { Link, useNavigate } from "react-router-dom"
import { usePhoneReportRow } from "../hooks/use-phone-report-row"
import { PHONE_ROW_WORDS, type PhoneReportRow } from "../phone-report-row"
import { phoneHref } from "@/features/phones/home/phone-hrefs"
import { isPhoneReport, PHONE_NOT_READ_FOR_ENTITIES, recordWords } from "../phone-entities"
import { useEvidenceMoves } from "../hooks/use-evidence-moves"
import type { MoveSource } from "../utils/move-targets"
import { OpenFileLocationButton } from "./OpenFileLocationButton"
import {
  MoreHorizontal,
  Eye,
  Play,
  FolderInput,
  Trash2,
  ContactRound,
  CalendarPlus,
  Link2,
  Pin,
  PinOff,
} from "lucide-react"
import { Checkbox } from "@/components/ui/checkbox"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { TableRow, TableCell } from "@/components/ui/table"
import {
  Tooltip,
  TooltipTrigger,
  TooltipContent,
} from "@/components/ui/tooltip"
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from "@/components/ui/dropdown-menu"
import { cn } from "@/lib/cn"
import { useEvidenceStore } from "../evidence.store"
import { useGuardedProcess } from "../hooks/use-guarded-process"
import { getFileTypeCategory } from "../utils/file-types"
import { getDisplayStatus } from "../utils/display-status"
import { fileMissingText } from "../utils/file-missing"
import { canonicalName } from '../utils/transcript-status'
import { FileCheckBadges } from "./FileCheckNotice"
import { RouteBadge } from "./RouteBadge"
import { ProcessHoldDialog } from "./ProcessHoldDialog"
import { toast } from "sonner"
import type { FileRoute } from "../hooks/use-route-checks"
import { EVIDENCE_KIND_TONE, evidenceKind, kindHover } from "../utils/evidence-kind"
import { ShareBar } from "@/lib/data-colour"
import type { EvidenceFileRecord, EvidenceFile } from "@/types/evidence.types"
import {
  financialLine,
  uploadLine,
  type FileProvenance,
} from "../hooks/use-file-provenance"

interface FileRowProps {
  dragSource?: MoveSource
  file: EvidenceFileRecord
  caseId: string
  /**
   * This file's route, passed in rather than fetched here.
   *
   * The check is a batch call with a fifty-id limit, so it belongs to whatever
   * renders the list. A row that asked for itself would be one request per row.
   */
  route?: FileRoute
  /** The most entities any file in view has, for the entity bar (lx-style mock2 #12). */
  maxEntities?: number
  /** Uploaded by / added to Financial by (batch call by the list, like ``route``). */
  provenance?: FileProvenance
  /** The file's production numbers with their kind, from the one case-wide read (null when it has none). */
  productionLine?: string | null
  onDelete?: (file: EvidenceFile) => void
  onAddToDossier?: (file: EvidenceFile) => void
  onAddToTimeline?: (file: EvidenceFile) => void
  onAddToEvent?: (file: EvidenceFile) => void
  isPinned?: boolean
  onPin?: (fileId: string) => void
  onUnpin?: (pinId: string) => void
  pinId?: string
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 * 1024 * 1024)
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`
}

function formatRelativeTime(dateStr: string | null): string {
  if (!dateStr) return "--"
  const date = new Date(dateStr)
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffMinutes = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMs / 3600000)
  const diffDays = Math.floor(diffMs / 86400000)

  if (diffMinutes < 1) return "Just now"
  if (diffMinutes < 60) return `${diffMinutes}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  if (diffDays < 7) return `${diffDays}d ago`
  return date.toLocaleDateString()
}

const PHONE_ROW_TONE: Record<PhoneReportRow["state"], string> = {
  reading: "bg-status-info-soft text-status-info border-status-info/30",
  ready: "bg-status-success-soft text-status-success border-status-success/30",
  partly: "bg-status-error-soft text-status-error border-status-error/30",
  copy: "bg-status-neutral-soft text-foreground border-border",
  failed: "bg-status-error-soft text-status-error border-status-error/30",
  waiting: "bg-status-neutral-soft text-status-neutral border-status-neutral/30",
}

/** Where opening a phone report's row goes (pd-list C): the phone, or while it is read or after it failed, the place
 * that shows its progress or why. Never a download. */
function phoneOpenHref(caseId: string, row: PhoneReportRow): string {
  return row.state === "reading" || row.state === "failed" ? row.open.href : phoneHref(caseId, row.extractionId)
}

const STATUS_STYLES: Record<string, string> = {
  processed: "bg-status-success-soft text-status-success border-status-success/30",
  processing: "bg-status-info-soft text-status-info border-status-info/30",
  unprocessed: "bg-status-neutral-soft text-status-neutral border-status-neutral/30",
  failed: "bg-status-error-soft text-status-error border-status-error/30",
}

export function FileRow({
  dragSource,
  route,
  maxEntities = 0,
  provenance,
  productionLine,
  file,
  caseId,
  onDelete,
  onAddToDossier,
  onAddToTimeline,
  onAddToEvent,
  isPinned,
  onPin,
  onUnpin,
  pinId,
}: FileRowProps) {
  const {
    selectedFileIds,
    toggleFileSelection,
    openDetail,
    detailFileId,
    detailOpen,
  } = useEvidenceStore()
  const moves = useEvidenceMoves()
  const singleSource: MoveSource = { kind: "files", files: [file] }
  const gate = useGuardedProcess(caseId)
  const { start, isChecking, isProcessing } = gate

  const navigate = useNavigate()
  // a file is a phone report when a phone reading holds it, whatever its own type says (the list may not send it)
  const phoneRow = usePhoneReportRow(caseId, file.id, true)
  const open = () => (phoneRow ? navigate(phoneOpenHref(caseId, phoneRow)) : openDetail(file.id))

  const isSelected = selectedFileIds.has(file.id)
  const typeCategory = getFileTypeCategory(file.original_filename)
  const displayStatus = getDisplayStatus(file)
  const statusClass = STATUS_STYLES[displayStatus] ?? STATUS_STYLES.unprocessed
  const kind = evidenceKind(file.original_filename, route, {
    processed: file.status === "processed",
    inFinancial: provenance?.in_financial,
  })
  const kindTone = kind ? EVIDENCE_KIND_TONE[kind.kind] : null

  // Only the success is announced here. A hold and a failure are both reported
  // by the gate, which knows what it held and why.
  const handleProcess = async () => {
    if ((await start({ fileIds: [file.id] })) === "started") {
      toast.success(`Processing ${file.original_filename}`)
    }
  }

  // Cast EvidenceFileRecord to EvidenceFile shape for compatibility with legacy handlers
  const asLegacyFile = file as unknown as EvidenceFile

  return (
    <TableRow
      data-corro={`evidence:${file.id}`}
      data-corro-label={file.original_filename}
      className={cn(
        "group",
        isSelected && "bg-amber-500/5",
        detailOpen &&
          detailFileId === file.id &&
          "bg-primary/10 ring-1 ring-inset ring-primary/30"
      )}
      data-state={isSelected ? "selected" : undefined}
      data-evidence-file-id={file.id}
      tabIndex={-1}
      draggable={Boolean(moves?.canMove)}
      onDragStart={(event) =>
        moves?.startDrag(event, dragSource ?? singleSource)
      }
      onDragEnd={() => moves?.endDrag()}
    >
      {/* Checkbox; the row's edge is the colour of what the file holds, named on hover and in the list's legend. */}
      <TableCell
        className="w-8"
        style={kindTone ? { boxShadow: `inset 4px 0 0 ${kindTone.edge}` } : undefined}
        data-kind={kind?.kind}
        title={kind ? kindHover(kind) : undefined}
      >
        <Checkbox
          aria-label={`Select ${file.original_filename}`}
          checked={isSelected}
          onCheckedChange={() => toggleFileSelection(file.id)}
        />
      </TableCell>

      {/* Filename */}
      <TableCell>
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              onClick={open}
              className="block w-full min-w-0 truncate text-left text-sm font-medium hover:text-amber-500 transition-colors"
            >
              {file.original_filename}
            </button>
          </TooltipTrigger>
          <TooltipContent>{file.original_filename}</TooltipContent>
        </Tooltip>
        {/* a phone report says what its reading is in words, under its name where there is room for them */}
        {phoneRow && (
          <div className="mt-1 whitespace-normal text-xs text-muted-foreground" data-testid="phone-report-records">
            {phoneRow.detail}
            {phoneRow.elsewhere && <span className="block">{phoneRow.elsewhere}</span>}
          </div>
        )}
        {financialLine(provenance) && (
          <div
            className="mt-1 truncate text-xs text-emerald-700 dark:text-emerald-400"
            title={[
              financialLine(provenance),
              provenance?.added_from ? `from ${provenance.added_from}` : "",
              provenance?.added_via ? `via ${provenance.added_via}` : "",
            ]
              .filter(Boolean)
              .join(" · ")}
          >
            {financialLine(provenance)}
          </div>
        )}
        {productionLine && (
          <div className="mt-1 truncate text-xs text-muted-foreground" title={productionLine} data-testid="file-production-numbers">
            {productionLine}
          </div>
        )}
        {!!file.reading_versions?.length && <button className="block mt-1 text-xs text-muted-foreground underline"
          onClick={() => openDetail(file.id)}>One PDF · {file.reading_versions.length} additional reading {file.reading_versions.length === 1 ? "version" : "versions"}</button>}
        {file.folder_path && (
          <div className="mt-1 flex min-w-0 items-center gap-2 text-xs text-muted-foreground">
            <span
              className="min-w-0 flex-1 truncate"
              title={[
                "Evidence root",
                ...file.folder_path.map((folder) => folder.name),
              ].join(" / ")}
            >
              {[
                "Evidence root",
                ...file.folder_path.map((folder) => folder.name),
              ].join(" / ")}
            </span>
            <OpenFileLocationButton
              caseId={caseId}
              evidenceId={file.id}
              compact
            />
          </div>
        )}
      </TableCell>

      {/* Type badge, and the route badge when the file is not an ordinary document */}
      <TableCell>
        <div className="flex flex-wrap items-center gap-1">
          <Badge variant="secondary" className="text-[10px]">
            {isPhoneReport(file) || phoneRow ? "Phone report" : typeCategory}
          </Badge>
          <RouteBadge route={route} />
          {file.status === "processed" && file.no_text && (
            <Badge
              variant="outline"
              className="text-[10px]"
              title="No page of this file held text the reading could find: a scan it could not read, or a blank file. Its Text view says which pages. Nothing was found in it because there was nothing to read."
            >
              No readable text
            </Badge>
          )}
          {(file.search_pending_chunks ?? 0) > 0 && (
            <Badge
              variant="outline"
              className="text-[10px]"
              title={`${file.search_pending_chunks} passages are waiting for the search service. Word search finds this file now; search by meaning will find it once the service answers.`}
            >
              Search pending
            </Badge>
          )}
          {kind && kindTone && kind.kind !== "Document" && route?.outcome !== "native" && (
            <span
              title={kind.basis}
              className={cn("rounded-full border px-2 text-[10px] font-bold", kindTone.text, kindTone.border)}
            >
              {kind.kind}
            </span>
          )}
        </div>
      </TableCell>

      {/* Size */}
      <TableCell className="font-mono text-xs text-muted-foreground">
        {formatSize(file.size)}
      </TableCell>

      {/* Status */}
      <TableCell>
        {phoneRow ? (
          <div className="flex flex-col items-start gap-1" data-testid="phone-report-state" data-state={phoneRow.state}>
            <span className={cn("inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-medium", PHONE_ROW_TONE[phoneRow.state])}>
              {PHONE_ROW_WORDS[phoneRow.state]}
            </span>
            <Link to={phoneRow.open.href} className="text-[11px] underline underline-offset-2">{phoneRow.open.label}</Link>
          </div>
        ) : (
        <span
          className={cn(
            "inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-medium capitalize",
            statusClass
          )}
        >
          {displayStatus}
        </span>
        )}
        {file.file_missing_since && (
          <span
            title={fileMissingText(file.file_missing_since)}
            className="ml-1 inline-flex items-center rounded-full border border-destructive/40 bg-destructive/10 px-2 py-0.5 text-[10px] font-medium text-destructive"
          >
            File missing
          </span>
        )}
        {file.file_missing_since && (
          <InfoTip text={fileMissingText(file.file_missing_since)} term="File missing" />
        )}
        <FileCheckBadges file={file} />
        {typeCategory === 'Audio' && <button className="mt-1 block text-left text-[10px] text-muted-foreground hover:underline"
          onClick={() => openDetail(file.id, { startSeconds: 0 })}>{file.transcript_review?.revision_id ? canonicalName(file.transcript_review) : file.status === 'processed' ? 'Processed · Transcript not reviewed' : 'Not transcribed'}</button>}
      </TableCell>

      {/* Entity count */}
      <TableCell className="font-mono text-xs text-muted-foreground">
        {phoneRow ? null : file.status === "processed" && isPhoneReport(file) ? (
          <span title={PHONE_NOT_READ_FOR_ENTITIES} data-testid="phone-report-records">{recordWords(file.entity_count)}</span>
        ) : file.status === "processed" ? (
          <>
            {`${file.entity_count ?? 0} / ${file.relationship_count ?? 0}`}
            {maxEntities > 0 && (
              <ShareBar value={file.entity_count ?? 0} max={maxEntities} className="mt-1 ml-0 block" />
            )}
          </>
        ) : (
          "--"
        )}
      </TableCell>

      {/* Date */}
      <TableCell className="text-xs text-muted-foreground">
        <span title={uploadLine(provenance, file.created_at)}>
          {formatRelativeTime(file.created_at)}
        </span>
      </TableCell>

      {/* Actions */}
      <TableCell>
        {/* Renders nothing until this row's own Process is held, and portals
            out of the table when it does, so the row markup stays a row. */}
        <ProcessHoldDialog gate={gate} />
        <div className="flex justify-end">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Actions for ${file.original_filename}`}
                className="opacity-100 sm:opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 data-[state=open]:opacity-100 transition-opacity"
              >
                <MoreHorizontal className="size-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onClick={open}>
                <Eye className="size-4" />
                {phoneRow ? phoneRow.open.label : "Open"}
              </DropdownMenuItem>
              {phoneRow && (
                <DropdownMenuItem onClick={() => openDetail(file.id)}>
                  <Eye className="size-4" />
                  Details and the original
                </DropdownMenuItem>
              )}
              <DropdownMenuItem
                onClick={handleProcess}
                disabled={file.status === "processing" || isChecking || isProcessing || !!file.file_missing_since}
              >
                <Play className="size-4" />
                Process
              </DropdownMenuItem>
              {isPinned && pinId && onUnpin ? (
                <DropdownMenuItem onClick={() => onUnpin(pinId)}>
                  <PinOff className="size-4" />
                  Unpin from workspace
                </DropdownMenuItem>
              ) : onPin ? (
                <DropdownMenuItem onClick={() => onPin(file.id)}>
                  <Pin className="size-4" />
                  Pin to workspace
                </DropdownMenuItem>
              ) : null}
              {onAddToTimeline ? (
                <DropdownMenuItem onClick={() => onAddToTimeline(asLegacyFile)}>
                  <CalendarPlus className="size-4" />
                  Add to Timeline
                </DropdownMenuItem>
              ) : null}
              {onAddToEvent ? (
                <DropdownMenuItem onClick={() => onAddToEvent(asLegacyFile)}>
                  <Link2 className="size-4" />
                  Add to event
                </DropdownMenuItem>
              ) : null}
              {onAddToDossier ? (
                <DropdownMenuItem onClick={() => onAddToDossier(asLegacyFile)}>
                  <ContactRound className="size-4" />
                  Add to Dossier
                </DropdownMenuItem>
              ) : null}
              <DropdownMenuItem
                disabled={!moves?.canMove}
                onClick={() => moves?.openMove(singleSource)}
              >
                <FolderInput className="size-4" />
                Move to…
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                variant="destructive"
                onClick={() => onDelete?.(asLegacyFile)}
              >
                <Trash2 className="size-4" />
                Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </TableCell>
    </TableRow>
  )
}
