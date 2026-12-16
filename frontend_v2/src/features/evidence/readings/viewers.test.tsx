import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { beforeEach, expect, it, vi } from "vitest"
import ReadingVideo from "./ReadingVideo"
import ReadingImage from "./ReadingImage"
import ReadingSounds from "./ReadingSounds"
import { CLIP } from "./reading.fixture"
import type { Reading } from "./reading"

const fetchAPI = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", () => ({ fetchAPI }))
vi.mock("@/features/cases/hooks/use-cases", () => ({ useCase: () => ({ data: {} }) }))
vi.mock("@/features/cases/hooks/use-case-permissions", () => ({ useCasePermissions: () => ({ canEdit: true }) }))

const PICTURE: Reading = {
  ...CLIP,
  file: { kind: "image", name: "receipt.png", width: 600, height: 800 },
  layers: [{ id: "ocr-1", kind: "ocr", state: "read", reason: null, producer: { made_by: "program", name: "PP-OCR" }, items: [
    { id: "ocr-1:1", text: "06:01 PM", confidence: 0.97, anchor: { box: [0.1, 0.2, 0.4, 0.25] } },
    { id: "ocr-1:2", text: "TOTAL 84.20", confidence: 0.99, anchor: { box: [0.1, 0.6, 0.5, 0.65] } }] }],
}
let answer: Reading | null

const show = (node: React.ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>)

beforeEach(() => {
  answer = structuredClone(CLIP)
  fetchAPI.mockReset()
  fetchAPI.mockImplementation(async (url: string, options?: { body?: { verdict: string; words?: string } }) => {
    if (!url.endsWith("/review")) return { reading: structuredClone(answer) }
    const id = decodeURIComponent(url.split("/").at(-2)!)
    const item = answer!.layers.flatMap((layer) => layer.items).find((one) => one.id === id)!
    const { verdict, words } = options!.body!
    item.review = verdict === "withdraw" ? undefined : { verdict: verdict === "correct" ? "corrected" : "confirmed", words: words ?? null, by: "Sam Reed", at: "2026-12-16T10:00:00Z" }
    return { item }
  })
  Object.defineProperty(HTMLMediaElement.prototype, "readyState", { configurable: true, get: () => 4 })
  HTMLMediaElement.prototype.play = vi.fn(async () => {})
  HTMLMediaElement.prototype.pause = vi.fn()
})

it("opens the player at the second of a citation", async () => {
  show(<ReadingVideo evidenceId="e1" caseId="c" url="/v.mp4" initialTime={12} />)
  await screen.findByText("Pull over here.")
  expect(document.querySelector("video")!.currentTime).toBe(12)
  expect(screen.getByTestId("video-clock")).toHaveTextContent("00:12")
})

it("plays from a line's second, and shows what an event rests on", async () => {
  show(<ReadingVideo evidenceId="e1" caseId="c" url="/v.mp4" />)
  fireEvent.click(await screen.findByText("A car is followed and told to pull over."))
  expect(document.querySelector("video")!.currentTime).toBe(5)
  expect(HTMLMediaElement.prototype.play).toHaveBeenCalled()
  const card = screen.getByRole("region", { name: "Chosen item" })
  fireEvent.click(within(card).getByRole("button", { name: /Pull over here/ }))
  expect(document.querySelector("video")!.currentTime).toBe(12)
})

it("filters the list by kind and by words, and says what was not read", async () => {
  show(<ReadingVideo evidenceId="e1" caseId="c" url="/v.mp4" />)
  const list = await screen.findByTestId("reading-list")
  expect(screen.getByText("Sounds: The sound reader is not running.")).toBeVisible()
  fireEvent.click(within(screen.getByRole("group", { name: "Show in the list" })).getByRole("button", { name: /Speech/ }))
  expect(within(list).queryByText("Pull over here.")).toBeNull()
  fireEvent.change(screen.getByLabelText("Find in this file's reading"), { target: { value: "191" } })
  expect(within(list).getAllByRole("button")).toHaveLength(1)
})

it("shows stills when the browser cannot play the video", async () => {
  show(<ReadingVideo evidenceId="e1" caseId="c" url="/v.avi" />)
  await screen.findByText("Pull over here.")
  fireEvent.error(document.querySelector("video")!)
  expect(screen.getByText(/cannot play this kind of video/)).toBeVisible()
  fireEvent.click(screen.getByText("Pull over here."))
  expect(screen.getByRole("img", { name: "The picture at 00:12" })).toHaveAttribute("src", "/api/evidence-readings/e1/moment?ms=12000&width=960")
})

it("shows stills beside the sound when the browser has no reader for the picture", async () => {
  show(<ReadingVideo evidenceId="e1" caseId="c" url="/v.mov" />)
  await screen.findByText("Pull over here.")
  const player = document.querySelector("video")!
  expect(player.videoWidth).toBe(0)
  fireEvent.loadedMetadata(player)
  expect(screen.getByText(/plays the sound of this video/)).toBeVisible()
  fireEvent.click(screen.getByText("Pull over here."))
  expect(player.currentTime).toBe(12)
  expect(HTMLMediaElement.prototype.play).toHaveBeenCalled()
  expect(screen.getByRole("img", { name: "The picture at 00:12" })).toBeVisible()
  expect(screen.getByRole("button", { name: "Play" })).toBeEnabled()
})

it("says so when a video has no reading, and still plays it", async () => {
  answer = null
  show(<ReadingVideo evidenceId="e1" caseId="c" url="/v.mp4" />)
  expect(await screen.findByText(/no list of moments yet/)).toBeVisible()
  expect(document.querySelector("video")).toHaveAttribute("src", "/v.mp4")
})

const loaded = () => {
  const picture = screen.getByRole("img", { name: "receipt.png" })
  Object.defineProperty(picture, "naturalWidth", { value: 600 })
  Object.defineProperty(picture, "naturalHeight", { value: 800 })
  fireEvent.load(picture)
}

it("draws a box over each printed line, and a click reads it and corrects it", async () => {
  answer = structuredClone(PICTURE)
  show(<ReadingImage evidenceId="e2" caseId="c" src="blob:x" name="receipt.png" />)
  await screen.findByTestId("reading-list")
  loaded()
  fireEvent.click(screen.getByRole("button", { name: "Text: 06:01 PM" }))
  const card = () => screen.getByRole("region", { name: "Chosen item" })
  expect(card()).toHaveTextContent("No person has confirmed it.")
  fireEvent.click(within(card()).getByRole("button", { name: "Correct" }))
  fireEvent.change(within(card()).getByRole("textbox"), { target: { value: "06:07 PM" } })
  fireEvent.click(within(card()).getByRole("button", { name: "Save correction" }))
  await waitFor(() => expect(screen.getByTestId("item-words")).toHaveTextContent("06:07 PM"))
  expect(card()).toHaveTextContent("As first read: 06:01 PM")
  expect(screen.getByRole("button", { name: "Text: 06:07 PM" })).toBeVisible()
  expect(fetchAPI).toHaveBeenCalledWith("/api/evidence-readings/e2/items/ocr-1%3A1/review", { method: "POST", body: { verdict: "correct", words: "06:07 PM" } })
  fireEvent.click(within(card()).getByRole("button", { name: "Undo the correction" }))
  await waitFor(() => expect(screen.getByTestId("item-words")).toHaveTextContent("06:01 PM"))
})

it("opens a picture with the box of a search hit chosen, and switches boxes off", async () => {
  answer = structuredClone(PICTURE)
  show(<ReadingImage evidenceId="e2" caseId="c" src="blob:x" name="receipt.png" initialBox={[0.1, 0.6, 0.5, 0.65]} />)
  expect(await screen.findByTestId("item-words")).toHaveTextContent("TOTAL 84.20")
  loaded()
  expect(screen.getByRole("button", { name: "Text: TOTAL 84.20" })).toHaveAttribute("aria-pressed", "true")
  fireEvent.click(screen.getByRole("checkbox", { name: /Text/ }))
  expect(screen.queryByRole("button", { name: "Text: TOTAL 84.20" })).toBeNull()
})

it("plays a recording from a sound", async () => {
  answer = structuredClone(CLIP)
  answer.layers = [{ id: "sound-1", kind: "sound", state: "read", reason: null, producer: { made_by: "model", name: "CNN14" }, items: [
    { id: "sound-1:1", label: "Dog", confidence: 0.7, anchor: { start_ms: 65_000, end_ms: 67_000 } }] }]
  const onPlay = vi.fn()
  show(<ReadingSounds evidenceId="e3" onPlay={onPlay} />)
  fireEvent.click(await screen.findByRole("button", { name: "Play Dog at 01:05" }))
  expect(onPlay).toHaveBeenCalledWith(65)
})
