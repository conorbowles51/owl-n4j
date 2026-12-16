import type { Reading } from "./reading"

const program = { made_by: "program" as const, name: "PP-OCR", version: "6" }
const model = { made_by: "model" as const, name: "OWLv2" }

/** A made-up clip: a camera line, a plate, a car, one person followed, speech and an event that rests on them. */
export const CLIP: Reading = {
  id: "r1",
  file: { kind: "video", name: "clip.mp4", width: 1280, height: 720, duration_ms: 41_000 },
  made_at: "2026-12-16T09:00:00+00:00",
  earlier_reviews: [],
  readings: 1,
  layers: [
    { id: "scenes-1", kind: "scenes", state: "read", reason: null, producer: { made_by: "program", name: "ffmpeg" }, items: [
      { id: "scenes-1:1", number: 1, anchor: { start_ms: 0, end_ms: 20_000, frame_ms: 0 } },
      { id: "scenes-1:2", number: 2, anchor: { start_ms: 20_000, end_ms: 41_000, frame_ms: 20_000 } }] },
    { id: "ocr-1", kind: "ocr", state: "read", reason: null, producer: program, items: [
      { id: "ocr-1:1", text: "2025-06-14 23:41:07 48 km/h", confidence: 0.91, overlay: true, anchor: { start_ms: 0, end_ms: 20_000, frame_ms: 0, box: [0.02, 0.93, 0.41, 0.98] },
        parsed: [{ type: "datetime", value: "2025-06-14T23:41:07", printed: "2025-06-14 23:41:07" }] }] },
    { id: "ocr-2", kind: "ocr", state: "read", reason: null, producer: program, items: [
      { id: "ocr-2:1", text: "191-D-4471", confidence: 0.88, anchor: { start_ms: 5_000, end_ms: 10_000, frame_ms: 5_000, box: [0.4, 0.5, 0.5, 0.55] },
        parsed: [{ type: "plate", value: "191D4471", printed: "191-D-4471" }] }] },
    { id: "objects-1", kind: "objects", state: "read", reason: null, producer: model, items: [
      { id: "objects-1:1", label: "car", confidence: 0.6, anchor: { start_ms: 0, end_ms: 5_000, frame_ms: 0, box: [0.3, 0.3, 0.6, 0.7] } },
      { id: "objects-1:2", label: "car", confidence: 0.9, anchor: { start_ms: 5_000, end_ms: 10_000, frame_ms: 5_000, box: [0.31, 0.3, 0.6, 0.7] } },
      { id: "objects-1:3", label: "car", confidence: 0.5, anchor: { start_ms: 40_000, end_ms: 41_000, frame_ms: 40_000, box: [0.3, 0.3, 0.4, 0.4] } }] },
    { id: "people-1", kind: "people", state: "read", reason: null, producer: { made_by: "model", name: "RT-DETR" }, items: [
      { id: "people-1:1", person: "person 1", confidence: 0.8, anchor: { start_ms: 20_000, end_ms: 24_000 }, sightings: [
        { anchor: { start_ms: 20_000, end_ms: 20_200, frame_ms: 20_000, box: [0.1, 0.2, 0.2, 0.6] } },
        { anchor: { start_ms: 20_200, end_ms: 20_400, frame_ms: 20_200, box: [0.2, 0.2, 0.3, 0.6] } }] }] },
    { id: "speech-1", kind: "speech", state: "read", reason: null, notes: ["Speakers are not told apart."], producer: { made_by: "model", name: "whisper large-v3-turbo" }, items: [
      { id: "speech-1:1", text: "Pull over here.", speaker: null, anchor: { start_ms: 12_000, end_ms: 13_400 } }] },
    { id: "sound-1", kind: "sound", state: "failed", reason: "The sound reader is not running.", producer: { made_by: "model", name: "CNN14" }, items: [] },
    { id: "embedding-1", kind: "embedding", state: "read", reason: null, producer: { made_by: "model", name: "SigLIP" }, items: [
      { id: "embedding-1:1", anchor: { start_ms: 0, end_ms: 5_000, frame_ms: 0 } }] },
    { id: "events-1", kind: "events", state: "read", reason: null, producer: { made_by: "model", name: "qwen3:4b-instruct" }, items: [
      { id: "events-1:1", text: "A car is followed and told to pull over.", rests_on: ["ocr-2:1", "speech-1:1"], anchor: { start_ms: 5_000, end_ms: 13_400 } }] },
  ],
}
