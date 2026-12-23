import { render, screen } from "@testing-library/react"
import { expect, it } from "vitest"
import "@/styles/globals.css"
import { TooltipProvider } from "@/components/ui/tooltip"
import { useGraphStore } from "@/stores/graph.store"
import { GraphToolbar } from "./GraphToolbar"

const overlaps = (a: DOMRect, b: DOMRect) =>
  a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom && b.top < a.bottom

// The showcase case's whole graph: 19,315 items, at the width the toolbar gets in a 1440x810 window and narrower.
for (const width of [1040, 900, 700]) {
  it(`the shown count never runs into the Types button at ${width}px`, () => {
    useGraphStore.setState({ searchMode: "filter", searchDraft: "", appliedSearchQuery: "", graphDimension: "2d", selectedEntityTypes: null })
    render(
      <div style={{ width }}>
        <TooltipProvider>
          <GraphToolbar caseId="case-1" scope="all" filteredNodes={19315} totalNodes={19315}
            typeCounts={new Map([["Person", 199], ["Document", 2235]])} />
        </TooltipProvider>
      </div>,
    )
    const count = screen.getByText("19,315 of 19,315 shown").getBoundingClientRect()
    const types = screen.getByRole("button", { name: /Types/ }).getBoundingClientRect()
    expect(overlaps(count, types)).toBe(false)
  })
}
