import { act, fireEvent, render, screen } from "@testing-library/react"
import { createPortal } from "react-dom"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"
import { NarrowCaseBar } from "./NarrowCaseBar"
import { isConversationPath, OPEN_SIDE_MENU, setMenuToolsSlot, useMenuToolsSlot } from "./narrow-shell"

// pd-chat D: at phone width a conversation trades the side menu's unlabelled icons for a labelled bottom bar.
describe("the phone-width shell of a conversation", () => {
  it("applies to the conversation screens only", () => {
    expect(isConversationPath("/cases/c1/conversations")).toBe(true)
    expect(isConversationPath("/cases/c1/phones/e1/records/conversations")).toBe(true)
    expect(isConversationPath("/cases/c1/phones/e1")).toBe(false)
    expect(isConversationPath("/cases/c1/phones/e1/records/media")).toBe(false)
    expect(isConversationPath("/cases/c1/evidence")).toBe(false)
  })

  it("labels every place in the bar, each at least 44 px tall, and Menu opens the side menu", () => {
    const opened = vi.fn()
    window.addEventListener(OPEN_SIDE_MENU, opened)
    render(<MemoryRouter><NarrowCaseBar caseId="c1" /></MemoryRouter>)
    const bar = screen.getByRole("navigation", { name: "Case" })
    for (const name of ["Cases", "Phones", "Evidence"]) expect(screen.getByRole("link", { name })).toHaveClass("min-h-11")
    expect(screen.getByRole("link", { name: "Phones" })).toHaveAttribute("href", "/cases/c1/phones")
    expect(bar.querySelectorAll("a, button")).toHaveLength(5)
    fireEvent.click(screen.getByRole("button", { name: "Menu" }))
    expect(opened).toHaveBeenCalled()
    window.removeEventListener(OPEN_SIDE_MENU, opened)
  })

  it("puts the case's tool bars in the Menu drawer while it is open, and nowhere while it is shut", () => {
    function Tools() {
      const slot = useMenuToolsSlot()
      return slot ? createPortal(<button type="button">Report a problem</button>, slot) : null
    }
    render(<Tools />)
    expect(screen.queryByRole("button", { name: "Report a problem" })).toBeNull()
    const drawer = document.createElement("div")
    document.body.appendChild(drawer)
    act(() => setMenuToolsSlot(drawer))
    expect(drawer).toContainElement(screen.getByRole("button", { name: "Report a problem" }))
    act(() => setMenuToolsSlot(null))
    expect(screen.queryByRole("button", { name: "Report a problem" })).toBeNull()
    drawer.remove()
  })
})
