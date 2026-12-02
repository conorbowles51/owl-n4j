/** A phone report on the Evidence page (source_type "phone_extraction"). Its engine job stores the number of records
 *  it read in the entity count, and no entities are read from a phone report into the graph, so the page showed a
 *  record count as entities and "No entities extracted from this file". These words say what is true instead. */
export const isPhoneReport = (f: { source_type?: string | null }) => f.source_type === "phone_extraction"

export const PHONE_NOT_READ_FOR_ENTITIES =
  "Entities are not read from phone reports into the graph. The phone's people, numbers, messages and calls are on the phone screens. Mentions of travel, meetings, places and money in its messages are read when someone starts What people said, checked."

export const recordWords = (count: number | null | undefined) =>
  `${(count ?? 0).toLocaleString("en-US")} ${count === 1 ? "record" : "records"}`
