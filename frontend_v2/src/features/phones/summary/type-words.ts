/** A Cellebrite record type in words a person reads (lx-phoneopen; lx-guidequiet's sweep): "InstantMessage" reads
 * "Messages in apps". A type with no entry is split into words ("ApplicationUsage" reads "Application usage"); the
 * report's own name stays on hover where the list shows it. */
const WORDS: Record<string, string> = {
  InstantMessage: "Messages in apps", SMS: "Text messages (SMS)", MMS: "Picture messages (MMS)", Chat: "Chats",
  Call: "Calls", Email: "E-mails", Contact: "Contacts", Party: "People named in records", Location: "Locations",
  CellTower: "Cell towers", WirelessNetwork: "Wi-Fi networks", VisitedPage: "Web pages visited",
  SearchedItem: "Searches typed", UserAccount: "Accounts", UserID: "User IDs", Cookie: "Web cookies",
  InstalledApplication: "Installed apps", Attachment: "Attachments", ProfilePicture: "Profile pictures",
  ContactPhoto: "Contact photos", DictionaryWord: "Words the keyboard learned", Note: "Notes",
  CalendarEntry: "Calendar entries", Notification: "Notifications", Password: "Saved passwords", Autofill: "Autofill entries",
  LogEntry: "Log entries", BluetoothDevice: "Bluetooth devices", Coordinate: "Map points", PhoneNumber: "Phone numbers",
  EmailAddress: "E-mail addresses", StreetAddress: "Street addresses", WebAddress: "Web addresses",
  TimeStampEntry: "Time stamps", PoweringEvent: "Power on and off", ApplicationUsage: "App use",
}

export function typeWords(modelType: string): string {
  if (WORDS[modelType]) return WORDS[modelType]
  const w = modelType.replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/_/g, " ").toLowerCase()
  return w.charAt(0).toUpperCase() + w.slice(1)
}
