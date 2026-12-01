import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, expect, it, vi } from "vitest"
import { EventCard } from "@/features/timeline/components/EventCard"
import type { TimelineEvent } from "@/features/timeline/api"

afterEach(() => vi.restoreAllMocks())

/** lx-phonechrono C: on the case timeline, a phone record a person added says it came from the phone, leads back to
 * the phone's day, and comes off in one click. Synthetic data only. */
it("shows the phone a record came from, links to its day and removes it in one step", async () => {
  const calls: { url: string; method: string }[] = []
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    calls.push({ url: String(input), method: init?.method ?? "GET" })
    return new Response(JSON.stringify({ removed: 1 }), { status: 200, headers: { "Content-Type": "application/json" } })
  })
  const event: TimelineEvent = {
    key: "timeline-entry:k1", name: "InstantMessage", type: "Message", date: "2023-03-14", time: "09:00", amount: null,
    summary: "Ana: synthetic", notes: null, connections: [],
    source: { kind: "phone_record", id: "r-1", date_basis: "Recorded time on the phone (America/New_York)", label: "InstantMessage", state: "current", extraction_id: "e1", phone_label: "Phone 2" },
  }
  render(
    <MemoryRouter initialEntries={["/cases/c1/timeline"]}>
      <QueryClientProvider client={new QueryClient()}>
        <Routes>
          <Route path="/cases/:id/timeline" element={<EventCard event={event} isSelected={false} isMultiSelected={false} searchTerm="" highlightedEntityKeys={new Set()} onSelect={() => {}} onMultiSelect={() => {}} />} />
        </Routes>
      </QueryClientProvider>
    </MemoryRouter>,
  )
  expect(screen.getByText("From the phone: Phone 2")).toBeInTheDocument()
  expect(screen.getByRole("link", { name: "Show in the phone's day" })).toHaveAttribute("href", "/cases/c1/phones/e1/day?day=2023-03-14&record=r-1")
  fireEvent.click(screen.getByRole("button", { name: "Remove from case timeline" }))
  await waitFor(() => expect(calls).toContainEqual({ url: "/api/timeline/entries?case_id=c1&event_key=timeline-entry%3Ak1", method: "DELETE" }))
})
