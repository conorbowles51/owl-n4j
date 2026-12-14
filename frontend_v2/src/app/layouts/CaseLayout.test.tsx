import { useState } from "react"
import { fireEvent, render, screen } from "@testing-library/react"
import { expect, it, vi } from "vitest"
import { CaseLayout } from "./CaseLayout"
vi.mock("@/components/ui/resizable", () => ({
  ResizablePanelGroup: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  ResizablePanel: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  ResizableHandle: () => <div />,
}))
const state = vi.hoisted(() => ({ narrow: false, collapsed: true, path: "/cases/case/workspace" }))
vi.mock("./narrow-panel-entry", () => ({ useNarrowPanelStartsCollapsed: () => {} }))
vi.mock("@/hooks/use-media-query", () => ({
  useMediaQuery: () => state.narrow,
}))
vi.mock("@/stores/ui.store", () => ({
  useUIStore: (select: (s: unknown) => unknown) =>
    select({ graphPanelCollapsed: state.collapsed }),
}))
vi.mock("react-router-dom", () => ({
  useParams: () => ({ id: "case" }),
  useNavigate: () => () => {},
  useMatch: (pattern: string) => (pattern.endsWith(state.path.split("/").pop() ?? "~") && state.path.endsWith("graph") ? {} : null),
  useLocation: () => ({ pathname: state.path }),
  Link: ({ children, to }: { children: React.ReactNode; to: string }) => <a href={to}>{children}</a>,
  Outlet: () => {
    const [value, setValue] = useState("")
    return (
      <input
        aria-label="Unfinished case work"
        value={value}
        onChange={(e) => setValue(e.target.value)}
      />
    )
  },
}))
vi.mock("@/components/ui/error-boundary", () => ({
  ErrorBoundary: ({ children }: { children: React.ReactNode }) => (
    <>{children}</>
  ),
}))
vi.mock("./CaseSidePanel", () => ({
  CaseSidePanelRail: () => <div>Panel rail</div>,
  CaseSidePanelContent: () => <div>Panel content</div>,
}))
vi.mock("@/features/phones/ui/CaseStrip", () => ({
  default: ({ problemScreen }: { problemScreen: string | null }) => (problemScreen ? <button type="button">Report a problem on {problemScreen}</button> : null),
}))
vi.mock("@/features/search/components/SearchDialog", () => ({ SearchDialog: () => null }))
vi.mock("@/features/evidence/components/EvidenceContextSidebar", () => ({
  EvidenceContextSidebar: () => null,
}))
vi.mock("@/components/ui/report-problem", () => ({
  ReportProblem: ({ screen }: { screen: string }) => <button type="button">Report a problem on {screen}</button>,
}))
it("preserves unfinished page state when resizing and toggling the case side panel", () => {
  state.narrow = false
  state.collapsed = true
  const view = render(<CaseLayout />)
  const input = screen.getByLabelText("Unfinished case work")
  fireEvent.change(input, { target: { value: "Unsubmitted review" } })
  for (const [narrow, collapsed] of [
    [true, true],
    [true, false],
    [false, false],
    [false, true],
  ]) {
    state.narrow = narrow
    state.collapsed = collapsed
    view.rerender(<CaseLayout />)
    expect(screen.getByLabelText("Unfinished case work")).toBe(input)
    expect(input).toHaveValue("Unsubmitted review")
  }
})

it("offers Report a problem on a phone screen and on no other page", async () => {
  state.narrow = false
  state.collapsed = true
  state.path = "/cases/case/phones/x/records/Contact"
  const { unmount } = render(<CaseLayout />)
  expect(await screen.findByRole("button", { name: "Report a problem on phone-records" })).toBeInTheDocument()
  unmount()
  state.path = "/cases/case/workspace"
  render(<CaseLayout />)
  expect(screen.queryByTestId("phone-problem-bar")).toBeNull()
})

it("with Corroborate off in this browser, shows the look in progress on every case screen, the graph included", async () => {
  localStorage.setItem("loupe.switch.corroborate-v2", "off")  // the earlier tray; Corroborate is on by default (Neil 23 Nov)
  localStorage.setItem("loupeRelationQuery:case", JSON.stringify({ id: "g1", count: 4 }))
  for (const path of ["/cases/case/workspace", "/cases/case/graph", "/cases/case/financial"]) {
    state.path = path
    const view = render(<CaseLayout />)
    expect(await screen.findByText("Looking into how 4 items relate")).toBeTruthy()
    view.unmount()
  }
  localStorage.clear()
  state.path = "/cases/case/workspace"
})
