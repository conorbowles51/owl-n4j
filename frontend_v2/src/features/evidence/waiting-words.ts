/** Plain words for the files waiting to be processed (WaitingFilesBar). */
export function waitingSentence(count: number, stoppedForCredit: number): string {
  const files = count === 1 ? "1 file waits" : `${count.toLocaleString("en-US")} files wait`
  if (!stoppedForCredit) return `${files} to be processed.`
  const stopped =
    stoppedForCredit === count
      ? "all stopped when an AI service ran out of credit"
      : `${stoppedForCredit.toLocaleString("en-US")} of them stopped when an AI service ran out of credit`
  return `${files} to be processed, ${stopped}. Those files are fine.`
}

export function dollars(value: number): string {
  return value < 1 ? "under $1" : `about $${Math.round(value).toLocaleString("en-US")}`
}
