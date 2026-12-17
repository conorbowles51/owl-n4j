import { OBJECTIVES, type FieldTestCase } from "./objectives"

/**
 * The field test's guided tour (lx-adam-fieldtest C): one step per screen, in the order the levels use them. A step
 * opens its screen and points at a `data-tour` control there; field-test.test.tsx checks that each control is in the
 * component the step names, so a renamed control fails a test instead of leaving a step pointing at nothing.
 */
export interface FieldTestStep {
  id: string
  title: string
  body: string
  /** The case the screen belongs to; null for the case list. */
  case: FieldTestCase | null
  path: string
  target: string
  /** The component file that draws the target, from src/features (read by the test). */
  component: string
  /** The objectives this screen answers, by id. */
  serves: string[]
}

export const STEPS: FieldTestStep[] = [
  {
    id: "cases", title: "Start from your case list", case: null, path: "/cases", target: "case-list",
    component: "cases/components/CaseListSidebar.tsx", serves: ["b1"],
    body: "Work in the case whose name starts with Field test. It is your own copy: add to it and correct it as you like, and the shared demo case stays as it was. Press Next to open it.",
  },
  {
    id: "phones", title: "Read a phone", case: "main", path: "phones", target: "phones-list",
    component: "phones/home/PhoneList.tsx", serves: ["a7", "a10", "a15", "a16"],
    body: "Open a phone to read its messages, calls, contacts and places. Messages recovered after deletion are marked.",
  },
  {
    id: "statements", title: "Check a statement before you use its total", case: "main", path: "financial?view=statements", target: "financial-tab-statements",
    component: "financial/components/FinancialNavigation.tsx", serves: ["a5", "a6"],
    body: "Open a statement to compare each payment with the page it was read from. Correct a wrong amount there: the first reading is kept beside your correction, and totals use only the corrected one.",
  },
  {
    id: "transactions", title: "Find a payment", case: "main", path: "financial?view=transactions", target: "financial-tab-transactions",
    component: "financial/components/FinancialNavigation.tsx", serves: ["a1", "a3", "a4"],
    body: "Filter payments by account, name, amount or date, then open one to see its line on the statement. People & businesses groups the same payments by who was paid.",
  },
  {
    id: "timeline", title: "Put events in order", case: "main", path: "timeline", target: "timeline-toolbar",
    component: "timeline/components/TimelineToolbar.tsx", serves: ["a9", "a17"],
    body: "Search for a name, or narrow the dates to one night. Messages, calls, payments and documents from that time come up together.",
  },
  {
    id: "map", title: "Check where a phone was", case: "main", path: "map", target: "map-canvas",
    component: "map/components/MapPage.tsx", serves: ["a20"],
    body: "Choose one phone with Only this, then click a position to open the record behind it. Use Areas to ask which phones were inside a place you draw.",
  },
  {
    id: "patterns", title: "Test what someone said", case: "main", path: "phone-patterns?view=check", target: "pattern-views",
    component: "pattern/components/PatternsPage.tsx", serves: ["a8", "a11", "a12", "a13"],
    body: "Check a statement weighs a claim against the phone's own records and says when they cannot settle it. Day view reads one night, and Together compares two phones.",
  },
  {
    id: "corroborate", title: "Connection or coincidence", case: "main", path: "corroborate", target: "corroborate-tabs",
    component: "corroborate/page/CorroboratePage.tsx", serves: ["a14"],
    body: "Choose two people or phones and a date, and ask Were they together? The answer comes with a grade, the checks behind it and what would change it.",
  },
  {
    id: "theories", title: "Weigh a theory", case: "main", path: "workspace?view=casework&kind=theory", target: "casework-type",
    component: "workspace/components/CaseworkListView.tsx", serves: ["b3", "b4", "b6"],
    body: "Open a theory to compare what supports it with what contradicts it. Add to theory, on a payment, message or document, files new evidence here. Convert to finding puts it in the report.",
  },
  {
    id: "agent", title: "Ask, then check the answer", case: "main", path: "agent", target: "agent-question",
    component: "agent/components/AgentPage.tsx", serves: ["c3", "c4", "c5", "b5"],
    body: "Ask in your own words, then open the citations and read the sources yourself. The Source check at the end of an answer says which citations support what they are cited for.",
  },
  {
    id: "embezzlement", title: "Review an embezzlement", case: "money", path: "financial?view=embezzlement", target: "financial-tab-embezzlement",
    component: "financial/components/FinancialNavigation.tsx", serves: ["a24", "a25", "a26"],
    body: "This is a second case, about an elderly parent's money. Work through the steps from left to right, and open any line to read the statement row it came from.",
  },
]

/** The address of a screen of the field test, given the cases it was assigned with; null when that case is missing. */
export function addressOf(path: string, role: FieldTestCase | null, cases: Record<string, string>): string | null {
  if (path.startsWith("/")) return path
  const id = role ? cases[role] : undefined
  return id ? `/cases/${encodeURIComponent(id)}/${path}` : null
}

export const servesWords = (step: FieldTestStep) => step.serves.map((id) => OBJECTIVES[id].title).join(" · ")

/** Whether the address is the step's screen (the part before "?" is the same). */
export function onScreen(step: FieldTestStep, cases: Record<string, string>, pathname: string): boolean {
  const at = addressOf(step.path, step.case, cases)
  return !!at && at.split("?")[0] === pathname
}
