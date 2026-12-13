import { render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { expect, it, vi } from "vitest"
import type { ReactNode } from "react"

vi.mock("react-map-gl/maplibre", () => ({ Popup: ({ children }: { children: ReactNode }) => <div>{children}</div> }))
vi.mock("@/features/significant/components/SignificantEntityButton", () => ({ SignificantEntityButton: () => null }))
vi.mock("@/features/theory/AddToTheory", () => ({ AddToTheory: () => null }))
import { EntityPopup } from "./EntityPopup"
import type { MapLocation } from "../hooks/use-map-data"

const base: MapLocation = { key: "k", name: "Someone", type: "person", latitude: 23.24, longitude: 79.94, manual_correction_history: [] }

function show(location: MapLocation) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <EntityPopup location={location} onClose={() => {}} onSetProximityAnchor={() => {}} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

it("a looked-up place says so, with the words it came from and the file they are in", () => {
  show({ ...base, point_kind: "looked_up", looked_up_from: { words: "NICKNAME", files: [{ name: "production.pdf", page: 2 }], files_total: 1 } })
  const note = screen.getByTestId("point-kind")
  expect(note.textContent).toContain("Looked up by Loupe")
  expect(note.textContent).toContain('From the words "NICKNAME" in production.pdf (page 2).')
  expect(note.textContent).toContain("The evidence holds no coordinates for this place, so it may be the wrong place.")
})

it("a photo's own place says it is recorded in the evidence", () => {
  show({ ...base, type: "document", point_kind: "recorded", evidence_file_id: "f1" })
  expect(screen.getByTestId("point-kind").textContent).toBe("Recorded in the evidence: the photo file holds these coordinates itself.")
})
