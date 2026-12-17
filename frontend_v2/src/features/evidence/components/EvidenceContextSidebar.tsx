import { useEffect, useState, useMemo } from "react"
import { AddToReport } from "@/features/reports/client/AddToReportLazy"
import { isPhoneReport, PHONE_NOT_READ_FOR_ENTITIES } from "../phone-entities"
import { usePhoneReportRow } from "../hooks/use-phone-report-row"
import { PHONE_ROW_WORDS } from "../phone-report-row"
import { Link } from "react-router-dom"
import { AddToTheory } from "@/features/theory/AddToTheory"
import { useQuery } from '@tanstack/react-query'
import { transcriptsAPI } from '../transcripts.api'
import { canonicalName } from '../utils/transcript-status'
import {
  Info,
  Loader2,
  MessageSquare,
  PanelRightClose,
  FileText,
  Calendar,
  HardDrive,
  Hash,
  AlertCircle,
  Download,
  Eye,
  ChevronDown,
  ChevronRight,
  Music,
  FolderOpen,
  Play,
  RotateCcw,
  Network,
  ArrowRight,
  Users,
  Building,
  MapPin,
  Banknote,
  NotebookPen,
  Tag,
  Search,
  X,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { ScrollArea } from "@/components/ui/scroll-area"
import { StatusIndicator, type ProcessingStatus } from "@/components/ui/status-indicator"
import { DocumentViewer } from "@/components/ui/document-viewer"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { cn } from "@/lib/cn"
import { downloadProtectedFile, useProtectedObjectUrl } from "@/lib/protected-file"
import { useEvidenceStore } from "../evidence.store"
import { useUIStore } from "@/stores/ui.store"
import { hasUnfinishedJobs, useJobs } from "../hooks/use-jobs"
import { useFolderContents } from "../hooks/use-folder-contents"
import { useFolderTree } from "../hooks/use-folder-tree"
import { folderPathLabel } from "../utils/move-targets"
import { JobsPanel } from "./JobsPanel"
import { FileSummaryPanel } from "./FileSummaryPanel"
import { ProductionNumbersPanel } from "./ProductionNumbersPanel"
import { UncheckedClaimsNotice } from "./UncheckedClaimsNotice"
import { FileCheckNotice } from "./FileCheckNotice"
import { PartlyReadNotice } from "./PartlyReadNotice"
import { ChatSidePanel } from "@/features/chat/components/ChatSidePanel"
import { NotebookPanel } from "@/features/notebook/components/NotebookPanel"
import { evidenceAPI } from "../api"
import { useGuardedProcess } from "../hooks/use-guarded-process"
import { fileMissingText } from "../utils/file-missing"
import { financialLine, uploadLine, useFileProvenance } from "../hooks/use-file-provenance"
import { ProcessHoldDialog } from "./ProcessHoldDialog"
import { useEvidenceFile } from "../hooks/use-evidence-detail"
import { useFileEntities, useFileRelationships } from "../hooks/use-file-entities"
import { getDisplayStatus } from "../utils/display-status"
import type { FileEntity, FileRelationship } from "../hooks/use-file-entities"
import type {
  EvidenceFileRecord,
  TranscriptSegment,
  TranscriptSpeakerSettings,
} from "@/types/evidence.types"
import { toast } from "sonner"
import { textWorkbenchHref } from "../lib/text-workbench-link"
import { FileAddActions } from "./FileAddActions"
import { PhotoDataPanel } from "./PhotoDataPanel"
import { TriageSourcePanel } from "./TriageSourcePanel"
import { DocumentDatesPanel } from "./DocumentDatesPanel"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { SignificantEntityButton } from "@/features/significant/components/SignificantEntityButton"
import { TextSearchPanel } from "./TextSearchPanel"
import {
  getDefaultSpeakerNames,
  resolveCanonicalSpeaker,
} from "./audio-transcript.utils"

// --- Shared helpers ---

const IMAGE_EXTS = new Set(["jpg", "jpeg", "png", "gif", "bmp", "svg", "webp"])
const AUDIO_EXTS = new Set(["mp3", "wav", "ogg", "flac", "aac", "m4a", "wma", "opus", "mpeg", "mpga"])
const VIDEO_EXTS = new Set(["mp4", "webm", "mov", "avi", "mkv", "flv", "wmv"])

function getExt(filename: string): string {
  return filename.split(".").pop()?.toLowerCase() ?? ""
}

function getMediaType(filename: string): "image" | "audio" | "video" | null {
  const ext = getExt(filename)
  if (IMAGE_EXTS.has(ext)) return "image"
  if (AUDIO_EXTS.has(ext)) return "audio"
  if (VIDEO_EXTS.has(ext)) return "video"
  return null
}

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function DetailRow({
  icon: Icon,
  label,
  value,
}: {
  icon: React.ElementType
  label: string
  value: React.ReactNode
}) {
  return (
    <div className="flex items-center gap-3 rounded-md px-1 py-1.5 transition-colors hover:bg-muted/40">
      <Icon className="size-3.5 shrink-0 text-muted-foreground/60" />
      <span className="w-20 shrink-0 text-xs text-muted-foreground">{label}</span>
      <span className="min-w-0 flex-1 text-sm text-foreground">{value}</span>
    </div>
  )
}

function CollapsibleSection({
  title,
  defaultOpen = true,
  count,
  children,
}: {
  title: string
  defaultOpen?: boolean
  count?: number
  children: React.ReactNode
}) {
  const [open, setOpen] = useState(defaultOpen)
  const Chevron = open ? ChevronDown : ChevronRight

  return (
    <div className="overflow-hidden rounded-lg border border-border bg-card">
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-muted-foreground transition-colors hover:bg-muted/50 hover:text-foreground"
      >
        <Chevron className="size-3.5 text-muted-foreground/60" />
        {title}
        {count != null && count > 0 && (
          <Badge variant="secondary" className="ml-auto text-[10px] px-1.5 py-0">
            {count}
          </Badge>
        )}
      </button>
      {open && (
        <div className="border-t border-border px-3 pb-3 pt-1">
          {children}
        </div>
      )}
    </div>
  )
}

function SmartThumbnail({
  file,
  fileUrl,
  onOpenViewer,
}: {
  file: EvidenceFileRecord
  fileUrl: string
  onOpenViewer: () => void
}) {
  const mediaType = getMediaType(file.original_filename)
  const {
    objectUrl,
    loading,
    error,
  } = useProtectedObjectUrl(fileUrl, Boolean(mediaType && fileUrl))

  if (!mediaType) return null

  return (
    <div className="overflow-hidden rounded-lg border border-border">
      {mediaType === "image" && (
        <button
          onClick={onOpenViewer}
          className="group relative w-full"
        >
          {loading ? (
            <div className="flex h-32 items-center justify-center bg-muted/30 text-xs text-muted-foreground">
              Loading preview...
            </div>
          ) : error || !objectUrl ? (
            <div className="flex h-32 items-center justify-center bg-muted/30 text-xs text-muted-foreground">
              Preview unavailable
            </div>
          ) : (
            <img
              src={objectUrl}
              alt={file.original_filename}
              className="w-full max-h-[200px] object-contain bg-muted/30"
              loading="lazy"
            />
          )}
          <div className="absolute inset-0 flex items-center justify-center bg-black/0 group-hover:bg-black/30 transition-colors">
            <Eye className="size-6 text-white opacity-0 group-hover:opacity-100 transition-opacity" />
          </div>
        </button>
      )}

      {mediaType === "audio" && (
        <div className="flex flex-col items-center gap-3 bg-muted/30 p-4">
          <Music className="size-8 text-muted-foreground" />
          <audio
            controls
            src={objectUrl ?? undefined}
            className="w-full"
            preload="metadata"
          />
        </div>
      )}

      {mediaType === "video" && (
        <div className="bg-black">
          <video
            controls
            src={objectUrl ?? undefined}
            className="w-full max-h-[200px]"
            preload="metadata"
          />
        </div>
      )}
    </div>
  )
}

// --- Category icon mapping ---

const CATEGORY_ICONS: Record<string, React.ElementType> = {
  Person: Users,
  Organization: Building,
  Location: MapPin,
  Financial: Banknote,
  Money: Banknote,
}

function getCategoryIcon(category: string): React.ElementType {
  return CATEGORY_ICONS[category] || Tag
}

// --- Entity list grouped by category ---

function EntityList({
  entities,
  caseId,
}: {
  entities: FileEntity[]
  caseId: string
}) {
  const grouped = useMemo(() => {
    const map = new Map<string, FileEntity[]>()
    for (const e of entities) {
      const existing = map.get(e.category) || []
      existing.push(e)
      map.set(e.category, existing)
    }
    return Array.from(map.entries()).sort((a, b) => a[0].localeCompare(b[0]))
  }, [entities])

  if (entities.length === 0) {
    return (
      <p className="py-3 text-center text-xs text-muted-foreground">
        No entities extracted from this file.
      </p>
    )
  }

  return (
    <div className="space-y-2.5">
      {grouped.map(([category, items]) => {
        const Icon = getCategoryIcon(category)
        return (
          <div key={category}>
            <div className="mb-1 flex items-center gap-1.5">
              <Icon className="size-3 text-muted-foreground/60" />
              <span className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                {category}
              </span>
              <span className="text-[10px] text-muted-foreground">({items.length})</span>
            </div>
            <div className="space-y-0.5">
              {items.map((entity) => (
                <div
                  key={entity.id}
                  className="flex items-center justify-between gap-2 rounded px-1.5 py-0.5 text-xs hover:bg-muted/40"
                >
                  <span className="min-w-0 truncate text-foreground">
                    {entity.name}
                  </span>
                  <div className="flex shrink-0 items-center gap-1">
                    {entity.confidence != null && (
                      <Badge
                        variant="outline"
                        className="shrink-0 px-1 py-0 text-[9px] font-normal text-muted-foreground"
                      >
                        {Math.round(entity.confidence * 100)}%
                      </Badge>
                    )}
                    {entity.key && (
                      <SignificantEntityButton
                        caseId={caseId}
                        entityKey={entity.key}
                        surface="evidence-context"
                        compact
                        className="size-6"
                      />
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )
      })}
    </div>
  )
}

// --- Relationship list ---

function RelationshipList({ relationships }: { relationships: FileRelationship[] }) {
  if (relationships.length === 0) {
    return (
      <p className="py-3 text-center text-xs text-muted-foreground">
        No relationships extracted from this file.
      </p>
    )
  }

  return (
    <div className="space-y-1">
      {relationships.map((rel, i) => (
        <div
          key={i}
          className="flex items-center gap-1 rounded px-1.5 py-1 text-xs hover:bg-muted/40"
        >
          <span className="min-w-0 shrink truncate text-foreground" title={rel.source_entity_name}>
            {rel.source_entity_name}
          </span>
          <ArrowRight className="size-3 shrink-0 text-muted-foreground/50" />
          <Badge
            variant="outline"
            className="shrink-0 px-1 py-0 text-[9px] font-medium uppercase text-amber-500/80"
          >
            {rel.type}
          </Badge>
          <ArrowRight className="size-3 shrink-0 text-muted-foreground/50" />
          <span className="min-w-0 shrink truncate text-foreground" title={rel.target_entity_name}>
            {rel.target_entity_name}
          </span>
          {rel.confidence != null && (
            <Badge
              variant="outline"
              className="ml-auto shrink-0 px-1 py-0 text-[9px] font-normal text-muted-foreground"
            >
              {Math.round(rel.confidence * 100)}%
            </Badge>
          )}
        </div>
      ))}
    </div>
  )
}

function formatTranscriptTime(seconds: number) {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`
    : `${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`
}

function TranscriptionPanel({
  transcription,
  segments,
  speakers,
  speakerMerges,
}: {
  transcription: string | null
  segments: TranscriptSegment[]
  speakers: Record<string, string>
  speakerMerges: Record<string, string>
}) {
  const transcript = transcription?.trim()
  const fallbackNames = useMemo(
    () => getDefaultSpeakerNames(segments),
    [segments]
  )
  const displaySpeakerName = (rawSpeaker: string) => {
    const canonicalSpeaker = resolveCanonicalSpeaker(
      rawSpeaker,
      speakerMerges
    )
    return (
      speakers[canonicalSpeaker] ||
      fallbackNames.get(canonicalSpeaker) ||
      canonicalSpeaker
    )
  }

  if (!transcript && segments.length === 0) {
    return (
      <p className="py-4 text-sm text-muted-foreground">
        No transcription available for this audio file.
      </p>
    )
  }

  return (
    <div className="max-h-80 overflow-y-auto py-3 pr-2">
      {segments.length > 0 ? (
        <div className="space-y-3">
          <p className="rounded-md bg-amber-500/5 px-2.5 py-2 text-[11px] leading-4 text-muted-foreground">
            Open the file for synchronized playback, transcript search, and speaker naming.
          </p>
          {segments.map((segment, index) => (
            <div key={segment.id || `${segment.start}-${index}`} className="grid grid-cols-[44px_1fr] gap-2">
              <span className="pt-0.5 font-mono text-[10px] text-muted-foreground">
                {formatTranscriptTime(segment.start)}
              </span>
              <div>
                <p className="text-[11px] font-semibold text-amber-600 dark:text-amber-400">
                  {displaySpeakerName(segment.speaker)}
                </p>
                <p className="mt-0.5 text-xs leading-5 text-foreground">{segment.text}</p>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="whitespace-pre-wrap break-words text-sm leading-6 text-foreground">
          {transcript}
        </p>
      )}
    </div>
  )
}

// --- Details panel content (inline version of EvidenceDetailSheet) ---

function DetailsPanelContent({
  file,
  caseId,
  anchor,
}: {
  file: EvidenceFileRecord
  caseId: string
  anchor: ReturnType<typeof useEvidenceStore.getState>["detailAnchor"]
}) {
  const [viewerOpen, setViewerOpen] = useState(false)
  const [viewerPage, setViewerPage] = useState(1)
  const [viewerTime, setViewerTime] = useState<number | undefined>()
  const [transcriptSpeakers, setTranscriptSpeakers] = useState(
    file.transcription_speakers || {}
  )
  const [transcriptSpeakerMerges, setTranscriptSpeakerMerges] = useState(
    file.transcription_speaker_merges || {}
  )
  const fileUrl = evidenceAPI.getFileUrl(file.id)
  const { data: folderTree, isLoading: folderTreeLoading } = useFolderTree(caseId)
  const { canEdit } = useCasePermissions(useCase(caseId).data)
  const ext = getExt(file.original_filename)
  const mediaType = getMediaType(file.original_filename)
  const displayStatus = getDisplayStatus(file)
  const reviewedTranscript = useQuery({ queryKey: ['transcript', file.id], queryFn: () => transcriptsAPI.get(file.id),
    enabled: mediaType === 'audio' && !!file.transcript_review?.revision_id, retry: false })

  const fileMissing = !!file.file_missing_since
  const phoneRow = usePhoneReportRow(caseId, file.id, true)
  const isProcessed = file.status === "processed"
  const isProcessing = file.status === "processing"
  const isFailed = file.status === "failed"
  // The engine's words for a cancelled run: the file is unprocessed, or keeps an earlier run; nothing went wrong.
  const isCancelledNote = !!file.last_error?.startsWith("Cancelled on request.")
  const isUnprocessed = file.status === "unprocessed"

  // `isProcessing` above is this file's own status, so the gate's two busy
  // flags are renamed rather than shadowing it.
  //
  // Kept whole as well as destructured, because the dialog takes the gate
  // rather than its pieces. See `ProcessGate`.
  const gate = useGuardedProcess(caseId)
  const provenance = useFileProvenance(caseId, [file.id]).data?.[file.id]
  const {
    start: startProcess,
    isChecking,
    isProcessing: isSending,
  } = gate
  const processBusy = isChecking || isSending

  useEffect(() => {
    if (!anchor) return
    setViewerPage(anchor.page ?? 1)
    setViewerTime(anchor.startSeconds)
    setViewerOpen(true)
  }, [anchor, file.id])

  useEffect(() => {
    setTranscriptSpeakers(file.transcription_speakers || {})
    setTranscriptSpeakerMerges(file.transcription_speaker_merges || {})
  }, [
    file.id,
    file.transcription_speaker_merges,
    file.transcription_speakers,
  ])

  // Only fetch entities/relationships for processed files
  const { data: entities, isLoading: entitiesLoading } = useFileEntities(
    isProcessed ? file.id : null
  )
  const { data: relationships, isLoading: relationshipsLoading } = useFileRelationships(
    isProcessed ? file.id : null
  )

  const handleProcess = () => {
    void startProcess({ fileIds: [file.id] })
  }

  const handleDownload = () => {
    void downloadProtectedFile(fileUrl, file.original_filename).catch((err: unknown) => {
      toast.error(err instanceof Error ? err.message : "Download failed")
    })
  }

  const handleTranscriptSpeakerSettingsChange = async (
    settings: TranscriptSpeakerSettings
  ) => {
    try {
      const result = await evidenceAPI.updateTranscriptSpeakerSettings(
        file.id,
        settings
      )
      setTranscriptSpeakers(result.speakers)
      setTranscriptSpeakerMerges(result.merges)
      toast.success("Speaker changes saved")
      return result
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Could not save speaker changes"
      )
      throw error
    }
  }

  return (
    <>
      {/* `handleProcess` discards the gate's answer, so this is the only thing
          that says a request was held. */}
      <ProcessHoldDialog gate={gate} />
      <ScrollArea className="h-full">
        <div className="space-y-4 p-4">
          {/* Header */}
          <div className="flex items-start gap-3">
            <div className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-amber-500/10">
              <FileText className="size-5 text-amber-500" />
            </div>
            <div className="min-w-0 flex-1">
              <h3 className="truncate text-sm font-semibold">
                {file.original_filename}
              </h3>
              <p className="mt-0.5 text-xs text-muted-foreground">
                {ext.toUpperCase() || "File"} &middot; {formatSize(file.size)}
              </p>
            </div>
          </div>

          {/* Status row */}
          <div className="flex items-center gap-2">
            <StatusIndicator status={displayStatus as ProcessingStatus} />
            {file.is_duplicate && !phoneRow && (
              <Badge variant="warning" className="text-[10px]">
                Duplicate
              </Badge>
            )}
          </div>

          {/* The record outlives its file: say so before anything offers to open it */}
          {file.file_missing_since && (
            <div role="alert" className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive">
              <p className="font-medium">File missing</p>
              <p className="mt-1">{fileMissingText(file.file_missing_since)}</p>
            </div>
          )}

          {/* A phone report (pd-list C): what it is in words, and opening it goes to the phone, never a download */}
          {phoneRow && (
            <div className="rounded-lg border p-3 text-xs" data-testid="phone-report-panel">
              <p><span className="font-medium">Phone report · {PHONE_ROW_WORDS[phoneRow.state]}.</span> {phoneRow.detail}</p>
              {phoneRow.elsewhere && <p className="mt-1 text-muted-foreground">{phoneRow.elsewhere}</p>}
            </div>
          )}

          {/* Action toolbar */}
          <div className="flex items-center gap-2">
            {phoneRow ? (
              <Button asChild variant="primary" size="sm">
                <Link to={phoneRow.open.href}>{phoneRow.open.label}</Link>
              </Button>
            ) : (
            <Button
              variant="primary"
              size="sm"
              disabled={fileMissing}
              onClick={() => setViewerOpen(true)}
            >
              <Eye className="size-3.5" />
              Open File
            </Button>
            )}
            {!phoneRow && <Button asChild variant="outline" size="sm" title="The original beside its extracted text">
              <a href={textWorkbenchHref(caseId, file.id)} target="_blank" rel="noopener">Text</a>
            </Button>}
            <Button variant="ghost" size="icon-sm" title={phoneRow ? "Download the original report, as received" : "Download"} disabled={fileMissing} onClick={handleDownload}>
              <Download className="size-3.5" />
            </Button>
            <AddToTheory caseId={caseId} surface="evidence" label="Add to theory…" items={[{ target_type: "evidence", target_id: file.id, target_label: file.original_filename }]} />
          </div>

          {!fileMissing && canEdit && (
            <div className="flex flex-wrap gap-2">
              <FileAddActions caseId={caseId} files={[{ id: file.id, name: file.original_filename }]} />
              <AddToReport caseId={caseId} label="Add its summary to report" items={[{ type: "evidence", id: file.id }]} />
            </div>
          )}
          {!phoneRow && file.from_triage && <TriageSourcePanel fileId={file.id} />}
          {mediaType === "image" && !fileMissing && (
            <PhotoDataPanel caseId={caseId} fileId={file.id} canEdit={canEdit} />
          )}
          {!fileMissing && <DocumentDatesPanel caseId={caseId} fileId={file.id} canEdit={canEdit} />}

          {/* Smart thumbnail */}
          {!fileMissing && !phoneRow && (
            <SmartThumbnail
              file={file}
              fileUrl={fileUrl}
              onOpenViewer={() => setViewerOpen(true)}
            />
          )}

          {/* --- Unprocessed: prominent Process button --- */}
          {mediaType === 'audio' && file.transcript_review?.revision_id && <div className="space-y-2 rounded-lg border p-3 text-xs">
            <p>{canonicalName(file.transcript_review)}</p>
            <Button size="sm" variant="outline" onClick={() => setViewerOpen(true)}>Review transcript</Button>
          </div>}
          {isUnprocessed && !fileMissing && (
            <div className="overflow-hidden rounded-lg border border-amber-500/20 bg-amber-500/5">
              <div className="flex flex-col items-center gap-3 p-4">
                <p className="text-xs text-muted-foreground text-center">
                  This file has not been processed yet. Process it to extract entities, relationships, and generate a summary.
                </p>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={handleProcess}
                  disabled={processBusy || fileMissing}
                >
                  {processBusy ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Play className="size-3.5" />
                  )}
                  Process this file
                </Button>
              </div>
            </div>
          )}

          {/* --- Processing: live progress indicator --- */}
          {isProcessing && (
            <div className="overflow-hidden rounded-lg border border-blue-500/20 bg-blue-500/5">
              <div className="flex items-center gap-3 p-4">
                <Loader2 className="size-5 shrink-0 animate-spin text-blue-500" />
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-medium text-blue-600 dark:text-blue-400">
                    Processing in progress
                  </p>
                  <p className="mt-0.5 text-[10px] text-muted-foreground">
                    Extracting entities and relationships...
                  </p>
                </div>
              </div>
            </div>
          )}

          {/* --- Failed: error card + retry --- */}
          {isFailed && file.last_error && (
            <div className="overflow-hidden rounded-lg border border-red-200 bg-red-50 dark:border-red-500/20 dark:bg-red-500/5">
              <div className="flex items-start gap-3 p-3">
                <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-red-500/10">
                  <AlertCircle className="size-4 text-red-500" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-semibold text-red-600 dark:text-red-400">
                    Processing failed
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-muted-foreground" data-testid="failure-reason">
                    {file.failure_reason || file.last_error}
                  </p>
                  {file.failure_reason && file.last_error && file.failure_reason !== file.last_error && (
                    <p className="mt-1 break-words text-[10px] leading-relaxed text-muted-foreground">
                      Recorded error: {file.last_error}
                    </p>
                  )}
                  <Button
                    variant="outline"
                    size="sm"
                    className="mt-2"
                    onClick={handleProcess}
                    disabled={processBusy || fileMissing}
                  >
                    {processBusy ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <RotateCcw className="size-3.5" />
                    )}
                    Process again
                  </Button>
                </div>
              </div>
            </div>
          )}

          <FileCheckNotice file={file} caseId={caseId} />
          <UncheckedClaimsNotice fileId={file.id} caseId={caseId} canEdit={canEdit} />

          {/* Details section (always shown) */}
          <CollapsibleSection title="Details">
            <DetailRow icon={HardDrive} label="File size" value={formatSize(file.size)} />
            <DetailRow
              icon={Calendar}
              label="Uploaded"
              value={uploadLine(provenance, file.created_at)}
            />
            {financialLine(provenance) && (
              <DetailRow
                icon={Calendar}
                label="Financial"
                value={[
                  financialLine(provenance),
                  provenance?.added_from ? `from ${provenance.added_from}` : "",
                  provenance?.added_via ? `via ${provenance.added_via}` : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              />
            )}
            {file.processed_at && (
              <DetailRow
                icon={Calendar}
                label="Processed"
                value={new Date(file.processed_at).toLocaleString()}
              />
            )}
            {file.folder_id && (
              <DetailRow
                icon={FolderOpen}
                label="Folder"
                value={
                  folderPathLabel(folderTree, file.folder_id) ??
                  (folderTreeLoading ? "Loading…" : "Folder not found")
                }
              />
            )}
            <DetailRow
              icon={Hash}
              label="SHA-256"
              value={
                <span className="break-all font-mono text-[10px]">
                  {file.sha256}
                </span>
              }
            />
          </CollapsibleSection>

          <CollapsibleSection title="Production numbers">
            <ProductionNumbersPanel caseId={caseId} fileId={file.id} />
          </CollapsibleSection>

          {/* --- Processed: AI Summary, Entities, Relationships, Processing Info --- */}
          {isProcessed && (
            <>
              {/* AI Summary section */}
              <CollapsibleSection title="AI Summary">
                <FileSummaryPanel
                  summary={file.summary}
                  onOpenFile={(_, page, atSeconds) => {
                    setViewerPage(page ?? 1)
                    setViewerTime(atSeconds)
                    setViewerOpen(true)
                  }}
                />
              </CollapsibleSection>

              {mediaType === "audio" && (
                <CollapsibleSection
                  title="Transcription"
                  defaultOpen={Boolean(file.transcription?.trim())}
                >
                  <TranscriptionPanel
                    transcription={reviewedTranscript.data?.transcription ?? file.transcription}
                    segments={reviewedTranscript.data?.segments ?? file.transcription_segments ?? []}
                    speakers={reviewedTranscript.data?.speakers ?? transcriptSpeakers}
                    speakerMerges={reviewedTranscript.data?.speaker_merges ?? transcriptSpeakerMerges}
                  />
                </CollapsibleSection>
              )}

              {/* Extracted Entities section (a phone report has none: it says why) */}
              {isPhoneReport(file) ? (
                <CollapsibleSection title="Extracted Entities" defaultOpen={false}>
                  <p className="py-3 text-xs text-muted-foreground" data-testid="phone-report-entities">
                    {PHONE_NOT_READ_FOR_ENTITIES}{" "}
                    <Link className="underline" to={`/cases/${encodeURIComponent(caseId)}/phones`}>Open the phones</Link>
                  </p>
                </CollapsibleSection>
              ) : (<>
              <CollapsibleSection
                title="Extracted Entities"
                count={entities?.length}
                defaultOpen={false}
              >
                {entitiesLoading ? (
                  <div className="flex items-center justify-center gap-2 py-4">
                    <Loader2 className="size-3.5 animate-spin text-muted-foreground" />
                    <span className="text-xs text-muted-foreground">Loading entities...</span>
                  </div>
                ) : (
                  <EntityList entities={entities || []} caseId={caseId} />
                )}
              </CollapsibleSection>

              {/* Relationships section */}
              <CollapsibleSection
                title="Key Relationships"
                count={relationships?.length}
                defaultOpen={false}
              >
                {relationshipsLoading ? (
                  <div className="flex items-center justify-center gap-2 py-4">
                    <Loader2 className="size-3.5 animate-spin text-muted-foreground" />
                    <span className="text-xs text-muted-foreground">Loading relationships...</span>
                  </div>
                ) : (
                  <RelationshipList relationships={relationships || []} />
                )}
              </CollapsibleSection>
              </>)}

              {/* Processing Info section */}
              {(file.entity_count != null || file.relationship_count != null || file.processed_at) && (
                <CollapsibleSection title="Processing Info" defaultOpen={false}>
                  {file.entity_count != null && (
                    <DetailRow
                      icon={Network}
                      label={isPhoneReport(file) ? "Records" : "Entities"}
                      value={file.entity_count}
                    />
                  )}
                  {file.relationship_count != null && !isPhoneReport(file) && (
                    <DetailRow
                      icon={Network}
                      label="Relations"
                      value={file.relationship_count}
                    />
                  )}
                  {file.processed_at && (
                    <DetailRow
                      icon={Calendar}
                      label="Processed"
                      value={new Date(file.processed_at).toLocaleString()}
                    />
                  )}
                </CollapsibleSection>
              )}
            </>
          )}

          {/* Non-failed error display for edge cases */}
          {!isFailed && isCancelledNote && (
            <p className="rounded-lg border bg-muted p-3 text-xs leading-relaxed text-muted-foreground">
              {file.last_error}
            </p>
          )}
          {!isFailed && <PartlyReadNotice file={file} />}
          {!isFailed && file.last_error && !isCancelledNote && (
            <div className="overflow-hidden rounded-lg border border-red-200 bg-red-50 dark:border-red-500/20 dark:bg-red-500/5">
              <div className="flex items-start gap-3 p-3">
                <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-red-500/10">
                  <AlertCircle className="size-4 text-red-500" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-semibold text-red-600 dark:text-red-400">
                    Processing failed
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-muted-foreground" data-testid="failure-reason">
                    {file.failure_reason || file.last_error}
                  </p>
                </div>
              </div>
            </div>
          )}
        </div>
      </ScrollArea>

      {/* Document Viewer modal */}
      <DocumentViewer
        caseId={caseId}
        evidenceId={file.id}
        open={viewerOpen}
        onOpenChange={setViewerOpen}
        documentUrl={fileUrl}
        documentName={file.original_filename}
        initialPage={viewerPage}
        initialTime={viewerTime}
        navigationKey={`${file.id}:${viewerPage}:${viewerTime ?? ""}`}
        transcription={file.transcription}
        transcriptionSegments={file.transcription_segments || []}
        transcriptSpeakers={transcriptSpeakers}
        transcriptSpeakerMerges={transcriptSpeakerMerges}
        onTranscriptSpeakerSettingsChange={
          handleTranscriptSpeakerSettingsChange
        }
      />
    </>
  )
}

// --- Main sidebar component ---

interface EvidenceContextSidebarProps {
  caseId: string
}

export function EvidenceContextSidebar({
  caseId,
}: EvidenceContextSidebarProps) {
  const {
    sidebarTab,
    setSidebarTab,
    detailFileId,
    detailAnchor,
    currentFolderId,
    textSearchOverlayOpen,
    closeTextSearch,
  } = useEvidenceStore()
  const setCollapsed = useUIStore((s) => s.setGraphPanelCollapsed)

  // Resolve detail file internally
  const { data: folderContents } = useFolderContents(caseId, currentFolderId)
  const folderDetailFile = folderContents?.files.find((f) => f.id === detailFileId) ?? null
  const { data: deepLinkedFile } = useEvidenceFile(
    detailFileId && !folderDetailFile ? detailFileId : null
  )
  const detailFile = folderDetailFile ?? deepLinkedFile ?? null
  // Polls every 5 s while a job is unfinished, otherwise once a minute (see useJobs); the Processing tab dot
  // shows whether a job is unfinished.
  const { data: jobs } = useJobs(caseId, true)
  const hasActiveJobs = useMemo(() => hasUnfinishedJobs(jobs), [jobs])

  const tabs = [
    { id: "details" as const, label: "Details", icon: Info },
    { id: "processing" as const, label: "Processing", icon: Loader2 },
    { id: "chat" as const, label: "AI Chat", icon: MessageSquare },
    { id: "notebook" as const, label: "Notebook", icon: NotebookPen },
  ]

  return (
    <div className="flex h-full flex-col border-l border-border bg-card">
      {textSearchOverlayOpen ? (
        <div className="flex h-10 items-center gap-2 border-b border-border bg-muted/30 px-2.5">
          <Search className="size-3.5 text-primary" />
          <span className="text-xs font-semibold">Text search</span>
          <div className="ml-auto flex items-center gap-0.5">
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Collapse text search panel"
                  onClick={() => setCollapsed(true)}
                >
                  <PanelRightClose className="size-3.5" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="left">Collapse panel</TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Close text search"
                  onClick={closeTextSearch}
                >
                  <X className="size-3.5" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="left">Close text search</TooltipContent>
            </Tooltip>
          </div>
        </div>
      ) : (
        <div className="flex items-center border-b border-border bg-muted/30">
          <div className="flex min-w-0 flex-1 overflow-x-auto">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setSidebarTab(tab.id)}
              className={cn(
                "flex shrink-0 items-center gap-1.5 whitespace-nowrap px-4 py-2 text-xs font-medium transition-colors border-b-2",
                sidebarTab === tab.id
                  ? "border-amber-500 text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground"
              )}
            >
              <tab.icon className="size-3.5" />
              {tab.label}
              {tab.id === "processing" && hasActiveJobs && (
                <span className="size-1.5 rounded-full bg-amber-500 animate-pulse" />
              )}
            </button>
          ))}
          </div>
          <div className="shrink-0 pr-1">
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Collapse evidence panel"
                  onClick={() => setCollapsed(true)}
                >
                  <PanelRightClose className="size-3.5" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="left">Collapse panel</TooltipContent>
            </Tooltip>
          </div>
        </div>
      )}

      {/* Tab content */}
      <div className="flex-1 overflow-hidden">
        {textSearchOverlayOpen ? (
          <TextSearchPanel caseId={caseId} />
        ) : sidebarTab === "details" && (
          detailFile ? (
            <DetailsPanelContent file={detailFile} caseId={caseId} anchor={detailAnchor} />
          ) : (
            <div className="flex h-full flex-col items-center justify-center gap-2 px-6 text-center">
              <Info className="size-8 text-muted-foreground/40" />
              <p className="text-sm font-medium text-muted-foreground">
                Select a file to view details
              </p>
              <p className="text-xs text-muted-foreground">
                Click a filename in the file list
              </p>
            </div>
          )
        )}
        {!textSearchOverlayOpen && sidebarTab === "processing" && (
          <JobsPanel caseId={caseId} />
        )}
        {!textSearchOverlayOpen && sidebarTab === "chat" && (
          <ChatSidePanel caseId={caseId} />
        )}
        {!textSearchOverlayOpen && sidebarTab === "notebook" && (
          <NotebookPanel caseId={caseId} />
        )}
      </div>
    </div>
  )
}
