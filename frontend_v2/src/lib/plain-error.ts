/**
 * An error text as a person can use it (lx-guidequiet D). A message written for people ("This statement was excluded
 * as a duplicate. Review ...") comes back without its error name; a technical fault (a database deadlock, a
 * traceback, a short code-like message) comes back as null, so the caller says it in one plain sentence and keeps the
 * raw text out of sight.
 */
export function plainError(error: string | null | undefined): string | null {
  if (!error) return null
  const m = /^[A-Za-z]*(?:Error|Exception): ([\s\S]*)$/.exec(error.trim())
  const rest = (m ? m[1] : error).trim()
  const technical =
    !/^[A-Z]/.test(rest) || rest.split(/\s+/).length < 6 || /[\n(]|Traceback|DETAIL|psycopg|sqlalchemy|\w+\.\w+\.\w+/.test(rest)
  return technical ? null : rest
}

/** A stopped attempt's error, for a notice that keeps the raw text under "Technical details, for support" below it. */
export function plainRunError(error: string): string {
  return plainError(error) ?? "It stopped on a technical fault. Try it again; if it stops again, send the details below to support."
}
