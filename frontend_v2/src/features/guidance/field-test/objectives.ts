/**
 * The field test's objectives, level by level (lx-adam-fieldtest C): what to find and where to start, with the screen
 * each one opens. The answers are not here and never belong here: this file is sent to the browser.
 */
export type FieldTestCase = "main" | "money"

export interface Objective {
  id: string
  title: string
  task: string
  start: string
  /** A screen of the case named by the level, or an address of its own when it starts with "/". */
  path: string
}

export interface Level {
  name: string
  title: string
  case: FieldTestCase
  items: Objective[]
}

export const LEVELS: Level[] = [
  {
    name: "Level 1", title: "Test the State's story", case: "main",
    items: [
      {
        id: "a1", title: "Mateo's share?", path: "financial?view=transactions",
        task: "The State says Kell's $650 a month to the garage is Mateo's share of the thefts. What do the records say the payments are for, and when did they start?",
        start: "Financial, then Transactions. Twenty months of payments are too many to scroll: filter the amount to 650. Then search the documents for what Kell was paying for.",
      },
      {
        id: "a2", title: "The eyewitness", path: "dossiers",
        task: "Lena Marsh says she saw a white tow truck with RUIZ on the door. The evening before her interview she texted her sister. What did she say?",
        start: "Open Dossiers, then Lena Marsh. Her interview runs to a dozen pages: search it for \"tow truck\" and see when it first comes up. Then read her phone's messages from the evening before.",
      },
    ],
  },
  {
    name: "Level 2", title: "Follow the money", case: "main",
    items: [
      {
        id: "a3", title: "Paying the witness", path: "financial?view=counterparties",
        task: "Kell paid two people after each theft night. One of them is the State's eyewitness. How much did he pay her each time?",
        start: "Financial, then People & businesses, or ask the case: \"What payments did Lena Marsh receive, and from whom?\" Kell's own statements show three of the five (his May statement is not in the ledger); Marsh's Pocketwire wallet shows all five, and so do the alerts on her phone.",
      },
      {
        id: "a4", title: "Just under the line", path: "financial?view=transactions",
        task: "After each theft night Kell deposited cash, each time at a different branch. What do the amounts have in common, and what was the largest?",
        start: "Financial, then Transactions on Kell's account, filtered for cash deposits. The two May deposits are on Kell's May statement, kept under Other financial records, and in the bank alerts on Kell's phone.",
      },
      {
        id: "a5", title: "A total you can trust", path: "financial?view=statements",
        task: "Before you total Kell's account, check his statements. One month is incomplete. Which month?",
        start: "Financial, then Statements & accounts. Look for a statement Loupe hasn't accepted.",
      },
      {
        id: "a6", title: "Fix a misreading", path: "financial?view=statements",
        task: "On Kell's March statement, the 18 March cash deposit is printed in two pieces. Check the reading against the page. What is the true amount? If a reading ever disagrees with the page, correct it.",
        start: "Open Kell's March statement and the 18 March deposit. Compare the reading with the page image.",
      },
    ],
  },
  {
    name: "Level 3", title: "The prepaid phone", case: "main",
    items: [
      {
        id: "a7", title: "Who it talks to", path: "phones",
        task: "The phone in Mateo's glovebox never contacts Mateo. On each theft night it messaged Lena Marsh. What did it tell her?",
        start: "Phones, open the prepaid phone, then its conversations.",
      },
      {
        id: "a8", title: "Where it lived", path: "phone-patterns?view=together",
        task: "Between 23 May and 7 June, the prepaid phone spent its evenings with another phone, at that phone owner's home. Whose? And on how many of the 16 days?",
        start: "Patterns, then Together, comparing the prepaid phone with each other phone. Or ask the case.",
      },
      {
        id: "a9", title: "How it got in the truck", path: "timeline",
        task: "So how did Kell's phone end up in Mateo's glovebox? Give the date.",
        start: "Timeline, narrowed to 7-9 June, then search it for Kell. Look at calls between Kell and Mateo, and the tow records.",
      },
      {
        id: "a10", title: "Trying to get it back", path: "search?q=tow%20truck",
        task: "The next day Kell messaged Okafor about the truck, then deleted the message. What did it say?",
        start: "Search for \"tow truck\" with Ctrl+K, or open Kell's conversation with Okafor.",
      },
    ],
  },
  {
    name: "Level 4", title: "Where was Mateo?", case: "main",
    items: [
      {
        id: "a11", title: "The second theft night", path: "phone-patterns?view=day&day=2024-04-12",
        task: "On 12 April, the second theft night, where was Mateo between about 10:30pm and 1am? Name the person he was with.",
        start: "Open Mateo's phone, then Patterns, Day view for 12 April. Then check documents and payments for that night.",
      },
      {
        id: "a12", title: "The third theft night", path: "phone-patterns?view=check",
        task: "On 3 May, the third theft night, where was Mateo? Then test his statement with Check a statement.",
        start: "Mateo's phone around midnight on 3 May: positions, a photo and a message in Spanish to his mother (the translation sits beside it). Then Patterns, Check a statement: \"I was at the hospital with my wife that night.\" Say At a place, choose Ferrowmere Medical Center on the case's Map, and give 3 May 23:15 to 4 May 03:35 in New York, which is 4 May 03:15 to 07:35 UTC.",
      },
      {
        id: "a13", title: "The cooperator's silence", path: "phone-patterns?view=grid",
        task: "On every theft night Kell's phone goes silent. Between what hours? Is it one long gap or several separate ones?",
        start: "Kell's phone, Patterns, then the Pattern grid or Day view on the theft nights.",
      },
    ],
  },
  {
    name: "Level 5", title: "Connection or coincidence?", case: "main",
    items: [
      {
        id: "a14", title: "The hardware store", path: "corroborate",
        task: "On 18 May, Mateo and Desmond Okafor were both at Quillan's Home Supply. Is that evidence they know each other? Run Corroborate's \"Were they together?\" and give its grade.",
        start: "Financial, Transactions: find the Quillan's payment of 18 May, right-click it and choose Corroborate. Add Desmond Okafor to the people, press together, then Ask.",
      },
      {
        id: "a15", title: "The other Mateo", path: "phones",
        task: "Okafor's phone has a contact saved as \"Mateo 🔧\". The State could use it to say Okafor knew Mateo Ruiz. Does it show that? Give the contact's full name.",
        start: "Open Okafor's phone and the contact. Compare the number with Mateo Ruiz's, then search the case for that number.",
      },
      {
        id: "a16", title: "The number's past", path: "phones/search",
        task: "Okafor's phone also has the prepaid phone's number, saved under a different name with calls from 2022. Whose name, and does it matter?",
        start: "Search the prepaid phone's number across all phones.",
      },
    ],
  },
  {
    name: "Level 6", title: "Break the State's case", case: "main",
    items: [
      {
        id: "a17", title: "The badge", path: "evidence",
        task: "Kell was fired on 20 April and HR asked for his badge to be switched off. Did his badge still open the warehouse dock on the theft nights after that?",
        start: "The badge log covers twenty months: search the documents for Kell's badge number from his termination e-mail. Then put the theft nights beside it on the Timeline.",
      },
      {
        id: "a18", title: "The storage unit", path: "search?q=Stowell",
        task: "Kell told the State he never rented storage. Who is storage unit 212 rented to, and whose card paid for it?",
        start: "Search \"Stowell\" or \"unit 212\". Then check the payments in Financial.",
      },
      {
        id: "a19", title: "The \"stolen\" tools", path: "evidence",
        task: "Police found two power tools in Mateo's garage. Are they stolen? Where did he get them, and what did he pay?",
        start: "Compare the serial numbers with the police loss lists. Then search for a receipt and the matching payment.",
      },
      {
        id: "a20", title: "The cell-site opinion", path: "map",
        task: "The State's cell-site report says the prepaid phone was \"at the garage\" at night. Why is that misleading?",
        start: "Find the cell-site report in the documents. Then compare with the prepaid phone's evenings in Places over time and the Map.",
      },
      {
        id: "a21", title: "What wasn't handed over", path: "evidence",
        task: "The State's discovery index lists seven phone extractions, numbered E-1 to E-7. Only six were produced. Which is missing, and what was it?",
        start: "The production runs to over 400 pages: search the documents for \"discovery index\", then compare it with the phones in the case.",
      },
    ],
  },
  {
    name: "Level 7", title: "Work with Chat and the Agent", case: "main",
    items: [
      {
        id: "c1", title: "A quick question", path: "chat",
        task: "In Chat, ask: \"What did Travis Kell send Gary Penn by email on 4 May?\" What was it? Then open the citation and read the source yourself.",
        start: "Chat in the side menu. Type the question, then click the citation in the answer.",
      },
      {
        id: "c2", title: "Catch a trap", path: "chat",
        task: "In Chat, ask: \"Did Mateo Ruiz ever call or message Desmond Okafor?\" What's the answer? Does it mistake Mateo Garza for Mateo Ruiz?",
        start: "Chat. Then read the Source check at the end of the answer.",
      },
      {
        id: "c3", title: "Give the Agent an investigation", path: "agent",
        task: "In Agent, ask: \"Which of Travis Kell's proffer statements are contradicted by other records in the case?\" Name one statement it shows to be false.",
        start: "Agent in the side menu. Watch the steps it takes, then open its citations.",
      },
      {
        id: "c4", title: "Make the Agent count", path: "agent",
        task: "Ask the Agent: \"How many serial numbers on Penn's Used Tools marketplace listings appear on the police loss lists?\"",
        start: "Agent. Then open the listings and loss lists it cites.",
      },
      {
        id: "c5", title: "Ask for a work product", path: "agent",
        task: "Ask the Agent for a table of the five theft nights showing where Kell's phone, Mateo's phone and the prepaid phone were. On which night was Mateo at the hospital?",
        start: "Agent. Ask for a table, and try exporting it to Word or PDF.",
      },
      {
        id: "c6", title: "Extra credit: your own AI assistant", path: "/settings/mcp",
        task: "If you use Claude Desktop, Claude Code or Cursor, connect it to the case: create a read-only key under Settings, then MCP, add it to your assistant, and ask it about the Ruiz case.",
        start: "Settings, then MCP. The page shows how to connect.",
      },
    ],
  },
  {
    name: "Level 8", title: "Build your case", case: "main",
    items: [
      {
        id: "b1", title: "Mark what matters", path: "graph",
        task: "On the Graph, find Travis Kell, Lena Marsh, Desmond Okafor, Brianna Cole and the prepaid phone. Right-click each: is it already marked Significant? Add any that is not. Then switch the case layer in the side menu from All data to Significant and open the Timeline. What does it show?",
        start: "Graph, then search for each name. Some names have more than one item; use the one with the most connections. Then the layer switch above Graph, Timeline, Map and Table in the side menu.",
      },
      {
        id: "b2", title: "The cooperator's file", path: "dossiers",
        task: "Open Travis Kell's dossier. His proffer is attached as an interview, with claims an AI drafted from it. How are those drafted claims labelled?",
        start: "Dossiers, then Travis Kell, then the Interviews tab.",
      },
      {
        id: "b3", title: "Weigh the defence theory", path: "workspace?view=casework&kind=theory",
        task: "Open Workspace, then the defence theory (T2). Open Compare what supports and contradicts it. How many items contradict it?",
        start: "Workspace, then Casework, then Theories, then T2.",
      },
      {
        id: "b4", title: "Add your own evidence", path: "evidence",
        task: "Find the lease for bay 4 in Evidence and use Add to theory to add it to T2 as Supports, with the reason \"the $650 is rent\".",
        start: "Evidence, click the lease file, then Add to theory in the panel beside it.",
      },
      {
        id: "b5", title: "Attack the State's theory", path: "agent",
        task: "In the Agent, start the guided investigation What breaks this theory on the State's theory (T1). Name one thing it finds that cuts against T1.",
        start: "Agent, a new thread: under Or start a guided workflow press Show 9 more workflows, then Use on What breaks this theory. In a thread that already has messages, Workflows is beside the question box.",
      },
      {
        id: "b6", title: "Stand behind it", path: "workspace?view=casework&kind=theory",
        task: "On T2, press Convert to finding. Then open Reports and export the casework report as a PDF.",
        start: "Workspace, T2, then Reports.",
      },
    ],
  },
  {
    name: "Bonus", title: "An embezzlement review", case: "money",
    items: [
      {
        id: "a24", title: "Direct transfers", path: "financial?view=embezzlement",
        task: "Open Financial, then Embezzlement review. In Follow the money, how much went directly from the parent's accounts to the trusted person by transfer?",
        start: "Embezzlement review, then Follow the money. Add two lines: Direct, under From your brief, and Direct before the date in the brief, under Against your brief. Two years of statements make the other lines long, so use only the two named Direct.",
      },
      {
        id: "a25", title: "A move that isn't a loss", path: "financial?view=embezzlement",
        task: "A $40,000 move into an account in both names is shown but not counted as money reaching the trusted person. Why not?",
        start: "Follow the money. Look at the grey line at the top of Found outside your brief.",
      },
      {
        id: "a26", title: "Cash after access", path: "financial?view=embezzlement",
        task: "In What changed, compare cash withdrawals before and after the trusted person got access. How much cash was withdrawn in the planted pattern?",
        start: "Embezzlement review, then What changed.",
      },
    ],
  },
]

export const OBJECTIVES: Record<string, Objective> = Object.fromEntries(LEVELS.flatMap((l) => l.items).map((o) => [o.id, o]))
