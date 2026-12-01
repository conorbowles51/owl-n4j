import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { FILE_OUTCOME_BADGE } from "../lib/badges"
import { attachmentKind, contentHref } from "../lib/chat-side"
import { MediaPlayer } from "../media/MediaPlayer"
import { useObjectUrl } from "../media/use-object-url"
import type { StreamRow } from "../schemas"

type Attachment = StreamRow["attachments"][number]

/**
 * One attachment inside a message (lx-chatreader C): a picture as a thumbnail that opens large and downloads; a
 * voice note, other sound or a video playing in place, falling back to a copy made on this server when the browser
 * cannot play the original (the original stays downloadable); any other file opens or downloads. A file the report
 * names but the extraction lacks says so. Nothing is fetched until the message is on screen, and sound or video
 * only when Play is pressed.
 */
export function InlineAttachment({ caseId, attachment }: { caseId: string; attachment: Attachment }) {
  const name = attachment.filename ?? "File not named in the report"
  const outcome = attachment.verification ? FILE_OUTCOME_BADGE[attachment.verification] ?? null : null
  if (!attachment.file_uid) {
    return (
      <p className="rounded border border-dashed px-2 py-1 text-xs" data-testid="attachment-missing">
        {attachment.verification === "missing"
          ? `The message had a file attached (${name}), but that file is not in the extraction.`
          : `The message names a file (${name}), but the report does not include it.`}
      </p>
    )
  }
  const kind = attachmentKind(attachment)
  return (
    <div className="flex flex-col gap-1" data-testid={`attachment-${kind}`}>
      {kind === "image" ? (
        <PictureThumb caseId={caseId} fileUid={attachment.file_uid} name={name} />
      ) : kind === "audio" || kind === "video" ? (
        <PlayInPlace caseId={caseId} fileUid={attachment.file_uid} name={name} kind={kind} />
      ) : (
        <span className="flex flex-wrap items-center gap-2 text-xs">
          <span className="break-all">{name}</span>
          <a className="underline underline-offset-2" href={contentHref(caseId, attachment.file_uid)} target="_blank" rel="noopener">
            Open
          </a>
          <a className="underline underline-offset-2" href={contentHref(caseId, attachment.file_uid)} download={attachment.filename ?? true}>
            Download
          </a>
        </span>
      )}
      {outcome && <span className="text-xs text-status-deleted">{outcome}</span>}
    </div>
  )
}

function PictureThumb({ caseId, fileUid, name }: { caseId: string; fileUid: string; name: string }) {
  const [open, setOpen] = useState(false)
  const thumb = useObjectUrl(caseId, fileUid, true, "thumbnail")
  const full = useObjectUrl(caseId, fileUid, open, "content")
  return (
    <>
      <button
        type="button"
        className="flex h-40 w-40 max-w-full items-center justify-center overflow-hidden rounded border bg-muted text-xs"
        onClick={(e) => {
          e.stopPropagation()
          setOpen(true)
        }}
        aria-label={`Open the picture ${name}`}
      >
        {thumb && "url" in thumb ? (
          <img src={thumb.url} alt={name} className="h-full w-full object-contain" />
        ) : thumb && "error" in thumb ? (
          <span className="px-2">{thumb.error}</span>
        ) : (
          <span className="px-2 text-muted-foreground">Loading the picture</span>
        )}
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-[min(96vw,1200px)]">
          <DialogHeader>
            <DialogTitle className="break-all">{name}</DialogTitle>
            <DialogDescription>The picture as it is in the extraction.</DialogDescription>
          </DialogHeader>
          {full && "url" in full ? (
            <img src={full.url} alt={name} className="max-h-[75vh] w-full object-contain" />
          ) : full && "error" in full ? (
            <p role="alert">{full.error}</p>
          ) : (
            <p role="status">Loading the picture</p>
          )}
          <a className="text-sm underline underline-offset-2" href={contentHref(caseId, fileUid)} download={name}>
            Download the picture
          </a>
        </DialogContent>
      </Dialog>
    </>
  )
}

function PlayInPlace({ caseId, fileUid, name, kind }: { caseId: string; fileUid: string; name: string; kind: "audio" | "video" }) {
  const [on, setOn] = useState(false)
  const file = useObjectUrl(caseId, fileUid, on, "content")
  const what = kind === "audio" ? "the voice note or sound" : "the video"
  if (!on) {
    return (
      <span className="flex flex-wrap items-center gap-2 text-xs">
        <Button size="sm" variant="outline" className="h-7" onClick={(e) => (e.stopPropagation(), setOn(true))} aria-label={`Play ${name}`}>
          {kind === "audio" ? "Play voice note" : "Play video"}
        </Button>
        <span className="break-all text-muted-foreground">{name}</span>
        <a className="underline underline-offset-2" href={contentHref(caseId, fileUid)} download={name} onClick={(e) => e.stopPropagation()}>
          Download
        </a>
      </span>
    )
  }
  if (file && "error" in file) return <p role="alert" className="text-xs">{file.error}</p>
  if (!file) return <p role="status" className="text-xs text-muted-foreground">Loading {what}</p>
  // the type the server sent decides audio or video; an unknown type is tried as the kind the report names
  const original = file.type.startsWith("audio/") || file.type.startsWith("video/") ? file : { ...file, type: kind === "audio" ? "audio/ogg" : "video/mp4" }
  return (
    <div className="text-xs" onClick={(e) => e.stopPropagation()}>
      <MediaPlayer caseId={caseId} fileUid={fileUid} original={original} autoPlay />
    </div>
  )
}
