import { describe, expect, it } from "vitest"
import { shownResultGraph } from "./result-graph-shown"
import type { ResultGraph } from "../types"

const node = (key: string, mentioned: boolean) => ({ key, name: key, type: "Person", confidence: 0.5, mentioned })

// live 25 Dec: 152 entities found, 21 named in the answer, all 152 laid out at once
const graph: ResultGraph = {
  nodes: [...Array.from({ length: 21 }, (_, i) => node(`n${i}`, true)), ...Array.from({ length: 131 }, (_, i) => node(`f${i}`, false))],
  links: [{ source: "n0", target: "n1", type: "PAID" }, { source: "n0", target: "f3", type: "KNOWS" }, { source: "f1", target: "f2", type: "KNOWS" }],
}

describe("the Result Graph's default layout", () => {
  it("lays out the entities the answer names and the links between them, and counts the rest", () => {
    const got = shownResultGraph(graph, false)
    expect(got.graph.nodes).toHaveLength(21)
    expect(got.graph.links.map((l) => l.type)).toEqual(["PAID"])
    expect([got.named, got.faded, got.hidingFaded]).toEqual([21, 131, true])
  })
  it("shows everything on request", () => {
    const got = shownResultGraph(graph, true)
    expect(got.graph.nodes).toHaveLength(152)
    expect(got.hidingFaded).toBe(false)
  })
  it("shows everything when the answer names none, so the pane is never empty", () => {
    const none = { nodes: graph.nodes.filter((n) => !n.mentioned), links: [] }
    expect(shownResultGraph(none, false).graph.nodes).toHaveLength(131)
  })
  it("reads link ends the layout has already turned into objects", () => {
    const laid = { nodes: graph.nodes, links: [{ source: { key: "n0" }, target: { key: "n2" }, type: "MET" }] } as unknown as ResultGraph
    expect(shownResultGraph(laid, false).graph.links).toHaveLength(1)
  })
})
