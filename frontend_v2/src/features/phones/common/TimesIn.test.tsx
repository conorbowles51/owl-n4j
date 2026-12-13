import { render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"

const state = vi.hoisted(() => ({ role: "owner", basis: "proposed_from_reports", zone: "America/New_York" }))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: { user_role: state.role } }) }))
vi.mock("./use-view-zone", () => ({
  useViewZone: () => ({ zone: state.zone, caseZone: state.zone, own: null, caseBasis: state.basis, loaded: true }),
}))
vi.mock("../api", () => ({ putOwnZone: vi.fn(), putSettings: vi.fn() }))

import { TimesIn } from "./TimesIn"

function show() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <TimesIn caseId="c1" />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("Times in (the call notes: the case zone's words)", () => {
  it("says the zone came from the phones' reports and links an editor to where the case's zone is set", () => {
    Object.assign(state, { role: "owner", basis: "proposed_from_reports", zone: "America/New_York" })
    show()
    expect(screen.getByRole("option", { name: "Eastern Time (from the phones’ reports)" })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Set the case’s zone" })).toHaveAttribute("href", "/cases/c1/phones/set-up#setup-zone")
    expect(screen.getByTestId("times-in")).not.toHaveTextContent(/not confirmed/)
  })

  it("says nobody has set a zone when times are in UTC, and tells a viewer who can set it", () => {
    Object.assign(state, { role: "viewer", basis: "utc_default", zone: "UTC" })
    show()
    expect(screen.getByRole("option", { name: "UTC (no case zone set yet)" })).toBeInTheDocument()
    expect(screen.queryByRole("link")).toBeNull()
    expect(screen.getByText("Someone who can edit the case sets its zone")).toBeInTheDocument()
  })

  it("shows only the zone once a person has set it for the case", () => {
    Object.assign(state, { role: "owner", basis: "case_setting", zone: "America/Chicago" })
    show()
    expect(screen.getByRole("option", { name: "Central Time (the case’s)" })).toBeInTheDocument()
    expect(screen.queryByRole("link")).toBeNull()
  })
})
