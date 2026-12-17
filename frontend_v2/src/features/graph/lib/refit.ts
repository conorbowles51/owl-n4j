/** The closest a refit goes: one item alone would otherwise fill the screen. */
export const REFIT_MAX_ZOOM = 3

/** True when the drawing lost or gained more than half its items since the view was last fitted, so a filter does
 *  not leave its result as dots at the old zoom. Hiding or expanding a few items leaves the view where it is. */
export function refitNeeded(fitted: number, now: number): boolean {
  if (fitted === 0 || now === 0) return false
  return now * 2 < fitted || now > fitted * 2
}
