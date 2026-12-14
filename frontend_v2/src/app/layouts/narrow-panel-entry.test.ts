import { renderHook } from "@testing-library/react"
import { act } from "react"
import { beforeEach, expect, it } from "vitest"

import { useUIStore } from "@/stores/ui.store"
import { useNarrowPanelStartsCollapsed } from "./narrow-panel-entry"

function visit(path: string) {
  window.history.pushState(null, "", path)
  return path
}

beforeEach(() => useUIStore.setState({ graphPanelCollapsed: true }))

it("at phone width a page starts with the remembered open panel collapsed (m121415501130861)", () => {
  useUIStore.setState({ graphPanelCollapsed: false }) // remembered from an earlier page or visit
  const path = visit("/cases/c/evidence")
  renderHook(() => useNarrowPanelStartsCollapsed(path, true))
  expect(useUIStore.getState().graphPanelCollapsed).toBe(true)
})

it("keeps a panel opened on the page, and leaves wide screens alone", () => {
  const view = renderHook(({ path, narrow }) => useNarrowPanelStartsCollapsed(path, narrow), {
    initialProps: { path: visit("/cases/c/evidence"), narrow: true },
  })
  act(() => useUIStore.getState().setGraphPanelCollapsed(false)) // a file selected on this page
  view.rerender({ path: "/cases/c/evidence", narrow: true })
  expect(useUIStore.getState().graphPanelCollapsed).toBe(false)

  view.rerender({ path: visit("/cases/c/phones"), narrow: true }) // the next page starts collapsed
  expect(useUIStore.getState().graphPanelCollapsed).toBe(true)

  useUIStore.setState({ graphPanelCollapsed: false })
  view.rerender({ path: visit("/cases/c/financial"), narrow: false })
  expect(useUIStore.getState().graphPanelCollapsed).toBe(false)
})
