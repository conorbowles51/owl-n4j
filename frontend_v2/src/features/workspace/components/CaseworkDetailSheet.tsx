import { LearnMore } from "@/components/ui/learn-more"
import { AddToReport } from "@/features/reports/client/AddToReportLazy"
import { CaseworkHistory } from "./CaseworkHistory"
import { TheoryKeywordLists } from "@/features/search/components/KeywordListsPage"
import { useEffect, useMemo, useRef, useState } from "react"
import { useUnsavedHistoryGuard } from "@/hooks/use-unsaved-history-guard"
import { useDossiers } from "@/features/dossiers/hooks"
import { useNavigate } from "react-router-dom"
import { PhoneLinkDetail } from "@/features/phones/PhoneLinkDetail"
import { CollectedPhoneExport } from "@/features/phones/CollectedPhoneExport"
import {
  passageHref,
  passageReaderWords,
} from "@/features/evidence/lib/text-workbench-link"
import { LinkStateNote } from "@/features/phones/LinkStateNote"
import { useLinkChoice, useLinkStates } from "@/features/phones/link-states"
import {
  isPhoneLinkType,
  phoneLinkHref,
  phoneLinkSummary,
} from "@/features/phones/phone-links"
import {
  ArchiveRestore,
  ArrowRight,
  CalendarClock,
  CheckSquare,
  Edit3,
  FileText,
  FolderOpen,
  GitBranch,
  Landmark,
  Link2,
  Loader2,
  RotateCcw,
  Smartphone,
  Sparkles,
  Trash2,
} from "lucide-react"
import { toast } from "sonner"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Markdown } from "@/components/ui/markdown"
import { ScrollArea } from "@/components/ui/scroll-area"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { Textarea } from "@/components/ui/textarea"
import { useEvidenceStore } from "@/features/evidence/evidence.store"
import { useGraphStore } from "@/stores/graph.store"
import { useUIStore } from "@/stores/ui.store"
import type { CaseworkLink, FindingSignificance } from "../casework-api"
import {
  caseworkTitle,
  citesPayments,
  FINDING_STATES,
  formatCaseworkDate,
  THEORY_STATES,
} from "../casework-utils"
import {
  useCaseworkEntry,
  useChangeCaseworkLifecycle,
  useConvertTheory,
  useDeleteCaseworkEntry,
  useRestoreCaseworkEntry,
  useSetLinkRelationship,
  useFindingEvidenceChanges,
} from "../hooks/use-casework"
import { FindingEvidenceChangeList } from "@/features/financial/components/FindingEvidenceChangeList"
import { linkTypeWords } from "@/generated/link-types"
import { useCurrentCaseworkLinks } from "../hooks/use-current-casework-links"
import { financialLinkHref, isFinancialLinkType } from "../financial-links"
import { CaseworkEditor } from "./CaseworkEditor"
import { EntryPhoneExport } from "./EntryPhoneExport"
import { RelationshipBadge, ReviewBadge } from "./CaseworkBadges"
import { WorkspaceAIPanel } from "@/features/workspace-ai/components/WorkspaceAIPanel"
import { DisconfirmPanel } from "@/features/workspace-ai/components/DisconfirmPanel"
import { RedCellPanel } from "@/features/workspace-ai/components/RedCellPanel"
import { TheoryReadingSection } from "@/features/theory/TheoryReading"
import { memberHref } from "@/features/theory/source-links"

interface CaseworkDetailSheetProps {
  caseId: string
  entryId: string | null
  open: boolean
  canEdit: boolean
  onOpenChange: (open: boolean) => void
  onOpenEvidence?: (
    id: string,
    name: string,
    anchor: Record<string, unknown>
  ) => void
  onOpenDossier?: (id: string) => void
  onOpenEntry?: (entryId: string) => void
  onBeforeNavigate?: () => boolean
}

function labelState(value?: string | null) {
  if (!value) return ""
  return value
    .replaceAll("_", " ")
    .replace(/^./, (letter) => letter.toUpperCase())
}

function anchorLabel(anchor: Record<string, unknown>) {
  const parts: string[] = []
  if (anchor.page) parts.push(`Page ${anchor.page}`)
  if (anchor.timestamp !== null && anchor.timestamp !== undefined)
    parts.push(
      typeof anchor.timestamp === "number"
        ? `${anchor.timestamp}s`
        : String(anchor.timestamp)
    )
  if (anchor.quote) parts.push(`“${String(anchor.quote).slice(0, 80)}”`)
  if (anchor.segment_id) parts.push(`Segment ${anchor.segment_id}`)
  return parts.join(" · ")
}

export function CaseworkDetailSheet({
  caseId,
  entryId,
  open,
  canEdit,
  onOpenChange,
  onOpenEntry,
  onOpenEvidence,
  onOpenDossier,
  onBeforeNavigate,
}: CaseworkDetailSheetProps) {
  const navigateTo = useNavigate()
  const [editing, setEditing] = useState(false)
  const [editDirty, setEditDirty] = useState(false)
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [dossierOffset, setDossierOffset] = useState(0)
  const [analysisOpen, setAnalysisOpen] = useState(false)
  const [lifecycleDialog, setLifecycleDialog] = useState(false)
  const [nextLifecycle, setNextLifecycle] = useState("")
  const [lifecycleRationale, setLifecycleRationale] = useState("")
  const [lifecycleBase, setLifecycleBase] = useState("")
  const [conversionDialog, setConversionDialog] = useState(false)
  const [conversionTitle, setConversionTitle] = useState("")
  const [conversionBody, setConversionBody] = useState("")
  const [conversionBase, setConversionBase] = useState({ title: "", body: "" })
  const [dialogSaving, setDialogSaving] = useState(false)
  const dialogSaveInFlight = useRef(false)
  const [conversionSignificance, setConversionSignificance] =
    useState<FindingSignificance | null>(null)
  const entryQuery = useCaseworkEntry(caseId, entryId ?? undefined, true)
  const entry = entryQuery.data
  const containingDossiers = useDossiers({
    caseId: open && entryId ? caseId : "",
    linkedEntryId: entryId ?? undefined,
    includeArchived: true,
    limit: 10,
    offset: dossierOffset,
  })
  useEffect(() => {
    const total = containingDossiers.data?.total
    if (total !== undefined && dossierOffset > 0 && dossierOffset >= total) {
      setDossierOffset(Math.max(0, Math.ceil(total / 10) - 1) * 10)
    }
  }, [containingDossiers.data?.total, dossierOffset])
  const linkStates = useLinkStates(
    caseId,
    "entry",
    entryId ?? undefined,
    open && !!entry?.links.some((link) => isPhoneLinkType(link.target_type))
  )
  const linkChoice = useLinkChoice(
    caseId,
    "entry",
    entryId ?? undefined,
    () => void entryQuery.refetch()
  )
  const lifecycleMutation = useChangeCaseworkLifecycle(caseId)
  const conversionMutation = useConvertTheory(caseId)
  const deleteMutation = useDeleteCaseworkEntry(caseId)
  const restoreMutation = useRestoreCaseworkEntry(caseId)
  const setRelationship = useSetLinkRelationship(caseId)
  const citationChanges = useFindingEvidenceChanges(
    caseId,
    open && entry && !entry.deleted_at && citesPayments(entry) ? [entry.id] : []
  )
  const changedHere = citationChanges.data?.entries[entry?.id ?? ""]
  const changedLinks = new Set(
    (changedHere?.changed ?? []).map((item) => item.link_id).filter(Boolean)
  )
  const currentSelection = useCurrentCaseworkLinks(caseId)
  const selectNodes = useGraphStore((state) => state.selectNodes)
  const expandGraphPanelTo = useUIStore((state) => state.expandGraphPanelTo)
  const openEvidenceDetail = useEvidenceStore((state) => state.openDetail)
  const lifecycleDirty =
    lifecycleDialog &&
    (nextLifecycle !== lifecycleBase || !!lifecycleRationale.trim())
  const conversionDirty =
    conversionDialog &&
    (conversionTitle !== conversionBase.title ||
      conversionBody !== conversionBase.body ||
      conversionSignificance !== null)
  useUnsavedHistoryGuard(
    lifecycleDirty || conversionDirty || dialogSaving,
    conversionDialog
      ? "Discard your unsaved finding draft and leave this page?"
      : "Discard your unsaved status changes and leave this page?"
  )

  const allowLeavingDrafts = () => {
    if (dialogSaveInFlight.current) return false
    if (
      conversionDirty &&
      !window.confirm("Discard your unsaved finding draft?")
    )
      return false
    if (
      lifecycleDirty &&
      !window.confirm("Discard your unsaved status changes?")
    )
      return false
    if (editDirty && !window.confirm("Discard your unsaved casework?"))
      return false
    return true
  }
  const beforeNavigate = () =>
    allowLeavingDrafts() && onBeforeNavigate?.() !== false
  const navigate = (href: string) => {
    if (!beforeNavigate()) return false
    navigateTo(href)
    return true
  }
  const closeLifecycleDialog = (next: boolean) => {
    if (dialogSaveInFlight.current) return
    if (
      !next &&
      lifecycleDirty &&
      !window.confirm("Discard your unsaved status changes?")
    )
      return
    setLifecycleDialog(next)
  }
  const closeConversionDialog = (next: boolean) => {
    if (dialogSaveInFlight.current) return
    if (
      !next &&
      conversionDirty &&
      !window.confirm("Discard your unsaved finding draft?")
    )
      return
    setConversionDialog(next)
  }

  useEffect(() => {
    setEditing(false)
    setEditDirty(false)
    setLifecycleDialog(false)
    setConversionDialog(false)
    setMutationError(null)
    setDossierOffset(0)
    setAnalysisOpen(false)
  }, [open, entryId])

  const closeSheet = (nextOpen: boolean) => {
    if (!nextOpen && !allowLeavingDrafts()) return
    onOpenChange(nextOpen)
  }

  const cancelEdit = () => {
    if (editDirty && !window.confirm("Discard your unsaved casework?")) return
    setEditDirty(false)
    setEditing(false)
  }

  const evidenceGroups = useMemo(() => {
    const groups = {
      supports: [] as CaseworkLink[],
      contradicts: [] as CaseworkLink[],
      context: [] as CaseworkLink[],
      unclassified: [] as CaseworkLink[],
    }
    if (!entry) return groups
    // Every link counts: files, quotes, phone records, payments, accounts, groups, agent answers.
    for (const link of entry.links) {
      groups[link.relationship ?? "unclassified"].push(link)
    }
    return groups
  }, [entry])

  const openLink = (targetType: string, targetId: string) => {
    if (targetType === "timeline_event") {
      navigate(
        `/cases/${caseId}/timeline?event=${encodeURIComponent(targetId)}`
      )
      return
    }
    if (targetType === "task" || targetType === "deadline") {
      navigate(
        `/cases/${caseId}/workspace?view=work&item=${encodeURIComponent(targetId)}`
      )
      return
    }
    if (isFinancialLinkType(targetType)) {
      navigate(financialLinkHref(caseId, targetType, targetId))
      return
    }
    if (isPhoneLinkType(targetType)) {
      const link = entry?.links.find(
        (item) => item.target_type === targetType && item.target_id === targetId
      )
      const href = link ? phoneLinkHref(caseId, link) : null
      if (href) navigate(href)
      return
    }
    if (targetType === "agent_answer") {
      const link = entry?.links.find(
        (item) => item.target_type === targetType && item.target_id === targetId
      )
      const href = memberHref(caseId, targetType, targetId, link?.source_anchor ?? {})
      if (href) navigate(href)
      return
    }
    if (targetType === "evidence_passage") {
      const link = entry?.links.find(
        (item) => item.target_type === targetType && item.target_id === targetId
      )
      navigate(passageHref(caseId, targetId, link?.source_anchor))
      return
    }
    if (targetType === "evidence") {
      if (onOpenEvidence) {
        const link = entry?.links.find(
          (item) =>
            item.target_type === targetType && item.target_id === targetId
        )
        onOpenEvidence(
          targetId,
          link?.target_label || "Source evidence",
          link?.source_anchor ?? {}
        )
        return
      }
      if (!navigate(`/cases/${caseId}/evidence`)) return
      openEvidenceDetail(targetId)
    } else if (targetType === "graph_entity") {
      if (!navigate(`/cases/${caseId}/graph`)) return
      selectNodes([targetId])
      expandGraphPanelTo("detail")
    } else if (targetType === "dossier") {
      if (onOpenDossier) {
        onOpenDossier(targetId)
        return
      }
      navigate(
        `/cases/${caseId}/dossiers?dossier=${encodeURIComponent(targetId)}`
      )
    } else if (targetType === "entry") {
      if (onOpenEntry) onOpenEntry(targetId)
      else
        navigate(
          `/cases/${caseId}/workspace?view=casework&entry=${encodeURIComponent(targetId)}`
        )
    }
  }

  const changeLifecycle = async () => {
    if (
      !entry ||
      !nextLifecycle ||
      nextLifecycle === entry.lifecycle_state ||
      dialogSaveInFlight.current
    )
      return
    dialogSaveInFlight.current = true
    setDialogSaving(true)
    setMutationError(null)
    try {
      await lifecycleMutation.mutateAsync({
        entryId: entry.id,
        version: entry.version,
        state: nextLifecycle,
        rationale: lifecycleRationale.trim() || undefined,
      })
      await entryQuery.refetch()
      setLifecycleDialog(false)
      setLifecycleRationale("")
      toast.success("Lifecycle updated")
    } catch (error) {
      setMutationError(
        error instanceof Error ? error.message : "Could not update lifecycle"
      )
      toast.error(
        error instanceof Error ? error.message : "Could not update lifecycle"
      )
    } finally {
      dialogSaveInFlight.current = false
      setDialogSaving(false)
    }
  }

  const convertTheory = async () => {
    if (
      !entry ||
      !conversionTitle.trim() ||
      !conversionBody.trim() ||
      dialogSaveInFlight.current
    )
      return
    dialogSaveInFlight.current = true
    setDialogSaving(true)
    setMutationError(null)
    try {
      const result = await conversionMutation.mutateAsync({
        entryId: entry.id,
        version: entry.version,
        significance: conversionSignificance,
        draft: { title: conversionTitle.trim(), body: conversionBody.trim() },
      })
      setConversionDialog(false)
      toast.success("Finding created and linked to the source theory")
      if (onOpenEntry) onOpenEntry(result.finding.id)
      else if (onBeforeNavigate?.() !== false)
        navigateTo(
          `/cases/${caseId}/workspace?view=casework&kind=finding&entry=${encodeURIComponent(result.finding.id)}`
        )
    } catch (error) {
      setMutationError(
        error instanceof Error ? error.message : "Could not convert theory"
      )
      toast.error(
        error instanceof Error ? error.message : "Could not convert theory"
      )
    } finally {
      dialogSaveInFlight.current = false
      setDialogSaving(false)
    }
  }

  const deleteEntry = async () => {
    if (
      !entry ||
      !window.confirm(`Move “${caseworkTitle(entry)}” to deleted casework?`)
    )
      return
    try {
      await deleteMutation.mutateAsync({
        entryId: entry.id,
        version: entry.version,
      })
      await entryQuery.refetch()
      toast.success("Casework deleted. It can be restored.")
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Could not delete casework"
      )
    }
  }

  const restoreEntry = async () => {
    if (!entry) return
    try {
      await restoreMutation.mutateAsync({
        entryId: entry.id,
        version: entry.version,
      })
      await entryQuery.refetch()
      toast.success("Casework restored")
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Could not restore casework"
      )
    }
  }

  return (
    <>
      <Sheet open={open} onOpenChange={closeSheet}>
        <SheetContent
          guardTypedContent={false}
          // the theory tour's panel: an open theory being read (not edited); other kinds of casework have no panel tour
          data-guide={entry?.entry_type === "theory" && !editing ? "theory-panel" : undefined}
          data-guide-panel={entry?.entry_type === "theory" && !editing ? "" : undefined}
          className="w-full gap-0 p-0 sm:w-[min(920px,96vw)] sm:max-w-[920px]"
          onClickCapture={(event) => {
            const anchor = (event.target as HTMLElement).closest?.("a[href]")
            if (
              anchor &&
              anchor.getAttribute("target") !== "_blank" &&
              !event.metaKey &&
              !event.ctrlKey &&
              !beforeNavigate()
            ) {
              event.preventDefault()
              event.stopPropagation()
            }
          }}
        >
          <SheetHeader className="border-b border-border/70 px-5 py-6 pr-12 sm:px-8 sm:pr-14">
            <SheetTitle className="font-display text-xl leading-snug [overflow-wrap:anywhere]">
              {entry ? caseworkTitle(entry) : "Casework"}
            </SheetTitle>
            <SheetDescription>
              {entry
                ? `${labelState(entry.entry_type)} · version ${entry.version}`
                : "Loading casework"}
            </SheetDescription>
          </SheetHeader>
          <ScrollArea className="min-h-0 flex-1">
            {entryQuery.isLoading ? (
              <div className="flex min-h-72 items-center justify-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="size-4 animate-spin" /> Loading casework
              </div>
            ) : !entry ? (
              <div
                role="alert"
                className="p-8 text-center text-sm text-muted-foreground"
              >
                <p>This entry could not be loaded.</p>
                <Button
                  variant="outline"
                  className="mt-4 h-10"
                  onClick={() => void entryQuery.refetch()}
                >
                  Try again
                </Button>
              </div>
            ) : editing ? (
              <div className="p-5 sm:p-8">
                <CaseworkEditor
                  key={entry.id}
                  caseId={caseId}
                  entry={entry}
                  currentSelection={currentSelection}
                  canEdit={canEdit && !entry.deleted_at}
                  onCancel={cancelEdit}
                  onDirtyChange={setEditDirty}
                  onReload={() => entryQuery.refetch()}
                  onSaved={async () => {
                    await entryQuery.refetch()
                    setEditDirty(false)
                    setEditing(false)
                  }}
                />
              </div>
            ) : (
              <div className="space-y-6 p-5 sm:p-8">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="outline">
                    {labelState(entry.entry_type)}
                  </Badge>
                  {entry.lifecycle_state && (
                    <Badge variant="slate">
                      {labelState(entry.lifecycle_state)}
                    </Badge>
                  )}
                  {entry.entry_type === "finding" && (
                    <Badge variant="outline">
                      {entry.significance
                        ? `${labelState(entry.significance)} significance`
                        : "Unrated significance"}
                    </Badge>
                  )}
                  {entry.confidence !== null &&
                    entry.confidence !== undefined && (
                      <Badge variant="outline">
                        {entry.confidence}% confidence
                      </Badge>
                    )}
                  <ReviewBadge entry={entry} />
                  {entry.deleted_at && (
                    <Badge variant="destructive">Deleted</Badge>
                  )}
                  {entry.needs_migration_review && (
                    <Badge variant="outline">Migration review needed</Badge>
                  )}
                </div>

                <div className="flex flex-wrap gap-2">
                  {canEdit && !entry.deleted_at && (
                    <Button className="h-10" onClick={() => setEditing(true)}>
                      <Edit3 className="size-3.5" /> Edit
                    </Button>
                  )}
                  {canEdit && !entry.deleted_at && (
                    <AddToReport caseId={caseId} className="h-10" items={[{ type: "entry", id: entry.id }]} />
                  )}
                  {canEdit && entry.lifecycle_state && !entry.deleted_at && (
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-10"
                      onClick={() => {
                        setMutationError(null)
                        setLifecycleRationale("")
                        setNextLifecycle(entry.lifecycle_state ?? "")
                        setLifecycleBase(entry.lifecycle_state ?? "")
                        setLifecycleDialog(true)
                      }}
                    >
                      <RotateCcw className="size-3.5" /> Change lifecycle
                    </Button>
                  )}
                  {canEdit &&
                    entry.entry_type === "theory" &&
                    entry.lifecycle_state !== "converted" &&
                    !entry.deleted_at && (
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-10"
                        data-guide="theory-convert"
                        onClick={() => {
                          setMutationError(null)
                          setConversionTitle(entry.title ?? "")
                          setConversionBody(entry.body)
                          setConversionBase({
                            title: entry.title ?? "",
                            body: entry.body,
                          })
                          setConversionSignificance(null)
                          setConversionDialog(true)
                        }}
                      >
                        <ArrowRight className="size-3.5" /> Convert to finding
                      </Button>
                    )}
                  {canEdit &&
                    (entry.deleted_at ? (
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-10"
                        onClick={restoreEntry}
                        disabled={restoreMutation.isPending}
                      >
                        <ArchiveRestore className="size-3.5" /> Restore
                      </Button>
                    ) : (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-10 text-muted-foreground hover:text-destructive"
                        onClick={deleteEntry}
                        disabled={deleteMutation.isPending}
                      >
                        <Trash2 className="size-3.5" /> Delete
                      </Button>
                    ))}
                </div>

                {entry.origin_label && (
                  <p
                    className="flex items-center gap-2 border-l-2 border-border pl-3 text-xs text-muted-foreground"
                    data-testid="entry-origin"
                    title={
                      entry.actor_origin?.model_id
                        ? `Model ${entry.actor_origin.model_id}`
                        : undefined
                    }
                  >
                    <Sparkles className="size-3.5 shrink-0 text-muted-foreground" />
                    {entry.origin_label}
                  </p>
                )}

                {entry.source_theory_entry_id && (
                  <button
                    type="button"
                    className="flex w-full items-center gap-3 rounded-lg border border-violet-200 bg-violet-50/70 p-3 text-left dark:border-violet-900 dark:bg-violet-950/30"
                    onClick={() =>
                      openLink("entry", entry.source_theory_entry_id!)
                    }
                  >
                    <Sparkles className="size-4 shrink-0 text-violet-600 dark:text-violet-300" />
                    <span className="min-w-0 flex-1">
                      <span className="block text-xs font-semibold">
                        Created from a theory
                      </span>
                      <span className="block text-xs text-muted-foreground">
                        Open the source theory and its conversion history
                      </span>
                    </span>
                    <ArrowRight className="size-4" />
                  </button>
                )}

                <article>
                  <Markdown
                    content={entry.body}
                    className="text-sm leading-7"
                  />
                </article>

                {!!entry.tags.length && (
                  <div className="flex flex-wrap gap-1.5">
                    {entry.tags.map((tag) => (
                      <Badge key={tag} variant="slate">
                        {tag}
                      </Badge>
                    ))}
                  </div>
                )}

                {entry.entry_type === "theory" &&
                  entry.confidence_rationale && (
                    <section className="border-l-2 border-status-warning/30 pl-4">
                      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                        Latest confidence rationale
                      </h3>
                      <p className="mt-1.5 text-sm leading-relaxed">
                        {entry.confidence_rationale}
                      </p>
                    </section>
                  )}

                {(containingDossiers.isLoading ||
                  containingDossiers.isError ||
                  !!containingDossiers.data?.dossiers.length) && (
                  <section
                    className="border-t border-border/70 pt-5"
                    aria-label="Containing dossiers"
                  >
                    <h3 className="text-sm font-semibold">Collected in</h3>
                    <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                      Dossiers that include this casework. Manage the collection
                      from the dossier.
                    </p>
                    {containingDossiers.isLoading ? (
                      <p
                        role="status"
                        className="mt-3 text-xs text-muted-foreground"
                      >
                        Loading dossiers…
                      </p>
                    ) : containingDossiers.isError ? (
                      <div className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
                        Couldn’t load dossiers.
                        <Button
                          variant="ghost"
                          className="h-10"
                          onClick={() => void containingDossiers.refetch()}
                        >
                          Retry
                        </Button>
                      </div>
                    ) : (
                      <div className="mt-2 divide-y divide-border/60">
                        {containingDossiers.data?.dossiers.map((dossier) => (
                          <button
                            key={dossier.id}
                            type="button"
                            onClick={() => openLink("dossier", dossier.id)}
                            className="flex min-h-11 w-full items-center gap-3 rounded-md py-2 text-left text-sm hover:bg-muted/40"
                          >
                            <FolderOpen className="size-4 shrink-0 text-muted-foreground" />
                            <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                              {dossier.display_name}
                              {dossier.archived_at && (
                                <span className="ml-2 text-xs text-muted-foreground">
                                  Archived
                                </span>
                              )}
                            </span>
                            <ArrowRight className="size-3.5 shrink-0 text-muted-foreground" />
                          </button>
                        ))}
                      </div>
                    )}
                    {(containingDossiers.data?.total ?? 0) > 10 && (
                      <nav
                        aria-label="Containing dossiers pagination"
                        className="mt-2 flex items-center justify-between"
                      >
                        <Button
                          variant="ghost"
                          className="h-10"
                          disabled={dossierOffset === 0}
                          onClick={() =>
                            setDossierOffset((value) => Math.max(0, value - 10))
                          }
                        >
                          Previous
                        </Button>
                        <span className="text-xs text-muted-foreground">
                          {dossierOffset + 1}–
                          {Math.min(
                            dossierOffset + 10,
                            containingDossiers.data?.total ?? 0
                          )}
                        </span>
                        <Button
                          variant="ghost"
                          className="h-10"
                          disabled={
                            dossierOffset + 10 >=
                            (containingDossiers.data?.total ?? 0)
                          }
                          onClick={() =>
                            setDossierOffset((value) => value + 10)
                          }
                        >
                          Next
                        </Button>
                      </nav>
                    )}
                  </section>
                )}

                {citationChanges.isError && (
                  <p role="status" className="text-sm">
                    Whether its cited payments changed could not be checked.
                  </p>
                )}
                {changedHere && (
                  <FindingEvidenceChangeList
                    evidence={changedHere}
                    noun={entry.entry_type}
                    onOpen={(id) =>
                      navigate(
                        financialLinkHref(caseId, "financial_transaction", id)
                      )
                    }
                  />
                )}
                {!!entry.links.length && (
                  <section className="space-y-3 border-t border-border/70 pt-5" data-guide="theory-links">
                    <div>
                      <h3 className="text-sm font-semibold">Linked material</h3>
                      <p className="text-xs text-muted-foreground">
                        Relationship assessments apply only to this entry.
                      </p>
                    </div>
                    {entry.links.some((link) =>
                      [
                        "phone_record",
                        "phone_selection",
                        "phone_thread",
                      ].includes(link.target_type)
                    ) && (
                      <EntryPhoneExport caseId={caseId} entryId={entry.id} />
                    )}
                    <div className="divide-y divide-border">
                      {entry.links.map((link) => {
                        const anchor = anchorLabel(link.source_anchor)
                        return (
                          <div key={link.id}>
                            <button
                              type="button"
                              disabled={
                                !(
                                  [
                                    "evidence",
                                    "evidence_passage",
                                    "graph_entity",
                                    "entry",
                                    "dossier",
                                    "task",
                                    "deadline",
                                    "timeline_event",
                                    "agent_answer",
                                  ] as string[]
                                ).includes(link.target_type) &&
                                !isPhoneLinkType(link.target_type) &&
                                !isFinancialLinkType(link.target_type)
                              }
                              title={
                                !(
                                  [
                                    "evidence",
                                    "evidence_passage",
                                    "graph_entity",
                                    "entry",
                                    "dossier",
                                    "task",
                                    "deadline",
                                    "timeline_event",
                                    "agent_answer",
                                  ] as string[]
                                ).includes(link.target_type) &&
                                !isPhoneLinkType(link.target_type) &&
                                !isFinancialLinkType(link.target_type)
                                  ? "This kind of link cannot be opened from here."
                                  : undefined
                              }
                              className="flex min-h-10 w-full min-w-0 items-center gap-2 py-2 text-left transition-colors enabled:hover:bg-muted/35 disabled:cursor-default"
                              onClick={() =>
                                openLink(link.target_type, link.target_id)
                              }
                            >
                              {isPhoneLinkType(link.target_type) ? (
                                <Smartphone className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                              ) : link.target_type === "evidence" ||
                                link.target_type === "evidence_passage" ? (
                                <FileText className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                              ) : isFinancialLinkType(link.target_type) ? (
                                <Landmark className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                              ) : link.target_type === "graph_entity" ? (
                                <GitBranch className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                              ) : link.target_type === "dossier" ? (
                                <FolderOpen className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                              ) : link.target_type === "task" ? (
                                <CheckSquare className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                              ) : link.target_type === "deadline" ||
                                link.target_type === "timeline_event" ? (
                                <CalendarClock className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                              ) : (
                                <Link2 className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                              )}
                              <span className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-2">
                                <span className="truncate text-xs font-semibold">
                                  {link.target_label || linkTypeWords(link.target_type)}
                                </span>
                                <span className="mt-1 flex flex-wrap items-center gap-1.5">
                                  <RelationshipBadge
                                    relationship={link.relationship}
                                  />
                                  {changedLinks.has(link.id) && (
                                    <span className="text-[10px] font-medium text-amber-800 dark:text-amber-300">
                                      Changed since cited
                                    </span>
                                  )}
                                  {anchor && (
                                    <span className="text-[10px] text-muted-foreground">
                                      {anchor}
                                    </span>
                                  )}
                                  {link.target_type === "evidence_passage" && (
                                    <span className="text-[10px] text-muted-foreground">
                                      {passageReaderWords(link.source_anchor)}
                                    </span>
                                  )}
                                  {isPhoneLinkType(link.target_type) && (
                                    <PhoneLinkDetail link={link} />
                                  )}
                                </span>
                              </span>
                            </button>
                            <LinkStateNote
                              caseId={caseId}
                              state={linkStates[link.id]}
                              busy={linkChoice.isPending}
                              onChoose={(state, choice) =>
                                linkChoice.mutateAsync({
                                  state,
                                  choice,
                                  expectedVersion: entry.version,
                                })
                              }
                            />
                            {link.target_type === "phone_selection" && (
                              <CollectedPhoneExport
                                caseId={caseId}
                                source="collection"
                                id={link.target_id}
                                label="Export this collection"
                              />
                            )}
                          </div>
                        )
                      })}
                    </div>
                  </section>
                )}

                {entry.links.length > 0 && (
                  <details className="space-y-3 border-t border-border pt-3">
                    <summary className="cursor-pointer text-xs font-semibold" data-guide="theory-compare">
                      Compare what supports and contradicts it (
                      {evidenceGroups.supports.length} for,{" "}
                      {evidenceGroups.contradicts.length} against)
                    </summary>
                    <div className="grid gap-3 md:grid-cols-2">
                      {(["supports", "contradicts"] as const).map(
                        (relationship) => (
                          <div
                            key={relationship}
                            data-testid={`compare-${relationship}`}
                            className="rounded-lg border border-border bg-muted/15 p-3"
                          >
                            <RelationshipBadge relationship={relationship} />
                            <div className="mt-2 space-y-1.5">
                              {evidenceGroups[relationship].length ? (
                                evidenceGroups[relationship].map((link) => (
                                  <button
                                    key={link.id}
                                    type="button"
                                    className="block w-full truncate rounded-md bg-background px-2.5 py-2 text-left text-xs font-medium hover:bg-muted"
                                    onClick={() =>
                                      openLink(link.target_type, link.target_id)
                                    }
                                  >
                                    <span className="text-muted-foreground">
                                      {linkTypeWords(link.target_type)}:{" "}
                                    </span>
                                    {link.target_label ||
                                      (isPhoneLinkType(link.target_type)
                                        ? phoneLinkSummary(link).kind
                                        : linkTypeWords(link.target_type))}
                                  </button>
                                ))
                              ) : (
                                <p className="py-2 text-xs text-muted-foreground">
                                  Nothing is marked{" "}
                                  {relationship === "supports"
                                    ? "as supporting"
                                    : "as contradicting"}{" "}
                                  it.
                                </p>
                              )}
                            </div>
                          </div>
                        )
                      )}
                    </div>
                    {evidenceGroups.context.length > 0 && (
                      <p className="text-xs text-muted-foreground">
                        Also linked as context:{" "}
                        {evidenceGroups.context.length.toLocaleString("en-US")}.
                      </p>
                    )}
                  </details>
                )}

                {evidenceGroups.unclassified.length > 0 && (
                  <section
                    aria-label="Links to review"
                    data-guide="theory-review"
                    className="space-y-2 border-t border-border pt-3"
                  >
                    <h3 className="text-xs font-semibold">
                      {evidenceGroups.unclassified.length.toLocaleString(
                        "en-US"
                      )}{" "}
                      {evidenceGroups.unclassified.length === 1
                        ? "link was"
                        : "links were"}{" "}
                      added without saying how{" "}
                      {evidenceGroups.unclassified.length === 1 ? "it bears" : "they bear"}{" "}
                      on this {entry.entry_type}
                    </h3>
                    <p className="text-xs text-muted-foreground">
                      They stay as they are until you choose.
                      <LearnMore term="Links to review" />
                    </p>
                    <div className="divide-y divide-border">
                      {evidenceGroups.unclassified.map((link) => (
                        <div
                          key={link.id}
                          className="flex flex-wrap items-center gap-2 py-1.5 text-xs"
                        >
                          <span className="min-w-0 flex-1 truncate">
                            <span className="text-muted-foreground">
                              {linkTypeWords(link.target_type)}:{" "}
                            </span>
                            {link.target_label ||
                              linkTypeWords(link.target_type)}
                          </span>
                          {canEdit &&
                            !entry.deleted_at &&
                            (
                              [
                                ["supports", "Supports"],
                                ["contradicts", "Contradicts"],
                                ["context", "Context"],
                              ] as const
                            ).map(([value, words]) => (
                              <Button
                                key={value}
                                size="sm"
                                variant="outline"
                                className="h-7 px-2 text-[11px]"
                                disabled={setRelationship.isPending}
                                onClick={() =>
                                  setRelationship.mutate(
                                    {
                                      entryId: entry.id,
                                      linkId: link.id,
                                      version: entry.version,
                                      relationship: value,
                                    },
                                    {
                                      onSuccess: () => void entryQuery.refetch(),
                                      onError: (error) =>
                                        toast.error(
                                          error instanceof Error
                                            ? error.message
                                            : "The choice was not saved"
                                        ),
                                    }
                                  )
                                }
                              >
                                {words}
                              </Button>
                            ))}
                        </div>
                      ))}
                    </div>
                  </section>
                )}

                {!entry.deleted_at &&
                  (entry.entry_type === "theory" || entry.links.length > 0) && (
                    <details
                      open={analysisOpen}
                      onToggle={(event) =>
                        setAnalysisOpen(event.currentTarget.open)
                      }
                      className="group border-t border-border/70 pt-5"
                    >
                      <summary className="cursor-pointer py-1 text-sm font-semibold" data-guide="theory-reading">
                        Reading & analysis
                      </summary>
                      {analysisOpen && (
                        <div className="mt-5 space-y-6">
                          <TheoryReadingSection
                            caseId={caseId}
                            entryId={entry.id}
                            onBeforeNavigate={beforeNavigate}
                          />
                          {entry.entry_type === "theory" && (
                            <>
                              <TheoryKeywordLists
                                caseId={caseId}
                                theoryId={entry.id}
                              />
                              <WorkspaceAIPanel
                                caseId={caseId}
                                targetType="theory"
                                targetId={entry.id}
                                canEdit={canEdit}
                              />
                              <RedCellPanel
                                caseId={caseId}
                                theoryId={entry.id}
                                canEdit={canEdit}
                              />
                              <DisconfirmPanel
                                caseId={caseId}
                                theoryId={entry.id}
                                canEdit={canEdit}
                              />
                            </>
                          )}
                        </div>
                      )}
                    </details>
                  )}

                <CaseworkHistory
                  key={`${entry.id}-revisions`}
                  title="Revision history"
                >
                  {(entry.revisions ?? [])
                    .slice()
                    .reverse()
                    .map((revision) => (
                      <div key={revision.id} className="py-2">
                        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-xs">
                          <span className="font-medium">
                            Version {revision.revision_number}
                          </span>
                          <span className="text-muted-foreground">
                            {revision.editor_name ||
                              revision.editor_email ||
                              "Unknown investigator"}{" "}
                            · {formatCaseworkDate(revision.created_at)}
                          </span>
                        </div>
                        <p className="mt-1 line-clamp-1 text-xs text-muted-foreground">
                          {revision.body}
                        </p>
                      </div>
                    ))}
                </CaseworkHistory>
                <CaseworkHistory
                  key={`${entry.id}-events`}
                  title="Lifecycle events"
                >
                  {(entry.events ?? [])
                    .slice()
                    .reverse()
                    .map((event) => (
                      <div key={event.id} className="py-2 text-xs">
                        <div className="flex flex-wrap justify-between gap-x-3 gap-y-1">
                          <span className="font-medium">
                            {labelState(event.event_type)}
                          </span>
                          <span className="text-muted-foreground">
                            {event.actor_name || event.actor_email || "System"}{" "}
                            · {formatCaseworkDate(event.created_at)}
                          </span>
                        </div>
                        {event.rationale && (
                          <p className="mt-1 line-clamp-2 text-muted-foreground">
                            {event.rationale}
                          </p>
                        )}
                      </div>
                    ))}
                </CaseworkHistory>
              </div>
            )}
          </ScrollArea>
        </SheetContent>
      </Sheet>

      <Dialog open={lifecycleDialog} onOpenChange={closeLifecycleDialog}>
        <DialogContent guardTypedContent={false}>
          <DialogHeader>
            <DialogTitle>Change lifecycle</DialogTitle>
            <DialogDescription>
              Record the investigative status of this {entry?.entry_type}. The
              event remains in its audit history.
            </DialogDescription>
          </DialogHeader>
          <fieldset disabled={dialogSaving} className="min-w-0 space-y-4">
            {mutationError && (
              <p role="alert" className="text-sm text-destructive">
                {mutationError}
              </p>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="lifecycle-status">Status</Label>
              <Select value={nextLifecycle} onValueChange={setNextLifecycle}>
                <SelectTrigger id="lifecycle-status" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {(entry?.entry_type === "finding"
                    ? FINDING_STATES
                    : THEORY_STATES
                  ).map((state) => (
                    <SelectItem
                      key={state}
                      value={state}
                      disabled={state === "converted"}
                    >
                      {labelState(state)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="lifecycle-rationale">Rationale (optional)</Label>
              <Textarea
                id="lifecycle-rationale"
                value={lifecycleRationale}
                onChange={(event) => setLifecycleRationale(event.target.value)}
                placeholder="What changed in the case?"
              />
            </div>
          </fieldset>
          <DialogFooter>
            <Button
              variant="outline"
              disabled={dialogSaving}
              onClick={() => closeLifecycleDialog(false)}
            >
              Cancel
            </Button>
            <Button
              onClick={changeLifecycle}
              disabled={
                !nextLifecycle ||
                nextLifecycle === entry?.lifecycle_state ||
                dialogSaving
              }
              disabledReason={dialogSaving ? undefined : "Choose a different status to save."}
            >
              {dialogSaving && <Loader2 className="size-3.5 animate-spin" />}{" "}
              Save lifecycle
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={conversionDialog} onOpenChange={closeConversionDialog}>
        <DialogContent guardTypedContent={false} className="sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>Create finding from theory</DialogTitle>
            <DialogDescription>
              Review the draft before saving. The original theory is marked
              Converted only once this finding is saved.
            </DialogDescription>
          </DialogHeader>
          <fieldset disabled={dialogSaving} className="min-w-0 space-y-4">
            {mutationError && (
              <p role="alert" className="text-sm text-destructive">
                {mutationError}
              </p>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="conversion-title">Finding title</Label>
              <Input
                id="conversion-title"
                value={conversionTitle}
                onChange={(event) => setConversionTitle(event.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="conversion-body">Finding</Label>
              <Textarea
                id="conversion-body"
                className="min-h-40"
                value={conversionBody}
                onChange={(event) => setConversionBody(event.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label>Significance</Label>
              <Select
                value={conversionSignificance ?? "unrated"}
                onValueChange={(value) =>
                  setConversionSignificance(
                    value === "unrated" ? null : (value as FindingSignificance)
                  )
                }
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="unrated">Unrated</SelectItem>
                  <SelectItem value="high">High</SelectItem>
                  <SelectItem value="medium">Medium</SelectItem>
                  <SelectItem value="low">Low</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </fieldset>
          <DialogFooter>
            <Button
              variant="outline"
              disabled={dialogSaving}
              onClick={() => closeConversionDialog(false)}
            >
              Cancel
            </Button>
            <Button
              onClick={convertTheory}
              disabled={
                !conversionTitle.trim() ||
                !conversionBody.trim() ||
                dialogSaving
              }
            >
              {dialogSaving ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <ArrowRight className="size-3.5" />
              )}{" "}
              Create finding
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
