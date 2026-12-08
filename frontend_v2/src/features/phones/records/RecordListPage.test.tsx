import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { RecordListPage } from "./RecordListPage"
import { recordListFilter, recordListHref } from "./record-list-url"

const mocks = vi.hoisted(() => ({ list: vi.fn() }))
vi.mock("../api", () => ({
  getRecordList: mocks.list,
  failureText: (_e: unknown, w: string) => w,
}))
vi.mock("../hooks/use-collect", () => ({ useCollectTargets: () => ({ data: [] }) }))
vi.mock("../phones-query", () => ({ phonesQuery: () => ({ queryKey: ["phones"], queryFn: async () => ({ phones: [{ extraction_id: "x1", label: "C3" }] }) }) }))
vi.mock("../components/RecordPanel", () => ({ PhoneRecordPanel: ({ recordUid }: { recordUid: string | null }) => (recordUid ? <p>panel for {recordUid}</p> : null) }))
vi.mock("../ui/AddToMenu", () => ({ AddToMenu: ({ links }: { links: unknown[] }) => <p>add {links.length}</p> }))
vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: ({ count }: { count: number }) => ({
    getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, start: 36 * (index + 1) })),
    getTotalSize: () => 36 * count,
    scrollToIndex: () => {},
  }),
}))

const row = (id: string, over: Record<string, unknown> = {}) => ({
  record_uid: id, extraction_id: "x1", title: `value ${id}`, time: "Mar 4, 2023", deleted_state: "Intact", interpretation_level: "generic",
  nested: false, copy: false, source_index: null, owner: null, open_in: "panel", cells: { Url: { text: `cell ${id}`, more: 2 } }, ...over,
})
const page = (items: unknown[], total: number, next: string | null = null, over: Record<string, unknown> = {}) => ({
  model_type: "VisitedPage", total, no_time: 0, next, more_fields: 3, zone: "UTC",
  columns: [{ id: "Url", header: "Url", sensitive: false, mapped: false }], items, ...over,
})

function Where() {
  const l = useLocation()
  return <p data-testid="where">{l.pathname + l.search}</p>
}

function Back() {
  const navigate = useNavigate()
  return <button type="button" onClick={() => navigate(-1)}>Go back</button>
}

function show(path = "/cases/c1/phones/x1/records/VisitedPage?placement=top", modelType = "VisitedPage", before: string[] = []) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[...before, path]} initialIndex={before.length}>
        <Routes>
          <Route path="/cases/:id/phones/:extraction/records/conversations" element={<Where />} />
          <Route path="/cases/:id/phones/:extraction/records/:type" element={<><RecordListPage caseId="c1" extraction="x1" modelType={modelType} /><Where /><Back /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  mocks.list.mockReset()
})

describe("the list for a record type (03 section 7.5)", () => {
  it("states the exact total from the server and asks for the filter in the address", async () => {
    mocks.list.mockResolvedValue(page([row("a")], 1))
    show()
    expect(await screen.findByText("value a")).toBeInTheDocument()
    expect(mocks.list.mock.calls[0][2]).toMatchObject({ phones: ["x1"], placement: "top" })
    expect(screen.getByText("cell a")).toBeInTheDocument()
    expect(screen.getByText(/more fields are in each record/)).toBeInTheDocument()
  })

  it("reads the one phone scope: phones named in the address are the phones listed (phones redesign rule 1)", async () => {
    mocks.list.mockResolvedValue(page([row("a")], 1))
    show("/cases/c1/phones/x1/records/VisitedPage?phones=x1,x2")
    expect(await screen.findByText("value a")).toBeInTheDocument()
    expect(mocks.list.mock.calls[0][2]).toMatchObject({ phones: ["x1", "x2"] })
  })

  it("fetches the next window near the end and never more than it needs", async () => {
    const first = Array.from({ length: 30 }, (_, i) => row(`r${i}`))
    mocks.list.mockImplementation(async (_c, _t, _f, cursor) => (cursor ? page([row("last")], 31) : page(first, 31, "next-1")))
    show()
    expect(await screen.findByText("value last")).toBeInTheDocument()
    expect(mocks.list).toHaveBeenCalledTimes(2)
    expect(mocks.list.mock.calls[1][3]).toBe("next-1")
  })

  it("opens the record panel for a record and Conversations for a message", async () => {
    mocks.list.mockResolvedValue(page([row("a"), row("m", { open_in: "conversations" })], 2))
    show()
    fireEvent.click(await screen.findByRole("button", { name: "value a" }))
    expect(screen.getByText("panel for a")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "value m" }))
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/records/conversations?record=m"))
  })

  it("marks a copy from another source and links to the record that holds it", async () => {
    mocks.list.mockResolvedValue(page([row("c", { copy: true, nested: true, owner: { record_uid: "own", model_type: "VisitedPage", title: "owner" } })], 1))
    show()
    expect(await screen.findByText(/Copy from another source/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "VisitedPage" }))
    expect(screen.getByText("panel for own")).toBeInTheDocument()
  })

  it("shows a masked value as hidden and a corrected value with its original", async () => {
    mocks.list.mockResolvedValue(page([row("a", { cells: { Url: { text: "••••", more: 0, masked: true } } }), row("b", { cells: { Url: { text: "new", more: 0, original: "old" } } })], 2))
    show()
    expect(await screen.findByLabelText("Hidden sensitive value")).toHaveTextContent("••••")
    expect(screen.getByText(/corrected, was old/)).toBeInTheDocument()
  })

  it("says what a date filter left out", async () => {
    mocks.list.mockResolvedValue(page([row("a")], 1, null, { no_time: 4 }))
    show("/cases/c1/phones/x1/records/VisitedPage?from=2023-03-01")
    expect(await screen.findByText(/4 records have no time and are not in this date range/)).toBeInTheDocument()
  })

  it("says plainly when nothing matches", async () => {
    mocks.list.mockResolvedValue(page([], 0))
    show()
    expect(await screen.findByText("No VisitedPage records match these filters.")).toBeInTheDocument()
  })

  it("asks the server for another order and goes back to the first window", async () => {
    mocks.list.mockResolvedValue(page([row("a")], 1))
    show()
    fireEvent.click(await screen.findByRole("button", { name: /^State/ }))
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("sort=deleted&direction=asc"))
    await waitFor(() => expect(mocks.list.mock.calls.at(-1)?.[2]).toMatchObject({ sort: "deleted", direction: "asc" }))
    expect(mocks.list.mock.calls.at(-1)?.[3]).toBeNull()
  })
})

describe("the search box on a phone's contacts", () => {
  const contacts = "/cases/c1/phones/x1/records/Contact?placement=top"
  const contact = (id: string) => row(id, { cells: { Name: { text: `name ${id}`, more: 0 } } })

  it("is first in the filter row and says what it searches", async () => {
    mocks.list.mockResolvedValue(page([contact("a")], 1, null, { model_type: "Contact" }))
    show(contacts, "Contact")
    const box = await screen.findByLabelText("Search names, numbers, e-mails and notes")
    const form = screen.getByRole("form", { name: "Filter the list" })
    expect(form.querySelector("input, select")).toBe(box)
    expect(box.className).toContain("h-11")
  })

  it("keeps the filters behind one button that says how many are set, so the records come first", async () => {
    mocks.list.mockResolvedValue(page([contact("a")], 1, null, { model_type: "Contact" }))
    show(`${contacts}&deleted=hide`, "Contact")
    await screen.findByLabelText("Search names, numbers, e-mails and notes")
    const button = screen.getByRole("button", { name: "Filters (2 set)" })
    expect(button).toHaveAttribute("aria-expanded", "false")
    expect(screen.queryByLabelText("From")).toBeNull()
    expect(screen.queryByLabelText("Deleted")).toBeNull()
    fireEvent.click(button)
    expect(button).toHaveAttribute("aria-expanded", "true")
    expect(screen.getByRole("group", { name: "Filters" })).toBeInTheDocument()
    expect(screen.getByLabelText("Deleted")).toHaveValue("hide")
    expect(screen.getByLabelText("From")).toBeInTheDocument()
  })

  it("counts contacts in the same word with and without a search", async () => {
    mocks.list.mockResolvedValue(page([contact("a"), contact("b")], 2, null, { model_type: "Contact" }))
    show(contacts, "Contact")
    await waitFor(() => expect(screen.getByTestId("result-count")).toHaveTextContent(/\b2 contacts\b/))
    expect(screen.getByTestId("result-count")).not.toHaveTextContent(/Contact records/)
  })

  it("asks again after a short pause, keeps the words in the address and counts N of M contacts", async () => {
    mocks.list.mockImplementation(async (_c, _t, f) => (f.q ? page([contact("a"), contact("b")], 2, null, { q: f.q, unsearched_total: 4391 }) : page([contact("a")], 4391, null, { unsearched_total: 4391 })))
    show(contacts, "Contact")
    const box = await screen.findByLabelText("Search names, numbers, e-mails and notes")
    fireEvent.change(box, { target: { value: "j" } })
    fireEvent.change(box, { target: { value: "jos" } })
    fireEvent.change(box, { target: { value: "(201) 555-0102 " } })
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("q=%28201%29+555-0102"))
    await waitFor(() => expect(screen.getByTestId("result-count")).toHaveTextContent("2 of 4,391 contacts"))
    const asked = mocks.list.mock.calls.map((c) => c[2].q)
    expect(asked).toEqual([undefined, "(201) 555-0102"])  // nothing is asked while typing goes on
    expect(screen.getByTestId("where")).toHaveTextContent("placement=top")
  })

  it("keeps every letter typed while the address catches up with an earlier pause", async () => {
    mocks.list.mockImplementation(async (_c, _t, f) => page([contact("a")], 1, null, { q: f.q ?? null, unsearched_total: 9 }))
    show(contacts, "Contact")
    const box = await screen.findByLabelText("Search names, numbers, e-mails and notes")
    vi.useFakeTimers()
    try {
      fireEvent.change(box, { target: { value: "z" } })
      vi.advanceTimersByTime(350)  // the pause ends: the address is asked for "z", and is not yet drawn
      fireEvent.change(box, { target: { value: "ze" } })  // a letter typed in the same moment
      vi.advanceTimersByTime(350)
    } finally {
      vi.useRealTimers()
    }
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("q=ze"))
    expect(box).toHaveValue("ze")
  })

  it("opens a shared link with its search, and Back brings the earlier search back into the box", async () => {
    mocks.list.mockImplementation(async (_c, _t, f) => page([contact("a")], 1, null, { q: f.q ?? null, unsearched_total: 9 }))
    show("/cases/c1/phones/x1/records/Contact?q=ana", "Contact", ["/cases/c1/phones/x1/records/Contact?q=jos%C3%A9"])
    const box = await screen.findByLabelText("Search names, numbers, e-mails and notes")
    expect(box).toHaveValue("ana")
    await waitFor(() => expect(mocks.list.mock.calls[0][2]).toMatchObject({ q: "ana" }))
    fireEvent.click(screen.getByRole("button", { name: "Go back" }))
    await waitFor(() => expect(box).toHaveValue("josé"))
    await waitFor(() => expect(mocks.list.mock.calls.at(-1)?.[2]).toMatchObject({ q: "josé" }))
  })

  it("says what was searched when nothing matches, and Clear brings the whole list back", async () => {
    mocks.list.mockImplementation(async (_c, _t, f) => (f.q ? page([], 0, null, { q: f.q, unsearched_total: 85 }) : page([contact("a")], 85)))
    show("/cases/c1/phones/x1/records/Contact?q=nobody", "Contact")
    expect(await screen.findByText('None of the 85 contacts on this phone match "nobody".')).toBeInTheDocument()
    expect(screen.queryByText(/No Contact records match/)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Clear the search" }))
    await waitFor(() => expect(screen.getByTestId("where")).not.toHaveTextContent("q="))
    expect(screen.getByLabelText("Search names, numbers, e-mails and notes")).toHaveValue("")
    expect(await screen.findByText("value a")).toBeInTheDocument()
  })

  it("names the scope it searched when every phone is listed", async () => {
    mocks.list.mockResolvedValue(page([], 0, null, { q: "zz", unsearched_total: 12 }))
    show("/cases/c1/phones/x1/records/Contact?phone=all&q=zz", "Contact")
    expect(await screen.findByText('None of the 12 contacts on every phone in the case match "zz".')).toBeInTheDocument()
  })

  it("Escape clears the box", async () => {
    mocks.list.mockImplementation(async (_c, _t, f) => page([contact("a")], 1, null, { q: f.q ?? null }))
    show("/cases/c1/phones/x1/records/Contact?q=ana", "Contact")
    const box = await screen.findByLabelText("Search names, numbers, e-mails and notes")
    fireEvent.keyDown(box, { key: "Escape" })
    expect(box).toHaveValue("")
    await waitFor(() => expect(screen.getByTestId("where")).not.toHaveTextContent("q="))
  })

  it("is not offered on a list the server does not search", async () => {
    mocks.list.mockResolvedValue(page([row("a")], 1))
    show("/cases/c1/phones/x1/records/VisitedPage?q=a.example")
    expect(await screen.findByText("value a")).toBeInTheDocument()
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument()
    expect(mocks.list.mock.calls[0][2].q).toBeUndefined()
    expect(screen.getByTestId("result-count")).toHaveTextContent("1 VisitedPage record")
  })
})

describe("record list addresses", () => {
  it("round-trip what a Summary count asks for", () => {
    const href = recordListHref("c1", "x1", "Instant Message", { placement: "top", deleted: "only" })
    expect(href).toBe("/cases/c1/phones/x1/records/Instant%20Message?placement=top&deleted=only")
    expect(recordListFilter(href.split("?")[1])).toMatchObject({ placement: "top", deleted: "only" })
  })
  it("keep the search and drop a blank one", () => {
    expect(recordListFilter("?q=Jos%C3%A9+N").q).toBe("José N")
    expect(recordListFilter("?q=++").q).toBeUndefined()
  })
  it("drops a value it does not know", () => {
    expect(recordListFilter("?placement=nowhere&sort=size")).toMatchObject({ placement: undefined, sort: undefined })
  })
})
