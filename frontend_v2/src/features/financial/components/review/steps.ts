import { createElement, lazy, type ComponentType } from "react"
import type { Matter } from "../../lib/matters"

/** The Embezzlement review's steps, in order. Each step is a component one unit of the fraud plan owns; a unit
 * that lands its step replaces its placeholder below with one line (see each comment). */
export type ReviewStepKey = "brief" | "who" | "money" | "changed" | "review" | "total" | "case"
export type StepProps = { caseId: string; matter: Matter; canEdit: boolean }

export const REVIEW_STEPS: { key: ReviewStepKey; label: string }[] = [
  { key: "brief", label: "Brief" },
  { key: "who", label: "Who's who" },
  { key: "money", label: "Follow the money" },
  { key: "changed", label: "What changed" },
  { key: "review", label: "Review" },
  { key: "total", label: "The total" },
  { key: "case", label: "The case" },
]

/** Words for a step whose screen is not in this build yet, so nothing on it looks finished or empty by mistake. */
export const NOT_YET: Partial<Record<ReviewStepKey, string>> = {
  changed: "What changed comes in a later release: the owner's money before and after the date access began, cash, deposits with no source and the balances side by side.",
  review: "Review comes in a later release: every lead in one list, with your decision on each.",
  total: "The total comes in a later release: the amounts you mark unexplained, each sum counted once.",
  case: "The case comes in a later release: the evidence for each part of the case, side by side.",
}

/** Steps 4 to 7: their owners replace null with a lazy import of their component, e.g.
 * `changed: lazy(() => import("./Step4WhatChanged").then((m) => ({ default: m.Step4WhatChanged })))`. */
export const LATER_STEPS: Partial<Record<ReviewStepKey, ComponentType<StepProps> | null>> = {
  changed: lazy(() =>
    import("./Step4WhatChanged").then((m) => ({
      default: (p: StepProps) => createElement(m.Step4WhatChanged, { caseId: p.caseId, matterId: p.matter.id }),
    }))
  ),
  review: lazy(() => import("./Step5Review").then((m) => ({ default: m.Step5Review }))),
  total: lazy(() => import("./Step6Total").then((m) => ({ default: m.Step6Total }))),
  // Evidence beyond the statements, filed by part (fraud plan U10); U11 builds the four columns around it.
  case: lazy(() => import("./Step7Evidence").then((m) => ({ default: m.Step7Evidence }))),
}
