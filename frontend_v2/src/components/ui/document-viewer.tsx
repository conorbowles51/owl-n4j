import { lazy, useState, useEffect, useRef, useCallback } from "react"
import { useDocumentStep, useReportDocument } from "@/features/guidance/history/document-step"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { EvidencePdfDocument } from "./evidence-pdf-document"
import { OFFICE_COPY_NOTICE, OFFICE_EXTS } from "./office-exts"
import { OfficeViewCopy } from "./office-view-copy"
import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileText,
  Image as ImageIcon,
  Film,
  Music,
  Loader2,
  X,
} from "lucide-react"
import { openProtectedFile, useProtectedObjectUrl } from "@/lib/protected-file"
import { cn } from "@/lib/cn"
import { AudioTranscriptViewer } from "@/features/evidence/components/AudioTranscriptViewer"
import {
  TranscriptReviewPane,
  type TranscriptCloseActions,
} from "@/features/evidence/components/TranscriptReviewPane"
import { LazyPanel } from "@/components/ui/lazy-panel"
import { OpenFileLocationButton } from "@/features/evidence/components/OpenFileLocationButton"
import type {
  TranscriptSegment,
  TranscriptSpeakerSettings,
} from "@/types/evidence.types"

const ReadingVideo = lazy(() => import("@/features/evidence/readings/ReadingVideo"))
const ReadingImage = lazy(() => import("@/features/evidence/readings/ReadingImage"))
const ReadingSounds = lazy(() => import("@/features/evidence/readings/ReadingSounds"))

const IMAGE_EXTS = [
  ".jpg",
  ".jpeg",
  ".png",
  ".gif",
  ".bmp",
  ".svg",
  ".webp",
  ".tiff",
  ".tif",
  ".heic",
  ".heif",
]
const AUDIO_EXTS = [
  ".mp3",
  ".wav",
  ".ogg",
  ".flac",
  ".aac",
  ".m4a",
  ".wma",
  ".opus",
  ".mpeg",
  ".mpga",
]
const VIDEO_EXTS = [".mp4", ".m4v", ".webm", ".mov", ".avi", ".mkv", ".flv", ".wmv", ".3gp", ".mts", ".m2ts"]
const PDF_EXTS = [".pdf"]
const TEXT_EXTS = [".txt", ".md", ".json", ".xml", ".csv", ".log"]

function getFileType(filename: string | undefined) {
  if (!filename) return "unknown"
  const ext = ("." + filename.split(".").pop()).toLowerCase()
  if (PDF_EXTS.includes(ext)) return "pdf"
  if (IMAGE_EXTS.includes(ext)) return "image"
  if (AUDIO_EXTS.includes(ext)) return "audio"
  if (VIDEO_EXTS.includes(ext)) return "video"
  if (TEXT_EXTS.includes(ext)) return "text"
  if (OFFICE_EXTS.includes(ext)) return "office"
  return "unknown"
}

const FILE_ICONS: Record<string, typeof FileText> = {
  image: ImageIcon,
  audio: Music,
  video: Film,
}

interface DocumentViewerProps {
  caseId?: string
  evidenceId?: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onCloseAutoFocus?: (event: Event) => void
  documentUrl?: string
  documentName?: string
  initialPage?: number
  /** A line shown under the header, e.g. why the file opened at its start. */
  notice?: string
  initialTime?: number
  /** The box in a picture a search hit was read from, as fractions of it. */
  initialBox?: readonly number[]
  navigationKey?: string
  transcription?: string | null
  transcriptionSegments?: TranscriptSegment[]
  transcriptSpeakers?: Record<string, string>
  transcriptSpeakerMerges?: Record<string, string>
  onTranscriptSpeakerSettingsChange?: (
    settings: TranscriptSpeakerSettings
  ) => Promise<TranscriptSpeakerSettings | void>
}

export function DocumentViewer({
  caseId,
  evidenceId,
  open,
  onOpenChange,
  onCloseAutoFocus,
  documentUrl,
  documentName,
  initialPage = 1,
  notice,
  initialTime,
  initialBox,
  navigationKey,
  transcription,
  transcriptionSegments,
  transcriptSpeakers,
  transcriptSpeakerMerges,
  onTranscriptSpeakerSettingsChange,
}: DocumentViewerProps) {
  const [loading, setLoading] = useState(true)
  const transcriptCloseActions = useRef<TranscriptCloseActions | null>(null)
  const [confirmTranscriptClose, setConfirmTranscriptClose] = useState(false)
  const [closeError, setCloseError] = useState<string | null>(null)
  const [savingBeforeClose, setSavingBeforeClose] = useState(false)
  const savingBeforeCloseRef = useRef(false)
  const registerCloseActions = useCallback(
    (actions: TranscriptCloseActions) => {
      transcriptCloseActions.current = actions
    },
    []
  )
  const requestOpenChange = (value: boolean) => {
    if (!value && transcriptCloseActions.current?.dirty) {
      setCloseError(null)
      setConfirmTranscriptClose(true)
      return false
    }
    onOpenChange(value)
    return true
  }
  const [error, setError] = useState<string | null>(null)
  const [playFrom, setPlayFrom] = useState<{ seconds: number; n: number } | null>(null)
  const [openFileError, setOpenFileError] = useState<string | null>(null)
  const [openingFile, setOpeningFile] = useState(false)
  const openFileAttempt = useRef(0)
  const openFileBusy = useRef(false)
  const [currentPage, setCurrentPage] = useState(initialPage)
  const [pageTotal, setPageTotal] = useState<{
    fileId: string
    count: number
  } | null>(null)
  const onPageCount = useCallback(
    (fileId: string, count: number) => setPageTotal({ fileId, count }),
    []
  )
  const totalPages =
    pageTotal && pageTotal.fileId === evidenceId ? pageTotal.count : null
  // The step history keeps which document and page is open, and a step that returns here asks for its page.
  useReportDocument(open && evidenceId ? { evidenceId, name: documentName, page: currentPage, pages: totalPages } : null)
  const wantedPage = useDocumentStep((s) => (open && evidenceId && s.wanted?.evidenceId === evidenceId ? s.wanted.page : null))
  useEffect(() => {
    if (!wantedPage) return
    setCurrentPage(wantedPage)
    useDocumentStep.getState().request(null)
  }, [wantedPage])
  const [textContent, setTextContent] = useState<string | null>(null)
  const iframeRef = useRef<HTMLIFrameElement>(null)
  const fetchIdRef = useRef(0)

  const fileType = getFileType(documentName)
  const IconComp = FILE_ICONS[fileType] ?? FileText
  // An office document with an evidence id reads as its PDF copy (office-view-copy.tsx): pages, page images.
  const officeCopy = fileType === "office" && Boolean(evidenceId)
  const isPdf = fileType === "pdf" || officeCopy
  const usesPageImages = isPdf && Boolean(evidenceId)
  // A video plays from its address: a blob would hold the whole file in memory before the first picture.
  const readsVideo = fileType === "video" && Boolean(evidenceId)
  const shouldFetchBlob =
    open && Boolean(documentUrl) && fileType !== "text" && !usesPageImages && !readsVideo
  const {
    objectUrl: protectedUrl,
    loading: protectedLoading,
    error: protectedError,
  } = useProtectedObjectUrl(documentUrl, shouldFetchBlob)

  // Reset and fetch when dialog opens
  useEffect(() => {
    ++openFileAttempt.current
    openFileBusy.current = false
    setOpeningFile(false)
    setOpenFileError(null)
    if (!open) return
    setLoading(true)
    setError(null)
    setCurrentPage(initialPage)
    setTextContent(null)

    if (documentUrl && fileType === "text") {
      const id = ++fetchIdRef.current
      fetch(documentUrl, { credentials: "include" })
        .then((res) => {
          if (!res.ok) throw new Error("Failed to load")
          return res.text()
        })
        .then((text) => {
          if (id === fetchIdRef.current) {
            setTextContent(text)
            setLoading(false)
          }
        })
        .catch(() => {
          if (id === fetchIdRef.current) {
            setError("Failed to load text document")
            setLoading(false)
          }
        })
    } else if (documentUrl && fileType !== "text") {
      setLoading(true)
    }
  }, [open, documentUrl, documentName, fileType, initialPage, navigationKey])

  useEffect(() => {
    if (!open || fileType === "text") return
    if (readsVideo) {
      setLoading(false)
      return
    }
    if (protectedError) {
      setError("Failed to load document")
      setLoading(false)
      return
    }
    setLoading(protectedLoading || !protectedUrl)
  }, [fileType, open, readsVideo, protectedError, protectedLoading, protectedUrl])

  const displayUrl = fileType === "text" ? documentUrl : protectedUrl
  const pdfUrlWithPage =
    displayUrl && isPdf ? `${displayUrl}#page=${currentPage}` : null

  const handleOpenInNewTab = () => {
    if (!documentUrl || openFileBusy.current) return
    const attempt = ++openFileAttempt.current
    openFileBusy.current = true
    setOpeningFile(true)
    setOpenFileError(null)
    void openProtectedFile(documentUrl)
      .catch(() => {
        if (attempt === openFileAttempt.current)
          setOpenFileError(
            "The original file could not be opened in a new tab. You can keep using this viewer or try again."
          )
      })
      .finally(() => {
        if (attempt === openFileAttempt.current) {
          openFileBusy.current = false
          setOpeningFile(false)
        }
      })
  }

  const renderContent = () => {
    if (!documentUrl) {
      return (
        <div className="flex h-full items-center justify-center">
          <div className="flex flex-col items-center gap-3 text-center p-6">
            <FileText className="size-8 text-muted-foreground" />
            <p className="text-sm text-muted-foreground">
              No document selected
            </p>
          </div>
        </div>
      )
    }

    switch (fileType) {
      case "image":
        if (evidenceId && open)
          return (
            <LazyPanel words="Opening the picture…">
              <ReadingImage
                key={`${evidenceId}:${navigationKey ?? ""}`}
                evidenceId={evidenceId}
                caseId={caseId}
                src={displayUrl ?? undefined}
                name={documentName}
                initialBox={initialBox}
                onLoad={() => setLoading(false)}
              />
            </LazyPanel>
          )
        return (
          <div className="flex h-full items-center justify-center bg-muted/50 p-4 overflow-auto">
            {displayUrl ? (
              <img
                src={displayUrl}
                alt={documentName}
                className="max-w-full max-h-full object-contain rounded shadow-lg"
                onLoad={() => setLoading(false)}
                onError={() => {
                  setLoading(false)
                  setError("Failed to load image")
                }}
              />
            ) : null}
          </div>
        )

      case "audio":
        if (evidenceId && caseId && open)
          return (
            <div className="flex h-full min-h-0 flex-col">
              <LazyPanel words="Opening the sounds…">
                <ReadingSounds evidenceId={evidenceId} onPlay={(seconds) => setPlayFrom((last) => ({ seconds, n: (last?.n ?? 0) + 1 }))} />
              </LazyPanel>
              <div className="min-h-0 flex-1">
                <TranscriptReviewPane
                  key={evidenceId}
                  evidenceId={evidenceId}
                  caseId={caseId}
                  registerCloseActions={registerCloseActions}
                  audioUrl={displayUrl ?? undefined}
                  documentName={documentName}
                  transcription={transcription}
                  segments={transcriptionSegments}
                  speakers={transcriptSpeakers}
                  speakerMerges={transcriptSpeakerMerges}
                  initialTime={initialTime}
                  playFrom={playFrom}
                  onCanPlay={() => setLoading(false)}
                  onError={() => {
                    setLoading(false)
                    setError("Failed to load audio")
                  }}
                />
              </div>
            </div>
          )
        return (
          <AudioTranscriptViewer
            audioUrl={displayUrl ?? undefined}
            documentName={documentName}
            transcription={transcription}
            segments={transcriptionSegments}
            speakers={transcriptSpeakers}
            speakerMerges={transcriptSpeakerMerges}
            initialTime={initialTime}
            onSpeakerSettingsChange={onTranscriptSpeakerSettingsChange}
            onCanPlay={() => setLoading(false)}
            onError={() => {
              setLoading(false)
              setError("Failed to load audio")
            }}
          />
        )

      case "video":
        if (evidenceId)
          return open ? (
            <LazyPanel words="Opening the video…">
              <ReadingVideo
                key={`${evidenceId}:${navigationKey ?? ""}`}
                evidenceId={evidenceId}
                caseId={caseId}
                url={documentUrl}
                name={documentName}
                initialTime={initialTime}
              />
            </LazyPanel>
          ) : null
        return (
          <div className="flex h-full items-center justify-center bg-black p-4">
            <video
              controls
              src={displayUrl ?? undefined}
              className="max-w-full max-h-full rounded"
              onCanPlay={() => setLoading(false)}
              onError={() => {
                setLoading(false)
                setError("Failed to load video")
              }}
              preload="metadata"
            />
          </div>
        )

      case "text":
        return (
          <div className="h-full overflow-auto bg-background p-6">
            {textContent !== null && (
              <pre className="text-sm text-foreground whitespace-pre-wrap font-mono leading-relaxed">
                {textContent}
              </pre>
            )}
          </div>
        )

      case "office":
        if (evidenceId)
          return open ? (
            <OfficeViewCopy
              key={evidenceId}
              evidenceId={evidenceId}
              page={currentPage}
              onPageCount={onPageCount}
              onVisiblePageChange={setCurrentPage}
            />
          ) : null
        return (
          <div className="flex h-full items-center justify-center p-6 text-sm text-muted-foreground">
            This file cannot be shown here. Download it to read it.
          </div>
        )

      case "pdf":
        if (evidenceId)
          return open ? (
            <EvidencePdfDocument
              key={evidenceId}
              evidenceId={evidenceId}
              page={currentPage}
              onPageCount={onPageCount}
              onVisiblePageChange={setCurrentPage}
            />
          ) : null
        return (
          <iframe
            ref={iframeRef}
            src={pdfUrlWithPage ?? undefined}
            className="h-full w-full border-0"
            onLoad={() => setLoading(false)}
            onError={() => {
              setLoading(false)
              setError("Failed to load document")
            }}
            title={documentName || "Document"}
          />
        )

      default:
        return (
          <iframe
            ref={iframeRef}
            src={displayUrl ?? undefined}
            className="h-full w-full border-0"
            onLoad={() => setLoading(false)}
            onError={() => {
              setLoading(false)
              setError("Failed to load document")
            }}
            title={documentName || "Document"}
          />
        )
    }
  }

  return (
    <Dialog open={open} onOpenChange={requestOpenChange}>
      <DialogContent
        onCloseAutoFocus={onCloseAutoFocus}
        className={cn(
          "h-[90vh] flex flex-col p-0 gap-0",
          ["audio", "video", "image"].includes(fileType)
            ? "w-[calc(100vw-2rem)] sm:w-[88vw] sm:max-w-[88vw]"
            : "w-[calc(100vw-2rem)] sm:w-[85vw] sm:max-w-[85vw] lg:w-[65vw] lg:max-w-[65vw]"
        )}
        showCloseButton={false}
      >
        <DialogHeader className="flex-row items-center justify-between border-b border-border px-4 py-3 space-y-0">
          <div className="flex min-w-0 items-center gap-3">
            <IconComp className="size-5 shrink-0 text-muted-foreground" />
            <div className="min-w-0">
              <DialogTitle className="truncate text-base" title={documentName}>
                {documentName || "Document Viewer"}
              </DialogTitle>
              <DialogDescription className="sr-only">
                Review this evidence file and any available source location or
                transcript.
              </DialogDescription>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {isPdf && (
              <div className="flex items-center gap-1 mr-2">
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Previous PDF page"
                  disabled={currentPage <= 1}
                  onClick={() => setCurrentPage(Math.max(1, currentPage - 1))}
                >
                  <ChevronLeft className="size-4" />
                </Button>
                <span className="text-xs text-muted-foreground min-w-[60px] text-center">
                  Page {currentPage}
                  {totalPages ? ` of ${totalPages}` : ""}
                </span>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Next PDF page"
                  disabled={totalPages !== null && currentPage >= totalPages}
                  onClick={() => setCurrentPage(currentPage + 1)}
                >
                  <ChevronRight className="size-4" />
                </Button>
              </div>
            )}
            {caseId && evidenceId && (
              <OpenFileLocationButton
                caseId={caseId}
                evidenceId={evidenceId}
                onNavigate={() => requestOpenChange(false)}
              />
            )}
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={handleOpenInNewTab}
              disabled={openingFile}
              title="Open in new tab"
            >
              <ExternalLink className="size-4" />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => requestOpenChange(false)}
              aria-label="Close document"
            >
              <X className="size-4" />
              <span className="hidden sm:inline">Close</span>
            </Button>
          </div>
        </DialogHeader>

        {(notice || officeCopy) && (
          <p
            role="status"
            className="border-b px-4 py-2 text-sm text-muted-foreground"
          >
            {[notice, officeCopy ? OFFICE_COPY_NOTICE : null].filter(Boolean).join(" ")}
          </p>
        )}

        {confirmTranscriptClose && (
          <div
            role="alertdialog"
            aria-label="Unsaved transcript changes"
            className="flex flex-wrap items-center gap-2 border-b bg-muted p-3 text-sm"
          >
            <p>Save your transcript changes before leaving?</p>
            <Button
              size="sm"
              disabled={savingBeforeClose}
              onClick={() => {
                if (savingBeforeCloseRef.current) return
                savingBeforeCloseRef.current = true
                setSavingBeforeClose(true)
                setCloseError(null)
                void transcriptCloseActions.current
                  ?.save()
                  .then(() => {
                    setConfirmTranscriptClose(false)
                    onOpenChange(false)
                  })
                  .catch((reason) =>
                    setCloseError(
                      reason instanceof Error
                        ? reason.message
                        : "Could not save"
                    )
                  )
                  .finally(() => {
                    savingBeforeCloseRef.current = false
                    setSavingBeforeClose(false)
                  })
              }}
            >
              Save and close
            </Button>
            <Button
              size="sm"
              disabled={savingBeforeClose}
              variant="outline"
              onClick={() => {
                transcriptCloseActions.current?.discard()
                setConfirmTranscriptClose(false)
                onOpenChange(false)
              }}
            >
              Discard unsaved edits
            </Button>
            <Button
              size="sm"
              disabled={savingBeforeClose}
              variant="ghost"
              onClick={() => setConfirmTranscriptClose(false)}
            >
              Stay
            </Button>
            {closeError && <p role="alert">{closeError}</p>}
          </div>
        )}
        {openFileError && (
          <div className="flex flex-wrap items-center gap-2 border-b px-4 py-2 text-sm">
            <p role="alert">{openFileError}</p>
            <Button
              variant="outline"
              size="sm"
              onClick={handleOpenInNewTab}
              disabled={openingFile}
            >
              Try opening again
            </Button>
          </div>
        )}
        <div className="min-h-0 flex-1 relative overflow-hidden">
          {loading && !usesPageImages && fileType !== "audio" && (
            <div className="absolute inset-0 z-10 flex items-center justify-center bg-background">
              <div className="flex flex-col items-center gap-3">
                <Loader2 className="size-8 text-muted-foreground animate-spin" />
                <p className="text-sm text-muted-foreground">
                  Loading {fileType}...
                </p>
              </div>
            </div>
          )}

          {error && fileType !== "audio" && (
            <div className="absolute inset-0 z-10 flex items-center justify-center bg-background">
              <div className="flex flex-col items-center gap-3 text-center p-6">
                <FileText className="size-8 text-destructive" />
                <p className="text-sm font-medium">Failed to load {fileType}</p>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleOpenInNewTab}
                >
                  <ExternalLink className="size-3.5 mr-1.5" />
                  Try opening in new tab
                </Button>
              </div>
            </div>
          )}

          {renderContent()}
        </div>
      </DialogContent>
    </Dialog>
  )
}
