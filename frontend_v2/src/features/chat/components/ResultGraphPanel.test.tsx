import { describe, expect, it, vi, beforeEach } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import type { ResultGraph } from "../types"

const fg = vi.hoisted(() => ({ seen: vi.fn<(props: Record<string, unknown>) => void>(), zoomToFit: vi.fn(), force: vi.fn() }))
const lastProps = () => fg.seen.mock.lastCall![0]
vi.mock("react-force-graph-2d", async () => {
  const React = await import("react")
  return {
    default: React.forwardRef((props: Record<string, unknown>, ref) => {
      fg.seen(props)
      React.useImperativeHandle(ref, () => ({ zoomToFit: fg.zoomToFit, d3Force: fg.force, d3ReheatSimulation: () => undefined }))
      return React.createElement("div", { "data-testid": "fg" })
    }),
  }
})
vi.mock("@/lib/theme-context", () => ({ useTheme: () => ({ theme: "light" }) }))

const node = (key: string, mentioned: boolean) => ({ key, name: key, type: "Person", confidence: 0.5, mentioned })
const graph: ResultGraph = {
  nodes: [...Array.from({ length: 21 }, (_, i) => node(`n${i}`, true)), ...Array.from({ length: 131 }, (_, i) => node(`f${i}`, false))],
  links: [],
}
vi.mock("../hooks/use-result-graph", () => ({
  useResultGraph: () => ({ mode: "cumulative", setMode: () => undefined, displayGraph: graph, selectedNodeKey: null, setSelectedNodeKey: () => undefined, selectedNode: null, isEmpty: false, nodeCount: 152 }),
}))

import { ResultGraphPanel } from "./ResultGraphPanel"
import { useChatStore } from "../stores/chat.store"

beforeEach(() => {
  fg.seen.mockReset()
  fg.zoomToFit.mockReset()
  fg.force.mockReset()
  useChatStore.setState({ resultGraphPanelOpen: true })
  ;(globalThis as { ResizeObserver?: unknown }).ResizeObserver ??= class { observe() {} disconnect() {} }
})

function show() {
  render(<MemoryRouter initialEntries={["/cases/c1/chat"]}><Routes><Route path="/cases/:id/chat" element={<ResultGraphPanel />} /></Routes></MemoryRouter>)
}

describe("Result Graph (live 25 Dec: 152 entities, 21 named, unreadable on open)", () => {
  it("lays out the 21 named entities by default and offers the 131 others", () => {
    show()
    expect((lastProps().graphData as ResultGraph).nodes).toHaveLength(21)
    expect(screen.getByTestId("result-graph-key").textContent).toContain("Not shown: 131 found while searching")
    fireEvent.click(screen.getByTestId("result-graph-faded-toggle"))
    expect((lastProps().graphData as ResultGraph).nodes).toHaveLength(152)
  })
  it("fits the view once the layout has settled, once per new layout", () => {
    show()
    const stop = lastProps().onEngineStop as () => void
    expect(typeof stop).toBe("function")
    stop()
    stop()
    expect(fg.zoomToFit).toHaveBeenCalledTimes(1)
  })
  it("keeps room for each label and holds unlinked entities near the rest", () => {
    show()
    const named = fg.force.mock.calls.filter((c) => c.length === 2).map((c) => c[0])
    expect(named).toEqual(expect.arrayContaining(["collide", "x", "y"]))
  })
})
