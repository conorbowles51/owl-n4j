import { LoadProgress } from "@/features/financial/components/LoadProgress"
import { AccountOwnershipReview } from "@/features/financial/components/AccountOwnershipReview"
import { useMemo, useState } from "react"
import { aiItemsLine, orderInsights, summariseAiItems } from "../lib/ai-items"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { useNavigate } from "react-router-dom"
import { isPhoneIdentityNode, phoneIdentityDecisionHref } from "@/features/phones/phone-links"
import { useGraphStore } from "@/stores/graph.store"
import { useAuthStore } from "@/features/auth/hooks/use-auth"
import { useNodeDetails } from "../hooks/use-node-details"
import { NodeBadge } from "@/components/ui/node-badge"
import { ConfidenceBar } from "@/components/ui/confidence-bar"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ScrollArea } from "@/components/ui/scroll-area"
import { Separator } from "@/components/ui/separator"
import { CitationLink, CitationProvider } from "@/components/citations/citations"
import { docHrefByName, parseCitation } from "@/lib/citations"
import { MarkdownSummary } from "@/components/ui/markdown-summary"
import { collectSummarySources } from "@/lib/summary-sources"
import { SummarySources } from "./SummarySources"
import { ConnectionsList } from "./ConnectionsList"
import { MultiNodePanel } from "./MultiNodePanel"
import { AddToTheory } from "@/features/theory/AddToTheory"
import { NodePropertiesTable } from "./NodePropertiesTable"
import { NotebookLinkedNotes } from "@/features/notebook/components/NotebookLinkedNotes"
import {
  Pencil,
  Expand,
  Star,
  CheckCircle2,
  XCircle,
  ChevronDown,
  ChevronRight,
  ContactRound,
} from "lucide-react"
import { graphAPI } from "../api"
import {
  getConfidenceTier,
  CONFIDENCE_TIER_LABELS,
  CONFIDENCE_TIER_BADGE_VARIANTS,
} from "@/lib/location-confidence"
import type { GraphData } from "@/types/graph.types"
import { AddToReport } from "@/features/reports/client/AddToReportLazy"
import { SignificantEntityButton } from "@/features/significant/components/SignificantEntityButton"
import {
  useAddSignificantEntities,
  useRemoveSignificantEntities,
  useSignificantManifest,
} from "@/features/significant/hooks/use-significant"
import { useCaseLayer } from "@/features/significant/stores/case-layer.store"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { useCreateDossier } from "@/features/dossiers"
import { NodePhoneConversations } from "./NodePhoneConversations"
import { MergeLineage } from "./MergeLineage"
import { useCase } from "@/features/cases/hooks/use-cases"
import { useCasePermissions } from "@/features/cases/hooks/use-case-permissions"
import { entityPanelColour } from "../lib/entity-panel-colours"

interface NodeDetailSheetProps {
  caseId: string
  graphData?: GraphData
  onEditNode?: (nodeKey: string) => void
  onExpandNode?: (key: string) => void
  onMergeSelected?: () => void
  onCompareSelected?: () => void
  onCreateSubgraph?: () => void
}

export function NodeDetailSheet({
  caseId,
  graphData,
  onEditNode,
  onExpandNode,
  onMergeSelected,
  onCompareSelected,
  onCreateSubgraph,
}: NodeDetailSheetProps) {
  const selectedNodeKeys = useGraphStore((s) => s.selectedNodeKeys)
  const clearSelection = useGraphStore((s) => s.clearSelection)
  const hideNode = useGraphStore((s) => s.hideNode)
  const selectNodes = useGraphStore((s) => s.selectNodes)
  const user = useAuthStore((s) => s.user)
  const caseLayer = useCaseLayer(caseId)
  const { entityKeySet: significantEntityKeys } = useSignificantManifest(caseId)
  const addSignificant = useAddSignificantEntities(caseId)
  const removeSignificant = useRemoveSignificantEntities(caseId)
  const createDossier = useCreateDossier(caseId)
  const navigate = useNavigate()
  const caseQuery = useCase(caseId)
  const { canEdit } = useCasePermissions(caseQuery.data)

  const firstKey = Array.from(selectedNodeKeys)[0] ?? null
  const { data: detail, isLoading } = useNodeDetails(firstKey, caseId)
  const queryClient = useQueryClient()
  const summaryCitations = useMemo(
    () => collectSummarySources(detail?.summary ?? ""),
    [detail?.summary]
  )

  const [factsExpanded, setFactsExpanded] = useState(true)
  const [insightsExpanded, setInsightsExpanded] = useState(true)
  const [showAllFacts, setShowAllFacts] = useState(false)
  const [showAllInsights, setShowAllInsights] = useState(false)
  const [showRejectedInsights, setShowRejectedInsights] = useState(false)
  const [bulkRemoveOpen, setBulkRemoveOpen] = useState(false)

  const nodeQueryKey = ["graph", "node", firstKey, caseId]

  const pinFactMutation = useMutation({
    mutationFn: ({
      factIndex,
      pinned,
    }: {
      factIndex: number
      pinned: boolean
    }) => graphAPI.pinFact(detail!.key, factIndex, pinned, caseId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: nodeQueryKey })
    },
    onError: () => {
      toast.error("Failed to update pin status")
    },
  })

  const verifyInsightMutation = useMutation({
    mutationFn: ({ insightIndex }: { insightIndex: number }) =>
      graphAPI.verifyInsight(
        detail!.key,
        insightIndex,
        user?.username ?? "user",
        caseId
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: nodeQueryKey })
      toast.success("Insight verified")
    },
    onError: () => {
      toast.error("Failed to verify insight")
    },
  })

  const rejectInsightMutation = useMutation({
    mutationFn: ({ insightIndex }: { insightIndex: number }) =>
      graphAPI.rejectInsight(detail!.key, insightIndex, caseId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: nodeQueryKey })
      toast.success("Insight rejected")
    },
    onError: () => {
      toast.error("Failed to reject insight")
    },
  })

  const selectedKeys = Array.from(selectedNodeKeys)
  const newSignificantKeys = selectedKeys.filter(
    (key) => !significantEntityKeys.has(key)
  )

  const addSelectionToSignificant = async () => {
    try {
      const result = await addSignificant.mutateAsync({
        entityKeys: newSignificantKeys,
        source: "selection",
        context: { surface: "graph_multi_selection" },
      })
      toast.success(
        `${(result.added_count ?? 0).toLocaleString()} entities added to Significant`
      )
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Could not add the selection to Significant"
      )
    }
  }

  const removeSelectionFromSignificant = async () => {
    try {
      const result = await removeSignificant.mutateAsync(selectedKeys)
      toast.success(
        `${(result.removed_count ?? 0).toLocaleString()} entities removed from Significant`
      )
      setBulkRemoveOpen(false)
      clearSelection()
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Could not remove the selection from Significant"
      )
    }
  }

  // Multi-select panel
  if (selectedNodeKeys.size > 1) {
    const selectedNodes =
      graphData?.nodes.filter((n) => selectedNodeKeys.has(n.key)) ?? []

    return (
      <>
        <div className="flex h-full min-h-0 flex-col overflow-hidden border-l border-border bg-card">
          <div className="px-4 pt-3">
            {(() => {
              // The selection as one group: every selected entity, and how it was chosen (lx-theorybuild A).
              const g = useGraphStore.getState()
              const significant = caseLayer === "significant"
              const keys = new Set(significant ? selectedKeys : Array.from(selectedNodeKeys))
              const byKey = new Map(selectedNodes.map((n) => [n.key, n.label]))
              const types = g.selectedEntityTypes ? Array.from(g.selectedEntityTypes) : []
              return (
                <AddToTheory
                  caseId={caseId}
                  surface={significant ? "significant" : "graph"}
                  group={{
                    group_type: significant ? "significant_set" : "graph_selection",
                    members: Array.from(keys).map((k) => ({ type: "graph_entity" as const, id: k, label: byKey.get(k) })),
                    how: { selection: "picked on the graph", ...(g.appliedSearchQuery ? { search: g.appliedSearchQuery } : {}), ...(types.length ? { types } : {}), ...(significant ? { layer: "significant" } : {}) },
                    words: `${keys.size} ${significant ? "Significant entities" : "entities"} selected on the graph`,
                  }}
                />
              )
            })()}
          </div>
          <MultiNodePanel
            nodes={selectedNodes}
            onMerge={selectedNodeKeys.size >= 2 ? onMergeSelected : undefined}
            onCompare={
              selectedNodeKeys.size === 2 ? onCompareSelected : undefined
            }
            onHideSelected={() => {
              for (const k of selectedNodeKeys) hideNode(k)
              clearSelection()
            }}
            onCreateSubgraph={onCreateSubgraph}
            onClearSelection={clearSelection}
            significantMode={caseLayer === "significant"}
            significantActionCount={
              caseLayer === "significant"
                ? selectedKeys.length
                : newSignificantKeys.length
            }
            onAddToSignificant={() => void addSelectionToSignificant()}
            onRemoveFromSignificant={() => setBulkRemoveOpen(true)}
            significantPending={
              addSignificant.isPending || removeSignificant.isPending
            }
            className="p-4"
          />
        </div>
        <Dialog open={bulkRemoveOpen} onOpenChange={setBulkRemoveOpen}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>
                Remove {selectedKeys.length.toLocaleString()} entities from
                Significant?
              </DialogTitle>
            </DialogHeader>
            <p className="text-sm text-muted-foreground">
              The underlying entities will remain in the full case graph. They
              will be removed only from the shared Significant layer.
            </p>
            <DialogFooter>
              <Button
                variant="outline"
                onClick={() => setBulkRemoveOpen(false)}
                disabled={removeSignificant.isPending}
              >
                Cancel
              </Button>
              <Button
                variant="danger"
                onClick={() => void removeSelectionFromSignificant()}
                disabled={removeSignificant.isPending}
              >
                {removeSignificant.isPending ? "Removing…" : "Remove"}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </>
    )
  }

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center border-l border-border bg-card">
        <LoadProgress caseId={caseId} page="case/node" />
      </div>
    )
  }

  if (!detail) return null

  const facts = detail.verified_facts ?? []
  const insights = detail.ai_insights ?? []
  const connections = detail.connections ?? []
  const properties = detail.properties ?? {}
  const managedIdentity = properties.financial_identity_managed === true
  const visibleFacts = showAllFacts ? facts : facts.slice(0, 5)
  const aiSummary = summariseAiItems(facts, insights)
  const orderedInsights = orderInsights(insights)
  const reviewableInsights = [...orderedInsights.open, ...orderedInsights.confirmed]
  const visibleInsights = [
    ...(showAllInsights ? reviewableInsights : reviewableInsights.slice(0, 5)),
    ...(showRejectedInsights ? orderedInsights.rejected : []),
  ]

  return (
    <CitationProvider caseId={caseId}>
    <div className="flex h-full flex-col overflow-hidden border-l border-border bg-card">
      {/* Header */}
      <div className="flex items-start justify-between border-b border-border px-4 py-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <NodeBadge type={detail.type} color={entityPanelColour(detail.type)} />
            <h3 className="truncate text-sm font-semibold">{detail.label}</h3>
            {(properties.latitude !== undefined ||
              properties.geocoding_status !== undefined) && (
              <Badge
                variant={
                  CONFIDENCE_TIER_BADGE_VARIANTS[
                    getConfidenceTier({
                      geocoding_confidence: properties.geocoding_confidence as
                        | string
                        | undefined,
                      manual_fields: properties.manual_fields as
                        | string[]
                        | undefined,
                    })
                  ]
                }
                className="shrink-0 text-[9px]"
              >
                {
                  CONFIDENCE_TIER_LABELS[
                    getConfidenceTier({
                      geocoding_confidence: properties.geocoding_confidence as
                        | string
                        | undefined,
                      manual_fields: properties.manual_fields as
                        | string[]
                        | undefined,
                    })
                  ]
                }
              </Badge>
            )}
          </div>
          {Array.isArray(detail.properties.aliases) &&
            (detail.properties.aliases as unknown[]).length > 0 && (
              <p className="mt-0.5 truncate text-[11px] italic text-muted-foreground">
                also known as:{" "}
                {(detail.properties.aliases as string[]).join(", ")}
              </p>
            )}
          {typeof detail.properties.specific_type === "string" &&
            detail.properties.specific_type.trim() && (
              <p className="mt-0.5 truncate text-[11px] text-muted-foreground">
                {detail.properties.specific_type}
              </p>
            )}
          {detail.confidence !== undefined && (
            <div className="mt-1.5 max-w-[200px]">
              <ConfidenceBar value={detail.confidence} />
            </div>
          )}
        </div>
        <div className="flex gap-1">
          <SignificantEntityButton
            caseId={caseId}
            entityKey={detail.key}
            surface="entity_detail"
            compact
          />
          <AddToTheory
            caseId={caseId}
            surface={caseLayer === "significant" ? "significant" : "graph"}
            label="Theory…"
            items={[{ target_type: "graph_entity", target_id: detail.key, target_label: detail.label }]}
          />
          {canEdit ? <AddToReport caseId={caseId} items={[{ type: "graph_entity", id: detail.key }]} label="Report" /> : null}
          {canEdit ? (
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Add to Dossiers"
              title="Add to Dossiers"
              disabled={createDossier.isPending}
              onClick={async () => {
                if (isPhoneIdentityNode(detail.type)) {
                  // Through the identity decision only (07 section 6.4 item 12).
                  navigate(phoneIdentityDecisionHref(caseId, detail.key))
                  return
                }
                try {
                  await createDossier.mutateAsync({
                    canonical_entity_key: detail.key,
                    display_name: detail.label,
                  })
                  toast.success("Added to Dossiers")
                } catch (error) {
                  toast.error(
                    error instanceof Error
                      ? error.message
                      : "Could not create Dossier"
                  )
                }
              }}
            >
              <ContactRound className="size-3.5" />
            </Button>
          ) : null}
          <Button
            variant="ghost"
            size="icon-sm"
            disabled={managedIdentity}
            title={
              managedIdentity
                ? "Review account identity in Financial using the control below"
                : "Edit entity"
            }
            onClick={() => onEditNode?.(detail.key)}
          >
            <Pencil className="size-3.5" />
          </Button>
          <Button aria-label="Show connected items"
            variant="ghost"
            size="icon-sm"
            onClick={() => onExpandNode?.(detail.key)}
          >
            <Expand className="size-3.5" />
          </Button>
        </div>
      </div>

      <ScrollArea className="flex-1 min-w-0 overflow-hidden">
        <NodePhoneConversations caseId={caseId} entityKey={detail.key} />
        <MergeLineage caseId={caseId} entityKey={detail.key} />
        {managedIdentity && (
          <section className="m-3 rounded border p-3 text-sm space-y-2">
            <p>
              {String(
                properties.financial_identity_summary ||
                  "Reviewed financial identity. Its relationships are shared with Financial."
              )}
            </p>
            <p>
              Holder, control, signatory and analysis links have different
              meanings. Review their sources and effective dates before
              interpreting common ownership.
            </p>
            <AccountOwnershipReview
              caseId={caseId}
              accountIds={
                typeof properties.ledger_account_id === "string"
                  ? [properties.ledger_account_id]
                  : []
              }
              partyId={
                typeof properties.financial_party_id === "string"
                  ? properties.financial_party_id
                  : undefined
              }
              label="Review saved identity and account relationships"
            />
          </section>
        )}
        {/* Summary */}
        {detail.summary && (
          <>
            <div className="px-4 py-3">
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                  Summary
                </h4>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  className="size-6"
                  disabled={managedIdentity}
                  title={
                    managedIdentity
                      ? "Review account identity in Financial using the control below"
                      : "Edit entity"
                  }
                  onClick={() => onEditNode?.(detail.key)}
                >
                  <Pencil className="size-3" />
                </Button>
              </div>
              <div
                className="min-w-0 overflow-hidden"
                style={{ overflowWrap: "anywhere" }}
              >
                <MarkdownSummary
                  content={summaryCitations.content}
                  sourceNumbers={summaryCitations.numbers}
                />
              </div>
            </div>
            <Separator />
          </>
        )}

        {/* Notes */}
        {detail.notes && (
          <>
            <div className="px-4 py-3">
              <h4 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                Notes
              </h4>
              <p className="text-xs leading-relaxed text-muted-foreground whitespace-pre-wrap break-words">
                {detail.notes}
              </p>
            </div>
            <Separator />
          </>
        )}

        {(facts.length > 0 || insights.length > 0) && (
          <p className="px-4 pt-3 text-[11px] text-muted-foreground" data-testid="ai-items-summary">
            {aiItemsLine(aiSummary)}
          </p>
        )}

        {/* Source-grounded facts (AI-extracted from the evidence; a person can pin them) */}
        {facts.length > 0 && (
          <>
            <div className="px-4 py-3">
              <button
                className="mb-2 flex w-full items-center gap-1 text-xs font-semibold uppercase tracking-wider text-muted-foreground"
                onClick={() => setFactsExpanded(!factsExpanded)}
              >
                {factsExpanded ? (
                  <ChevronDown className="size-3" />
                ) : (
                  <ChevronRight className="size-3" />
                )}
                Source-grounded facts
                <span className="ml-1 normal-case tracking-normal font-normal">· AI-extracted</span>
                <Badge variant="slate" className="ml-auto text-[10px]">
                  {facts.length}
                </Badge>
              </button>
              {factsExpanded && (
                <div className="space-y-2">
                  {visibleFacts.map((fact, i) => (
                    <div
                      key={i}
                      className="flex items-start gap-2 rounded-md border border-border/50 p-2"
                    >
                      <Button aria-label={fact.pinned ? "Unpin this fact" : "Pin this fact"}
                        variant="ghost"
                        size="icon-sm"
                        className="mt-0.5 shrink-0"
                        onClick={() =>
                          pinFactMutation.mutate({
                            factIndex: i,
                            pinned: !fact.pinned,
                          })
                        }
                      >
                        <Star
                          className={`size-3 ${fact.pinned ? "fill-amber-500 text-amber-500" : "text-muted-foreground"}`}
                        />
                      </Button>
                      <div className="min-w-0 flex-1">
                        <p className="text-xs break-words">{fact.text}</p>
                        {fact.source_doc && (
                          // a fact names its file by name: a name several files share opens a choice, never a guess
                          <CitationLink
                            citation={parseCitation(docHrefByName(fact.source_doc, fact.page))!}
                            className="mt-0.5 text-[10px] text-muted-foreground hover:text-foreground hover:underline transition-colors text-left"
                          >
                            Source: {fact.source_doc}
                            {fact.page != null && ` p.${fact.page}`}
                          </CitationLink>
                        )}
                      </div>
                    </div>
                  ))}
                  {facts.length > 5 && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-xs"
                      onClick={() => setShowAllFacts(!showAllFacts)}
                    >
                      {showAllFacts
                        ? "Show less"
                        : `Show ${facts.length - 5} more`}
                    </Button>
                  )}
                </div>
              )}
            </div>
            <Separator />
          </>
        )}

        {/* AI Insights */}
        {insights.length > 0 && (
          <>
            <div className="px-4 py-3">
              <button
                className="mb-2 flex w-full items-center gap-1 text-xs font-semibold uppercase tracking-wider text-muted-foreground"
                onClick={() => setInsightsExpanded(!insightsExpanded)}
              >
                {insightsExpanded ? (
                  <ChevronDown className="size-3" />
                ) : (
                  <ChevronRight className="size-3" />
                )}
                AI Insights
                <Badge variant="slate" className="ml-auto text-[10px]">
                  {insights.length}
                </Badge>
              </button>
              {insightsExpanded && (
                <div className="space-y-2">
                  {visibleInsights.map(({ insight, index: i }) => (
                    <div
                      key={i}
                      className={`rounded-md border p-2 ${
                        insight.rejected
                          ? "border-red-800/30 bg-red-900/10 opacity-50"
                          : insight.verified
                            ? "border-green-800/30 bg-green-900/10"
                            : "border-border/50"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2 min-w-0">
                        <p className="text-xs flex-1 break-words">
                          {insight.text}
                        </p>
                        {insight.confidence != null && (
                          <Badge
                            variant="slate"
                            className="shrink-0 text-[10px]"
                          >
                            {Math.round(insight.confidence * 100)}%
                          </Badge>
                        )}
                      </div>
                      {!insight.verified && !insight.rejected && (
                        <div className="mt-1.5 flex gap-1">
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-5 text-[10px] text-green-600 dark:text-green-400"
                            onClick={() =>
                              verifyInsightMutation.mutate({ insightIndex: i })
                            }
                          >
                            <CheckCircle2 className="size-3" />
                            Verify
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            className="h-5 text-[10px] text-red-600 dark:text-red-400"
                            onClick={() =>
                              rejectInsightMutation.mutate({ insightIndex: i })
                            }
                          >
                            <XCircle className="size-3" />
                            Reject
                          </Button>
                        </div>
                      )}
                      {insight.verified && insight.verified_by && (
                        <p className="mt-1 text-[10px] text-green-600 dark:text-green-400">
                          Verified by {insight.verified_by}
                        </p>
                      )}
                    </div>
                  ))}
                  {reviewableInsights.length > 5 && (
                    <Button variant="ghost" size="sm" className="text-xs" onClick={() => setShowAllInsights(!showAllInsights)}>
                      {showAllInsights ? "Show fewer" : `Show ${reviewableInsights.length - 5} more`}
                    </Button>
                  )}
                  {orderedInsights.rejected.length > 0 && (
                    <Button variant="ghost" size="sm" className="text-xs" onClick={() => setShowRejectedInsights(!showRejectedInsights)}>
                      {showRejectedInsights ? "Hide rejected" : `Show ${orderedInsights.rejected.length} rejected`}
                    </Button>
                  )}
                </div>
              )}
            </div>
            <Separator />
          </>
        )}

        {/* Connections */}
        <div className="px-4 py-3">
          <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            Connections
          </h4>
          <ConnectionsList
            connections={connections}
            onNodeClick={(key) => selectNodes([key])}
            caseId={caseId}
            entity={{ key: detail.key, label: detail.label }}
          />
        </div>

        <Separator />

        {/* Linked notebook notes */}
        <div className="px-4 py-3">
          <NotebookLinkedNotes
            caseId={caseId}
            targetType="entity"
            targetId={detail.key}
            targetLabel={detail.label}
          />
        </div>

        <Separator />

        {/* Properties */}
        <div className="px-4 py-3">
          <div className="mb-2 flex items-center justify-between gap-2">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Properties
            </h4>
            <Button
              variant="ghost"
              size="icon-sm"
              className="size-6"
              disabled={managedIdentity}
              title={
                managedIdentity
                  ? "Review account identity in Financial using the control below"
                  : "Edit entity"
              }
              onClick={() => onEditNode?.(detail.key)}
            >
              <Pencil className="size-3" />
            </Button>
          </div>
          <NodePropertiesTable properties={properties} />
        </div>

        {summaryCitations.sources.length > 0 && (
          <>
            <Separator />
            <SummarySources sources={summaryCitations.sources} />
          </>
        )}
      </ScrollArea>
    </div>
    </CitationProvider>
  )
}
