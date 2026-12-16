import type { Group } from "./reading"

/** One colour a group, from the theme's own set. The group's name is always written beside it. */
export const GROUP_BORDER: Record<Group, string> = {
  events: "border-status-info",
  scenes: "border-status-neutral",
  speech: "border-source-2",
  sound: "border-source-2",
  ocr: "border-source-3",
  plates: "border-status-success",
  people: "border-source-4",
  objects: "border-source-1",
  description: "border-status-model",
  metadata: "border-status-neutral",
  checks: "border-status-warning",
}
