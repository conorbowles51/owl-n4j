import { create } from "zustand"
import type { GuidanceSettings } from "../api"

/** The field test's name in the guidance marks: the assignment, and where its tour stands. */
export const FIELD_TEST = "field-test"

export const fieldTestCases = (s: GuidanceSettings | undefined) => s?.assigned?.[FIELD_TEST] ?? null

/** The tour still has to open by itself: assigned, and neither finished nor skipped. The screens' own tours wait. */
export const fieldTestDue = (s: GuidanceSettings | undefined) => !!fieldTestCases(s) && !s?.tours[FIELD_TEST]?.state

/** What is open now. Kept outside React so the tour survives the change from the case list to a case. */
export const useFieldTest = create<{ step: number | null; list: boolean; ended: boolean }>(() => ({
  step: null, list: false, /** Ended here: a save still on its way must not open the tour again. */ ended: false,
}))
