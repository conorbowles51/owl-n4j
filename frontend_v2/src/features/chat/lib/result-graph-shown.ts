import type { ResultGraph, ResultGraphNode } from "../types"

const end = (v: unknown): string => (typeof v === "string" ? v : (v as { key?: string } | null)?.key ?? "")

/**
 * What the Result Graph lays out (live 25 Dec: a money conversation found 152 entities and named 21; all 152 drawn at
 * once made three clusters of overlapping labels). By default the entities the answer names and the links between
 * them; the ones only found while searching join on request. An answer that names none shows everything, so the pane
 * is never empty while the search found something.
 */
export function shownResultGraph(graph: ResultGraph, withFaded: boolean): { graph: ResultGraph; named: number; faded: number; hidingFaded: boolean } {
  const named = graph.nodes.filter((n) => n.mentioned).length
  const faded = graph.nodes.length - named
  if (withFaded || named === 0 || faded === 0) return { graph, named, faded, hidingFaded: false }
  const keep = new Set(graph.nodes.filter((n: ResultGraphNode) => n.mentioned).map((n) => n.key))
  return {
    graph: { nodes: graph.nodes.filter((n) => keep.has(n.key)), links: graph.links.filter((l) => keep.has(end(l.source)) && keep.has(end(l.target))) },
    named, faded, hidingFaded: true,
  }
}
