import { useRef, useEffect, useLayoutEffect, useCallback, useMemo, useState } from "react"
import { useEdgeWindow, windowStyle } from "../stores/edge-window.store"
import { REFIT_MAX_ZOOM, refitNeeded } from "../lib/refit"
import { isLitLink, litPairs, usePairHighlight } from "../stores/pair-highlight.store"
import ForceGraph2D, {
  type ForceGraphMethods,
  type NodeObject,
  type LinkObject,
} from "react-force-graph-2d"
import { useGraphStore } from "@/stores/graph.store"
import { getNodeColor, getCanvasColors } from "@/lib/theme"
import { useTheme } from "@/lib/theme-context"
import type { GraphData } from "@/types/graph.types"
import type { LayoutMessage } from "../lib/warmup-layout"
import { normaliseLinks, registerCanvasGraphSource } from "../lib/graph-snapshot"
import { linkEndKey, nearestLink } from "../lib/edge-hit"
import { relationshipMarkKey, useSignificantManifest } from "@/features/significant/hooks/use-significant"
import { GraphEdgeMenu, type EdgeMenuState } from "./GraphEdgeMenu"

/** A relationship marked significant (GR-01): drawn amber and heavier, and kept at every zoom. */
export const SIGNIFICANT_EDGE_COLOR = "#d97706"
/** The People in contact panel's pair on the canvas (lx-graphclarity B4): a blue apart from the significant amber. */
export const PAIR_HIGHLIGHT_COLOR = "#0ea5e9"

/* ------------------------------------------------------------------ */
/*  Types for react-force-graph-2d                                     */
/* ------------------------------------------------------------------ */

interface FGNode {
  id: string
  key: string
  label: string
  type: string
  confidence?: number
  community_id?: number
  mentioned?: boolean
  _degree?: number
}

interface FGLink {
  source: string
  target: string
  type: string
  weight?: number
}

type ForceNode = NodeObject<FGNode>
type ForceLink = LinkObject<FGNode, FGLink>

const EMPTY_GRAPH: { nodes: ForceNode[]; links: ForceLink[] } = { nodes: [], links: [] }

// Links have no click or hover action, so nothing is drawn for them on the hidden
// hit-test canvas. Without this, force-graph strokes every link there on every frame
// (89,862 on BNB2: about 6 s of a 25 s arranging trace). A click on a link line now
// counts as a click on the background.
const NO_LINK_POINTER_AREA = () => {}

// While a large graph is arranged, positions in between are drawn only after the page has been free for
// this many times the length of the previous drawing (the page is then blocked at most 1/(1+4) = 20% of
// the time by these drawings).
const DRAW_IDLE_FACTOR = 4

/* ------------------------------------------------------------------ */
/*  Props                                                              */
/* ------------------------------------------------------------------ */

interface GraphCanvasProps {
  data: GraphData
  caseId: string
  graphRef?: React.MutableRefObject<ForceGraphMethods | undefined>
  /**
   * Told the true steps of a large graph's layout while it is arranged (null once done), for the page's loading
   * panel. Without it the canvas says it on its own ("Arranging N nodes… step k of 50").
   */
  onLayoutProgress?: (progress: { step: string; done: number; total: number } | null) => void
  /** Set to a reader of the nodes and links as drawn now, with the positions the engine gives them (Corroborate's lasso). */
  drawnRef?: React.MutableRefObject<(() => { nodes: unknown[]; links: unknown[] }) | null>
}

/* ------------------------------------------------------------------ */
/*  Component                                                          */
/* ------------------------------------------------------------------ */

export function GraphCanvas({ data, caseId, graphRef: externalRef, onLayoutProgress, drawnRef }: GraphCanvasProps) {
  const { relationshipKeySet: significantLinks } = useSignificantManifest(caseId)
  const [edgeMenu, setEdgeMenu] = useState<EdgeMenuState | null>(null)
  const closeEdgeMenu = useCallback(() => setEdgeMenu(null), [])
  const containerRef = useRef<HTMLDivElement>(null)
  const internalRef = useRef<ForceGraphMethods<FGNode, FGLink> | undefined>(undefined)
  const fgRef = externalRef ?? internalRef
  const [dimensions, setDimensions] = useState({ width: 800, height: 600 })
  const hasZoomedToFit = useRef(false)
  const fittedCount = useRef(0)

  const {
    selectedNodeKeys,
    selectNodes,
    addToSelection,
    hiddenNodeKeys,
    pinnedNodeKeys,
    linkDistance,
    chargeStrength,
    centerStrength,
    showRelationshipLabels,
    selectionMode,
    openContextMenu,
  } = useGraphStore()

  const { theme } = useTheme()
  const isDark =
    theme === "dark" ||
    (theme === "system" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches)
  const canvasColors = getCanvasColors(isDark)

  const [hoveredNode, setHoveredNode] = useState<string | null>(null)

  /* ---- Drag selection state ---- */
  const [dragStart, setDragStart] = useState<{ x: number; y: number } | null>(null)
  const [dragEnd, setDragEnd] = useState<{ x: number; y: number } | null>(null)
  const isDraggingRef = useRef(false)
  const [isDraggingState, setIsDraggingState] = useState(false)

  /* ---- Resize observer ---- */
  useEffect(() => {
    const el = containerRef.current
    if (!el) return
    const ro = new ResizeObserver((entries) => {
      const { width, height } = entries[0].contentRect
      if (width > 0 && height > 0) setDimensions({ width, height })
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  /* ---- Build force-graph data with degree calc ---- */
  const fgData = useMemo(() => {
    const visibleNodes = data.nodes.filter((n) => !hiddenNodeKeys.has(n.key))
    const visibleKeys = new Set(visibleNodes.map((n) => n.key))

    const degreeCounts = new Map<string, number>()
    for (const e of data.edges) {
      if (visibleKeys.has(e.source) && visibleKeys.has(e.target)) {
        degreeCounts.set(e.source, (degreeCounts.get(e.source) ?? 0) + 1)
        degreeCounts.set(e.target, (degreeCounts.get(e.target) ?? 0) + 1)
      }
    }

    const nodes: ForceNode[] = visibleNodes.map((n) => {
      const isPinned = pinnedNodeKeys.has(n.key)
      return {
        id: n.key,
        key: n.key,
        label: n.label,
        type: n.type,
        confidence: n.confidence,
        community_id: n.community_id,
        mentioned: n.mentioned,
        _degree: degreeCounts.get(n.key) ?? 0,
        ...(isPinned && n.x != null && n.y != null
          ? { fx: n.x, fy: n.y }
          : {}),
      }
    })

    const links: ForceLink[] = data.edges
      .filter((e) => visibleKeys.has(e.source) && visibleKeys.has(e.target))
      .map((e) => ({
        source: e.source,
        target: e.target,
        type: e.type,
        weight: e.weight,
      }))

    return { nodes, links }
  }, [data, hiddenNodeKeys, pinnedNodeKeys])

  // A snapshot keeps where each node sits on screen: the layout writes x/y onto these node objects in place.
  const fgDataRef = useRef(fgData)
  useEffect(() => {
    fgDataRef.current = fgData
  }, [fgData])
  useEffect(
    () =>
      registerCanvasGraphSource(() => ({
        nodes: fgDataRef.current.nodes.map((n) => ({ key: String(n.key), x: n.x, y: n.y })),
        links: normaliseLinks(fgDataRef.current.links),
      })),
    [],
  )

  /* ---- Adaptive force simulation tuning ---- */
  const nodeCount = fgData.nodes.length
  const isLargeGraph = nodeCount > 500
  const simAlphaDecay = isLargeGraph ? 0.05 : 0.02
  const simVelocityDecay = isLargeGraph ? 0.5 : 0.3
  const simCooldownTime = isLargeGraph ? 1500 : 3000
  const simWarmupTicks = isLargeGraph ? 50 : 0

  /* ---- Large graphs: warm-up layout steps in a worker ---- */
  // The warm-up steps of a large graph block the page in one piece before anything is drawn (BNB2,
  // 35,693 nodes: 31 s on the server's test browser). A worker runs the same steps. It sends the
  // positions reached so far about once a second; the canvas draws them without stepping the layout
  // itself (no steps on the page, no dragging) and says the graph is still being arranged. When the
  // worker has run every step the canvas takes its final positions and settles as before. Until the
  // first positions arrive the canvas is empty: a previous graph left on it could be clicked, for a
  // hidden node or another case. Without a worker the canvas warms up itself, as before.
  const [workerLayout, setWorkerLayout] = useState<{
    data: typeof fgData
    phase: "arranging" | "laidOut" | "onPage"
    step: number
    // the graph object handed to the canvas: a new one makes the canvas start its layout afresh
    shown: typeof fgData
  } | null>(null)
  useEffect(() => {
    if (!isLargeGraph) return
    let worker: Worker
    try {
      worker = new Worker(new URL("../lib/warmup-layout.worker.ts", import.meta.url), { type: "module" })
    } catch {
      setWorkerLayout({ data: fgData, phase: "onPage", step: 0, shown: fgData })
      return
    }
    worker.onmessage = (event: MessageEvent<LayoutMessage>) => {
      const { positions, step, done } = event.data
      fgData.nodes.forEach((node, i) => {
        node.x = positions[i * 4]
        node.y = positions[i * 4 + 1]
        node.vx = positions[i * 4 + 2]
        node.vy = positions[i * 4 + 3]
      })
      setWorkerLayout({ data: fgData, phase: done ? "laidOut" : "arranging", step, shown: fgData })
      if (done) worker.terminate()
    }
    worker.onerror = () => {
      // positions already drawn are dropped and the canvas warms up from fresh starting positions, as
      // before; the new graph object makes it start afresh even when the arranged graph is on show
      fgData.nodes.forEach((node) => {
        delete node.x
        delete node.y
        delete node.vx
        delete node.vy
      })
      setWorkerLayout({ data: fgData, phase: "onPage", step: 0, shown: { ...fgData } })
      worker.terminate()
    }
    const { linkDistance, chargeStrength, centerStrength } = useGraphStore.getState()
    worker.postMessage({
      nodes: fgData.nodes.map((n) => ({ id: n.id, fx: n.fx, fy: n.fy })),
      links: fgData.links.map((l) => ({ source: l.source, target: l.target })),
      params: {
        ticks: simWarmupTicks,
        alphaDecay: simAlphaDecay,
        velocityDecay: simVelocityDecay,
        linkDistance,
        chargeStrength,
        centerStrength,
      },
    })
    return () => worker.terminate()
    // the force settings are read when the layout starts; changing them later reheats the canvas (below)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fgData, isLargeGraph])
  const currentLayout = isLargeGraph && workerLayout?.data === fgData ? workerLayout : null
  const shownData = isLargeGraph ? (currentLayout?.shown ?? EMPTY_GRAPH) : fgData
  if (drawnRef) drawnRef.current = () => shownData
  const shownWarmupTicks = isLargeGraph && currentLayout?.phase !== "onPage" ? 0 : simWarmupTicks
  const layingOut = isLargeGraph && (!currentLayout || currentLayout.phase === "arranging")
  const arranging = currentLayout?.phase === "arranging"
  const arrangedSteps = arranging ? currentLayout.step : 0
  const arrangedNodes = fgData.nodes.length
  // Before paint, so the panel never closes between the graph arriving and its layout starting.
  useLayoutEffect(() => {
    if (!onLayoutProgress) return
    onLayoutProgress(
      layingOut
        ? { step: `Arranging ${arrangedNodes.toLocaleString("en-US")} items`, done: arrangedSteps, total: simWarmupTicks }
        : null
    )
  }, [onLayoutProgress, layingOut, arrangedSteps, arrangedNodes, simWarmupTicks])
  useEffect(() => (onLayoutProgress ? () => onLayoutProgress(null) : undefined), [onLayoutProgress])

  // Draw positions the worker sends without stepping the layout on the page (cooldownTicks 0 stops the
  // engine after one frame); when it has finished, run the canvas's own settling from the worker's final
  // positions, as a fresh graph does. One drawing of a large graph blocks the page for as long as it
  // takes (BNB2 on the server's test browser: 2-3 s), and the worker sends positions about once a
  // second, so drawing every set kept the page blocked almost the whole time it was being arranged. The
  // first and the final positions are always drawn; a set in between is drawn only once the previous
  // drawing has finished and the page has had DRAW_IDLE_FACTOR times its length free. Every set is still
  // written to the nodes, so a pan or zoom shows the latest.
  const layoutStep = currentLayout?.step
  const layoutPhase = currentLayout?.phase
  const drawTiming = useRef<{ requestedAt: number | null; lastMs: number; lastEnd: number }>({
    requestedAt: null,
    lastMs: 0,
    lastEnd: 0,
  })
  useEffect(() => {
    if (layoutPhase !== "arranging" && layoutPhase !== "laidOut") return
    const timing = drawTiming.current
    const now = performance.now()
    const first = layoutPhase === "arranging" && layoutStep === 0
    // a hidden page draws no frames: asking then would count the hidden time as one drawing's length
    const idleEnough =
      typeof document !== "undefined" && document.visibilityState !== "hidden" &&
      timing.requestedAt === null && now - timing.lastEnd >= DRAW_IDLE_FACTOR * timing.lastMs
    if (layoutPhase === "laidOut" || first || idleEnough) {
      timing.requestedAt = now
      fgRef.current?.d3ReheatSimulation()
    }
  }, [layoutStep, layoutPhase, fgRef])
  const handleRenderFramePost = useCallback(() => {
    const timing = drawTiming.current
    if (timing.requestedAt === null) return
    const now = performance.now()
    timing.lastMs = now - timing.requestedAt
    timing.lastEnd = now
    timing.requestedAt = null
  }, [])

  /* ---- Apply force parameters ---- */
  useEffect(() => {
    const fg = fgRef.current
    if (!fg) return
    fg.d3Force("link")?.distance(linkDistance)
    fg.d3Force("charge")?.strength(chargeStrength)
    fg.d3Force("center")?.strength(centerStrength)
    fg.d3ReheatSimulation()
  }, [linkDistance, chargeStrength, centerStrength, fgRef])

  /* ---- Auto zoom-to-fit on first data load ---- */
  const handleEngineStop = useCallback(() => {
    if (arranging) return // zoom to the arranged graph, not to its first positions
    if (!hasZoomedToFit.current && fgRef.current && shownData.nodes.length > 0) {
      hasZoomedToFit.current = true
      fittedCount.current = shownData.nodes.length
      setTimeout(() => fgRef.current?.zoomToFit(400, 50), 100)
    } else if (hasZoomedToFit.current && fgRef.current && refitNeeded(fittedCount.current, shownData.nodes.length)) {
      // a filter left a few items of many (or gave the many back): without this they stay dots at the old zoom
      fittedCount.current = shownData.nodes.length
      fgRef.current.zoomToFit(0, 50)
      if (fgRef.current.zoom() > REFIT_MAX_ZOOM) fgRef.current.zoom(REFIT_MAX_ZOOM)
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shownData.nodes.length, arranging])

  // the People in contact panel's pair under the pointer or chosen there (lx-graphclarity B4)
  const pairHover = usePairHighlight((st) => st.hover)
  const pairChosen = usePairHighlight((st) => st.chosen)
  const lit = useMemo(() => litPairs(pairHover, pairChosen), [pairHover, pairChosen])

  /* ---- Custom node renderer with LOD tiers ---- */
  const paintNode = useCallback(
    (node: ForceNode, ctx: CanvasRenderingContext2D, globalScale: number) => {
      const x = node.x ?? 0
      const y = node.y ?? 0

      /* ---- Node rendering with LOD ---- */
      const isSelected = selectedNodeKeys.has(node.key)
      const isHovered = hoveredNode === node.key

      // Size by degree, scaled by confidence
      const baseSz = 4 + Math.min((node._degree ?? 0) * 0.8, 12)
      const confFactor = node.confidence != null ? 0.7 + node.confidence * 1.3 : 1
      const sz = baseSz * confFactor

      // Opacity based on mentioned flag
      const alpha = node.mentioned === false ? 0.45 : 1.0
      const color = getNodeColor(node.type)

      // a person in the pair the People in contact panel points at: a wide ring at every zoom
      if (lit.nodes.has(node.key)) {
        ctx.globalAlpha = 1
        ctx.beginPath()
        ctx.arc(x, y, sz + 4 / Math.min(globalScale, 1), 0, 2 * Math.PI)
        ctx.strokeStyle = PAIR_HIGHLIGHT_COLOR
        ctx.lineWidth = 3 / globalScale
        ctx.stroke()
      }
      ctx.globalAlpha = alpha

      /* LOD: Dots tier (globalScale < 0.3) — circle only */
      if (globalScale < 0.3) {
        ctx.beginPath()
        ctx.arc(x, y, sz, 0, 2 * Math.PI)
        ctx.fillStyle = color
        ctx.fill()

        // Still show selection ring even at low zoom
        if (isSelected) {
          ctx.beginPath()
          ctx.arc(x, y, sz + 2.5, 0, 2 * Math.PI)
          ctx.strokeStyle = canvasColors.selectionStroke
          ctx.lineWidth = 2 / globalScale
          ctx.stroke()
        }

        ctx.globalAlpha = 1.0
        return
      }

      /* LOD: Compact tier (globalScale 0.3–1.0) — circle + selective labels */
      if (globalScale < 1.0) {
        // Selection ring
        if (isSelected) {
          ctx.beginPath()
          ctx.arc(x, y, sz + 2.5, 0, 2 * Math.PI)
          ctx.strokeStyle = canvasColors.selectionStroke
          ctx.lineWidth = 2 / globalScale
          ctx.stroke()
        }

        // Node circle
        ctx.beginPath()
        ctx.arc(x, y, sz, 0, 2 * Math.PI)
        ctx.fillStyle = color
        ctx.fill()

        // Label only for high-degree, selected, or hovered nodes
        const showLabel = (node._degree ?? 0) > 5 || isSelected || isHovered
        if (showLabel) {
          const fontSize = Math.max(10 / globalScale, 2)
          ctx.font = `${fontSize}px "IBM Plex Sans", system-ui, sans-serif`
          ctx.textAlign = "center"
          ctx.textBaseline = "top"
          ctx.fillStyle = canvasColors.labelText
          const label = node.label.length > 20 ? node.label.slice(0, 18) + "..." : node.label
          ctx.fillText(label, x, y + sz + 2)
        }

        ctx.globalAlpha = 1.0
        return
      }

      /* LOD: Full tier (globalScale >= 1.0) — everything */

      // Selection ring
      if (isSelected) {
        ctx.beginPath()
        ctx.arc(x, y, sz + 2.5, 0, 2 * Math.PI)
        ctx.strokeStyle = canvasColors.selectionStroke
        ctx.lineWidth = 2 / globalScale
        ctx.stroke()
      }

      // Hover ring
      if (isHovered && !isSelected) {
        ctx.beginPath()
        ctx.arc(x, y, sz + 2, 0, 2 * Math.PI)
        ctx.strokeStyle = canvasColors.hoverStroke
        ctx.lineWidth = 1.5 / globalScale
        ctx.stroke()
      }

      // Node circle
      ctx.beginPath()
      ctx.arc(x, y, sz, 0, 2 * Math.PI)
      ctx.fillStyle = color
      ctx.fill()

      // Label
      const fontSize = Math.max(10 / globalScale, 2)
      ctx.font = `${fontSize}px "IBM Plex Sans", system-ui, sans-serif`
      ctx.textAlign = "center"
      ctx.textBaseline = "top"
      ctx.fillStyle = canvasColors.labelText
      const label =
        node.label.length > 20
          ? node.label.slice(0, 18) + "..."
          : node.label
      ctx.fillText(label, x, y + sz + 2)

      ctx.globalAlpha = 1.0
    },
    [selectedNodeKeys, hoveredNode, canvasColors, lit]
  )

  const edgeWindow = useEdgeWindow((st) => st.window)
  const edgeCounts = useEdgeWindow((st) => st.counts)

  /* ---- Custom link renderer with LOD tiers ---- */
  const paintLink = useCallback(
    (link: ForceLink, ctx: CanvasRenderingContext2D, globalScale: number) => {
      const src = link.source as ForceNode
      const tgt = link.target as ForceNode
      if (!src?.x || !tgt?.x) return
      const marked = significantLinks.size > 0 &&
        significantLinks.has(relationshipMarkKey(String(src.key ?? ""), link.type, String(tgt.key ?? "")))

      const litLink = isLitLink(link.type, String(src.id ?? ""), String(tgt.id ?? ""), lit.links)
      if (litLink) {
        // the pair the People in contact panel points at: drawn at every zoom, over the usual line
        ctx.beginPath()
        ctx.moveTo(src.x, src.y!)
        ctx.lineTo(tgt.x, tgt.y!)
        ctx.strokeStyle = PAIR_HIGHLIGHT_COLOR
        ctx.lineWidth = 4 / Math.sqrt(globalScale)
        ctx.globalAlpha = 1
        ctx.setLineDash([])
        ctx.stroke()
        ctx.globalAlpha = 1.0
        return
      }

      /* LOD: skip links entirely at very low zoom (a significant one is still drawn) */
      if (globalScale < 0.3 && !marked) return

      // the Graph time slider (03 14.3): a phone pair's edge restyled from its count in the window
      const ws = windowStyle(link.type, String(src.id ?? ""), String(tgt.id ?? ""), edgeWindow, edgeCounts)
      const baseWidth = Math.max(0.5, (link.weight ?? 1) * 0.8) * (ws?.widthFactor ?? 1)
      const width = (marked ? Math.max(2, baseWidth * 2.5) : baseWidth) / Math.sqrt(globalScale)
      const linkColor = marked ? SIGNIFICANT_EDGE_COLOR : canvasColors.linkColor

      ctx.beginPath()
      ctx.moveTo(src.x, src.y!)
      ctx.lineTo(tgt.x, tgt.y!)
      ctx.strokeStyle = linkColor
      ctx.lineWidth = width
      ctx.globalAlpha = marked ? 0.95 : (ws?.alpha ?? 0.4)
      ctx.setLineDash(ws?.dashed ? [4 / globalScale, 3 / globalScale] : [])
      ctx.stroke()
      ctx.setLineDash([])

      /* LOD: Thin lines only (globalScale 0.3–0.6) — no arrows, no labels */
      if (globalScale < 0.6) {
        ctx.globalAlpha = 1.0
        return
      }

      /* Full detail (globalScale >= 0.6) — arrows + labels */

      // Arrowhead
      const dx = tgt.x - src.x
      const dy = tgt.y! - src.y!
      const len = Math.sqrt(dx * dx + dy * dy)
      if (len < 1) {
        ctx.globalAlpha = 1.0
        return
      }

      const tgtSz = 4 + Math.min((tgt._degree ?? 0) * 0.8, 12)
      const arrowLen = 4 / globalScale
      const endX = tgt.x - (dx / len) * (tgtSz + 1)
      const endY = tgt.y! - (dy / len) * (tgtSz + 1)
      const angle = Math.atan2(dy, dx)

      ctx.beginPath()
      ctx.moveTo(endX, endY)
      ctx.lineTo(
        endX - arrowLen * Math.cos(angle - 0.4),
        endY - arrowLen * Math.sin(angle - 0.4)
      )
      ctx.lineTo(
        endX - arrowLen * Math.cos(angle + 0.4),
        endY - arrowLen * Math.sin(angle + 0.4)
      )
      ctx.closePath()
      ctx.fillStyle = linkColor
      ctx.fill()

      // Relationship label
      if (showRelationshipLabels && link.type) {
        const midX = (src.x + tgt.x) / 2
        const midY = (src.y! + tgt.y!) / 2
        const fontSize = Math.max(8 / globalScale, 1.5)
        ctx.font = `${fontSize}px "IBM Plex Sans", system-ui, sans-serif`
        ctx.textAlign = "center"
        ctx.textBaseline = "middle"

        const text = link.type
        const metrics = ctx.measureText(text)
        const pad = 2 / globalScale
        ctx.fillStyle = canvasColors.labelBg
        ctx.fillRect(
          midX - metrics.width / 2 - pad,
          midY - fontSize / 2 - pad,
          metrics.width + pad * 2,
          fontSize + pad * 2
        )
        ctx.fillStyle = canvasColors.labelText
        ctx.globalAlpha = 0.8
        ctx.fillText(text, midX, midY)
      }

      ctx.globalAlpha = 1.0
    },
    [showRelationshipLabels, canvasColors, edgeWindow, edgeCounts, significantLinks, lit]
  )

  /* ---- Click handlers ---- */
  const handleNodeClick = useCallback(
    (node: ForceNode, event: MouseEvent) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey) {
        addToSelection(node.key)
      } else {
        selectNodes([node.key])
      }
    },
    [selectNodes, addToSelection]
  )

  const handleBackgroundClick = useCallback(() => {
    if (isDraggingRef.current) return
    selectNodes([])
    setDragStart(null)
    setDragEnd(null)
  }, [selectNodes])

  // Right-click on an edge (GR-01): the edge is found only now, by distance to each line (no per-frame hit area).
  const handleBackgroundRightClick = useCallback(
    (event: MouseEvent) => {
      event.preventDefault()
      const fg = fgRef.current
      const rect = containerRef.current?.getBoundingClientRect()
      if (!fg || !rect) return
      const point = fg.screen2GraphCoords(event.clientX - rect.left, event.clientY - rect.top)
      const zoom = typeof fg.zoom === "function" ? fg.zoom() : 1
      const hit = nearestLink(shownData.links as ForceLink[], point.x, point.y, 6 / (zoom || 1))
      if (!hit) {
        setEdgeMenu(null)
        return
      }
      const src = hit.source as ForceNode
      const tgt = hit.target as ForceNode
      setEdgeMenu({
        x: event.clientX,
        y: event.clientY,
        sourceKey: linkEndKey(src),
        sourceLabel: src.label ?? linkEndKey(src),
        type: hit.type,
        targetKey: linkEndKey(tgt),
        targetLabel: tgt.label ?? linkEndKey(tgt),
      })
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [shownData.links]
  )

  const handleNodeRightClick = useCallback(
    (node: ForceNode, event: MouseEvent) => {
      event.preventDefault()
      if (!selectedNodeKeys.has(node.key)) {
        addToSelection(node.key)
      }
      openContextMenu({
        x: event.clientX,
        y: event.clientY,
        nodeKey: node.key,
        nodeLabel: node.label,
        nodeType: node.type,
      })
    },
    [openContextMenu, selectedNodeKeys, addToSelection]
  )

  const handleNodeHover = useCallback(
    (node: ForceNode | null) => setHoveredNode(node?.key ?? null),
    []
  )

  /* ---- Box/marquee selection pointer handlers ---- */
  const handlePointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (selectionMode !== "drag") return
      const rect = containerRef.current?.getBoundingClientRect()
      if (!rect) return
      const x = e.clientX - rect.left
      const y = e.clientY - rect.top
      setDragStart({ x, y })
      setDragEnd({ x, y })
      isDraggingRef.current = false
      setIsDraggingState(false)
    },
    [selectionMode]
  )

  const handlePointerMove = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (selectionMode !== "drag" || !dragStart) return
      const rect = containerRef.current?.getBoundingClientRect()
      if (!rect) return
      const x = e.clientX - rect.left
      const y = e.clientY - rect.top
      isDraggingRef.current = true
      setIsDraggingState(true)
      setDragEnd({ x, y })
    },
    [selectionMode, dragStart]
  )

  const handlePointerUp = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (selectionMode !== "drag" || !dragStart) return
      const rect = containerRef.current?.getBoundingClientRect()
      if (!rect) return
      const endX = e.clientX - rect.left
      const endY = e.clientY - rect.top

      // Micro-drag guard: skip if drag < 5px
      const dx = Math.abs(endX - dragStart.x)
      const dy = Math.abs(endY - dragStart.y)
      if (dx < 5 && dy < 5) {
        setDragStart(null)
        setDragEnd(null)
        isDraggingRef.current = false
        setIsDraggingState(false)
        return
      }

      const fg = fgRef.current
      if (!fg) {
        setDragStart(null)
        setDragEnd(null)
        isDraggingRef.current = false
        setIsDraggingState(false)
        return
      }

      // Convert screen corners to graph coordinates
      const topLeft = fg.screen2GraphCoords(
        Math.min(dragStart.x, endX),
        Math.min(dragStart.y, endY)
      )
      const bottomRight = fg.screen2GraphCoords(
        Math.max(dragStart.x, endX),
        Math.max(dragStart.y, endY)
      )

      const minGX = topLeft.x
      const maxGX = bottomRight.x
      const minGY = topLeft.y
      const maxGY = bottomRight.y

      // the nodes drawn (none while a large graph is being laid out)
      const selected = shownData.nodes
        .filter((n) => {
          const nx = n.x ?? 0
          const ny = n.y ?? 0
          return nx >= minGX && nx <= maxGX && ny >= minGY && ny <= maxGY
        })
        .map((n) => n.key)

      if (selected.length > 0) selectNodes(selected)

      setDragStart(null)
      setDragEnd(null)
      isDraggingRef.current = false
      setIsDraggingState(false)
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [selectionMode, dragStart, shownData.nodes, selectNodes]
  )

  /* ---- Node drag to pin ---- */
  const handleNodeDragEnd = useCallback(
    (node: ForceNode) => {
      node.fx = node.x
      node.fy = node.y
      useGraphStore.getState().pinNode(node.key)
    },
    []
  )

  return (
    <div
      ref={containerRef}
      className="relative h-full w-full bg-slate-100 dark:bg-slate-950"
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
    >
      <ForceGraph2D
        ref={fgRef as React.MutableRefObject<ForceGraphMethods<FGNode, FGLink>>}
        graphData={shownData}
        width={dimensions.width}
        height={dimensions.height}
        backgroundColor={canvasColors.background}
        nodeCanvasObject={paintNode}
        nodePointerAreaPaint={(node: ForceNode, color, ctx) => {
          const sz = 4 + Math.min((node._degree ?? 0) * 0.8, 12)
          ctx.beginPath()
          ctx.arc(node.x ?? 0, node.y ?? 0, sz + 3, 0, 2 * Math.PI)
          ctx.fillStyle = color
          ctx.fill()
        }}
        linkCanvasObject={paintLink}
        linkPointerAreaPaint={NO_LINK_POINTER_AREA}
        onNodeClick={handleNodeClick}
        onNodeRightClick={handleNodeRightClick}
        onNodeHover={handleNodeHover}
        onNodeDragEnd={handleNodeDragEnd}
        onBackgroundClick={handleBackgroundClick}
        onBackgroundRightClick={handleBackgroundRightClick}
        onEngineStop={handleEngineStop}
        onRenderFramePost={handleRenderFramePost}
        enableNodeDrag={selectionMode === "click" && !arranging}
        enablePanInteraction={selectionMode !== "drag"}
        cooldownTime={simCooldownTime}
        d3AlphaDecay={simAlphaDecay}
        d3VelocityDecay={simVelocityDecay}
        warmupTicks={shownWarmupTicks}
        cooldownTicks={arranging ? 0 : Infinity}
      />

      {layingOut && !onLayoutProgress && (
        <div className="pointer-events-none absolute left-1/2 top-3 -translate-x-1/2 rounded-md bg-slate-100/90 dark:bg-slate-900/80 px-2 py-1 text-xs text-slate-600 dark:text-slate-400">
          Arranging {fgData.nodes.length.toLocaleString("en-US")} items…
          {arranging && ` step ${currentLayout.step} of ${simWarmupTicks}`}
        </div>
      )}

      {edgeMenu && <GraphEdgeMenu caseId={caseId} menu={edgeMenu} onClose={closeEdgeMenu} />}

      {/* Drag selection rectangle overlay */}
      {selectionMode === "drag" && dragStart && dragEnd && isDraggingState && (
        <div
          className="pointer-events-none absolute border border-blue-500/50 bg-blue-500/10"
          style={{
            left: Math.min(dragStart.x, dragEnd.x),
            top: Math.min(dragStart.y, dragEnd.y),
            width: Math.abs(dragEnd.x - dragStart.x),
            height: Math.abs(dragEnd.y - dragStart.y),
          }}
        />
      )}

      {/* Stats overlay */}
      <div className="absolute bottom-3 left-3 rounded-md bg-slate-100/90 dark:bg-slate-900/80 px-2 py-1 text-[10px] text-slate-600 dark:text-slate-400">
        {fgData.nodes.length.toLocaleString("en-US")} items · {fgData.links.length.toLocaleString("en-US")} links
        {hiddenNodeKeys.size > 0 && ` · ${hiddenNodeKeys.size} hidden`}
      </div>
    </div>
  )
}
