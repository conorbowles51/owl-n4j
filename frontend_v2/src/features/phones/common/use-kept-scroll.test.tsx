import { act, fireEvent, render, screen } from "@testing-library/react"
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom"
import { afterEach, describe, expect, it, vi } from "vitest"
import { KEPT_SCROLL_WAIT_MS, useKeptScroll } from "./use-kept-scroll"

/** pd-walk, 4 Dec 2026: on the Phones list, Media, Is it complete?, Several phones together and Search, opening a
 * record and coming Back put the reader at the top of the page. The pane now keeps its place. */
let height = 2000
function pane(el: HTMLElement | null) {
  if (!el || "kept" in el.dataset) return
  el.dataset.kept = ""
  let top = 0
  Object.defineProperty(el, "scrollTop", { configurable: true, get: () => top, set: (v: number) => { top = v } })
  Object.defineProperty(el, "scrollHeight", { configurable: true, get: () => height })
  Object.defineProperty(el, "clientHeight", { configurable: true, get: () => 800 })
}

function List() {
  const kept = useKeptScroll("test")
  const nav = useNavigate()
  return (
    <div ref={(n) => { pane(n); kept(n) }} data-testid="pane">
      <button type="button" onClick={() => nav("/record")}>Open a record</button>
    </div>
  )
}
function Record() {
  const nav = useNavigate()
  return <button type="button" onClick={() => nav(-1)}>Back</button>
}
const show = (entries = ["/list"]) => render(
  <MemoryRouter initialEntries={entries}>
    <Routes><Route path="/list" element={<List />} /><Route path="/record" element={<Record />} /></Routes>
  </MemoryRouter>,
)

describe("useKeptScroll", () => {
  afterEach(() => { sessionStorage.clear(); vi.useRealTimers(); height = 2000 })

  it("puts a pane back where it was when the person comes Back from a record", async () => {
    show()
    const el = screen.getByTestId("pane")
    el.scrollTop = 640
    fireEvent.scroll(el)
    fireEvent.click(screen.getByText("Open a record"))
    fireEvent.click(await screen.findByText("Back"))
    const back = await screen.findByTestId("pane")
    await vi.waitFor(() => expect(back.scrollTop).toBe(640))
  })

  it("waits for the page to grow tall enough before it restores, and a new visit starts at the top", async () => {
    vi.useFakeTimers()
    show()
    const el = screen.getByTestId("pane")
    el.scrollTop = 1500
    fireEvent.scroll(el)
    fireEvent.click(screen.getByText("Open a record"))
    height = 900 // the list has not loaded yet on return
    fireEvent.click(screen.getByText("Back"))
    const back = screen.getByTestId("pane")
    act(() => { vi.advanceTimersByTime(500) })
    expect(back.scrollTop).toBe(0)
    height = 3000
    act(() => { vi.advanceTimersByTime(200) })
    expect(back.scrollTop).toBe(1500)
  })

  it("gives the place up when the content never grows, or the person scrolls first", () => {
    vi.useFakeTimers()
    show()
    const el = screen.getByTestId("pane")
    el.scrollTop = 1500
    fireEvent.scroll(el)
    fireEvent.click(screen.getByText("Open a record"))
    height = 900
    fireEvent.click(screen.getByText("Back"))
    const back = screen.getByTestId("pane")
    fireEvent.wheel(back)
    height = 3000
    act(() => { vi.advanceTimersByTime(KEPT_SCROLL_WAIT_MS + 500) })
    expect(back.scrollTop).toBe(0)
  })
})
