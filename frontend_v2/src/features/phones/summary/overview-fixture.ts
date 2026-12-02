import type { Overview } from "./overview-api"

/** A synthetic phone's overview for tests: a suggested owner, accounts on the device, texts kept apart. */
export const OVERVIEW: Overview = {
  extraction_id: "e1", standing: "active", state: "ingested", reconciliation: "exact", reading_progress: null,
  name: { label: "iPhone 5s (A1533) · June 2019 extraction", set_by_person: false, by: null, at: null },
  owner: {
    set_by_person: null,
    suggested: { name: "Synthetic Owner", words: "The name on 12 messages and calls this phone sent." },
    suggested_number: { identity_key: "phone:+12025550100", text: "+1 202-555-0100", words: "Read from the phone's own device information." },
  },
  clues: {
    accounts: [{ what: "Apple ID", value: "synthetic.owner@example.com", where: "Device information in the report" }],
    accounts_total: 1, device_names: [{ what: "Device name in its settings", value: "Synthetic phone" }],
    numbers: ["+12025550100"], imei: ["013984008188922"], file_name: "Apple_iPhone 5s (A1533)_2019-06-11_Report.zip",
  },
  device: {
    make: "Apple", model: "iPhone 5s (A1533)", os: "iOS 10.3.3", extraction_types: ["Advanced Logical"],
    extraction_start: "6/11/2019 10:02(UTC-4)", extraction_month: "June 2019",
    tool: ["Cellebrite Physical Analyzer 7.17.1.1"], report_file: "report.xml", received_as: "Apple_iPhone 5s (A1533)_2019-06-11_Report.zip",
  },
  folder: "Discovery / Phones", uploaded_from: null,
  counts: [
    { key: "messages", words: "Messages", count: 14, link: "/cases/case-1/phones/e1/records/conversations?kinds=message", group: "messages" },
    { key: "app:WhatsApp", words: "WhatsApp", count: 14, link: "/cases/case-1/phones/e1/records/conversations?kinds=message&apps=WhatsApp", group: "messages", part: true },
    { key: "sms", words: "Text messages (SMS)", count: 344, link: "/cases/case-1/phones/e1/records/SMS?placement=top", group: "messages", apart: true },
    { key: "call", words: "Calls", count: 93, link: "/cases/case-1/phones/e1/records/conversations?kinds=call" },
    { key: "image", words: "Pictures", count: 1200, link: "/cases/case-1/phones/e1/records/media?category=Image" },
  ],
}
