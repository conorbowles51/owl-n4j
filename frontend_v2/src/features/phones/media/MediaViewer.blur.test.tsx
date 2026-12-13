import { fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"

const kind = vi.hoisted(() => ({ type: "image/jpeg" }))
vi.mock("../api", async (orig) => ({
  ...(await orig<object>()),
  getMediaDetail: vi.fn(async () => ({
    file_uid: "f1", extraction_id: "e1", category: "Image", local_path: "files/IMG_1.jpg", size: 10, hashes: {}, verification: "verified",
    verification_words: "Matches", missing: false, missing_words: null, deleted_state: null, is_carved: false, message_count: 0, messages: [], filename: "IMG_1.jpg",
  })),
  getDerivedTexts: vi.fn(async () => ({ file_uid: "f1", items: [] })),
}))
vi.mock("./use-object-url", () => ({ useObjectUrl: () => ({ url: "blob:x", type: kind.type }) }))
vi.mock("./MediaPlayer", () => ({ MediaPlayer: () => <div data-testid="player" /> }))
vi.mock("./MediaReadings", () => ({ DerivedTexts: () => null }))
vi.mock("@/features/pattern/components/CollectBar", () => ({ CollectBar: () => null }))
vi.mock("../common", async (orig) => ({ ...(await orig<object>()), useViewZone: () => ({ zone: "UTC", caseZone: "UTC", own: null }) }))

import { MediaViewer } from "./MediaViewer"

function show(blurred: boolean, onReveal = vi.fn(), onBlur = vi.fn()) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter><MediaViewer caseId="c" fileUid="f1" blurred={blurred} onReveal={onReveal} onBlur={onBlur} /></MemoryRouter>
    </QueryClientProvider>,
  )
  return { onReveal, onBlur }
}

describe("the large view blurs again (the call notes of 13 Dec)", () => {
  it("a shown picture offers Blur again, one press, a 44 px target", async () => {
    kind.type = "image/jpeg"
    const { onBlur } = show(false)
    const again = await screen.findByRole("button", { name: "Blur IMG_1.jpg again" })
    expect(again.className).toContain("min-h-11")
    // the picture's frame keeps its full height in the scrolling column, so neither the picture nor the button is cut
    expect(screen.getByTestId("media-frame")).toContainElement(again)
    expect(screen.getByTestId("media-frame")).toHaveClass("shrink-0")
    fireEvent.click(again)
    expect(onBlur).toHaveBeenCalledOnce()
  })
  it("a blurred picture offers Show and no Blur again", async () => {
    kind.type = "image/jpeg"
    const { onReveal } = show(true)
    fireEvent.click(await screen.findByRole("button", { name: "Show IMG_1.jpg" }))
    expect(onReveal).toHaveBeenCalledOnce()
    expect(screen.queryByRole("button", { name: /again/ })).toBeNull()
  })
  it("a blurred video does not play until shown, and a shown one blurs again", async () => {
    kind.type = "video/mp4"
    const { onReveal } = show(true)
    fireEvent.click(await screen.findByRole("button", { name: "Show IMG_1.jpg" }))
    expect(onReveal).toHaveBeenCalledOnce()
    expect(screen.queryByTestId("player")).toBeNull()
  })
  it("a shown video plays and offers Blur again", async () => {
    kind.type = "video/mp4"
    show(false)
    expect(await screen.findByTestId("player")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Blur IMG_1.jpg again" })).toBeInTheDocument()
  })
})
