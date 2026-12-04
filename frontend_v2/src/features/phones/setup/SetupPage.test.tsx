import { fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { describe, expect, it, vi } from "vitest"

/** Set up the phones (pd-trust D; backend tests/test_phone_setup_page.py). Invented data only. */
const fetchAPI = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", () => ({ fetchAPI, ApiError: class extends Error {} }))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: { user_role: "owner" } }) }))
vi.mock("@/features/evidence/hooks/use-jobs", () => ({ useJobs: () => ({ data: [] }) }))
vi.mock("../common", async (orig) => ({
  ...(await orig<typeof import("../common")>()),
  useCasePhoneTags: () => ({ byId: new Map(), active: [], phones: [], loading: false }),
}))

import SetupPage from "./SetupPage"

const PAGE = {
  case_id: "c1", count: 3, count_words: "3 decisions for investigators. 1 thing for your system owner.", phones: 3,
  owners: [
    { extraction_id: "p4", tag: "PH4", short_name: "PH4 · Rafa Quintero?", label: "Moto", device: "Moto G Power", state: "suggested", who: "Rafa Quintero", suggested: true,
      clues: [{ what: "Saved on PH1 as", value: "Rafa Q", source: "Other phones in this case" }, { what: "Account", value: "rquintero.taller@gmail.com", source: "Accounts" }],
      identity_key: "phone:+17175550244", clues_more: 0 },
    { extraction_id: "p5", tag: "PH5", short_name: "PH5 · owner not known", label: "SE", device: null, state: "unknown", who: "Not known", suggested: false, clues: [], identity_key: null },
  ],
  confirmed: [],
  zone: { name: "America/New_York", state: "proposed", note: "Proposed from the phones' reports: 2 of 3 phones state Eastern Time.", proposal: null },
  same: [{ id: "s1", who: "“Rafa”, “Rafa Q” and “Tío Rafa”", why: "Each name is saved with the same number, +1 717-555-0244.", level: "strong", identity_keys: ["phone:+17175550244"], dossier_id: null, new_person_name: "Rafa", reasons: ["name_support"], expected_revision: "r1" }],
  same_faint: 4,
  problems: [{ kind: "partly_read", extraction_id: "p2", tag: "PH2", title: "PH2's report stopped part way", words: "Reading stopped at line 632.", link: "/cases/c1/phones/p2/complete" }],
}

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/cases/c1/phones/set-up"]}>
        <Routes><Route path="/cases/:id/phones/set-up" element={<SetupPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function answer(url: string, init?: { method?: string }) {
  if (url.startsWith("/api/phones/set-up-page")) return PAGE
  if (url.startsWith("/api/phones/readings") || url.includes("readings")) return { items: [{ id: "r1", extraction_id: "p2", status: "open", records: 3 }] }
  if (url.includes("/owner") && init?.method === "POST") return { decision_id: "d1", owner_identity_keys: [] }
  if (url.includes("identity-decisions")) return { decisions: ["d2"], dossier_id: null, revision: "r2" }
  if (url.startsWith("/api/phones/translations/setting")) {
    return { mode: "every", words: "Every Spanish message, as each phone is read", set_by: null, set_at: null, default: true,
      untranslated: { messages: 0, chars: 0 }, estimate: { seconds: 0, cost_usd: 0, words: "no time" },
      choices: [{ mode: "every", words: "Every Spanish message, as each phone is read" }, { mode: "asked", words: "Only when someone asks" }] }
  }
  return {}
}

describe("Set up the phones", () => {
  it("opens with the count of decisions, and readings that are not investigators' are not on any phone row", async () => {
    fetchAPI.mockImplementation(async (url: string, init?: { method?: string }) => answer(url, init))
    show()
    expect(await screen.findByTestId("setup-count")).toHaveTextContent("3 decisions for investigators. 1 thing for your system owner.")
    const owners = screen.getByTestId("owner-PH4")
    expect(owners).toHaveTextContent("Loupe's suggestion. Nobody on the case has confirmed it.")
    expect(owners).toHaveTextContent("Saved on PH1 as Rafa Q (Other phones in this case)")
    expect(document.body.textContent).not.toMatch(/readings for the system owner to check/)
    expect(screen.getByTestId("system-owner-problem")).toHaveTextContent("PH2's report stopped part way")
  })

  it("confirming a suggested owner takes one click and records a reason from its clues", async () => {
    fetchAPI.mockImplementation(async (url: string, init?: { method?: string }) => answer(url, init))
    show()
    fireEvent.click(await screen.findByRole("button", { name: "Confirm Rafa Quintero" }))
    await vi.waitFor(() => expect(fetchAPI).toHaveBeenCalledWith("/api/phones/p4/owner", expect.objectContaining({ method: "POST" })))
    const body = fetchAPI.mock.calls.find((c) => c[0] === "/api/phones/p4/owner")![1].body
    expect(body.identity_key).toBe("phone:+17175550244")
    expect(body.reason).toMatch(/^Confirmed Loupe's suggestion on Set up after seeing its clues: Saved on PH1 as Rafa Q/)
  })

  it("the case zone and a same-person join each take one click", async () => {
    fetchAPI.mockImplementation(async (url: string, init?: { method?: string }) => answer(url, init))
    show()
    const zone = await screen.findByTestId("setup-zone")
    fireEvent.click(within(zone).getByRole("button", { name: "Use Eastern Time" }))
    await vi.waitFor(() => expect(fetchAPI).toHaveBeenCalledWith("/api/phones/settings", { method: "PUT", body: { case_id: "c1", time_zone: "America/New_York" } }))
    expect(await screen.findByTestId("translation-setting")).toHaveTextContent("Every Spanish message read so far has English.")
    const same = screen.getByTestId("same-person")
    fireEvent.click(within(same).getByRole("button", { name: "Treat as one person" }))
    await vi.waitFor(() => expect(fetchAPI).toHaveBeenCalledWith("/api/phones/identity-decisions", expect.objectContaining({ method: "POST" })))
    const body = fetchAPI.mock.calls.find((c) => c[0] === "/api/phones/identity-decisions")![1].body
    expect(body).toMatchObject({ decision: "link_phone_identity", identity_keys: ["phone:+17175550244"], new_person_name: "Rafa" })
  })
})
