import { announce } from "@/features/guidance/announce"
import { LearnMore } from "@/components/ui/learn-more"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { AddToTheory } from "@/features/theory/AddToTheory"
import type { MutableRefObject, ReactNode } from "react"
import { useNavigate, useParams, useSearchParams } from "react-router-dom"
import ForceGraph2D, {
  type ForceGraphMethods,
  type LinkObject,
  type NodeObject,
} from "react-force-graph-2d"
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts"
import {
  Bot,
  ChartColumn,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  Crosshair,
  Database,
  Download,
  FileSearch,
  FileText,
  Info,
  ListChecks,
  Loader2,
  Map as MapIcon,
  Network,
  NotebookPen,
  PanelRight,
  PanelRightClose,
  PanelRightOpen,
  Plus,
  Search,
  Send,
  Settings2,
  Sparkles,
  Star,
  Table2,
  Wrench,
  X,
  RotateCcw,
} from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { AgentCitationProvider, AgentMarkdown, CitationCheckLine } from "./AgentCitations"
import { AgentArtifactNotes } from "./AgentArtifactNotes"
import { ArtifactDataTable } from "./ArtifactDataTable"
import { ExtendedArtifact } from "./ExtendedArtifact"
import { ArtifactReportDocument } from "./ArtifactReportDocument"
import { AgentBriefAttachment, type AgentBrief } from "./AgentBriefAttachment"
import { ArtifactRevisionControls } from "./ArtifactRevisionControls"
import { artifactIdentity, artifactRevision, latestArtifactVersion } from "../artifact-data"
import { AcceptAnswerIntoAssessment } from "./AcceptAnswerIntoAssessment"
import { AnswerRating } from "./AnswerRating"
import { AgentRunRecordPanel } from "./AgentRunRecordPanel"
import { AgentWorkflowPicker } from "./AgentWorkflowPicker"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { Switch } from "@/components/ui/switch"
import { AllCasesSwitch } from "./AllCasesSwitch"
import { DeepSwitch } from "./DeepSwitch"
import { DEEP_COST_NOTE, looksBroad } from "../deep-investigation"
import { firstShownDetails, useFollowNewestStep } from "../investigation-trail-follow"
import { AgentCapabilitiesHelp } from "./AgentCapabilitiesHelp"
import { downloadProtectedFile } from "@/lib/protected-file"
import { getCanvasColors, getNodeColor } from "@/lib/theme"
import { useTheme } from "@/lib/theme-context"
import { useGraphStore } from "@/stores/graph.store"
import { useUIStore } from "@/stores/ui.store"
import { EditNodeDialog } from "@/features/graph/components/EditNodeDialog"
import { NodeDetailSheet } from "@/features/graph/components/NodeDetailSheet"
import { useMediaQuery } from "@/hooks/use-media-query"
import { NotebookPanel } from "@/features/notebook/components/NotebookPanel"
import { useCaseLayer } from "@/features/significant/stores/case-layer.store"
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from "@/components/ui/resizable"
import { cn } from "@/lib/cn"
import { agentAPI } from "../api"
import { localStartMs, useAgentRunStore } from "../stores/agent-run.store"
import { AgentRunProgress, AgentUnansweredNote } from "./AgentRunProgress"
import { ToolSteeringCard } from "./ToolSteeringCard"
import { trailNewestFirst, type InvestigationTrailStep } from "../agent-trail"
import { AgentModelPicker } from "./AgentModelPicker"
import { modelParams, useAgentModelChoices } from "../agent-model-choice"
import { unansweredQuestion, useFollowServerRun } from "../agent-run-progress"
import { ActiveAIModel } from "@/features/settings/components/ActiveAIModel"
import { MandateUsageBanner } from "@/features/workspace/components/MandateUsageBanner"
import { useCaseContext } from "@/features/workspace/hooks/use-workspace"
import { workspaceAPI } from "@/features/workspace/api"
import type { AgentArtifactExportFormat } from "../api"
import type {
  AgentArtifact,
  AgentActivityItem,
  AgentClarification,
  AgentClientMessage,
  AgentStoredMessage,
  AgentThreadSummary,
  AgentToolTraceItem,
  AgentMandateUsage,
  AgentRunSteering,
  AgentSteeringEntry,
} from "../types"
import { Tooltip as UiTooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"

type Dict = Record<string, unknown>

const INVESTIGATION_TRAIL_SETTING_KEY = "owl.agent.showInvestigationTrail"

interface AgentFGNode {
  id: string
  key: string
  label: string
  type: string
  summary?: string
  _degree?: number
}

interface AgentFGLink {
  source: string
  target: string
  type: string
  properties?: Dict
}

type AgentForceNode = NodeObject<AgentFGNode>
type AgentForceLink = LinkObject<AgentFGNode, AgentFGLink>

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value))
}

function getArtifactGraphLayout(nodeCount: number, linkCount: number, width: number, height: number) {
  const density = linkCount / Math.max(nodeCount, 1)
  const shorterSide = Math.max(320, Math.min(width || 520, height || 420))
  const roomBoost = shorterSide > 720 ? 28 : shorterSide > 520 ? 14 : 0

  return {
    linkDistance: clamp(138 + Math.sqrt(Math.max(nodeCount, 1)) * 15 + density * 18 + roomBoost, 150, 310),
    chargeStrength: -clamp(380 + nodeCount * 8 + density * 70, 440, 1250),
    centerStrength: nodeCount > 35 ? 0.035 : 0.045,
    alphaDecay: nodeCount > 35 ? 0.018 : 0.022,
    velocityDecay: nodeCount > 35 ? 0.44 : 0.38,
    cooldownTime: nodeCount > 35 ? 4200 : 3400,
    warmupTicks: nodeCount > 35 ? 90 : 60,
    zoomPadding: clamp(shorterSide * 0.13, 76, 132),
  }
}

function getArtifactNodeRadius(node: AgentForceNode, nodeCount: number) {
  const degree = node._degree ?? 0
  const denseScale = nodeCount > 30 ? 0.76 : nodeCount > 18 ? 0.86 : 1
  return (4.4 + Math.min(Math.log1p(degree) * 2.3, 6.2)) * denseScale
}

const artifactIcons = {
  graph: Network,
  table: Table2,
  map: MapIcon,
  report: FileText,
  chart: ChartColumn,
  workbook: Table2, presentation: FileText, interactive: PanelRight,
  timeline: ListChecks, matrix: Table2, diagram: Network,
} as const

const CHART_COLORS = [
  "#B41624",
  "#5571C8",
  "#2C8197",
  "#C25778",
  "#8060A9",
  "#6F8B45",
  "#C4653F",
  "#B37A2E",
]

function asArray<T = Dict>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : []
}

function asRecord(value: unknown): Dict {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Dict)
    : {}
}

function valueText(value: unknown): string {
  if (value === null || value === undefined) return ""
  if (typeof value === "object") return JSON.stringify(value)
  return String(value)
}

function numericValue(value: unknown): number | null {
  if (typeof value === "boolean" || value === null || value === undefined) return null
  if (typeof value === "number") return Number.isFinite(value) ? value : null
  if (typeof value === "string") {
    const parsed = Number(value.replace(/,/g, "").trim())
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

function stringOrNull(value: unknown): string | null {
  if (typeof value !== "string") return null
  const trimmed = value.trim()
  return trimmed ? trimmed : null
}

function normalizeActivity(value: unknown, fallbackId: string): AgentActivityItem | null {
  const record = asRecord(value)
  const title = stringOrNull(record.title)
  if (!title) return null
  return {
    id: stringOrNull(record.id) ?? fallbackId,
    tool_name: stringOrNull(record.tool_name),
    phase: stringOrNull(record.phase) ?? undefined,
    status: stringOrNull(record.status) ?? undefined,
    title,
    detail: stringOrNull(record.detail),
    result_detail: stringOrNull(record.result_detail),
    duration_ms: numericValue(record.duration_ms),
  }
}

function normalizeStoredToolTrace(items: Array<Record<string, unknown>>): AgentToolTraceItem[] {
  return items
    .map((item, index) => {
      const id = stringOrNull(item.id) ?? `stored_tool_${index}`
      const status: AgentToolTraceItem["status"] = item.status === "success" ? "success" : "error"
      return {
        id,
        name: stringOrNull(item.name) ?? "unknown",
        arguments: asRecord(item.arguments),
        status,
        duration_ms: numericValue(item.duration_ms) ?? 0,
        summary: stringOrNull(item.summary),
        result_id: stringOrNull(item.result_id),
        error: stringOrNull(item.error),
        activity: normalizeActivity(item.activity, id),
      }
    })
    .filter((item) => item.name !== "unknown" || item.summary || item.activity)
}

function loadInvestigationTrailSetting() {
  try {
    return localStorage.getItem(INVESTIGATION_TRAIL_SETTING_KEY) !== "false"
  } catch {
    return true
  }
}

function saveInvestigationTrailSetting(value: boolean) {
  try {
    localStorage.setItem(INVESTIGATION_TRAIL_SETTING_KEY, value ? "true" : "false")
  } catch {
    // Ignore storage failures in private browsing or restricted environments.
  }
}

function entityKeyFromRecord(value: Dict): string | null {
  for (const key of ["key", "entity_key", "node_key", "target_key", "source_key"]) {
    const candidate = value[key]
    if (typeof candidate === "string" && candidate.trim()) return candidate
  }
  return null
}

function storedToClientMessage(message: AgentStoredMessage): AgentClientMessage | null {
  if (message.role !== "user" && message.role !== "assistant") return null
  return {
    id: message.id,
    role: message.role,
    content: message.content,
    clarification: message.clarification ?? null,
    toolTraceSummary: normalizeStoredToolTrace(message.tool_trace_summary),
    citationCheck: message.citation_check ?? null,
    createdAt: message.created_at,
    runId: message.run_id ?? null,
    writtenBy: message.written_by ?? null,
  }
}

function formatTime(value?: string) {
  if (!value) return ""
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ""
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
}

function formatToolName(name: string) {
  return name.replace(/_/g, " ")
}

function formatDuration(ms?: number | null) {
  if (!ms || ms <= 0) return null
  if (ms < 1000) return `${ms}ms`
  return `${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)}s`
}

function quoteDetail(value: unknown, maxChars = 90) {
  const text = valueText(value).trim()
  if (!text) return null
  const trimmed = text.length > maxChars ? `${text.slice(0, maxChars - 3)}...` : text
  return `"${trimmed}"`
}

function describeToolActivity(item: AgentToolTraceItem): AgentActivityItem {
  const args = item.arguments ?? {}
  const titleArg = quoteDetail(args.title)
  const query = quoteDetail(args.query)
  const entityKey = quoteDetail(args.entity_key)
  let title = "Used agent tool"
  let detail = "Gathering case context before answering."

  switch (item.name) {
    case "get_case_overview":
      title = "Checked the case overview"
      detail = "I need the case size and available entity types before narrowing the search."
      break
    case "search_graph_entities":
      title = query ? `Searched the graph for ${query}` : "Searched the graph"
      detail = "Finding matching entities before expanding their relationships."
      break
    case "inspect_graph_schema":
      title = "Inspected available graph fields"
      detail = "I need to inspect available fields before writing Cypher."
      break
    case "get_entity_details":
      title = entityKey ? `Loaded entity details for ${entityKey}` : "Loaded entity details"
      detail = "Checking the entity's verified fields and direct context."
      break
    case "get_entity_neighborhood":
      title = entityKey ? `Loaded graph neighborhood for ${entityKey}` : "Loaded a graph neighborhood"
      detail = "Expanding nearby nodes and relationships to see the local context."
      break
    case "find_paths_between_entities":
      title = "Looked for relationship paths"
      detail = "Checking how selected entities connect inside the case graph."
      break
    case "search_documents":
      title = query ? `Searched documents for ${query}` : "Searched documents"
      detail = "Looking for source text and citations that support the answer."
      break
    case "run_readonly_cypher":
      title = "Queried graph data"
      detail = "Running a safe read-only Cypher query scoped to this case."
      break
    case "get_timeline_events":
      title = "Loaded chronological case events"
      detail = "Gathering dated events so the answer can be ordered in time."
      break
    case "get_financial_records":
      title = "Loaded financial relationship context"
      detail = "Checking graph-linked financial evidence, separate from the complete imported payment ledger."
      break
    case "get_financial_transactions":
      title = args.mode === "intelligence" ? "Loaded financial relationship context" : "Read imported payments"
      detail = args.mode === "intelligence"
        ? "Checking graph-linked financial evidence, separately from the imported payment ledger."
        : "Checking saved payment rows and their sources within the selected financial scope."
      break
    case "analyze_financial_transactions":
      title = "Analysed imported payments"
      detail = "Calculating across all matching payments, keeping currencies and bank/card accounts separate."
      break
    case "get_financial_coverage":
      title = "Checked financial coverage"
      detail = "Checking which saved accounts, periods and payments are represented, and what remains outside this analysis."
      break
    case "get_map_locations":
      title = "Loaded map locations"
      detail = "Checking geocoded entities that can support a map view."
      break
    case "build_graph_artifact":
      title = titleArg ? `Built graph view ${titleArg}` : "Built a graph view"
      detail = "Assembling the selected nodes and relationships into a focused graph artifact."
      break
    case "build_table_artifact":
      title = titleArg ? `Built table ${titleArg}` : "Built a table from graph data"
      detail = "Turning Cypher results into a table artifact."
      break
    case "build_table_artifact_from_rows":
      title = titleArg ? `Built table ${titleArg}` : "Built a table from analyzed findings"
      detail = "Structuring the findings into rows the workspace can export."
      break
    case "build_chart_artifact": {
      const chartType = valueText(args.chart_type || "chart").replace(/_/g, " ")
      title = titleArg ? `Built ${chartType} chart ${titleArg}` : `Built a ${chartType} chart`
      detail = "Turning the numeric summary into a chart artifact."
      break
    }
    case "build_report_artifact":
      title = titleArg ? `Built report ${titleArg}` : "Built a report artifact"
      detail = "Composing the selected findings and embedded views into a report."
      break
    case "build_map_artifact":
      title = titleArg ? `Built map ${titleArg}` : "Built a map view"
      detail = "Assembling the relevant locations into a focused map artifact."
      break
    case "request_clarification":
      title = "Asked for clarification"
      detail = stringOrNull(args.question) ?? "Waiting for the user to choose a scope before continuing."
      break
    default:
      title = formatToolName(item.name)
      break
  }

  return {
    id: item.id,
    tool_name: item.name,
    phase: "result",
    status: item.status,
    title,
    detail,
    result_detail: item.error || item.summary || null,
    duration_ms: item.duration_ms,
  }
}

function stepFromActivity(activity: AgentActivityItem): InvestigationTrailStep {
  const status =
    activity.status === "error" ? "error" : activity.status === "running" ? "running" : "success"
  return {
    id: activity.id,
    toolName: activity.tool_name,
    title: activity.title,
    detail: activity.detail,
    result: activity.result_detail,
    status,
    durationMs: activity.duration_ms,
  }
}

function stepFromTraceItem(item: AgentToolTraceItem): InvestigationTrailStep {
  const activity = item.activity ?? describeToolActivity(item)
  const status = item.status === "error" ? "error" : "success"
  return {
    id: item.id,
    toolName: item.name,
    title: activity.title,
    detail: activity.detail,
    result: item.error || activity.result_detail || item.summary || null,
    status,
    durationMs: item.duration_ms,
  }
}

function upsertActivity(items: AgentActivityItem[], next: AgentActivityItem) {
  const index = items.findIndex((item) => item.id === next.id)
  if (index === -1) return [...items, next]
  const copy = [...items]
  copy[index] = { ...copy[index], ...next }
  return copy
}

function artifactFilename(artifact: AgentArtifact, format: AgentArtifactExportFormat) {
  const slug = artifact.title
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, "-")
    .replace(/-{2,}/g, "-")
    .replace(/^[-._]+|[-._]+$/g, "")
    .slice(0, 80)
  return `${slug || "agent-artifact"}-${artifact.type}.${format}`
}

function firstEntityKeyFromArtifact(artifact: AgentArtifact): string | null {
  if (artifact.type === "graph") {
    return entityKeyFromRecord(asArray<Dict>(artifact.data.nodes)[0] ?? {})
  }
  if (artifact.type === "map") {
    return entityKeyFromRecord(asArray<Dict>(artifact.data.locations)[0] ?? {})
  }
  if (artifact.type === "table") {
    return entityKeyFromRecord(asArray<Dict>(artifact.data.rows)[0] ?? {})
  }
  if (artifact.type === "chart") {
    return entityKeyFromRecord(asArray<Dict>(artifact.data.rows)[0] ?? {})
  }
  if (artifact.type === "report") {
    for (const section of asArray<Dict>(artifact.data.sections)) {
      for (const embed of asArray<Dict>(section.embeds)) {
        const data = asRecord(embed.data)
        const key =
          entityKeyFromRecord(asArray<Dict>(data.nodes)[0] ?? {}) ||
          entityKeyFromRecord(asArray<Dict>(data.rows)[0] ?? {})
        if (key) return key
      }
    }
  }
  return null
}

function reportEmbeddedArtifact(embed: Dict, artifacts: AgentArtifact[]): AgentArtifact | null {
  if (embed.available === false) return null
  const type = valueText(embed.type)
  const data = asRecord(embed.data)
  // The saved embed is pinned to its report revision; a newer library item must not replace it.
  if (type in artifactIcons && Object.keys(data).length > 0) return {
    id: valueText(embed.artifact_id || embed.id || "embedded-report-artifact"),
    type: type as AgentArtifact["type"], title: valueText(embed.title || "Embedded artifact"),
    data, metadata: asRecord(embed.metadata),
  }
  return artifacts.find((artifact) => artifact.id === valueText(embed.artifact_id)) ?? null
}

function chartSeries(artifact: AgentArtifact) {
  const yKeys = asArray<unknown>(artifact.data.y_keys).map(valueText).filter(Boolean)
  const explicit = asArray<Dict>(artifact.data.series)
  const byKey = new Map(explicit.map((item) => [valueText(item.key), item]))
  return yKeys.map((key, index) => {
    const item = byKey.get(key) ?? {}
    return {
      key,
      label: valueText(item.label || key.replace(/_/g, " ")),
      color: valueText(item.color) || CHART_COLORS[index % CHART_COLORS.length],
      stack: valueText(item.stack),
    }
  })
}

export function AgentPage() {
  const { id: caseId } = useParams()
  const caseLayer = useCaseLayer(caseId)
  const [threads, setThreads] = useState<AgentThreadSummary[]>([])
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null)
  const [messages, setMessages] = useState<AgentClientMessage[]>([])
  // The model for the next message (AG-08): null is the Settings default.
  const modelChoices = useAgentModelChoices()
  const [modelKey, setModelKey] = useState<string | null>(null)
  const [artifacts, setArtifacts] = useState<AgentArtifact[]>([])
  const [toolTrace, setToolTrace] = useState<AgentToolTraceItem[]>([])
  const [activityTrail, setActivityTrail] = useState<AgentActivityItem[]>([])
  // The run's tool switches and notes (ToolSteeringCard): as the stream last said, and as the card last read.
  const [streamSteering, setStreamSteering] = useState<Pick<AgentRunSteering, "applied" | "off"> | null>(null)
  const [steeringView, setSteeringView] = useState<AgentRunSteering | null>(null)
  const [showWorkflows, setShowWorkflows] = useState(false)
  // The guided workflow this thread was started with: its follow-ups (a clarification answer, "continue" after the
  // tool budget) keep the plan. Cleared only by a new thread or by picking another thread (the reload after a run
  // finishes keeps it).
  const [threadWorkflowId, setThreadWorkflowId] = useState<string | null>(null)
  const [input, setInput] = useState("")
  const [brief, setBrief] = useState<AgentBrief | null>(null)
  const [briefLoading, setBriefLoading] = useState(false)
  const [mandateOverride, setMandateOverride] = useState("")
  // All-cases mode (Neil 2026-11-01: an option, never the default): off for every new or reopened conversation.
  const [allCases, setAllCases] = useState(false)
  const [deep, setDeep] = useState(false)
  useEffect(() => setAllCases(false), [caseId])
  const activeThreadIdRef = useRef<string | null>(null)
  const threadLoadSequence = useRef(0)
  const initialRunRecovery = useRef(false)
  useEffect(() => {
    activeThreadIdRef.current = activeThreadId
  }, [activeThreadId])
  const [mandateUsage, setMandateUsage] = useState<AgentMandateUsage | null>(null)
  const [pendingClarification, setPendingClarification] = useState<AgentClarification | null>(null)
  const [revisionNeeded, setRevisionNeeded] = useState(false)
  const [showInvestigationTrail, setShowInvestigationTrail] = useState(loadInvestigationTrailSetting)
  const [selectedArtifactId, setSelectedArtifactId] = useState<string | null>(null)
  const [detailsPanelOpen, setDetailsPanelOpen] = useState(false)
  const [detailsPanelTab, setDetailsPanelTab] = useState<"details" | "notebook">("details")
  // Below 768 px the chat and the artifacts take turns at full width (lx-deepinvest 17 Nov: side by side at 390 px
  // they were squeezed and their buttons clipped).
  const narrowViewport = useMediaQuery("(max-width: 767px)")
  const [narrowPane, setNarrowPane] = useState<"chat" | "artifacts">("chat")
  const selectNodes = useGraphStore((s) => s.selectNodes)
  const selectedNodeKeys = useGraphStore((s) => s.selectedNodeKeys)
  const sharedPanelTab = useUIStore((s) => s.graphPanelTab)
  const sharedPanelCollapsed = useUIStore((s) => s.graphPanelCollapsed)
  const sharedRun = useAgentRunStore((state) =>
    caseId ? state.runsByCase[caseId] : undefined
  )
  const isLoading = sharedRun?.isLoading ?? false
  const viewingRunningThread = !sharedRun?.threadId || sharedRun.threadId === activeThreadId
  const activeRunId = sharedRun?.runId ?? null
  useFollowServerRun(caseId)
  const caseContext = useCaseContext(caseId ?? "")

  const selectedArtifact = useMemo(
    () => artifacts.find((artifact) => artifact.id === selectedArtifactId) ?? latestArtifactVersion(artifacts),
    [artifacts, selectedArtifactId]
  )

  useEffect(() => {
    if (!sharedPanelCollapsed && sharedPanelTab === "notebook") {
      setDetailsPanelTab("notebook")
      setDetailsPanelOpen(true)
    }
  }, [sharedPanelCollapsed, sharedPanelTab])

  const visibleToolTrace = useMemo(
    () => toolTrace.filter((tool) => tool.name !== "request_clarification"),
    [toolTrace]
  )
  const inlineClarificationRunIds = useMemo(() => {
    const ids = new Set<string>()
    messages.forEach((message) => {
      if (message.clarification?.pending_run_id) ids.add(message.clarification.pending_run_id)
    })
    return ids
  }, [messages])
  const activeClarificationMessageId = useMemo(() => {
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      const message = messages[index]
      if (message.role === "user") return null
      if (message.clarification) return message.id
    }
    return null
  }, [messages])
  const composerClarification =
    pendingClarification && !inlineClarificationRunIds.has(pendingClarification.pending_run_id)
      ? pendingClarification
      : null

  const handleEntitySelect = useCallback(
    (key: string) => {
      selectNodes([key])
      setDetailsPanelOpen(true)
    },
    [selectNodes]
  )

  const handleArtifactSelect = useCallback(
    (artifact: AgentArtifact) => {
      setSelectedArtifactId(artifact.id)
      const key = firstEntityKeyFromArtifact(artifact)
      if (key) handleEntitySelect(key)
    },
    [handleEntitySelect]
  )

  useEffect(() => {
    if (selectedNodeKeys.size > 0) setDetailsPanelOpen(true)
  }, [selectedNodeKeys])

  useEffect(() => {
    saveInvestigationTrailSetting(showInvestigationTrail)
  }, [showInvestigationTrail])

  const loadThreads = useCallback(async () => {
    if (!caseId) return
    try {
      const nextThreads = await agentAPI.listThreads(caseId)
      setThreads(nextThreads)
    } catch {
      toast.error("Failed to load agent threads")
    }
  }, [caseId])

  useEffect(() => {
    loadThreads()
  }, [loadThreads])


  const loadThread = useCallback(async (threadId: string) => {
    initialRunRecovery.current = true
    const sequence = ++threadLoadSequence.current
    if (activeThreadIdRef.current !== threadId) setAllCases(false)
    activeThreadIdRef.current = threadId
    try {
      if (!caseId) return
      const [thread, context, versions] = await Promise.all([
        agentAPI.getThread(threadId),
        workspaceAPI.getCaseContext(caseId),
        workspaceAPI.listMandateVersions(caseId),
      ])
      if (sequence !== threadLoadSequence.current) return
      setActiveThreadId(thread.id)
      setBrief(null)
      setBriefLoading(false)
      setMessages(thread.messages.map(storedToClientMessage).filter(Boolean) as AgentClientMessage[])
      setArtifacts(thread.artifacts)
      const latest = new Map<string, AgentArtifact>()
      for (const artifact of thread.artifacts) if (artifactRevision(artifact) >= artifactRevision(latest.get(artifactIdentity(artifact)) ?? artifact)) latest.set(artifactIdentity(artifact), artifact)
      setRevisionNeeded([...latest.values()].some((artifact) => asRecord(artifact.metadata.validation).status === "needs_revision"
        || asRecord(artifact.metadata.completion_review).status === "needs_revision"))
      setToolTrace([])
      setActivityTrail([])
      setPendingClarification(null)
      setSelectedArtifactId(latestArtifactVersion(thread.artifacts)?.id ?? null)
      const anchored = versions.find((version) => version.id === thread.mandate_version_id) ?? null
      setMandateUsage({
        version: anchored,
        active_version_id: context.active_mandate?.id ?? null,
        active_version_number: context.active_mandate?.version_number ?? null,
        is_stale: Boolean(anchored && context.active_mandate && anchored.id !== context.active_mandate.id),
        is_incomplete: !anchored,
      })
    } catch {
      toast.error("Failed to load agent thread")
    }
  }, [caseId])

  // Opened from a theory (or any link to an answer): ?thread=<id>&message=<id> opens that thread and shows that answer.
  const [searchParams] = useSearchParams()
  const linkedThread = searchParams.get("thread")
  const linkedMessage = searchParams.get("message")
  const openedLink = useRef<string | null>(null)
  useEffect(() => {
    if (!caseId || !linkedThread || openedLink.current === linkedThread) return
    openedLink.current = linkedThread
    void loadThread(linkedThread)
  }, [caseId, linkedThread, loadThread])
  const [shownMessage, setShownMessage] = useState<string | null>(null)
  useEffect(() => {
    if (!linkedMessage || shownMessage === linkedMessage || activeThreadId !== linkedThread) return
    const node = document.getElementById(`agent-message-${linkedMessage}`)
    if (!node) return
    node.scrollIntoView({ block: "center" })
    setShownMessage(linkedMessage)
  }, [activeThreadId, linkedMessage, linkedThread, messages, shownMessage])

  useEffect(() => {
    if (!sharedRun?.isLoading || !sharedRun.threadId || initialRunRecovery.current) return
    initialRunRecovery.current = true
    if (activeThreadIdRef.current === null) void loadThread(sharedRun.threadId)
  }, [loadThread, sharedRun?.isLoading, sharedRun?.threadId])

  useEffect(() => {
    if (!caseId || !sharedRun?.terminalState) return

    let cancelled = false
    const terminalState = sharedRun.terminalState
    const terminalError = sharedRun.error
    const terminalRunId = sharedRun.runId
    const terminalQuestion = sharedRun.inputMessage ?? null

    const consumeTerminalRun = async () => {
      const viewingRun = activeThreadIdRef.current === sharedRun.threadId
      if (sharedRun.runId && sharedRun.threadId && viewingRun) {
        await loadThread(sharedRun.threadId)
      }
      if (cancelled) return
      if (terminalState === "needs_revision" && activeThreadIdRef.current === sharedRun.threadId) setRevisionNeeded(true)

      if (terminalState === "failed" && activeThreadIdRef.current === sharedRun.threadId) {
        const message = terminalError || "Agent request failed"
        setMessages((current) => [
          ...current.map((item) => (item.pending ? { ...item, pending: false } : item)),
          {
            id: `error_${Date.now()}`,
            role: "assistant",
            content: `The run failed before I could write a final response.\n\n${message}`,
            createdAt: new Date().toISOString(),
            retryQuestion: terminalQuestion,
            runId: /no (?:resumable )?checkpoint/i.test(message) ? null : terminalRunId,
          },
        ])
      }

      await loadThreads()
      if (!cancelled) {
        useAgentRunStore.getState().clearRun(caseId, terminalRunId)
      }
    }

    void consumeTerminalRun()
    return () => {
      cancelled = true
    }
  }, [caseId, loadThread, loadThreads, sharedRun?.error, sharedRun?.inputMessage, sharedRun?.runId, sharedRun?.terminalState, sharedRun?.threadId])

  const startNewThread = () => {
    initialRunRecovery.current = true
    threadLoadSequence.current++
    activeThreadIdRef.current = null
    setAllCases(false)
    setActiveThreadId(null)
    setThreadWorkflowId(null)
    setMessages([])
    setArtifacts([])
    setToolTrace([])
    setActivityTrail([])
    setPendingClarification(null)
    setSelectedArtifactId(null)
    setInput("")
    setBrief(null)
    setBriefLoading(false)
    setRevisionNeeded(false)
    setMandateOverride("")
    setMandateUsage(null)
  }

  const sendMessage = async (overridePrompt?: string, workflowId?: string, resumeRunId?: string) => {
    if (briefLoading) { toast.info("Wait for the brief preview to finish before sending."); return }
    const basePrompt = (overridePrompt ?? input).trim()
    const prompt = brief && overridePrompt == null ? `${basePrompt}\n\nAttached brief: ${brief.name}\n${brief.text}` : basePrompt
    if (prompt.length > 250_000) { toast.error("The combined message and brief exceed 250,000 characters. Shorten the message or attach a smaller brief."); return }
    if (!prompt || !caseId || isLoading) return
    initialRunRecovery.current = true
    setRevisionNeeded(false)
    // The Significant layer reads no phones or ledger, so no workflow plan is sent there.
    const runWorkflowId = caseLayer === "significant" ? undefined : (workflowId ?? threadWorkflowId ?? undefined)
    if (workflowId) setThreadWorkflowId(workflowId)

    const optimisticId = `local_${Date.now()}`
    const requestMandateOverride = mandateOverride.trim()
    setInput("")
    if (overridePrompt == null) setBrief(null)
    if (requestMandateOverride) setMandateOverride("")
    setPendingClarification(null)
    useAgentRunStore.getState().startRun(caseId, activeThreadId, prompt)
    if (resumeRunId) useAgentRunStore.getState().updateRun(caseId, { runId: resumeRunId, statusText: "Resuming saved work" })
    setToolTrace([])
    setActivityTrail([])
    setStreamSteering(null)
    setSteeringView(null)
    if (!resumeRunId) setMessages((current) => [
      ...current,
      { id: optimisticId, role: "user", content: prompt, pending: true },
    ])

    let streamedRunId: string | null = null
    let streamThreadId = activeThreadIdRef.current
    let ended = false
    try {
      await agentAPI.streamMessage(
        {
          caseId,
          message: prompt,
          resumeRunId,
          threadId: activeThreadId,
          caseLayer,
          mandateOverride: requestMandateOverride ? { perspective: requestMandateOverride } : undefined,
          workflowId: runWorkflowId,
          allCases: allCases && caseLayer !== "significant",
          deep: deep && !(allCases && caseLayer !== "significant"),
          ...modelParams(modelChoices.find((choice) => choice.key === modelKey)),
        },
        (event) => {
          const viewingRun = activeThreadIdRef.current === streamThreadId
          if (event.type === "run_started") {
            streamedRunId = event.run_id
            streamThreadId = event.thread_id
            if (viewingRun) { activeThreadIdRef.current = event.thread_id; setActiveThreadId(event.thread_id) }
            useAgentRunStore.getState().updateRun(caseId, {
              threadId: event.thread_id,
              runId: event.run_id,
              ...(event.started_at ? { startedAt: localStartMs(event.started_at, event.server_time) } : {}),
              ...(event.progress ? { progress: event.progress } : {}),
            })
            useAgentRunStore.getState().updateRun(caseId, {
              statusText: "Investigating the case",
            })
            if (viewingRun) setMessages((current) =>
              current.map((message) =>
                message.id === optimisticId
                  ? {
                      ...message,
                      id: event.user_message_id ?? optimisticId,
                      pending: false,
                    }
                  : message
              )
            )
          }

          if (event.type === "status") {
            useAgentRunStore.getState().updateRun(caseId, { statusText: event.message })
          }

          if (event.type === "progress") {
            useAgentRunStore.getState().updateRun(caseId, { progress: event.progress, stale: false })
          }

          if (event.type === "steering" && viewingRun) {
            setStreamSteering({ applied: event.applied, off: event.off })
          }

          if (event.type === "activity") {
            if (viewingRun) setActivityTrail((current) => upsertActivity(current, event.activity))
            if (event.activity.phase === "plan") {
              useAgentRunStore.getState().updateRun(caseId, {
                statusText: event.activity.title,
              })
            } else if (event.activity.result_detail || event.activity.detail) {
              useAgentRunStore.getState().updateRun(caseId, {
                statusText:
                  event.activity.result_detail || event.activity.detail || event.activity.title,
              })
            }
          }

          if (event.type === "tool_plan") {
            const names = event.tools
              .map((tool) =>
                describeToolActivity({
                  id: tool.id || `planned_${tool.name || "tool"}`,
                  name: tool.name || "tool",
                  arguments: tool.arguments || {},
                  status: "success",
                  duration_ms: 0,
                }).title
              )
              .join(", ")
            useAgentRunStore.getState().updateRun(caseId, {
              statusText: names || "Using tools",
            })
          }

          if (event.type === "tool_result") {
            if (viewingRun) setToolTrace((current) => [...current, event.tool])
            if (viewingRun) setActivityTrail((current) =>
              upsertActivity(current, {
                ...(event.tool.activity ?? describeToolActivity(event.tool)),
                id: event.tool.id,
                tool_name: event.tool.name,
                status: event.tool.status,
                phase: "result",
                duration_ms: event.tool.duration_ms,
                result_detail:
                  event.tool.error ||
                  event.tool.activity?.result_detail ||
                  event.tool.summary ||
                  null,
              })
            )
            useAgentRunStore.getState().updateRun(caseId, {
              statusText: event.tool.summary || describeToolActivity(event.tool).title,
            })
          }

          if (event.type === "artifact") {
            if (viewingRun) setArtifacts((current) => {
              const next = [...current.filter((artifact) => artifact.id !== event.artifact.id), event.artifact]
              setSelectedArtifactId((selected) => selected ?? event.artifact.id)
              return next
            })
            useAgentRunStore.getState().updateRun(caseId, {
              statusText: `Created ${event.artifact.type} artifact`,
            })
          }

          if (event.type === "clarification") {
            if (viewingRun) setPendingClarification(event.clarification)
            useAgentRunStore.getState().updateRun(caseId, {
              statusText: "Clarification needed",
            })
          }

          if (event.type === "answer") {
            useAgentRunStore.getState().updateRun(caseId, {
              statusText: "Writing final answer",
            })
          }

          if (event.type === "done") {
            const response = event.response
            if (viewingRun) {
            setActiveThreadId(response.thread_id)
            setMessages((current) => [
              ...current.map((message) =>
                message.id === optimisticId
                  ? { ...message, id: response.user_message_id ?? optimisticId, pending: false }
                  : message
              ),
              {
                id: response.assistant_message_id ?? response.run_id,
                role: "assistant",
                content: response.answer,
                clarification: response.clarification ?? null,
                toolTraceSummary: response.tool_trace,
                citationCheck: response.citation_check ?? null,
                createdAt: response.created_at,
                runId: response.run_id,
                writtenBy: response.model_info?.written_by ?? null,
              },
            ])
            setPendingClarification(null)
            setActivityTrail([])
            if (response.artifacts.length > 0) {
              setArtifacts((current) => [...current.filter((a) => !response.artifacts.some((next) => next.id === a.id)), ...response.artifacts])
              setSelectedArtifactId(latestArtifactVersion(response.artifacts)?.id ?? null)
            }
            setToolTrace(response.tool_trace)
            setMandateUsage(response.mandate)
            }
            ended = true
            useAgentRunStore.getState().finishRun(caseId, response.status === "needs_revision" ? "needs_revision" : "completed")
            announce(caseId, {
              kind: "agent-run-done",
              threadId: response.thread_id,
              payments: new Set(response.answer.match(/txn:\/\/[^\s)\]]+/g) ?? []).size,
              records: new Set(response.answer.match(/rec:\/\/[^\s)\]]+/g) ?? []).size,
              deep: deep && !(allCases && caseLayer !== "significant"),
            })
          }

          if (event.type === "cancelled") {
            ended = true
            useAgentRunStore.getState().finishRun(caseId, "cancelled")
          }

          if (event.type === "error") {
            ended = true
            throw new Error(event.message)
          }
        }
      )
      if (!ended && streamedRunId) {
        // The stream closed before the run said it ended (a dropped connection): the run goes on server-side.
        useAgentRunStore.getState().updateRun(caseId, { source: "poll" })
      }
    } catch (error) {
      if (!ended && streamedRunId) {
        useAgentRunStore.getState().updateRun(caseId, { source: "poll" })
        return
      }
      const message = error instanceof Error ? error.message : "Agent request failed"
      useAgentRunStore.getState().finishRun(caseId, "failed", message)
      toast.error(message, { duration: 12000 })
    }
  }

  // Started from another page: ?workflow=<id>&question=<text> sends that guided question once (the link analysis page).
  const startedFromLink = useRef(false)
  const linkedWorkflow = searchParams.get("workflow")
  const linkedQuestion = searchParams.get("question")
  useEffect(() => {
    if (startedFromLink.current || !caseId || !linkedWorkflow || !linkedQuestion || isLoading) return
    startedFromLink.current = true
    void sendMessage(linkedQuestion, linkedWorkflow)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId, linkedWorkflow, linkedQuestion])

  const adoptCurrentMandate = async () => {
    if (!activeThreadId) return
    try {
      setMandateUsage(await agentAPI.adoptCurrentMandate(activeThreadId))
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not adopt the current objective")
    }
  }

  // Continue from the same durable checkpoint when the original run is known.
  const [retryQuestion, setRetryQuestion] = useState<string | null>(null)
  const [resumeId, setResumeId] = useState<string | undefined>()
  const dismissStoppedRun = () => {
    if (caseId) useAgentRunStore.getState().clearRun(caseId)
  }
  const retryStoppedRun = () => {
    if (!caseId || !sharedRun?.inputMessage) return
    const question = sharedRun.inputMessage
    setResumeId(sharedRun.runId || undefined)
    if (sharedRun.threadId) setActiveThreadId(sharedRun.threadId)
    useAgentRunStore.getState().clearRun(caseId)
    setRetryQuestion(question)
  }
  // The last question in the thread has no answer and nothing runs for it (stopped, or ended without one).
  const unanswered = unansweredQuestion(messages)
  useEffect(() => {
    if (!retryQuestion || isLoading) return
    setRetryQuestion(null)
    void sendMessage(retryQuestion, undefined, resumeId)
    setResumeId(undefined)
    // sendMessage is re-created each render; the question is what triggers the retry.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [retryQuestion, isLoading])

  const cancelActiveRun = async () => {
    if (!activeRunId) return
    try {
      await agentAPI.cancelRun(activeRunId)
      if (caseId) {
        useAgentRunStore.getState().updateRun(caseId, {
          statusText: "Cancellation requested",
        })
      }
    } catch {
      toast.error("Failed to cancel agent run")
    }
  }

  const activeThreadTitle =
    threads.find((thread) => thread.id === activeThreadId)?.title ?? "New agent thread"

  const conversationPane = (
      <section className="flex h-full min-w-0 flex-col">
        <header className="flex min-w-0 flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex size-8 items-center justify-center rounded-md bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300">
              <Bot className="size-4" />
            </div>
            <div className="min-w-0">
              <h1 className="truncate text-sm font-semibold text-foreground">
                AI Agent
              </h1>
              <p className="truncate text-xs text-muted-foreground">
                {activeThreadTitle}
              </p>
            </div>
          </div>
          <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
            {/* Below md the thread list is hidden, so the header carries the only way to start a new thread. */}
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-8 md:hidden"
              onClick={startNewThread}
              data-testid="agent-new-thread-narrow"
            >
              <Plus className="size-4" />
              New thread
            </Button>
            {caseLayer === "significant" ? (
              <Badge
                variant="outline"
                className="border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-200"
              >
                <Star className="size-3 fill-current" />
                Significant only
              </Badge>
            ) : null}
            <AgentCapabilitiesHelp onPick={setInput} />
            <DeepSwitch checked={deep} disabled={isLoading || (allCases && caseLayer !== "significant")} onCheckedChange={setDeep} />
            <AllCasesSwitch
              checked={allCases && caseLayer !== "significant"}
              disabled={caseLayer === "significant" || isLoading}
              onCheckedChange={setAllCases}
            />
            <Popover>
              <PopoverTrigger asChild>
                <Button
                  type="button"
                  size="icon"
                  variant="ghost"
                  className="size-8"
                  aria-label="Agent settings"
                  title="Agent settings"
                >
                  <Settings2 className="size-4" />
                </Button>
              </PopoverTrigger>
              <PopoverContent align="end" className="w-72 p-3">
                <div className="space-y-3">
                  <div>
                    <div className="text-sm font-semibold text-foreground">
                      Agent settings
                    </div>
                    <p className="mt-0.5 text-xs leading-5 text-muted-foreground">
                      Tune how the agent explains its work in this browser.
                    </p>
                  </div>
                  <div className="flex items-start justify-between gap-3 rounded-md border border-border bg-muted/20 p-3">
                    <div className="min-w-0">
                      <label
                        htmlFor="agent-investigation-trail"
                        className="text-sm font-medium text-foreground"
                      >
                        Investigation trail
                      </label>
                      <p className="mt-0.5 text-xs leading-5 text-muted-foreground">
                        Show live searches, graph queries, and artifact steps in the chat.
                      </p>
                    </div>
                    <Switch
                      id="agent-investigation-trail"
                      size="sm"
                      checked={showInvestigationTrail}
                      onCheckedChange={setShowInvestigationTrail}
                      aria-label="Show investigation trail"
                    />
                  </div>
                </div>
              </PopoverContent>
            </Popover>
            <ActiveAIModel workload="agent" />
            <Badge variant="outline">
              {artifacts.length} artifacts
            </Badge>
          </div>
        </header>

        <MandateUsageBanner
          versionNumber={mandateUsage?.version?.version_number ?? caseContext.data?.active_mandate?.version_number}
          activeVersionNumber={mandateUsage?.active_version_number ?? caseContext.data?.active_mandate?.version_number}
          stale={mandateUsage?.is_stale}
          incomplete={mandateUsage ? mandateUsage.is_incomplete : !caseContext.data?.active_mandate}
          temporaryOverride={mandateOverride}
          onTemporaryOverrideChange={setMandateOverride}
          onAdoptCurrent={mandateUsage?.is_stale ? adoptCurrentMandate : undefined}
        />

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5">
          {messages.length === 0 ? (
            // min-h-full, not h-full: centred content taller than the box (the guided workflows) must grow and scroll,
            // or its top is pushed above the scroll area where no one can reach it
            <div className="flex min-h-full items-center justify-center" data-testid="agent-empty">
              <div className="w-full max-w-2xl text-center">
                <div className="mx-auto mb-4 flex size-12 items-center justify-center rounded-lg border border-border bg-card">
                  <Sparkles className="size-5 text-amber-600 dark:text-amber-300" />
                </div>
                <h2 className="text-sm font-semibold text-foreground">
                  Ask the agent to investigate
                </h2>
                <p className="mt-1 text-sm text-muted-foreground">
                  {caseLayer === "significant"
                    ? "It will investigate only the entities and induced relationships in your Significant layer."
                    : "Ask for case research, a saved finding, a detailed report, a workbook, a presentation or an interactive analysis."}
                </p>
                {caseId && caseLayer !== "significant" && (
                  <div className="mt-5">
                    <h3 className="mb-2 text-left text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Or start a guided workflow
                    </h3>
                    <AgentWorkflowPicker
                      caseId={caseId}
                      disabled={isLoading}
                      onStart={(workflowId, question) => sendMessage(question, workflowId)}
                    />
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="mx-auto flex w-full max-w-4xl flex-col gap-5">
              {messages.map((message) => (
                <MessageBubble
                  key={message.id}
                  message={message}
                  linked={message.id === linkedMessage && activeThreadId === linkedThread}
                  caseId={caseId}
                  showInvestigationTrail={showInvestigationTrail}
                  onClarificationAnswer={
                    message.id === activeClarificationMessageId && !isLoading
                      ? (answer) => sendMessage(answer, undefined, /^continue$/i.test(answer.trim()) && message.clarification?.context.reason === "tool_budget_exhausted" ? message.clarification.pending_run_id : undefined)
                      : undefined
                  }
                  onRetry={
                    message.retryQuestion && !isLoading ? () => { setResumeId(message.runId ?? undefined); setRetryQuestion(message.retryQuestion ?? null) } : undefined
                  }
                />
              ))}
              {!isLoading && unanswered !== null && (
                <AgentUnansweredNote resumable={!!messages[messages.length - 1]?.runId} onRetry={() => { setResumeId(messages[messages.length - 1]?.runId ?? undefined); setRetryQuestion(unanswered) }} />
              )}
              {isLoading && viewingRunningThread && sharedRun && (
                <AgentRunProgress
                  run={sharedRun}
                  onStop={activeRunId ? cancelActiveRun : undefined}
                  onRetry={sharedRun.inputMessage ? retryStoppedRun : undefined}
                  onDismiss={dismissStoppedRun}
                />
              )}
              {isLoading && viewingRunningThread && sharedRun && !sharedRun.stale && activeRunId && (
                <ToolSteeringCard
                  runId={activeRunId}
                  trace={visibleToolTrace}
                  streamed={streamSteering}
                  onSteering={setSteeringView}
                />
              )}
              {isLoading && viewingRunningThread && showInvestigationTrail && (activityTrail.length > 0 || visibleToolTrace.length > 0 || (steeringView?.applied.length ?? 0) > 0) && (
                <InvestigationTrail
                  activities={activityTrail}
                  trace={visibleToolTrace}
                  steering={steeringView ? [...steeringView.applied, ...steeringView.pending] : []}
                  live
                  defaultOpen
                />
              )}
            </div>
          )}
        </div>

        {visibleToolTrace.length > 0 && !showInvestigationTrail && (
          <ToolTrace trace={visibleToolTrace} />
        )}

        <div className="border-t border-border bg-background p-4">
          {isLoading && !viewingRunningThread && sharedRun?.threadId && <div role="status" className="mx-auto mb-3 flex max-w-3xl flex-wrap items-center gap-2 rounded border border-border p-2 text-xs"><span>The agent is working in another conversation. You can read and export this saved work.</span><Button size="sm" variant="outline" onClick={() => { if (sharedRun.threadId) void loadThread(sharedRun.threadId) }}>View running conversation</Button></div>}
          {composerClarification && (
            <div className="mx-auto mb-3 max-w-3xl">
              <ClarificationPanel
                clarification={composerClarification}
                onAnswer={(answer) => sendMessage(answer, undefined, /^continue$/i.test(answer.trim()) && composerClarification.context.reason === "tool_budget_exhausted" ? composerClarification.pending_run_id : undefined)}
                disabled={isLoading}
              />
            </div>
          )}
          {showWorkflows && caseId && messages.length > 0 && caseLayer !== "significant" && (
            <div className="mx-auto mb-3 max-h-96 max-w-3xl overflow-y-auto rounded-lg border border-border bg-background p-3">
              <AgentWorkflowPicker
                caseId={caseId}
                disabled={isLoading}
                onStart={(workflowId, question) => {
                  setShowWorkflows(false)
                  sendMessage(question, workflowId)
                }}
              />
            </div>
          )}
          {revisionNeeded && <p role="status" className="mx-auto mb-2 max-w-3xl rounded border border-amber-500/40 bg-amber-500/10 p-2 text-xs">The draft is saved, but checks found issues that need revision. Review the response and artifact notes before using it.</p>}
          <AgentBriefAttachment key={activeThreadId ?? "new-thread"} brief={brief} onChange={setBrief} onBusyChange={setBriefLoading} disabled={isLoading} />
          {deep && !isLoading ? (
            <p className="mx-auto mb-1 max-w-3xl text-xs text-muted-foreground" data-testid="deep-cost-note">{DEEP_COST_NOTE}</p>
          ) : null}
          {!deep && !isLoading && looksBroad(input) ? (
            <div className="mx-auto mb-1 flex max-w-3xl items-center gap-2 text-xs text-muted-foreground" data-testid="deep-offer">
              <span>This is a broad question. A deep investigation works through the whole case and writes a full report.</span>
              <Button type="button" size="sm" variant="secondary" className="h-6 px-2 text-xs" onClick={() => setDeep(true)}>
                Use deep investigation
              </Button>
            </div>
          ) : null}
          <div className="mx-auto flex min-w-0 max-w-3xl flex-wrap items-end gap-2 rounded-lg border border-border bg-card p-2 shadow-sm" data-tour="agent-question">
            {messages.length > 0 && caseLayer !== "significant" && (
              <Button
                size="sm"
                variant={showWorkflows ? "secondary" : "ghost"}
                onClick={() => setShowWorkflows(!showWorkflows)}
                aria-expanded={showWorkflows}
                aria-label="Guided workflows"
              >
                Workflows
              </Button>
            )}
            <textarea
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault()
                  sendMessage()
                }
              }}
              className="order-first max-h-40 min-h-16 w-full min-w-0 basis-full resize-none bg-transparent px-2 py-2 text-sm outline-none placeholder:text-muted-foreground"
              aria-label="Agent request"
              placeholder="Describe the work and the report or artifact you need…"
              rows={1}
              disabled={isLoading}
            />
            <AgentModelPicker choices={modelChoices} value={modelKey} onChange={setModelKey} disabled={isLoading} />
            <Button size="icon" className="ml-auto shrink-0" onClick={() => sendMessage()} disabled={(!input.trim() && !brief) || isLoading || briefLoading} aria-label="Send agent prompt">
              {isLoading ? <Loader2 className="size-4 animate-spin" /> : <Send className="size-4" />}
            </Button>
          </div>
        </div>
      </section>
  )

  const artifactsPane = (
        <ArtifactWorkspace
          artifacts={artifacts}
          selectedArtifact={selectedArtifact}
          selectedArtifactId={selectedArtifactId}
          onSelectArtifact={handleArtifactSelect}
          exportEnabled={!isLoading || !viewingRunningThread}
          agentBusy={isLoading}
          onEntitySelect={handleEntitySelect}
          onSaved={(artifact) => { setArtifacts((current) => [...current.filter((a) => a.id !== artifact.id), artifact]); handleArtifactSelect(artifact) }}
          onRevise={(message) => { void sendMessage(message) }}
        />
  )

  return (
    <AgentCitationProvider caseId={caseId ?? ""}>
    <div className="flex h-full min-h-0 bg-background">
      <aside className="hidden w-64 shrink-0 border-r border-border bg-panel md:flex md:flex-col">
        <div className="flex items-center justify-between border-b border-border px-3 py-3">
          <div className="min-w-0">
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              AI
            </p>
            <h2 className="truncate text-sm font-semibold text-foreground">
              Agent threads
            </h2>
          </div>
          <Button size="icon" variant="ghost" onClick={startNewThread} aria-label="New agent thread">
            <Plus className="size-4" />
          </Button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-2">
          {threads.length === 0 ? (
            <div className="rounded-md border border-dashed border-border p-3 text-xs text-muted-foreground">
              No agent threads yet.
            </div>
          ) : (
            <div className="space-y-1">
              {threads.map((thread) => (
                <button
                  key={thread.id}
                  type="button"
                  onClick={() => {
                    if (thread.id !== activeThreadId) setThreadWorkflowId(null)
                    loadThread(thread.id)
                  }}
                  className={cn(
                    "w-full rounded-md px-3 py-2 text-left text-sm transition-colors hover:bg-muted",
                    activeThreadId === thread.id && "bg-muted text-foreground"
                  )}
                >
                  <span className="block truncate font-medium">{thread.title}</span>
                  <span className="mt-0.5 block text-xs text-muted-foreground">
                    {thread.message_count} messages
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      </aside>

      {narrowViewport ? (
        <div className="flex min-w-0 flex-1 flex-col" data-testid="agent-narrow-panes">
          <div role="tablist" aria-label="Agent panes" className="flex shrink-0 border-b border-border">
            {(["chat", "artifacts"] as const).map((pane) => (
              <button
                key={pane}
                type="button"
                role="tab"
                aria-selected={narrowPane === pane}
                onClick={() => setNarrowPane(pane)}
                className={`flex-1 px-3 py-2 text-sm ${narrowPane === pane ? "border-b-2 border-primary font-medium" : "text-muted-foreground"}`}
              >
                {pane === "chat" ? "Chat" : `Artifacts (${artifacts.length})`}
              </button>
            ))}
          </div>
          <div className="min-h-0 flex-1">{narrowPane === "chat" ? conversationPane : artifactsPane}</div>
        </div>
      ) : (
      <ResizablePanelGroup orientation="horizontal" className="min-w-0 flex-1">
        <ResizablePanel id="agent-conversation" order={1} defaultSize={58} minSize={36}>
          {conversationPane}
        </ResizablePanel>

        <ResizableHandle withHandle />

        <ResizablePanel id="agent-artifacts" order={2} defaultSize={42} minSize={24}>
          {artifactsPane}
        </ResizablePanel>
      </ResizablePanelGroup>
      )}
      {detailsPanelOpen ? (
        <aside className={narrowViewport ? "fixed inset-0 z-40 bg-background" : "h-full w-[360px] shrink-0"}>
          <AgentEntityDetailsPanel
            caseId={caseId}
            tab={detailsPanelTab}
            onTabChange={setDetailsPanelTab}
            onClose={() => setDetailsPanelOpen(false)}
          />
        </aside>
      ) : narrowViewport ? null : (
        <AgentEntityDetailsRail
          hasSelection={selectedNodeKeys.size > 0}
          activeTab={detailsPanelTab}
          onOpen={(tab) => {
            setDetailsPanelTab(tab)
            setDetailsPanelOpen(true)
          }}
        />
      )}
    </div>
    </AgentCitationProvider>
  )
}

const SAVED_MESSAGE_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

function MessageBubble({
  message,
  caseId,
  showInvestigationTrail,
  onClarificationAnswer,
  onRetry,
  linked = false,
}: {
  message: AgentClientMessage
  /** the answer a link opened (a theory's addition): marked so it is found at once */
  linked?: boolean
  caseId?: string
  showInvestigationTrail: boolean
  onClarificationAnswer?: (answer: string) => void
  onRetry?: () => void
}) {
  const isUser = message.role === "user"
  const clarificationQuestion = message.clarification?.question.trim()
  const repeatsClarification =
    !isUser &&
    Boolean(clarificationQuestion) &&
    message.content.trim() === clarificationQuestion
  const showClarificationPanel = !isUser && Boolean(message.clarification && onClarificationAnswer)
  const hideMessageBodyForPanel = showClarificationPanel && repeatsClarification

  if (isUser) {
    return (
      <article className="flex justify-end">
        <div className="max-w-[82%] rounded-lg border border-slate-900 bg-slate-900 px-3 py-2 text-sm text-white shadow-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-50 sm:max-w-[68%]">
          <p className="whitespace-pre-wrap">{message.content}</p>
          <div className="mt-1 text-[11px] text-white/70 dark:text-slate-300">
            {message.pending ? "Sending..." : formatTime(message.createdAt)}
          </div>
        </div>
      </article>
    )
  }

  return (
    <article
      id={`agent-message-${message.id}`}
      aria-current={linked ? "true" : undefined}
      className={cn("flex gap-3", linked && "rounded-lg ring-2 ring-primary/60 ring-offset-2")}
    >
      {linked && <span className="sr-only">The answer added to the theory</span>}
      <div className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground ring-1 ring-border/60">
        <Bot className="size-4" />
      </div>
      <div className="min-w-0 flex-1 py-0.5 text-sm text-foreground">
        {!hideMessageBodyForPanel ? (
          <AgentMarkdown
            content={message.content}
            className="max-w-none leading-6 [overflow-wrap:anywhere]"
          />
        ) : null}
        {!hideMessageBodyForPanel && message.citationCheck && <CitationCheckLine check={message.citationCheck} />}
        {showClarificationPanel && message.clarification && onClarificationAnswer && (
          <div className={cn("max-w-3xl", !hideMessageBodyForPanel && "mt-3")}>
            <ClarificationPanel
              clarification={message.clarification}
              onAnswer={onClarificationAnswer}
            />
          </div>
        )}
        {showInvestigationTrail && message.toolTraceSummary && message.toolTraceSummary.length > 0 && (
          <InvestigationTrail
            trace={message.toolTraceSummary.filter((tool) => tool.name !== "request_clarification")}
            className="mt-3 max-w-3xl"
          />
        )}
        {onRetry && (
          <Button type="button" size="sm" variant="secondary" className="mt-2 h-7 px-2 text-xs" onClick={onRetry}>
            <RotateCcw className="mr-1 size-3" />
            {message.runId ? "Resume run" : "Ask again"}
          </Button>
        )}
        <div className="mt-1 text-[11px] text-muted-foreground" data-testid="agent-answer-meta">
          {formatTime(message.createdAt)}
          {message.writtenBy ? ` · ${message.writtenBy}` : ""}
          {message.content.includes("**Source check**") && <LearnMore term="Source check" label="About the Source check" />}
        </div>
        {caseId && !message.pending && !showClarificationPanel && message.content.trim() && SAVED_MESSAGE_ID.test(message.id) ? (
          <AnswerRating caseId={caseId} messageId={message.id} />
        ) : null}
        {caseId && !message.pending && !showClarificationPanel && message.content.trim() && SAVED_MESSAGE_ID.test(message.id) ? (
          <AcceptAnswerIntoAssessment caseId={caseId} messageId={message.id} />
        ) : null}
        {caseId && !message.pending && message.role === "assistant" && message.content.trim() && SAVED_MESSAGE_ID.test(message.id) ? (
          // The answer with its citations, added as a model reading (lx-theorybuild A).
          <div className="mt-1">
            <AddToTheory caseId={caseId} surface="agent" label="Add answer to theory…" items={[{ target_type: "agent_answer", target_id: message.id }]} />
          </div>
        ) : null}
        {!message.pending && message.runId && SAVED_MESSAGE_ID.test(message.runId) ? (
          <AgentRunRecordPanel runId={message.runId} />
        ) : null}
      </div>
    </article>
  )
}

function ClarificationPanel({
  clarification,
  onAnswer,
  disabled = false,
}: {
  clarification: AgentClarification
  onAnswer: (answer: string) => void
  disabled?: boolean
}) {
  const [customAnswer, setCustomAnswer] = useState("")
  const sendCustomAnswer = () => {
    const answer = customAnswer.trim()
    if (!answer || disabled) return
    setCustomAnswer("")
    onAnswer(answer)
  }

  return (
    <div className="overflow-hidden rounded-lg border border-border bg-card text-card-foreground shadow-sm">
      <div className="flex gap-3 border-b border-border bg-muted/30 px-3 py-3">
        <div className="flex size-8 shrink-0 items-center justify-center rounded-md bg-background text-amber-700 ring-1 ring-border dark:text-amber-300">
          <CircleHelp className="size-4" />
        </div>
        <div className="min-w-0">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
            Clarification needed
          </div>
          <div className="mt-0.5 text-sm font-medium leading-5 text-foreground">
            {clarification.question}
          </div>
        </div>
      </div>
      <div className="space-y-3 p-3">
        <div className="grid gap-2 sm:grid-cols-2">
          {clarification.options.map((option) => (
            <Button
              key={option.id}
              type="button"
              size="sm"
              variant="outline"
              className="h-auto min-h-10 justify-start whitespace-normal rounded-md border-border bg-background px-3 py-2 text-left text-xs font-medium leading-snug text-foreground shadow-none hover:border-amber-300 hover:bg-amber-50 hover:text-amber-950 dark:hover:border-amber-500/50 dark:hover:bg-amber-500/10 dark:hover:text-amber-100"
              disabled={disabled}
              title={option.description ?? option.label}
              onClick={() => onAnswer(option.label)}
            >
              <span className="min-w-0">{option.label}</span>
            </Button>
          ))}
        </div>
        {clarification.allow_free_text && (
          <div className="flex gap-2">
            <input
              value={customAnswer}
              onChange={(event) => setCustomAnswer(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault()
                  sendCustomAnswer()
                }
              }}
              className="min-w-0 flex-1 rounded-md border border-border bg-background px-3 py-2 text-xs text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-amber-400 focus:ring-2 focus:ring-amber-100 dark:focus:ring-amber-500/20"
              placeholder="Type your own answer"
              disabled={disabled}
            />
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-9 w-9 shrink-0 p-0"
              disabled={disabled || !customAnswer.trim()}
              onClick={sendCustomAnswer}
              aria-label="Send custom clarification answer"
            >
              <Send className="size-3.5" />
            </Button>
          </div>
        )}
      </div>
    </div>
  )
}

function AgentEntityDetailsRail({
  hasSelection,
  activeTab,
  onOpen,
}: {
  hasSelection: boolean
  activeTab: "details" | "notebook"
  onOpen: (tab: "details" | "notebook") => void
}) {
  return (
    <aside className="flex h-full w-12 shrink-0 flex-col items-center gap-1 border-l border-border bg-panel pt-2">
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        className={cn("relative", activeTab === "details" && "text-foreground")}
        onClick={() => onOpen("details")}
        title="Entity details"
      >
        <Info className="size-4" />
        {activeTab === "details" && hasSelection && (
          <span className="absolute -left-1 top-1/2 h-4 w-0.5 -translate-y-1/2 rounded-full bg-amber-500" />
        )}
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        className={cn("relative", activeTab === "notebook" && "text-foreground")}
        onClick={() => onOpen("notebook")}
        title="Notebook"
      >
        <NotebookPen className="size-4" />
        {activeTab === "notebook" && (
          <span className="absolute -left-1 top-1/2 h-4 w-0.5 -translate-y-1/2 rounded-full bg-amber-500" />
        )}
      </Button>
    </aside>
  )
}

function AgentEntityDetailsPanel({
  caseId,
  tab,
  onTabChange,
  onClose,
}: {
  caseId?: string
  tab: "details" | "notebook"
  onTabChange: (tab: "details" | "notebook") => void
  onClose: () => void
}) {
  const selectedNodeKeys = useGraphStore((s) => s.selectedNodeKeys)
  const [editNodeKey, setEditNodeKey] = useState<string | null>(null)

  return (
    <section className="flex h-full min-w-0 flex-col border-l border-border bg-card">
      <header className="flex items-center border-b border-border bg-panel">
        <button
          type="button"
          onClick={() => onTabChange("details")}
          className={cn(
            "flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition-colors",
            tab === "details"
              ? "border-foreground text-foreground"
              : "border-transparent text-muted-foreground hover:text-foreground"
          )}
        >
          <Info className="size-3.5" />
          Details
        </button>
        <button
          type="button"
          onClick={() => onTabChange("notebook")}
          className={cn(
            "flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition-colors",
            tab === "notebook"
              ? "border-foreground text-foreground"
              : "border-transparent text-muted-foreground hover:text-foreground"
          )}
        >
          <NotebookPen className="size-3.5" />
          Notebook
        </button>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          className="ml-auto mr-1"
          onClick={onClose}
          title="Collapse details"
        >
          <PanelRightClose className="size-3.5" />
        </Button>
      </header>

      <div className="min-h-0 flex-1 overflow-hidden">
        {tab === "notebook" && caseId ? (
          <NotebookPanel caseId={caseId} />
        ) : caseId && selectedNodeKeys.size > 0 ? (
          <NodeDetailSheet
            caseId={caseId}
            onEditNode={(nodeKey) => setEditNodeKey(nodeKey)}
          />
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-2 px-6 text-center">
            <PanelRightOpen className="size-8 text-muted-foreground/40" />
            <p className="text-sm font-medium text-muted-foreground">
              Select an entity to inspect it
            </p>
            <p className="text-xs text-muted-foreground">
              Click graph nodes, table rows, or map points.
            </p>
          </div>
        )}
      </div>

      <EditNodeDialog
        open={!!editNodeKey}
        onOpenChange={(open) => !open && setEditNodeKey(null)}
        nodeKey={editNodeKey}
        caseId={caseId ?? ""}
      />
    </section>
  )
}

function activityIconFor(toolName?: string | null) {
  switch (toolName) {
    case "search_graph_entities":
      return Search
    case "search_documents":
      return FileSearch
    case "inspect_graph_schema":
    case "run_readonly_cypher":
    case "get_financial_transactions":
    case "get_financial_coverage":
    case "analyze_financial_transactions":
      return Database
    case "build_graph_artifact":
    case "get_entity_neighborhood":
    case "find_paths_between_entities":
      return Network
    case "build_table_artifact":
    case "build_table_artifact_from_rows":
      return Table2
    case "build_chart_artifact":
      return ChartColumn
    case "build_report_artifact":
      return FileText
    case "build_map_artifact":
    case "get_map_locations":
      return MapIcon
    case "request_clarification":
      return CircleHelp
    default:
      return ListChecks
  }
}

function InvestigationTrail({
  trace = [],
  activities = [],
  steering = [],
  live = false,
  defaultOpen = false,
  className,
}: {
  trace?: AgentToolTraceItem[]
  activities?: AgentActivityItem[]
  /** The person's switches and notes: each placed after the step the run took it at; one not yet taken is newest. */
  steering?: AgentSteeringEntry[]
  live?: boolean
  defaultOpen?: boolean
  className?: string
}) {
  const [open, setOpen] = useState(defaultOpen || live)
  const toolSteps = useMemo(() => {
    const activitySteps = activities.map(stepFromActivity)
    if (activitySteps.length > 0) return activitySteps
    return trace.map(stepFromTraceItem)
  }, [activities, trace])
  // Newest first, so the newest stays in view (tool steering C).
  const steps = useMemo(() => trailNewestFirst(toolSteps, steering), [toolSteps, steering])
  const duration = useMemo(
    () => steps.reduce((total, step) => total + (step.durationMs || 0), 0),
    [steps]
  )
  const durationLabel = formatDuration(duration)
  const isOpen = open || live
  const details = useMemo(() => firstShownDetails(steps.map((step) => step.detail)), [steps])
  const newestStep = useFollowNewestStep(isOpen ? steps.length : 0, live)

  if (steps.length === 0) return null

  return (
    <div className={cn("rounded-lg border border-border bg-muted/20 text-sm", className)}>
      <button
        type="button"
        className="flex w-full items-center gap-2 px-3 py-2 text-left"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={isOpen}
      >
        {isOpen ? (
          <ChevronDown className="size-3.5 text-muted-foreground" />
        ) : (
          <ChevronRight className="size-3.5 text-muted-foreground" />
        )}
        <ListChecks className="size-3.5 text-amber-600 dark:text-amber-300" />
        <span className="font-medium text-foreground">Investigation trail</span>
        <span className="text-xs text-muted-foreground">
          {toolSteps.length} {toolSteps.length === 1 ? "step" : "steps"}
          {durationLabel ? ` - ${durationLabel}` : ""} · newest first
        </span>
        {live && (
          <Badge variant="secondary" className="ml-auto text-[10px]">
            Live
          </Badge>
        )}
      </button>
      {isOpen && (
        <div className="max-h-[28rem] overflow-y-auto border-t border-border px-3 py-2">
          <div className="space-y-2">
            {steps.map((step, index) => {
              if (step.steering) {
                const entry = step.steering
                return (
                  <div
                    key={`steer_${entry.id}`}
                    data-testid="trail-steering"
                    className="rounded-md border border-[#5a4a1d] bg-[#1d1a12] px-2.5 py-2 text-[#f0d48a]"
                  >
                    <div className="flex items-baseline gap-2">
                      <span className="font-medium">{entry.title}</span>
                      <span className="ml-auto shrink-0 text-[11px] opacity-80">
                        {entry.step != null
                          ? `step ${entry.step} · applies from step ${entry.applies_from ?? entry.step + 1}`
                          : "applies from the next step"}
                      </span>
                    </div>
                    <p className="mt-0.5 text-xs leading-5 opacity-90">{entry.kind === "note" ? `“${entry.note ?? ""}”` : entry.result}</p>
                  </div>
                )
              }
              const Icon = activityIconFor(step.toolName)
              const durationText = formatDuration(step.durationMs)
              return (
                <div
                  key={`${step.id}_${index}`}
                  ref={index === steps.length - 1 ? newestStep : undefined}
                  className="flex gap-2"
                >
                  <div className="flex w-5 shrink-0 flex-col items-center">
                    <span
                      className={cn(
                        "mt-0.5 flex size-5 items-center justify-center rounded-full border bg-background",
                        step.status === "error"
                          ? "border-destructive/40 text-destructive"
                          : step.status === "running"
                            ? "border-amber-400/50 text-amber-600 dark:text-amber-300"
                            : "border-emerald-500/30 text-emerald-600 dark:text-emerald-300"
                      )}
                    >
                      {step.status === "running" ? (
                        <Loader2 className="size-3 animate-spin" />
                      ) : step.status === "error" ? (
                        <X className="size-3" />
                      ) : (
                        <CheckCircle2 className="size-3" />
                      )}
                    </span>
                    {index < steps.length - 1 && <span className="mt-1 h-full w-px bg-border" />}
                  </div>
                  <div className="min-w-0 flex-1 pb-2">
                    <div className="flex min-w-0 items-center gap-2">
                      <Icon className="size-3.5 shrink-0 text-muted-foreground" />
                      <span className="truncate font-medium text-foreground">
                        {step.title}
                      </span>
                      {durationText && (
                        <span className="ml-auto shrink-0 text-[11px] text-muted-foreground">
                          {durationText}
                        </span>
                      )}
                    </div>
                    {details[index] && (
                      <p className="mt-0.5 text-xs leading-5 text-muted-foreground">
                        {details[index]}
                      </p>
                    )}
                    {step.result && (
                      <p className="mt-1 rounded-md bg-background/70 px-2 py-1.5 text-xs leading-5 text-muted-foreground">
                        <span className="font-medium text-foreground">Result:</span> {step.result}
                      </p>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </div>
  )
}

function ToolTrace({ trace }: { trace: AgentToolTraceItem[] }) {
  return (
    <div className="border-t border-border bg-muted/20 px-4 py-2">
      <div className="mx-auto max-w-3xl">
        <div className="mb-2 flex items-center gap-2 text-xs font-medium text-muted-foreground">
          <Wrench className="size-3.5" />
          Tool trace
        </div>
        <div className="flex gap-2 overflow-x-auto pb-1">
          {trace.map((item) => (
            <div
              key={item.id}
              className="min-w-48 rounded-md border border-border bg-background px-2.5 py-2 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate font-medium text-foreground">
                  {formatToolName(item.name)}
                </span>
                <Badge variant={item.status === "success" ? "secondary" : "destructive"} className="text-[10px]">
                  {item.duration_ms}ms
                </Badge>
              </div>
              <p className="mt-1 line-clamp-2 text-muted-foreground">
                {item.error || item.summary || "Completed"}
              </p>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

export function ArtifactWorkspace({ artifacts, selectedArtifact, selectedArtifactId, onSelectArtifact, exportEnabled, onEntitySelect, onSaved, onRevise, agentBusy = false }: {
  artifacts: AgentArtifact[]; selectedArtifact: AgentArtifact | null; selectedArtifactId: string | null;
  onSelectArtifact: (artifact: AgentArtifact) => void; exportEnabled: boolean; onEntitySelect: (key: string) => void;
  onSaved: (artifact: AgentArtifact) => void; onRevise: (message: string) => void
  agentBusy?: boolean
}) {
  const [query, setQuery] = useState("")
  const [showVersions, setShowVersions] = useState(false)
  const [focused, setFocused] = useState(false)
  const latest = useMemo(() => {
    const byId = new Map<string, AgentArtifact>()
    for (const artifact of artifacts) {
      const key = artifactIdentity(artifact)
      if (!byId.has(key) || artifactRevision(byId.get(key)!) < artifactRevision(artifact)) byId.set(key, artifact)
    }
    return [...byId.values()]
  }, [artifacts])
  const visible = (showVersions ? artifacts : latest).filter((a) => `${a.title} ${a.type} ${a.id}`.toLocaleLowerCase().includes(query.toLocaleLowerCase()))
  return <section aria-label="Artifact workspace" className={cn("flex min-w-0 flex-col bg-muted/10", focused ? "fixed inset-3 z-40 rounded-lg border border-border bg-background shadow-xl" : "h-full")}>
    <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
      <div><h2 className="text-sm font-semibold">Agent artifacts</h2><p className="text-xs text-muted-foreground">{latest.length} saved deliverables · {artifacts.length} versions</p></div>
      <Button size="sm" variant="outline" onClick={() => setFocused(!focused)}>{focused ? "Return to conversation" : "Expand workspace"}</Button>
    </header>
    {!artifacts.length ? <div className="flex flex-1 items-center justify-center p-6 text-center"><div><FileText className="mx-auto mb-3 size-8 text-muted-foreground" /><h3 className="text-sm font-medium">Your work appears here</h3><p className="mt-2 max-w-sm text-xs text-muted-foreground">Ask for a detailed report, workbook, presentation, diagram or interactive analysis.</p></div></div> : <>
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
        <Search className="size-4 text-muted-foreground" /><input aria-label="Search saved artifacts" placeholder="Find any saved artifact…" value={query} onChange={(e) => setQuery(e.target.value)} className="h-8 min-w-24 flex-1 rounded border border-border bg-background px-2 text-sm" />
        <label className="flex items-center gap-1 text-xs text-muted-foreground"><input type="checkbox" checked={showVersions} onChange={(e) => setShowVersions(e.target.checked)} />All versions</label>
      </div>
      <div className="flex max-h-32 shrink-0 flex-wrap gap-2 overflow-auto border-b border-border px-3 py-2" aria-label="Saved artifact library">
        {visible.map((artifact) => { const Icon = artifactIcons[artifact.type] ?? FileText; return <button key={artifact.id} type="button" onClick={() => onSelectArtifact(artifact)} aria-pressed={selectedArtifactId === artifact.id} className={cn("flex max-w-80 items-center gap-2 rounded-md border px-2.5 py-2 text-left text-xs", selectedArtifactId === artifact.id ? "border-primary/40 bg-primary/10 text-foreground" : "border-border bg-background text-muted-foreground hover:text-foreground")}><Icon className="size-3.5 shrink-0" /><span className="truncate font-medium">{artifact.title}</span><span className="shrink-0 text-[10px]">v{artifactRevision(artifact)}</span></button> })}
        {!visible.length && <p className="p-2 text-xs text-muted-foreground">No matching artifacts. Clear the search to see all saved work.</p>}
      </div>
      {selectedArtifact && <ArtifactRevisionControls key={selectedArtifact.id} artifact={selectedArtifact} artifacts={artifacts} disabled={!exportEnabled} agentBusy={agentBusy} onSaved={onSaved} onSelect={(version) => { if (artifacts.some((a) => a.id === version.id)) onSelectArtifact(version); else onSaved(version) }} onRevise={onRevise} />}
      <div className="flex min-h-0 min-w-0 flex-1 px-3 py-3">{selectedArtifact && <ArtifactRenderer key={selectedArtifact.id} artifact={selectedArtifact} artifacts={artifacts} exportEnabled={exportEnabled} onEntitySelect={onEntitySelect} />}</div>
    </>}
  </section>
}

function ArtifactRenderer({
  artifact,
  artifacts,
  exportEnabled,
  onEntitySelect,
}: {
  artifact: AgentArtifact
  artifacts: AgentArtifact[]
  exportEnabled: boolean
  onEntitySelect: (key: string) => void
}) {
  if (artifact.type === "graph" || artifact.type === "diagram") return <GraphArtifact artifact={artifact} exportEnabled={exportEnabled} onEntitySelect={onEntitySelect} />
  if (["table", "matrix", "timeline"].includes(artifact.type)) return <TableArtifact artifact={artifact} exportEnabled={exportEnabled} onEntitySelect={onEntitySelect} />
  if (artifact.type === "map") return <MapArtifact artifact={artifact} exportEnabled={exportEnabled} onEntitySelect={onEntitySelect} />
  if (artifact.type === "report") return <ReportArtifact artifact={artifact} artifacts={artifacts} exportEnabled={exportEnabled} onEntitySelect={onEntitySelect} />
  if (artifact.type === "chart") return <ChartArtifact artifact={artifact} exportEnabled={exportEnabled} />
  return <ArtifactShell artifact={artifact} exportEnabled={exportEnabled}><ExtendedArtifact artifact={artifact} renderEmbed={(embed, index) => <ReportEmbedBlock key={index} embed={embed} artifacts={artifacts} onEntitySelect={onEntitySelect} />} /></ArtifactShell>
}

function ArtifactShell({
  artifact,
  children,
  exportEnabled,
  headerActions,
}: {
  artifact: AgentArtifact
  children: ReactNode
  exportEnabled: boolean
  headerActions?: ReactNode
}) {
  const Icon = artifactIcons[artifact.type] ?? FileText
  const [isDownloading, setIsDownloading] = useState(false)
  const { id: artifactCaseId } = useParams()
  const exportFormats: AgentArtifactExportFormat[] =
    artifact.type === "report" ? ["pdf", "docx", "html", "pptx"] : artifact.type === "presentation" ? ["pptx", "pdf", "html", "docx"] : artifact.type === "interactive" ? ["html", "pdf", "docx", "csv", "xlsx"] : artifact.type === "workbook" ? ["xlsx", "pdf", "html", "docx"] : ["table", "matrix", "timeline"].includes(artifact.type) ? ["xlsx", "csv", "pdf", "docx", "html"] : ["svg", "png", "pdf", "docx", "html", "csv", "xlsx"]

  const downloadArtifact = async (format: AgentArtifactExportFormat) => {
    if (!exportEnabled || isDownloading) return
    setIsDownloading(true)
    try {
      await downloadProtectedFile(
        agentAPI.artifactExportUrl(artifact.id, format),
        artifactFilename(artifact, format)
      )
      toast.success(`${format.toUpperCase()} export downloaded`)
    } catch (error) {
      const message = error instanceof Error ? error.message : `Failed to download ${format.toUpperCase()}`
      toast.error(message)
    } finally {
      setIsDownloading(false)
    }
  }

  return (
    <div className="flex h-full min-h-0 w-full min-w-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border/70 px-1 pb-2">
        <div className="flex min-w-0 items-center gap-2">
          <Icon className="size-4 text-muted-foreground" />
          <h3 className="truncate text-sm font-semibold text-foreground">
            {artifact.title}
          </h3>
        </div>
        <div className="flex w-full min-w-0 flex-wrap items-center gap-2">
          {headerActions}
          {artifactCaseId && SAVED_MESSAGE_ID.test(artifact.id) && (
            <AddToTheory caseId={artifactCaseId} surface="agent" label="Theory…" items={[{ target_type: "agent_artifact", target_id: artifact.id, target_label: `Agent ${artifact.type}: ${artifact.title}` }]} />
          )}
          {exportFormats.map((format) => (
            <Button
              key={format}
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-xs"
              onClick={() => downloadArtifact(format)}
              disabled={!exportEnabled || isDownloading}
              title={exportEnabled ? `Download ${format.toUpperCase()}` : "Exports are available when the run finishes"}
            >
              {isDownloading ? (
                <Loader2 className="mr-1 size-3 animate-spin" />
              ) : (
                <Download className="mr-1 size-3" />
              )}
              {format === "docx" ? "Word" : format.toUpperCase()}
            </Button>
          ))}
          <Badge variant="secondary" className="capitalize">
            {artifact.type}
          </Badge>
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col pt-3">{children}</div>
    </div>
  )
}

function GraphArtifact({
  artifact,
  exportEnabled,
  onEntitySelect,
}: {
  artifact: AgentArtifact
  exportEnabled: boolean
  onEntitySelect: (key: string) => void
}) {
  const rawNodes = asArray<Dict>(artifact.data.nodes)
  const rawLinks = asArray<Dict>(artifact.data.links)
  const containerRef = useRef<HTMLDivElement>(null)
  const graphRef = useRef<ForceGraphMethods<AgentFGNode, AgentFGLink> | undefined>(undefined)
  const [dimensions, setDimensions] = useState({ width: 520, height: 420 })
  const { id: caseId } = useParams()
  const navigate = useNavigate()
  const selectedNodeKeys = useGraphStore((s) => s.selectedNodeKeys)
  const clearSubgraph = useGraphStore((s) => s.clearSubgraph)
  const addToSubgraph = useGraphStore((s) => s.addToSubgraph)
  const selectNodes = useGraphStore((s) => s.selectNodes)
  const setSpotlightVisible = useGraphStore((s) => s.setSpotlightVisible)
  const { theme } = useTheme()
  const isDark =
    theme === "dark" ||
    (theme === "system" &&
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches)
  const canvasColors = getCanvasColors(isDark)

  useEffect(() => {
    const element = containerRef.current
    if (!element) return
    const observer = new ResizeObserver((entries) => {
      const { width, height } = entries[0].contentRect
      if (width > 0 && height > 0) setDimensions({ width, height })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  const graphData = useMemo<{ nodes: AgentForceNode[]; links: AgentForceLink[] }>(() => {
    const endpointLookup = new Map<string, string>()
    const degreeCounts = new Map<string, number>()
    const nodes: AgentForceNode[] = rawNodes.map((node, index) => {
      const key = valueText(node.key || node.id || `node_${index}`)
      const label = valueText(node.name || node.label || key)
      endpointLookup.set(key, key)
      if (node.id != null) endpointLookup.set(valueText(node.id), key)
      if (node.name != null) endpointLookup.set(valueText(node.name), key)
      return {
        id: key,
        key,
        label,
        type: valueText(node.type || "entity").toLowerCase(),
        summary: valueText(node.summary),
      }
    })

    const links = rawLinks
      .map((link) => {
        const source = endpointLookup.get(valueText(link.source)) ?? valueText(link.source)
        const target = endpointLookup.get(valueText(link.target)) ?? valueText(link.target)
        if (!source || !target) return null
        degreeCounts.set(source, (degreeCounts.get(source) ?? 0) + 1)
        degreeCounts.set(target, (degreeCounts.get(target) ?? 0) + 1)
        return {
          source,
          target,
          type: valueText(link.type || link.relationship || "RELATED_TO"),
          properties: asRecord(link.properties),
        }
      })
      .filter(Boolean) as AgentForceLink[]

    return {
      nodes: nodes.map((node) => ({ ...node, _degree: degreeCounts.get(node.key) ?? 0 })),
      links,
    }
  }, [rawNodes, rawLinks])

  const layout = useMemo(
    () =>
      getArtifactGraphLayout(
        graphData.nodes.length,
        graphData.links.length,
        dimensions.width,
        dimensions.height
      ),
    [dimensions.height, dimensions.width, graphData.links.length, graphData.nodes.length]
  )

  useEffect(() => {
    const graph = graphRef.current
    if (!graph || graphData.nodes.length === 0) return

    const linkForce = graph.d3Force("link")
    linkForce?.distance(layout.linkDistance)
    linkForce?.strength?.(graphData.nodes.length > 35 ? 0.34 : 0.42)

    graph.d3Force("charge")?.strength(layout.chargeStrength)
    graph.d3Force("center")?.strength(layout.centerStrength)
    graph.d3ReheatSimulation()
  }, [
    graphData.links.length,
    graphData.nodes.length,
    layout.centerStrength,
    layout.chargeStrength,
    layout.linkDistance,
  ])

  useEffect(() => {
    if (graphData.nodes.length === 0) return
    const fitTimer = window.setTimeout(() => {
      graphRef.current?.zoomToFit(550, layout.zoomPadding)
    }, 900)
    return () => window.clearTimeout(fitTimer)
  }, [graphData.nodes.length, graphData.links.length, layout.zoomPadding])

  const spotlightKeys = useMemo(
    () => Array.from(new Set(graphData.nodes.map((node) => node.key).filter(Boolean))),
    [graphData.nodes]
  )

  const openInSpotlight = useCallback(() => {
    if (!caseId || spotlightKeys.length === 0) return
    clearSubgraph()
    addToSubgraph(spotlightKeys)
    setSpotlightVisible(true)
    selectNodes(spotlightKeys)
    navigate(`/cases/${caseId}/graph`, {
      state: {
        workspaceGraphSource: {
          sourceType: "Agent artifact",
          sourceId: artifact.id,
          sourceLabel: artifact.title,
          entityKeys: spotlightKeys,
        },
      },
    })
  }, [
    addToSubgraph,
    artifact.id,
    artifact.title,
    caseId,
    clearSubgraph,
    navigate,
    selectNodes,
    setSpotlightVisible,
    spotlightKeys,
  ])

  const paintNode = useCallback(
    (node: AgentForceNode, ctx: CanvasRenderingContext2D, globalScale: number) => {
      const x = node.x ?? 0
      const y = node.y ?? 0
      const isSelected = selectedNodeKeys.has(node.key)
      const nodeCount = graphData.nodes.length
      const radius = getArtifactNodeRadius(node, nodeCount)

      if (isSelected) {
        ctx.beginPath()
        ctx.arc(x, y, radius + 4, 0, 2 * Math.PI)
        ctx.strokeStyle = "#B41624"
        ctx.lineWidth = 2 / globalScale
        ctx.stroke()
      }

      ctx.beginPath()
      ctx.arc(x, y, radius, 0, 2 * Math.PI)
      ctx.fillStyle = getNodeColor(node.type)
      ctx.fill()

      ctx.beginPath()
      ctx.arc(x, y, radius, 0, 2 * Math.PI)
      ctx.strokeStyle = canvasColors.background
      ctx.lineWidth = 2 / globalScale
      ctx.stroke()

      const degree = node._degree ?? 0
      const labelScaleThreshold = nodeCount > 28 ? 1.25 : nodeCount > 16 ? 1.08 : 0
      const shouldShowLabel =
        isSelected || labelScaleThreshold === 0 || globalScale >= labelScaleThreshold || degree >= 4

      if (!shouldShowLabel) return

      const fontSize = Math.max(9 / globalScale, 2.4)
      ctx.font = `${fontSize}px "IBM Plex Sans", system-ui, sans-serif`
      ctx.textAlign = "center"
      ctx.textBaseline = "top"
      ctx.fillStyle = canvasColors.labelText
      const label = node.label.length > 26 ? `${node.label.slice(0, 24)}...` : node.label
      ctx.fillText(label, x, y + radius + 3)
    },
    [canvasColors, graphData.nodes.length, selectedNodeKeys]
  )

  const paintLink = useCallback(
    (link: AgentForceLink, ctx: CanvasRenderingContext2D, globalScale: number) => {
      const source = link.source as AgentForceNode
      const target = link.target as AgentForceNode
      if (source?.x == null || source.y == null || target?.x == null || target.y == null) return

      ctx.save()
      ctx.beginPath()
      ctx.moveTo(source.x, source.y)
      ctx.lineTo(target.x, target.y)
      ctx.strokeStyle = canvasColors.linkColor
      ctx.globalAlpha = graphData.links.length > 35 ? 0.26 : 0.36
      ctx.lineWidth = Math.max(0.8 / Math.sqrt(globalScale), 0.45)
      ctx.stroke()

      const dx = target.x - source.x
      const dy = target.y - source.y
      const length = Math.sqrt(dx * dx + dy * dy)
      if (length > 1) {
        const angle = Math.atan2(dy, dx)
        const arrowLen = 5 / globalScale
        const targetRadius = getArtifactNodeRadius(target, graphData.nodes.length)
        const endX = target.x - (dx / length) * (targetRadius + 3)
        const endY = target.y - (dy / length) * (targetRadius + 3)
        ctx.beginPath()
        ctx.moveTo(endX, endY)
        ctx.lineTo(
          endX - arrowLen * Math.cos(angle - 0.45),
          endY - arrowLen * Math.sin(angle - 0.45)
        )
        ctx.lineTo(
          endX - arrowLen * Math.cos(angle + 0.45),
          endY - arrowLen * Math.sin(angle + 0.45)
        )
        ctx.closePath()
        ctx.fillStyle = canvasColors.linkColor
        ctx.fill()
      }

      const showLinkLabel =
        link.type &&
        length > 44 / Math.max(globalScale, 0.1) &&
        (graphData.links.length <= 12 ||
          globalScale >= (graphData.links.length > 35 ? 1.65 : 1.25))

      if (showLinkLabel) {
        const midX = (source.x + target.x) / 2
        const midY = (source.y + target.y) / 2
        const fontSize = Math.max(8 / globalScale, 2)
        const text = link.type.length > 28 ? `${link.type.slice(0, 26)}...` : link.type
        ctx.font = `${fontSize}px "IBM Plex Sans", system-ui, sans-serif`
        const metrics = ctx.measureText(text)
        const padX = 3 / globalScale
        const padY = 2 / globalScale
        ctx.globalAlpha = 0.9
        ctx.fillStyle = canvasColors.labelBg
        ctx.fillRect(
          midX - metrics.width / 2 - padX,
          midY - fontSize / 2 - padY,
          metrics.width + padX * 2,
          fontSize + padY * 2
        )
        ctx.fillStyle = canvasColors.labelText
        ctx.textAlign = "center"
        ctx.textBaseline = "middle"
        ctx.fillText(text, midX, midY)
      }

      ctx.restore()
    },
    [canvasColors, graphData.links.length, graphData.nodes.length]
  )

  return (
    <ArtifactShell
      artifact={artifact}
      exportEnabled={exportEnabled}
      headerActions={artifact.type === "graph" &&
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 px-2 text-xs"
          onClick={openInSpotlight}
          disabled={spotlightKeys.length === 0}
          title="Open these nodes in the main graph spotlight"
        >
          <Crosshair className="mr-1 size-3" />
          Spotlight
        </Button>
      }
    >
      <div
        ref={containerRef}
        className="min-h-[320px] flex-1 overflow-hidden rounded-md border border-border bg-slate-100 dark:bg-slate-950"
      >
        {graphData.nodes.length === 0 ? (
          <SmallEmpty label="No graph nodes returned" />
        ) : (
          <ForceGraph2D
            ref={graphRef as MutableRefObject<ForceGraphMethods<AgentFGNode, AgentFGLink>>}
            graphData={graphData}
            width={dimensions.width}
            height={dimensions.height}
            backgroundColor={canvasColors.background}
            nodeLabel={(node) => { const label = document.createElement("div"); label.textContent = node.label; return label.innerHTML }}
            nodeCanvasObject={paintNode}
            nodePointerAreaPaint={(node: AgentForceNode, color, ctx) => {
              const radius = getArtifactNodeRadius(node, graphData.nodes.length)
              ctx.beginPath()
              ctx.arc(node.x ?? 0, node.y ?? 0, radius + 5, 0, 2 * Math.PI)
              ctx.fillStyle = color
              ctx.fill()
            }}
            linkCanvasObject={paintLink}
            linkDirectionalParticles={0}
            onNodeClick={(node) => { if (artifact.type === "graph") onEntitySelect(node.key) }}
            onEngineStop={() => graphRef.current?.zoomToFit(450, layout.zoomPadding)}
            cooldownTime={layout.cooldownTime}
            warmupTicks={layout.warmupTicks}
            d3AlphaDecay={layout.alphaDecay}
            d3VelocityDecay={layout.velocityDecay}
            enableNodeDrag
          />
        )}
      </div>
      <div className="mt-3 grid shrink-0 grid-cols-2 gap-2 text-xs">
        <Stat label="Nodes" value={graphData.nodes.length} />
        <Stat label="Relationships" value={graphData.links.length} />
      </div>
      <details className="mt-3 max-h-72 shrink-0 overflow-auto text-xs"><summary className="cursor-pointer">All nodes and relationships</summary><ArtifactDataTable data={{ rows: rawNodes }} label={`${artifact.title} nodes`} /><ArtifactDataTable data={{ rows: rawLinks }} label={`${artifact.title} relationships`} /></details>
    </ArtifactShell>
  )
}

function ChartPreview({ artifact }: { artifact: AgentArtifact }) {
  const rows = asArray<Dict>(artifact.data.rows)
  const rawType = valueText(artifact.data.chart_type)
  const chartType = ["bar", "stacked_bar", "line", "area", "pie", "donut", "scatter"].includes(rawType)
    ? rawType
    : "bar"
  const xKey = valueText(artifact.data.x_key)
  const categoryKey = valueText(artifact.data.category_key)
  const valueKey = valueText(artifact.data.value_key)
  const xLabel = valueText(artifact.data.x_label || xKey || categoryKey)
  const yLabel = valueText(artifact.data.y_label || valueKey)
  const series = chartSeries(artifact)
  const chartData = useMemo(
    () =>
      rows.map((row) => {
        const normalized: Dict = { ...row }
        for (const item of series) {
          normalized[item.key] = numericValue(row[item.key])
        }
        if (valueKey) normalized[valueKey] = numericValue(row[valueKey])
        if (xKey && chartType === "scatter") normalized[xKey] = numericValue(row[xKey])
        return normalized
      }),
    [chartType, rows, series, valueKey, xKey]
  )
  const pieData = useMemo(
    () =>
      rows
        .map((row) => ({
          name: valueText(row[categoryKey] || "Unknown"),
          value: numericValue(row[valueKey]) ?? 0,
        }))
        .filter((item) => item.value !== 0),
    [categoryKey, rows, valueKey]
  )

  const axisTick = { fill: "var(--muted-foreground)", fontSize: 11 }
  const tooltipStyle = {
    background: "var(--popover)",
    border: "1px solid var(--border)",
    borderRadius: "8px",
    color: "var(--popover-foreground)",
    fontSize: "12px",
  }

  const chartBody = () => {
    if (rows.length === 0) return <SmallEmpty label="No chart rows returned" />
    if (chartType === "pie" || chartType === "donut") {
      if (!categoryKey || !valueKey || pieData.length === 0) {
        return <SmallEmpty label="No pie chart values returned" />
      }
      return (
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Tooltip contentStyle={tooltipStyle} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Pie
              data={pieData}
              dataKey="value"
              nameKey="name"
              innerRadius={chartType === "donut" ? "52%" : 0}
              outerRadius="78%"
              paddingAngle={chartType === "donut" ? 2 : 1}
              label={({ name, percent }) => `${name} ${((percent ?? 0) * 100).toFixed(0)}%`}
              labelLine={false}
            >
              {pieData.map((_, index) => (
                <Cell key={index} fill={CHART_COLORS[index % CHART_COLORS.length]} />
              ))}
            </Pie>
          </PieChart>
        </ResponsiveContainer>
      )
    }

    if (!xKey || series.length === 0) {
      return <SmallEmpty label="No chart axes returned" />
    }

    if (chartType === "line") {
      return (
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData} margin={{ top: 12, right: 18, left: 4, bottom: 12 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
            <XAxis dataKey={xKey} tick={axisTick} label={xLabel ? { value: xLabel, position: "insideBottom", offset: -8 } : undefined} />
            <YAxis tick={axisTick} width={56} label={yLabel ? { value: yLabel, angle: -90, position: "insideLeft" } : undefined} />
            <Tooltip contentStyle={tooltipStyle} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {series.map((item) => (
              <Line key={item.key} type="monotone" dataKey={item.key} name={item.label} stroke={item.color} strokeWidth={2.2} dot={{ r: 2.8 }} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      )
    }

    if (chartType === "area") {
      return (
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={chartData} margin={{ top: 12, right: 18, left: 4, bottom: 12 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
            <XAxis dataKey={xKey} tick={axisTick} label={xLabel ? { value: xLabel, position: "insideBottom", offset: -8 } : undefined} />
            <YAxis tick={axisTick} width={56} label={yLabel ? { value: yLabel, angle: -90, position: "insideLeft" } : undefined} />
            <Tooltip contentStyle={tooltipStyle} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {series.map((item) => (
              <Area key={item.key} type="monotone" dataKey={item.key} name={item.label} stroke={item.color} fill={item.color} fillOpacity={0.22} strokeWidth={2} />
            ))}
          </AreaChart>
        </ResponsiveContainer>
      )
    }

    if (chartType === "scatter") {
      return (
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 12, right: 18, left: 4, bottom: 12 }}>
            <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
            <XAxis type="number" dataKey="x" name={xLabel || xKey} tick={axisTick} />
            <YAxis type="number" dataKey="y" name={yLabel || series[0]?.label} tick={axisTick} width={56} />
            <Tooltip contentStyle={tooltipStyle} cursor={{ strokeDasharray: "3 3" }} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {series.map((item) => (
              <Scatter
                key={item.key}
                name={item.label}
                fill={item.color}
                data={chartData
                  .map((row) => ({ x: numericValue(row[xKey]), y: numericValue(row[item.key]) }))
                  .filter((point) => point.x !== null && point.y !== null)}
              />
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      )
    }

    return (
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={chartData} margin={{ top: 12, right: 18, left: 4, bottom: 12 }}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
          <XAxis dataKey={xKey} tick={axisTick} label={xLabel ? { value: xLabel, position: "insideBottom", offset: -8 } : undefined} />
          <YAxis tick={axisTick} width={56} label={yLabel ? { value: yLabel, angle: -90, position: "insideLeft" } : undefined} />
          <Tooltip contentStyle={tooltipStyle} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {series.map((item) => (
            <Bar
              key={item.key}
              dataKey={item.key}
              name={item.label}
              fill={item.color}
              radius={chartType === "stacked_bar" ? [0, 0, 0, 0] : [4, 4, 0, 0]}
              stackId={chartType === "stacked_bar" ? item.stack || "total" : undefined}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
    )
  }

  return chartBody()
}

function ChartArtifact({
  artifact,
  exportEnabled,
}: {
  artifact: AgentArtifact
  exportEnabled: boolean
}) {
  const rows = asArray<Dict>(artifact.data.rows)
  const rawType = valueText(artifact.data.chart_type)
  const chartType = ["bar", "stacked_bar", "line", "area", "pie", "donut", "scatter"].includes(rawType)
    ? rawType
    : "bar"
  const valueKey = valueText(artifact.data.value_key)
  const series = chartSeries(artifact)

  return (
    <ArtifactShell artifact={artifact} exportEnabled={exportEnabled}>
      <div className="flex min-h-0 flex-1 flex-col gap-3">
        <div className="grid shrink-0 grid-cols-3 gap-2 text-xs">
          <Stat label="Type" value={chartType.replace("_", " ")} />
          <Stat label="Rows" value={rows.length} />
          <Stat label="Series" value={Math.max(series.length, valueKey ? 1 : 0)} />
        </div>
        <AgentArtifactNotes artifact={artifact} />
        <div className="min-h-[360px] flex-1 rounded-md bg-muted/20 p-3 text-muted-foreground">
          <ChartPreview artifact={artifact} />
        </div>
      </div>
    </ArtifactShell>
  )
}

function ReportArtifact({ artifact, artifacts, exportEnabled, onEntitySelect }: {
  artifact: AgentArtifact; artifacts: AgentArtifact[]; exportEnabled: boolean; onEntitySelect: (key: string) => void
}) {
  return <ArtifactShell artifact={artifact} exportEnabled={exportEnabled}>
    <ArtifactReportDocument artifact={artifact} renderEmbed={(embed, index) => <ReportEmbedBlock key={valueText(embed.artifact_id) || index} embed={embed} artifacts={artifacts} onEntitySelect={onEntitySelect} />} />
  </ArtifactShell>
}

function ReportEmbedBlock({
  embed,
  artifacts,
  onEntitySelect,
  ancestors = [],
}: {
  embed: Dict
  artifacts: AgentArtifact[]
  onEntitySelect: (key: string) => void
  ancestors?: Dict[]
}) {
  const artifact = reportEmbeddedArtifact(embed, artifacts)
  const caption = valueText(embed.caption).trim()

  if (!artifact) {
    return (
      <figure className="border-y border-border/70 py-3">
        <figcaption className="text-xs font-medium text-muted-foreground">
          {valueText(embed.title || "Referenced artifact")}
        </figcaption>
        <p className="mt-1 text-xs text-muted-foreground">
          {valueText(embed.reason || "This embedded artifact is not available in the report snapshot.")}
        </p>
      </figure>
    )
  }

  if (ancestors.includes(artifact.data)) return <p className="my-3 text-xs text-muted-foreground">{artifact.title} refers back to an enclosing artifact. Open its saved version from the artifact library.</p>
  const renderNested = (next: Dict, index: number) => <ReportEmbedBlock key={index} embed={next} artifacts={artifacts} onEntitySelect={onEntitySelect} ancestors={[...ancestors, artifact.data]} />
  if (artifact.type === "report") return <figure className="my-4"><ArtifactReportDocument artifact={artifact} renderEmbed={renderNested} /></figure>
  if (artifact.type === "graph" || artifact.type === "diagram") {
    return (
      <ReportGraphEmbed
        artifact={artifact}
        caption={caption}
        onEntitySelect={onEntitySelect}
      />
    )
  }

  if (artifact.type === "chart") {
    return (
      <ReportChartEmbed
        artifact={artifact}
        caption={caption}
      />
    )
  }

  if (artifact.type === "map") return <div className="my-3 h-[38rem]"><MapArtifact artifact={artifact} exportEnabled={false} onEntitySelect={onEntitySelect} /></div>
  if (["interactive", "presentation", "workbook"].includes(artifact.type)) return <figure className="my-4"><figcaption className="mb-2 text-xs font-medium">{artifact.title}</figcaption><ExtendedArtifact artifact={artifact} renderEmbed={renderNested} /></figure>
  return (
    <ReportTableEmbed
      artifact={artifact}
      caption={caption}
      onEntitySelect={onEntitySelect}
    />
  )
}

function ReportChartEmbed({
  artifact,
  caption,
}: {
  artifact: AgentArtifact
  caption: string
}) {
  const rows = asArray<Dict>(artifact.data.rows)
  const chartType = valueText(artifact.data.chart_type || "chart").replace("_", " ")

  return (
    <figure className="border-y border-border/70 py-3">
      <figcaption className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="font-semibold text-foreground">Chart: {artifact.title}</span>
        <span className="text-muted-foreground">
          {chartType} · {rows.length} rows
        </span>
      </figcaption>
      {caption && <p className="mt-1 text-xs leading-5 text-muted-foreground">{caption}</p>}
      <div className="mt-3 h-80 rounded-md bg-muted/20 p-3 text-muted-foreground">
        <ChartPreview artifact={artifact} />
      </div>
    </figure>
  )
}

function ReportTableEmbed({ artifact, caption, onEntitySelect }: { artifact: AgentArtifact; caption: string; onEntitySelect: (key: string) => void }) {
  return <figure className="border-y border-border/70 py-3">
    <figcaption className="mb-3 text-xs font-semibold">Table: {artifact.title}</figcaption>
    {caption && <p className="mb-3 text-xs text-muted-foreground">{caption}</p>}
    <ArtifactDataTable data={artifact.data} label={artifact.title} onRowSelect={(row) => { const key = entityKeyFromRecord(row); if (key) onEntitySelect(key) }} />
  </figure>
}

function ReportGraphEmbed({
  artifact,
  caption,
  onEntitySelect,
}: {
  artifact: AgentArtifact
  caption: string
  onEntitySelect: (key: string) => void
}) {
  const rawNodes = asArray<Dict>(artifact.data.nodes)
  const rawLinks = asArray<Dict>(artifact.data.links)
  const nodes = rawNodes.map((node, index) => {
    const key = valueText(node.key || node.id || `node-${index}`)
    return {
      key,
      label: valueText(node.name || node.label || key),
      type: valueText(node.type || "entity").toLowerCase(),
    }
  })
  const endpointLookup = new Map<string, string>()
  nodes.forEach((node) => {
    endpointLookup.set(node.key, node.key)
    endpointLookup.set(node.label, node.key)
  })
  const links = rawLinks
    .map((link) => ({
      source: endpointLookup.get(valueText(link.source)) ?? valueText(link.source),
      target: endpointLookup.get(valueText(link.target)) ?? valueText(link.target),
    }))
    .filter((link) => endpointLookup.has(link.source) && endpointLookup.has(link.target))

  const width = Math.max(560, nodes.length * 25)
  const height = Math.max(230, nodes.length * 18)
  const centerX = width / 2
  const centerY = height / 2
  const radius = nodes.length <= 2 ? 54 : Math.min(width, height) / 2 - 65
  const positions = new Map(
    nodes.map((node, index) => {
      if (nodes.length === 1) return [node.key, { x: centerX, y: centerY }]
      const angle = -Math.PI / 2 + (index / nodes.length) * Math.PI * 2
      return [
        node.key,
        {
          x: centerX + Math.cos(angle) * radius,
          y: centerY + Math.sin(angle) * radius,
        },
      ]
    })
  )

  return (
    <figure className="border-y border-border/70 py-3">
      <figcaption className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="font-semibold text-foreground">Graph: {artifact.title}</span>
        <span className="text-muted-foreground">
          {rawNodes.length} nodes, {rawLinks.length} relationships
        </span>
      </figcaption>
      {caption && <p className="mt-1 text-xs leading-5 text-muted-foreground">{caption}</p>}
      {nodes.length === 0 ? (
        <div className="mt-3">
          <SmallEmpty label="No embedded graph nodes" />
        </div>
      ) : (
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="mt-3 h-56 w-full rounded-md bg-muted/25"
          role="img"
          aria-label={`Embedded graph ${artifact.title}`}
        >
          {links.map((link, index) => {
            const source = positions.get(link.source)
            const target = positions.get(link.target)
            if (!source || !target) return null
            return (
              <line
                key={`${link.source}-${link.target}-${index}`}
                x1={source.x}
                y1={source.y}
                x2={target.x}
                y2={target.y}
                stroke="currentColor"
                strokeOpacity="0.2"
                strokeWidth="1.4"
                className="text-muted-foreground"
              />
            )
          })}
          {nodes.map((node) => {
            const position = positions.get(node.key) ?? { x: centerX, y: centerY }
            const shortLabel = node.label.length > 22 ? `${node.label.slice(0, 20)}...` : node.label
            return (
              <g
                key={node.key}
                role={artifact.type === "graph" ? "button" : undefined}
                tabIndex={artifact.type === "graph" ? 0 : undefined}
                aria-label={node.label}
                className={artifact.type === "graph" ? "cursor-pointer outline-none" : ""}
                onClick={() => { if (artifact.type === "graph") onEntitySelect(node.key) }}
                onKeyDown={(event) => {
                  if (artifact.type === "graph" && (event.key === "Enter" || event.key === " ")) {
                    event.preventDefault()
                    onEntitySelect(node.key)
                  }
                }}
              >
                <title>{node.label}</title>
                <circle
                  cx={position.x}
                  cy={position.y}
                  r="10"
                  fill={getNodeColor(node.type)}
                  stroke="currentColor"
                  strokeOpacity="0.2"
                  strokeWidth="1.5"
                />
                <text
                  x={position.x}
                  y={position.y + 23}
                  textAnchor="middle"
                  className="fill-muted-foreground text-[10px]"
                >
                  {shortLabel}
                </text>
              </g>
            )
          })}
        </svg>
      )}
      <details className="mt-3 text-xs"><summary className="cursor-pointer">All nodes and relationships</summary><ArtifactDataTable data={{ rows: rawNodes }} label={`${artifact.title} nodes`} /><ArtifactDataTable data={{ rows: rawLinks }} label={`${artifact.title} relationships`} /></details>
    </figure>
  )
}

function TableArtifact({ artifact, exportEnabled, onEntitySelect }: { artifact: AgentArtifact; exportEnabled: boolean; onEntitySelect: (key: string) => void }) {
  return <ArtifactShell artifact={artifact} exportEnabled={exportEnabled}>
    <AgentArtifactNotes artifact={artifact} />
    <div className="min-h-0 flex-1 overflow-auto"><ArtifactDataTable data={artifact.data} label={artifact.title} onRowSelect={(row) => { const key = entityKeyFromRecord(row); if (key) onEntitySelect(key) }} /></div>
  </ArtifactShell>
}

function MapArtifact({
  artifact,
  exportEnabled,
  onEntitySelect,
}: {
  artifact: AgentArtifact
  exportEnabled: boolean
  onEntitySelect: (key: string) => void
}) {
  const { id: caseId } = useParams()
  const navigate = useNavigate()
  const locations = asArray<Dict>(artifact.data.locations ?? artifact.data.points ?? artifact.data.rows)
    .map((location): Dict => ({ ...location, name: location.name ?? location.label,
      latitude: location.latitude ?? location.lat, longitude: location.longitude ?? location.lng ?? location.lon }))
  // XF-12: a phone point carries its rec:// link and opens its record; an entity opens in the graph.
  const open = (raw: Dict) => {
    const rec = typeof raw.rec === "string" ? raw.rec.replace(/^rec:\/\//, "") : ""
    if (rec && caseId) return navigate(`/cases/${encodeURIComponent(caseId)}/records/${encodeURIComponent(rec)}`)
    const key = entityKeyFromRecord(raw)
    if (key) onEntitySelect(key)
  }
  const coords = locations
    .map((location) => ({
      raw: location,
      latitude: Number(location.latitude),
      longitude: Number(location.longitude),
    }))
    .filter((location) => location.raw.latitude != null && location.raw.longitude != null
      && Number.isFinite(location.latitude) && Number.isFinite(location.longitude)
      && Math.abs(location.latitude) <= 90 && Math.abs(location.longitude) <= 180)

  const minLat = coords.length ? Math.min(...coords.map((location) => location.latitude)) : 0
  const maxLat = coords.length ? Math.max(...coords.map((location) => location.latitude)) : 1
  const minLng = coords.length ? Math.min(...coords.map((location) => location.longitude)) : 0
  const maxLng = coords.length ? Math.max(...coords.map((location) => location.longitude)) : 1
  const latSpan = Math.max(maxLat - minLat, 0.001)
  const lngSpan = Math.max(maxLng - minLng, 0.001)

  return (
    <ArtifactShell artifact={artifact} exportEnabled={exportEnabled}>
      <AgentArtifactNotes artifact={artifact} />
      <div className="relative min-h-[320px] flex-1 overflow-hidden rounded-md border border-border bg-slate-950">
        <div className="absolute inset-0 opacity-30 [background-image:linear-gradient(rgba(255,255,255,.18)_1px,transparent_1px),linear-gradient(90deg,rgba(255,255,255,.18)_1px,transparent_1px)] [background-size:32px_32px]" />
        {coords.map((location, index) => {
          const left = maxLng === minLng ? 50 : ((location.longitude - minLng) / lngSpan) * 86 + 7
          const top = maxLat === minLat ? 50 : 93 - ((location.latitude - minLat) / latSpan) * 86
          return (
            <UiTooltip key={valueText(location.raw.key || index)}>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  className="absolute size-3 rounded-full bg-amber-400 shadow-[0_0_0_4px_rgba(227,59,76,.22)] outline-none ring-offset-2 ring-offset-slate-950 transition-transform hover:scale-125 focus-visible:ring-2 focus-visible:ring-amber-300"
                  style={{ left: `${left}%`, top: `${top}%` }}
                  aria-label={`Location ${index + 1}: ${valueText(location.raw.name || location.raw.key || "Unnamed location")}`}
                  onClick={() => open(location.raw)}
                />
              </TooltipTrigger>
              <TooltipContent>{`Location ${index + 1}: ${valueText(location.raw.name || location.raw.key || "Unnamed location")}`}</TooltipContent>
            </UiTooltip>
          )
        })}
      </div>
      <div className="mt-3 grid max-h-44 shrink-0 grid-cols-1 gap-2 overflow-y-auto pr-1">
        {locations.map((location, index) => {
          const key = entityKeyFromRecord(location)
          return (
            <button
              key={valueText(location.key || index)}
              type="button"
              onClick={() => open(location)}
              className={cn(
                "rounded-md border border-border px-3 py-2 text-left text-xs",
                key && "hover:border-amber-400/70 hover:bg-amber-50/40 dark:hover:bg-amber-500/10"
              )}
            >
              <div className="font-medium text-foreground">
                {valueText(location.name || location.key || "Unnamed location")}
              </div>
              <div className="mt-0.5 text-muted-foreground">
                {valueText(location.latitude)}, {valueText(location.longitude)}
              </div>
            </button>
          )
        })}
      </div>
    </ArtifactShell>
  )
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-md border border-border bg-muted/30 px-3 py-2">
      <div className="text-[11px] uppercase tracking-wide text-muted-foreground">
        {label}
      </div>
      <div className="mt-0.5 text-sm font-semibold text-foreground">
        {value}
      </div>
    </div>
  )
}

function SmallEmpty({ label }: { label: string }) {
  return (
    <div className="rounded-md border border-dashed border-border p-4 text-center text-xs text-muted-foreground">
      {label}
    </div>
  )
}
