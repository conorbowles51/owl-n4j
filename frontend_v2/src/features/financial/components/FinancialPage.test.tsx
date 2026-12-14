import { useFinancialDraftStore } from "../stores/financial-drafts"
import { useInvestigationScopeStore } from "../stores/investigation-scope"
// This existing workflow fixture has case editing and upload access.
vi.mock("../hooks/use-financial-access", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../hooks/use-financial-access")>()),
  useFinancialAccess: () => ({
    canEdit: true,
    canUpload: true,
    ready: true,
    error: false,
  }),
}))
/**
 * What this file is here to hold in place.
 *
 * The financial page reads two stores that are written independently and can
 * disagree: the relational ledger in Postgres, and the Neo4j graph. Before this
 * unit the page was the graph and nothing else, and it returned early on the
 * graph query before the tab strip was rendered at all.
 *
 * That is why most of these tests are about the empty and in-flight graph. A
 * case whose bank file has just been sent to the ledger has ledger rows and no
 * graph, and under the old arrangement that is exactly the case where the page
 * showed "No documentary transactions" and offered no way through to the rows
 * that do exist. The tests below fail if that early return ever comes back.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { proofStanding } from "@/test/proof-standing-fixture"
import { TooltipProvider } from "@/components/ui/tooltip"

import type { LedgerTransaction, Transaction } from "../api"
import { useFinancialStore } from "../stores/financial.store"
import { FinancialPage } from "./FinancialPage"
import { useStatementWorkspace } from "../stores/statement-workspace"

const graph = vi.hoisted(() => ({ useTransactions: vi.fn() }))
const ledger = vi.hoisted(() => ({ useLedgerTransactions: vi.fn() }))
const runs = vi.hoisted(() => ({ useIngestionRuns: vi.fn() }))
const adjudication = vi.hoisted(() => ({ useRowAdjudication: vi.fn() }))
const standing = vi.hoisted(() => ({ useProofStanding: vi.fn() }))
const decisions = vi.hoisted(() => ({ useCaseDecisions: vi.fn() }))

vi.mock("@/features/cases/hooks/use-cases", () => ({
  useCase: (id: string) => ({
    data: { id, title: "Synthetic case" },
    isPending: false,
  }),
}))

const idleMutation = { mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false }

vi.mock("../hooks/use-financial-data", () => ({
  useTransactions: graph.useTransactions,
  useFinancialCategories: () => ({ data: [] }),
  useFinancialEntities: () => ({ data: [] }),
  useCategorize: () => idleMutation,
  useBatchCategorize: () => idleMutation,
  useCreateCategory: () => idleMutation,
  useUpdateDetails: () => idleMutation,
  useUpdateAmount: () => idleMutation,
  useSetFromTo: () => idleMutation,
  useBatchSetFromTo: () => idleMutation,
  useBulkCorrect: () => idleMutation,
  useLinkSubTransaction: () => idleMutation,
  useUnlinkSubTransaction: () => idleMutation,
}))

// The real query factory (InvestigatorPeople reads the cache by its key since 86ea71f6); only the hook is faked.
vi.mock("../hooks/use-ledger-transactions", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../hooks/use-ledger-transactions")>()),
  useLedgerTransactions: ledger.useLedgerTransactions,
}))
// The page's ledger fixtures stand for every row (the full ledger path): the Transactions first view is not
// available here, so the panel reads every row at once. The first view is tested in LedgerPanel.firstView.test.tsx.
vi.mock("../hooks/use-ledger-first-view", () => ({
  FIRST_VIEW_PAGE_SIZES: [25, 50, 100, 250],
  useLedgerFirstView: () => ({
    data: { case_id: "case-1", available: false, reason: "test", total: 0 },
    isError: false,
    isPending: false,
  }),
}))
vi.mock("../hooks/use-ledger-count", () => ({
  useLedgerCount: () => ({ data: undefined }),
}))

// Control run-history results independently of the ledger and graph fixtures.
vi.mock("../hooks/use-ingestion-runs", () => ({
  useIngestionRuns: runs.useIngestionRuns,
}))

// Keep adjudication outcomes deterministic while checking dialog lifetime.
vi.mock("../hooks/use-row-adjudication", () => ({
  useRowAdjudication: adjudication.useRowAdjudication,
}))

// Decision-log rendering has its own tests; this suite checks page placement.
vi.mock("../hooks/use-case-decisions", () => ({
  useCaseDecisions: decisions.useCaseDecisions,
}))

vi.mock("../hooks/use-proof-standing", () => ({
  useProofStanding: standing.useProofStanding,
}))

beforeEach(() => {
  useFinancialDraftStore.setState({ drafts: {} })
  useInvestigationScopeStore.getState().reset()
  useStatementWorkspace.setState({ selections: {}, reviewChoices: {} })
  standing.useProofStanding.mockReturnValue({
    data: proofStanding(),
    isPending: false,
    isError: false,
    isFetching: false,
    refetch: vi.fn(),
  })
})

function makeGraphRow(): Transaction {
  return {
    key: "tx-1",
    financial_view_mode: "transaction",
    financial_record_kind: "transaction",
    is_financial_event: true,
    is_evidence_backed_transaction: true,
    date: "2026-03-01",
    name: "Wire out",
    amount: 1200,
    currency: "USD",
    from_entity: { key: "e-1", name: "Northgate Holdings" },
    to_entity: { key: "e-2", name: "Marlowe Supply" },
  }
}

/** The graph query, in the three states the page used to branch on. */
function graphLoading() {
  graph.useTransactions.mockReturnValue({ data: undefined, isLoading: true })
}
function graphEmpty() {
  graph.useTransactions.mockReturnValue({
    data: { transactions: [], uses_legacy_financial_model: false },
    isLoading: false,
  })
}
function graphWithRows() {
  graph.useTransactions.mockReturnValue({
    data: {
      transactions: [makeGraphRow()],
      uses_legacy_financial_model: false,
    },
    isLoading: false,
  })
}

function makeLedgerRow(
  overrides: Partial<LedgerTransaction> = {}
): LedgerTransaction {
  return {
    key: "txn-1",
    case_id: "case-1",
    account_id: "acct-1",
    source_document_id: "doc-1",
    ingestion_run_id: "run-1",
    statement_period_id: null,
    ref_id: "ref-1",
    row_index: 0,
    amount_minor: 123456,
    currency: "USD",
    direction: "debit",
    running_balance_minor: null,
    transaction_date: "2024-03-01",
    posted_date: null,
    value_date: null,
    effective_date: null,
    ordering_date: "2024-03-01",
    ordering_date_source: "transaction",
    description: "CARD PAYMENT",
    counterparty_raw: null,
    transaction_type: null,
    bank_reference: null,
    proof_class: "p2",
    extraction_layer: 1,
    ledger_status: "admitted",
    quarantine_reason: null,
    superseded_by_id: null,
    ...overrides,
  }
}

function ledgerEmpty() {
  ledger.useLedgerTransactions.mockReturnValue({
    data: { case_id: "case-1", transactions: [], total: 0 },
    isPending: false,
    isError: false,
    error: null,
  })
}

/**
 * One mock serves both ledger panels, and only one of them is mounted at a
 * time, so what this returns is whatever the tab on screen is reading.
 */
function ledgerWithRows(rows: LedgerTransaction[]) {
  ledger.useLedgerTransactions.mockReturnValue({
    data: { case_id: "case-1", transactions: rows, total: rows.length },
    isPending: false,
    isError: false,
    error: null,
  })
}

/** Idle, and never asked to do anything. See the mock's comment. */
function adjudicationIdle() {
  adjudication.useRowAdjudication.mockReturnValue({
    mutate: vi.fn(),
    reset: vi.fn(),
    isPending: false,
    data: undefined,
    error: null,
  })
}

/** Nothing decided: the decisions tab says so rather than drawing a table. */
function decisionsEmpty() {
  decisions.useCaseDecisions.mockReturnValue({
    data: {
      case_id: "case-1",
      decisions: [],
      total: 0,
      limit: 100,
      offset: 0,
      truncated: false,
    },
    isPending: false,
    isError: false,
    error: null,
  })
}

/** No attempt recorded: the notice stays silent, the attempts tab says so. */
function runsEmpty() {
  runs.useIngestionRuns.mockReturnValue({
    data: { case_id: "case-1", runs: [], total: 0 },
    isPending: false,
    isError: false,
    error: null,
  })
}

/**
 * `TooltipProvider` is mounted app-wide in `app/providers.tsx`, so the page
 * always has one in production. Without it here the transaction table throws
 * into its error boundary, and a tab asserted to be showing the graph would in
 * fact be showing a caught error.
 */
// Real auxiliary panels need the same query provider as the application.
// Keep it stable across rerenders, but isolate its cache between tests.
let pageQueries: QueryClient
beforeEach(() => {
  pageQueries = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  // The People view waits for the complete account directory before declaring
  // an empty scope; this page fixture has no saved or quiet accounts.
  pageQueries.setQueryDefaults(["financial-ledger", "case-1", "account-parties"], { staleTime: Infinity })
  pageQueries.setQueryData(["financial-ledger", "case-1", "account-parties"], {
    case_id: "case-1", revision: "a".repeat(64), accounts: [], parties: [], history: [], source_choices: [],
  })
})

function pageTree(entry = "/cases/case-1/financial") {
  return (
    <QueryClientProvider client={pageQueries}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[entry]}>
          <Routes>
            <Route path="/cases/:id/financial" element={<FinancialPage />} />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>
  )
}

function renderPage() {
  return render(pageTree())
}

/** The toolbar's search box. Present only where the graph chrome is drawn. */
const GRAPH_SEARCH = "Search transactions..."

/**
 * Radix tab triggers change the tab on `mousedown`, verified in
 * `@radix-ui/react-tabs` (its trigger has no `onClick`). `fireEvent.click`
 * dispatches no `mousedown`, so it leaves the tab where it was and every
 * assertion after it silently describes the previous tab.
 */
function selectTab(name: string) {
  const tab = screen.queryByRole("tab", { name })
  if (tab) fireEvent.mouseDown(tab)
  else {
    fireEvent.pointerDown(
      screen.getByRole("button", { name: /^More financial tools/ }),
      { button: 0, ctrlKey: false }
    )
    fireEvent.click(screen.getByRole("menuitem", { name }))
  }
}

describe("FinancialPage", () => {
  beforeEach(() => {
    localStorage.clear()
    useFinancialStore.getState().reset()
    graph.useTransactions.mockReset()
    ledger.useLedgerTransactions.mockReset()
    runs.useIngestionRuns.mockReset()
    adjudication.useRowAdjudication.mockReset()
    ledgerEmpty()
    runsEmpty()
    adjudicationIdle()
  })

  it("opens the payment a link names, e.g. a ledger row the AI agent cited", async () => {
    graphWithRows()
    render(pageTree("/cases/case-1/financial?view=transactions&payment=row-7"))
    expect(await screen.findByRole("dialog", { name: "Transaction details" })).toBeVisible()
  })

  it("retains Transactions on return and clears filters only with Reset view", () => {
    graphWithRows()
    ledgerWithRows([
      makeLedgerRow({ key: "one", account_id: "a" }),
      makeLedgerRow({ key: "two", account_id: "b" }),
    ])
    useInvestigationScopeStore
      .getState()
      .apply("case-1", { accountId: "a", startDate: "2020-01-01" })
    renderPage()
    selectTab("Transactions")
    expect(ledger.useLedgerTransactions).toHaveBeenCalledWith(
      "case-1",
      expect.objectContaining({ accountId: "a" })
    )
    fireEvent.change(screen.getByLabelText("Search payments"), {
      target: { value: "my filter" },
    })
    selectTab("Findings & Observations")
    selectTab("Transactions")
    expect(screen.getByLabelText("Search payments")).toHaveValue("my filter")
    expect(
      Object.values(useInvestigationScopeStore.getState().scopes)[0]
    ).toMatchObject({ accountId: "a" })
    fireEvent.click(screen.getByRole("button", { name: "Reset view" }))
    expect(screen.getByLabelText("Search payments")).toHaveValue("")
    expect(Object.values(useInvestigationScopeStore.getState().scopes)).toEqual(
      [{}]
    )
  })

  it("opens on overview, with investigation pages and supporting tools available", () => {
    graphWithRows()
    renderPage()

    const tabs = screen.getAllByRole("tab")
    expect(tabs.map((t) => t.textContent)).toEqual([
      "Overview",
      "Statements & accounts",
      "Transactions",
      "People & businesses",
      "Follow money",
      "Embezzlement review",
      "Trends",
      "Findings & Observations",
    ])
    expect(tabs[0]).toHaveAttribute("aria-selected", "true")
  })

  it("keeps case-wide checks in Review accounts, outside statement review", () => {
    graphLoading()
    renderPage()
    selectTab("Statements & accounts")
    expect(screen.queryByText("Account checks")).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Review accounts" }))
    fireEvent.click(screen.getByText("Account checks"))
    expect(
      screen.getByRole("button", { name: "Check statement balances" })
    ).toBeInTheDocument()
    expect(
      screen.getByRole("button", { name: "Check statement coverage" })
    ).toBeInTheDocument()
    expect(
      screen.queryByText(
        /No (?:included rows in the ledger|imported payments yet)/i
      )
    ).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Statement files" }))
    expect(screen.queryByText("Account checks")).not.toBeInTheDocument()
  })

  // 390 px wide (13 Nov): the section menu plus a pinned workspace bar covered ~650 of 844 px, hiding queue rows.
  it("scrolls Statements as one page on narrow screens with the workspace bar unpinned", () => {
    graphWithRows()
    renderPage()
    selectTab("Statements & accounts")
    const bar = screen.getByRole("group", { name: "Statement workspace" })
    expect(bar.className.split(/\s+/)).not.toContain("sticky")
    expect(bar.className.split(/\s+/)).toContain("md:sticky")
    const page = bar.closest("[data-narrow-page-scroll]")
    expect(page?.className.split(/\s+/)).toContain("max-md:overflow-y-auto")
  })

  // 390 px wide (13 Nov): the menu, the payments switch and the search bar filled the screen and the payment list
  // scrolled in a 282 px inner panel below them.
  it("scrolls Transactions as one page on narrow screens", () => {
    graphWithRows()
    renderPage()
    selectTab("Transactions")
    const heading = screen.getByRole("heading", { level: 2, name: /^Transactions/ })
    const list = heading.closest("header")?.parentElement
    expect(list?.className.split(/\s+/)).toContain("max-md:overflow-visible")
    const page = heading.closest("[data-narrow-page-scroll]")
    expect(page?.className.split(/\s+/)).toContain("max-md:overflow-y-auto")
  })

  // This journey renders every retained tab repeatedly and checks the original file input.
  // It is one journey on purpose: the same input element has to survive every switch.
  // Measured on the shared deploy box: 41.5 s run alone, 252 s in a full run under load. On 4 Nov: 129 s alone at
  // load 26-32; past the unit project's 300 s budget alone at load 39-49 on the earlier ledger mock, and in its whole
  // file at load ~45 on the current one. The 900 s budget is a hang guard; nothing here asserts time.
  it("retains the selected PDF when switching financial tabs and transaction modes", () => {
    graphWithRows()
    renderPage()
    selectTab("Statements & accounts")
    // The review queue opens first; uploads live under Statement files.
    expect(
      within(
        screen.getByRole("group", { name: "Statement workspace" })
      ).getByRole("button", { name: "Review queue" })
    ).toHaveAttribute("aria-pressed", "true")
    fireEvent.click(
      within(
        screen.getByRole("group", { name: "Statement workspace" })
      ).getByRole("button", { name: "Statement files" })
    )
    act(() =>
      useStatementWorkspace.getState().setOpen("anonymous:case-1", true)
    )
    fireEvent.click(screen.getByRole("button", { name: "Upload a statement" }))
    const input = screen.getByLabelText("PDF document") as HTMLInputElement
    const file = new File(["pdf"], "unfinished-statement.pdf", {
      type: "application/pdf",
    })
    fireEvent.change(input, { target: { files: [file] } })
    fireEvent.click(screen.getByRole("button", { name: "Review accounts" }))
    expect(screen.getByText("unfinished-statement.pdf")).not.toBeVisible()
    selectTab("Transactions")
    expect(screen.getByText("unfinished-statement.pdf")).not.toBeVisible()
    selectTab("Statements & accounts")
    fireEvent.click(
      within(
        screen.getByRole("group", { name: "Statement workspace" })
      ).getByRole("button", {
        name: "Statement files",
      })
    )
    expect(screen.getByText("unfinished-statement.pdf")).not.toBeVisible()
    fireEvent.click(screen.getByRole("button", { name: "Remove imports…" }))
    expect(
      screen.getByRole("heading", { name: "Remove imports or start again" })
    ).toBeVisible()
    expect(screen.getByText("unfinished-statement.pdf")).not.toBeVisible()
    fireEvent.click(
      within(
        screen.getByRole("group", { name: "Statement workspace" })
      ).getByRole("button", { name: "Statement files" })
    )
    fireEvent.click(
      screen.getByRole("button", { name: "Continue last statement review" })
    )
    expect(screen.getByLabelText("PDF document")).toBe(input)
    expect(screen.getByText("unfinished-statement.pdf")).toBeVisible()
    selectTab("Transactions")
    fireEvent.click(
      screen.getByRole("button", { name: "Other financial records" })
    )
    fireEvent.click(
      screen.getByRole("button", { name: "Statement payments" })
    )
    selectTab("Statements & accounts")
    fireEvent.click(
      within(
        screen.getByRole("group", { name: "Statement workspace" })
      ).getByRole("button", {
        name: "Statement files",
      })
    )
    expect(screen.getByLabelText("PDF document")).toBe(input)
    expect(input.files?.[0]).toBe(file)
  }, 900_000)

  it("mounts the ledger panel in the ledger tab", () => {
    graphWithRows()
    renderPage()
    selectTab("Transactions")

    expect(ledger.useLedgerTransactions).toHaveBeenCalledWith("case-1", {}, true)
    expect(
      screen.getAllByText(
        /No (?:included rows in the ledger|imported payments yet)/i
      )[0]
    ).toBeInTheDocument()
  })

  /**
   * The counts, filters and totals in the graph chrome are computed from graph
   * rows. Drawn above a ledger table they would read as a description of it.
   */
  it("keeps the graph chrome out of the ledger tab", () => {
    graphWithRows()
    renderPage()

    expect(screen.queryByPlaceholderText(GRAPH_SEARCH)).not.toBeInTheDocument()

    selectTab("Transactions")
    expect(screen.queryByPlaceholderText(GRAPH_SEARCH)).not.toBeInTheDocument()
    fireEvent.click(
      screen.getByRole("button", { name: "Other financial records" })
    )
    expect(
      screen.getByPlaceholderText("Search other financial records...")
    ).toBeInTheDocument()
  })

  /** The case that used to be unreachable: ledger rows, no graph. */
  it("opens the source-linked pattern review screen", () => {
    graphEmpty()
    renderPage()
    selectTab("Look for patterns")
    expect(
      screen.getByRole("heading", { name: "Patterns to investigate" })
    ).toBeInTheDocument()
  })

  it("still reaches the ledger when the graph has no rows", () => {
    graphEmpty()
    renderPage()
    selectTab("Transactions")

    expect(screen.getAllByRole("tab")).toHaveLength(8)
    expect(
      screen.getAllByText(
        /No (?:included rows in the ledger|imported payments yet)/i
      )[0]
    ).toBeInTheDocument()
  })

  it("still reaches the ledger while the graph query is in flight", () => {
    graphLoading()
    renderPage()
    selectTab("Transactions")

    expect(screen.getAllByRole("tab")).toHaveLength(8)
    expect(
      screen.getAllByText(
        /No (?:included rows in the ledger|imported payments yet)/i
      )[0]
    ).toBeInTheDocument()
  })

  it("says it is loading other records, and a failed load is not shown as no records", () => {
    graphLoading()
    const view = renderPage()
    selectTab("Transactions")
    fireEvent.click(
      screen.getByRole("button", { name: "Other financial records" })
    )
    expect(screen.getByTestId("records-loading").textContent).toContain(
      "Loading other financial records…"
    )
    graph.useTransactions.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error("The server took too long"),
    })
    view.rerender(pageTree())
    const failure = screen.getByTestId("records-error").textContent
    expect(failure).toContain("These records could not be loaded")
    expect(failure).toContain("The server took too long")
    expect(
      screen.queryByText("No other financial records")
    ).not.toBeInTheDocument()
  })

  it("reads the graph's records only where they are shown: Other financial records", () => {
    graphEmpty()
    renderPage()
    const enabled = () =>
      graph.useTransactions.mock.calls.map((call) => call[2]?.enabled)
    // Overview, then Transactions with statement payments: the graph's 33.6 MB read (d5b330d1) is not asked for.
    expect(enabled().every((value) => value === false)).toBe(true)
    selectTab("Transactions")
    expect(enabled().every((value) => value === false)).toBe(true)
    fireEvent.click(
      screen.getByRole("button", { name: "Other financial records" })
    )
    expect(enabled().at(-1)).toBe(true)
  })

  it("says it is loading until the graph's answer arrives, never no records", () => {
    // The first render after the read is enabled: no answer yet, and no fetch flag either.
    graph.useTransactions.mockReturnValue({ data: undefined, isLoading: false, isError: false })
    renderPage()
    selectTab("Transactions")
    fireEvent.click(
      screen.getByRole("button", { name: "Other financial records" })
    )
    expect(screen.getByTestId("records-loading")).toBeInTheDocument()
    expect(screen.queryByText("No other financial records")).not.toBeInTheDocument()
  })

  it("shows the graph's empty state inside the graph tab, not over the page", () => {
    graphEmpty()
    renderPage()

    expect(
      screen.queryByText("No documentary transactions")
    ).not.toBeInTheDocument()

    selectTab("Transactions")
    fireEvent.click(
      screen.getByRole("button", { name: "Other financial records" })
    )
    expect(screen.getByText("No other financial records")).toBeInTheDocument()
    expect(screen.queryByPlaceholderText(GRAPH_SEARCH)).not.toBeInTheDocument()
  })
})

/**
 * The attempts tab is the record of what was loaded into the ledger. Its own
 * behaviour is covered in `IngestionRunsPanel.test.tsx`; what is asserted here
 * is only that the page reaches it, and reaches it without the graph.
 */
describe("FinancialPage, the attempts tab", () => {
  beforeEach(() => {
    localStorage.clear()
    useFinancialStore.getState().reset()
    graph.useTransactions.mockReset()
    ledger.useLedgerTransactions.mockReset()
    runs.useIngestionRuns.mockReset()
    adjudication.useRowAdjudication.mockReset()
    ledgerEmpty()
    runsEmpty()
    adjudicationIdle()
  })

  it("mounts the attempts panel when the tab is selected", () => {
    graphWithRows()
    renderPage()

    expect(
      screen.queryByText("No attempts recorded against this case")
    ).not.toBeInTheDocument()

    selectTab("Processing history")
    expect(
      screen.getByText("No attempts recorded against this case")
    ).toBeInTheDocument()
  })

  /**
   * The counts and filters in the graph chrome describe graph rows. Drawn above
   * the record of ingestion attempts they would read as a description of it.
   */
  it("keeps the graph chrome out of the attempts tab", () => {
    graphWithRows()
    renderPage()

    selectTab("Processing history")
    expect(screen.queryByPlaceholderText(GRAPH_SEARCH)).not.toBeInTheDocument()
  })

  /** Ledger rows and no graph: the record of what put them there is reachable. */
  it("reaches the attempts tab when the graph has no rows", () => {
    graphEmpty()
    renderPage()

    selectTab("Processing history")
    expect(
      screen.getByText("No attempts recorded against this case")
    ).toBeInTheDocument()
    expect(
      screen.queryByText("No documentary transactions")
    ).not.toBeInTheDocument()
  })

  /**
   * The notice above the ledger and the attempts tab must share one fetch. That
   * holds only while every caller passes the case id and nothing else, so the
   * page is checked for a stray second argument here as well as in the panel.
   */
  it("reads the attempts with no window and no status filter", () => {
    graphWithRows()
    renderPage()

    selectTab("Processing history")
    for (const call of runs.useIngestionRuns.mock.calls) {
      expect(call).toEqual(["case-1"])
    }
  })
})

/**
 * The decisions tab shows the record of what was decided about this case's
 * evidence and on what grounds. Its own behaviour is covered in
 * `DecisionsPanel.test.tsx`; what is asserted here is that the page reaches it,
 * that it reaches it without the graph, and that the panel is mounted only when
 * the tab is on screen.
 */
describe("FinancialPage, the decisions tab", () => {
  beforeEach(() => {
    localStorage.clear()
    useFinancialStore.getState().reset()
    graph.useTransactions.mockReset()
    ledger.useLedgerTransactions.mockReset()
    runs.useIngestionRuns.mockReset()
    adjudication.useRowAdjudication.mockReset()
    decisions.useCaseDecisions.mockReset()
    ledgerEmpty()
    runsEmpty()
    decisionsEmpty()
    adjudicationIdle()
  })

  it("mounts the decisions panel when the tab is selected", () => {
    graphWithRows()
    renderPage()

    expect(
      screen.queryByText("Nothing has been decided about this case")
    ).not.toBeInTheDocument()

    selectTab("Change history")
    expect(
      screen.getByText("Nothing has been decided about this case")
    ).toBeInTheDocument()
  })

  /**
   * The counts and filters in the graph chrome describe graph rows. Drawn above
   * the record of decisions they would read as a description of it.
   */
  it("keeps the graph chrome out of the decisions tab", () => {
    graphWithRows()
    renderPage()

    selectTab("Change history")
    expect(screen.queryByPlaceholderText(GRAPH_SEARCH)).not.toBeInTheDocument()
  })

  /**
   * Ledger rows and no graph. This is the case a decision is most likely to
   * have been taken on, because quarantining a row is one of the things that
   * keeps it out of the graph in the first place.
   */
  it("reaches the decisions tab when the graph has no rows", () => {
    graphEmpty()
    renderPage()

    selectTab("Change history")
    expect(
      screen.getByText("Nothing has been decided about this case")
    ).toBeInTheDocument()
    expect(
      screen.queryByText("No documentary transactions")
    ).not.toBeInTheDocument()
  })

  /**
   * The panel is handed the case and nothing else. A second argument, even
   * `{}`, would open a second cache entry against the same page, for the reason
   * `use-case-decisions.ts` records.
   */
  it("reads the decisions with no filters and no window", () => {
    graphWithRows()
    renderPage()

    selectTab("Change history")
    for (const call of decisions.useCaseDecisions.mock.calls) {
      expect(call).toEqual(["case-1"])
    }
  })
})

/**
 * The held-out tab shows the rows a case's totals leave out. Its own behaviour
 * is covered in `QuarantinePanel.test.tsx`; what is asserted here is that the
 * page reaches it, that it reaches it without the graph, and that it asks for
 * the quarantined population rather than the ledger's default one.
 */
describe("FinancialPage, the held-out tab", () => {
  beforeEach(() => {
    localStorage.clear()
    useFinancialStore.getState().reset()
    graph.useTransactions.mockReset()
    ledger.useLedgerTransactions.mockReset()
    runs.useIngestionRuns.mockReset()
    adjudication.useRowAdjudication.mockReset()
    ledgerEmpty()
    runsEmpty()
    adjudicationIdle()
  })

  it("mounts the quarantine panel when the tab is selected", () => {
    graphWithRows()
    renderPage()

    expect(
      screen.queryByText(/No payments are waiting in excluded transactions/i)
    ).not.toBeInTheDocument()

    selectTab("Excluded transactions")
    expect(
      screen.getByText(/No payments are waiting in excluded transactions/i)
    ).toBeInTheDocument()
  })

  /**
   * The one claim this tab cannot get wrong. Every sentence on it is about
   * quarantine, and the ledger read defaults to `admitted` when no status is
   * sent, so a missing status here would put admitted rows under copy saying
   * they are being held out of the totals.
   */
  it("asks the ledger for the quarantined rows", () => {
    graphWithRows()
    renderPage()

    selectTab("Excluded transactions")
    expect(ledger.useLedgerTransactions).toHaveBeenCalledWith("case-1", {
      ledgerStatus: "quarantined",
    })
  })

  /** The counts and filters in the graph chrome describe graph rows. */
  it("keeps the graph chrome out of the held-out tab", () => {
    graphWithRows()
    renderPage()

    selectTab("Excluded transactions")
    expect(screen.queryByPlaceholderText(GRAPH_SEARCH)).not.toBeInTheDocument()
  })

  /** Ledger rows and no graph: what the totals exclude is still reachable. */
  it("reaches the held-out tab when the graph has no rows", () => {
    graphEmpty()
    renderPage()

    selectTab("Excluded transactions")
    expect(
      screen.getByText(/No payments are waiting in excluded transactions/i)
    ).toBeInTheDocument()
    expect(
      screen.queryByText("No documentary transactions")
    ).not.toBeInTheDocument()
  })
})

/**
 * Where the dialog is mounted, and why it has to be there.
 *
 * The change a person asks for on a row is answered once, in the response to
 * that one write, and the answer includes whether the change rescued a
 * reconciled period. Nothing else on this screen says it. So the dialog has to
 * outlive two things that happen the moment a change succeeds: the row leaving
 * the list it was clicked in, and the person moving off the tab that list was
 * on. Both are tested below by taking the row away underneath an open dialog,
 * which is what the ledger invalidation does in production.
 *
 * A dialog owned by either panel fails the first of these, because both panels
 * return an empty state before rendering anything below it. A dialog rendered
 * inside `TabsContent` fails the second, because only the active tab's content
 * is mounted.
 */
describe("FinancialPage, the row adjudication dialog", () => {
  beforeEach(() => {
    localStorage.clear()
    useFinancialStore.getState().reset()
    graph.useTransactions.mockReset()
    ledger.useLedgerTransactions.mockReset()
    runs.useIngestionRuns.mockReset()
    adjudication.useRowAdjudication.mockReset()
    runsEmpty()
    adjudicationIdle()
  })

  it("opens on the row whose action was pressed, from the ledger tab", () => {
    graphWithRows()
    ledgerWithRows([makeLedgerRow({ key: "txn-9" })])
    renderPage()

    if (
      ["transactions", "overview"].includes(
        useFinancialStore.getState().mainView
      )
    )
      selectTab("Import review")
    fireEvent.click(
      within(screen.getByRole("tabpanel")).getByTestId("ledger-row-action")
    )

    expect(screen.getByTestId("adjudication-row")).toHaveAttribute(
      "data-row-key",
      "txn-9"
    )
  })

  it("opens on the row whose action was pressed, from the held-out tab", () => {
    graphWithRows()
    ledgerWithRows([
      makeLedgerRow({
        key: "txn-4",
        ledger_status: "quarantined",
        quarantine_reason: "balance_break",
      }),
    ])
    renderPage()

    selectTab("Excluded transactions")
    if (
      ["transactions", "overview"].includes(
        useFinancialStore.getState().mainView
      )
    )
      selectTab("Import review")
    fireEvent.click(
      within(screen.getByRole("tabpanel")).getByTestId("ledger-row-action")
    )

    expect(screen.getByTestId("adjudication-row")).toHaveAttribute(
      "data-row-key",
      "txn-4"
    )
  })

  /**
   * The list going empty is what a successful release looks like from this
   * page: the ledger reads are invalidated and the row is no longer in the
   * quarantined population. The panel is correct to show its empty state. The
   * dialog holding the only statement of what the change did must not go with
   * it.
   */
  it("stays open after its row leaves the list underneath it", () => {
    graphWithRows()
    ledgerWithRows([
      makeLedgerRow({ key: "txn-4", ledger_status: "quarantined" }),
    ])
    const { rerender } = renderPage()

    selectTab("Excluded transactions")
    if (
      ["transactions", "overview"].includes(
        useFinancialStore.getState().mainView
      )
    )
      selectTab("Import review")
    fireEvent.click(
      within(screen.getByRole("tabpanel")).getByTestId("ledger-row-action")
    )
    expect(screen.getByTestId("adjudication-row")).toBeInTheDocument()

    ledgerEmpty()
    rerender(pageTree())

    expect(
      screen.getByText(/No payments are waiting in excluded transactions/i)
    ).toBeInTheDocument()
    expect(screen.getByTestId("adjudication-row")).toHaveAttribute(
      "data-row-key",
      "txn-4"
    )
  })

  /**
   * The same guard on the other side. Setting a row aside takes it out of the
   * admitted population, so the ledger tab empties underneath the dialog in
   * exactly the way the held-out tab does.
   *
   * There is no companion test for a change of tab while the dialog is open,
   * because there is no such thing: the dialog is modal, so Radix hides the
   * rest of the document from the accessibility tree and the tab strip cannot
   * be reached behind it. Mounting outside `Tabs` is still what the other six
   * dialogs on this page do, and it costs nothing to match them.
   */
  it("stays open after its row leaves the ledger underneath it", () => {
    graphWithRows()
    ledgerWithRows([makeLedgerRow({ key: "txn-9" })])
    const { rerender } = renderPage()

    if (
      ["transactions", "overview"].includes(
        useFinancialStore.getState().mainView
      )
    )
      selectTab("Import review")
    fireEvent.click(
      within(screen.getByRole("tabpanel")).getByTestId("ledger-row-action")
    )
    expect(screen.getByTestId("adjudication-row")).toBeInTheDocument()

    ledgerEmpty()
    rerender(pageTree())

    expect(
      screen.getAllByText(
        /No (?:included rows in the ledger|imported payments yet)/i
      )[0]
    ).toBeInTheDocument()
    expect(screen.getByTestId("adjudication-row")).toHaveAttribute(
      "data-row-key",
      "txn-9"
    )
  })

  it("closes only when the person closes it", () => {
    graphWithRows()
    ledgerWithRows([makeLedgerRow({ key: "txn-9" })])
    renderPage()

    if (
      ["transactions", "overview"].includes(
        useFinancialStore.getState().mainView
      )
    )
      selectTab("Import review")
    fireEvent.click(
      within(screen.getByRole("tabpanel")).getByTestId("ledger-row-action")
    )
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }))

    expect(screen.queryByTestId("adjudication-row")).not.toBeInTheDocument()
  })
})

it("shows the classification census even when both the graph and admitted ledger are empty", () => {
  useFinancialStore.getState().reset()
  graphEmpty()
  ledgerEmpty()
  runsEmpty()
  adjudicationIdle()
  renderPage()
  selectTab("Import review")
  expect(screen.getByTestId("proof-standing-totals")).toHaveTextContent(
    "5 financial source documents"
  )
  expect(standing.useProofStanding).toHaveBeenCalledWith("case-1")
  expect(screen.getByTestId("proof-standing-panel")).toBeInTheDocument()
  expect(
    screen.getByRole("region", { name: "Duplicate candidates" })
  ).toBeInTheDocument()
})

vi.mock("../hooks/use-duplicate-candidates", () => ({
  useDuplicateCandidates: () => ({
    isPending: true,
    isFetching: false,
    refetch: vi.fn(),
  }),
}))

describe("FinancialPage authoritative Trends", () => {
  beforeEach(() => {
    localStorage.clear()
    useFinancialStore.getState().reset()
    ledgerEmpty()
    runsEmpty()
    adjudicationIdle()
  })
  it.each(["empty", "loading"])(
    "reaches ledger trends with a %s graph",
    (state) => {
      if (state === "empty") graphEmpty()
      else graphLoading()
      renderPage()
      selectTab("Trends")
      expect(
        screen.getByRole("heading", { name: "Trends" })
      ).toBeInTheDocument()
      expect(
        screen.getByText(/No dated payments in this scope/)
      ).toBeInTheDocument()
      expect(
        screen.queryByPlaceholderText(GRAPH_SEARCH)
      ).not.toBeInTheDocument()
      expect(screen.queryByText("Money Out")).not.toBeInTheDocument()
    }
  )
  it("separates intelligence and always permits returning to ledger analysis", () => {
    graphEmpty()
    renderPage()
    selectTab("Trends")
    fireEvent.click(
      screen.getByRole("button", { name: "Other financial records" })
    )
    expect(
      screen.queryByRole("heading", { name: "Trends" })
    ).not.toBeInTheDocument()
    expect(
      within(screen.getByRole("tabpanel")).getByText(
        /correcting a statement payment does not change these records/
      )
    ).toBeInTheDocument()
    fireEvent.click(
      screen.getByRole("button", { name: "Statement payments" })
    )
    expect(screen.getByRole("heading", { name: "Trends" })).toBeInTheDocument()
  })
})

describe("FinancialPage authoritative Transactions", () => {
  beforeEach(() => {
    localStorage.clear()
    useFinancialStore.getState().reset()
    ledgerEmpty()
    runsEmpty()
    adjudicationIdle()
  })
  it.each(["empty", "loading", "populated"])(
    "shows ledger transactions independently of a %s graph",
    (state) => {
      if (state === "empty") graphEmpty()
      else if (state === "loading") graphLoading()
      else graphWithRows()
      renderPage()
      selectTab("Transactions")
      expect(
        screen.getAllByText(
          /No (?:included rows in the ledger|imported payments yet)/i
        )[0]
      ).toBeInTheDocument()
      expect(
        screen.getByRole("button", { name: "Add statements" })
      ).toBeInTheDocument()
      expect(
        screen.queryByRole("region", { name: "Statement import" })
      ).not.toBeInTheDocument()
      expect(
        screen.queryByPlaceholderText(GRAPH_SEARCH)
      ).not.toBeInTheDocument()
      expect(screen.queryByText("Money Out")).not.toBeInTheDocument()
    }
  )
  it("returns from intelligence to current ledger readings", () => {
    graphEmpty()
    renderPage()
    selectTab("Transactions")
    fireEvent.click(
      screen.getByRole("button", { name: "Other financial records" })
    )
    expect(
      screen.queryByText(
        /No (?:included rows in the ledger|imported payments yet)/i
      )
    ).not.toBeVisible()
    expect(
      within(screen.getByRole("tabpanel")).getByText(
        /correcting a statement payment does not change these records/
      )
    ).toBeInTheDocument()
    fireEvent.click(
      screen.getByRole("button", { name: "Statement payments" })
    )
    expect(
      screen.getAllByText(
        /No (?:included rows in the ledger|imported payments yet)/i
      )[0]
    ).toBeInTheDocument()
  })
})

describe("FinancialPage authoritative Counterparties", () => {
  beforeEach(() => {
    localStorage.clear()
    useFinancialStore.getState().reset()
    ledgerEmpty()
    runsEmpty()
    adjudicationIdle()
  })
  it.each(["empty", "loading", "populated"])(
    "shows ledger transactions independently of a %s graph",
    (state) => {
      if (state === "empty") graphEmpty()
      else if (state === "loading") graphLoading()
      else graphWithRows()
      renderPage()
      selectTab("People & businesses")
      expect(
        screen.getByRole("heading", { name: "People & businesses" })
      ).toBeInTheDocument()
      expect(
        screen.getByText("No imported payments in this scope")
      ).toBeInTheDocument()
      expect(
        screen.queryByPlaceholderText(GRAPH_SEARCH)
      ).not.toBeInTheDocument()
      expect(screen.queryByText("Money Out")).not.toBeInTheDocument()
    }
  )
  it("says counterparty analysis is for statement payments when other records are shown", () => {
    // With other records loaded, the tab shows only this notice: no sender or beneficiary tables.
    graphWithRows()
    renderPage()
    selectTab("People & businesses")
    fireEvent.click(
      screen.getByRole("button", { name: "Other financial records" })
    )
    const panel = screen.getByRole("tabpanel")
    expect(
      within(panel).getByText("Counterparty analysis is only available for transactions")
    ).toBeInTheDocument()
    expect(
      within(panel).getByText("Select Statement payments above to examine who paid or received money.")
    ).toBeInTheDocument()
    expect(within(panel).queryByText("Senders")).not.toBeInTheDocument()
    expect(within(panel).queryByText("Beneficiaries")).not.toBeInTheDocument()
  })
  it("returns from intelligence to current ledger readings", () => {
    graphEmpty()
    renderPage()
    selectTab("People & businesses")
    fireEvent.click(
      screen.getByRole("button", { name: "Other financial records" })
    )
    expect(
      screen.queryByRole("heading", { name: "People & businesses" })
    ).not.toBeInTheDocument()
    expect(
      within(screen.getByRole("tabpanel")).getByText(
        /correcting a statement payment does not change these records/
      )
    ).toBeInTheDocument()
    fireEvent.click(
      screen.getByRole("button", { name: "Statement payments" })
    )
    expect(
      screen.getByRole("heading", { name: "People & businesses" })
    ).toBeInTheDocument()
  })
})
