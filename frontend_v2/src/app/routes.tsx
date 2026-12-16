import { Suspense } from "react"
import { timedLazy as lazy } from "@/lib/timed-lazy"
import { Routes, Route, Navigate, useLocation } from "react-router-dom"
import { PageLoading } from "./page-loading"
import { LoginPage } from "@/features/auth/components/LoginPage"
import { ProtectedRoute } from "@/features/auth/components/ProtectedRoute"
import { AppLayout } from "./layouts/AppLayout"
import { CaseLayout } from "./layouts/CaseLayout"
import { AdminLayout } from "./layouts/AdminLayout"
import { CaseManagementPage } from "@/features/cases/components/CaseManagementPage"

// Lazy-loaded heavy views
const EvidenceExplorer = lazy(() =>
  import("@/features/evidence/components/EvidenceExplorer").then((m) => ({
    default: m.EvidenceExplorer,
  }))
)
const PicturesPage = lazy(() => import("@/features/evidence/readings/PicturesPage"))
const TextWorkbenchPage = lazy(() =>
  import("@/features/evidence/components/TextWorkbenchPage").then((m) => ({
    default: m.TextWorkbenchPage,
  }))
)
const GraphPage = lazy(() =>
  import("@/features/graph/components/GraphPage").then((m) => ({
    default: m.GraphPage,
  }))
)
const TimelinePage = lazy(() =>
  import("@/features/timeline/components/TimelinePage").then((m) => ({
    default: m.TimelinePage,
  }))
)
const MapPage = lazy(() =>
  import("@/features/map/components/MapPage").then((m) => ({
    default: m.MapPage,
  }))
)
const TablePage = lazy(() =>
  import("@/features/table/components/TablePage").then((m) => ({
    default: m.TablePage,
  }))
)
const FinancialPage = lazy(() =>
  import("@/features/financial/components/FinancialPage").then((m) => ({
    default: m.FinancialPage,
  }))
)
const AroundEventPage = lazy(() => import("@/features/overlap/money/AroundEventPage"))
const PhonePrototypePage = lazy(() => import("@/features/phones/prototype/PhonePrototypePage"))
const PhoneGuidePage = lazy(() => import("@/features/phones/PhoneGuidePage"))
const MoneySignalsPage = lazy(() => import("@/features/phones/analysis/MoneySignalsPage"))
const DeletionTimelinePage = lazy(() => import("@/features/phones/analysis/DeletionTimelinePage"))
const RelationshipsPage = lazy(() => import("@/features/phones/analysis/RelationshipsPage"))
const DeviceUsersPage = lazy(() => import("@/features/phones/analysis/DeviceUsersPage"))
const OtherDevicesPage = lazy(() => import("@/features/phones/analysis/OtherDevicesPage"))
const PlansPage = lazy(() => import("@/features/phones/analysis/PlansPage"))
const MonitoringAppsPage = lazy(() => import("@/features/phones/analysis/MonitoringAppsPage"))
const ReparsePage = lazy(() => import("@/features/phones/analysis/ReparsePage"))
const IncidentWindowPage = lazy(() => import("@/features/phones/analysis/IncidentWindowPage"))
const MessagesAcrossPhonesPage = lazy(() => import("@/features/phones/analysis/MessagesAcrossPhonesPage"))
const GroupRolesPage = lazy(() => import("@/features/phones/analysis/GroupRolesPage"))
const TypedWordsPage = lazy(() => import("@/features/phones/analysis/TypedWordsPage"))
const IntentPage = lazy(() => import("@/features/phones/analysis/IntentPage"))
const CommonContactsPage = lazy(() => import("@/features/phones/analysis/CommonContactsPage"))
const ContactMatrixPage = lazy(() => import("@/features/phones/analysis/ContactMatrixPage"))
const NumberSwitchingPage = lazy(() => import("@/features/phones/analysis/NumberSwitchingPage"))
const ExtractionComparisonPage = lazy(() => import("@/features/phones/analysis/ExtractionComparisonPage"))
const AnalysesPage = lazy(() => import("@/features/phones/analysis/AnalysesPage"))
const PatternsPage = lazy(() =>
  import("@/features/pattern/components/PatternsPage").then((m) => ({ default: m.PatternsPage }))
)
const PhoneSetupPage = lazy(() => import("@/features/phones/setup/SetupPage"))
const PhoneCompletePage = lazy(() => import("@/features/phones/check/CompletePage"))
const ConversationsPage = lazy(() => import("@/features/conversations/ConversationsPage"))
const TranslationsPage = lazy(() => import("@/features/phones/english/TranslationsPage"))
const MediaPage = lazy(() => import("@/features/phones/media/MediaPage"))
const MediaSpreadPage = lazy(() => import("@/features/phones/media/MediaSpreadPage"))
const PhoneAskPage = lazy(() => import("@/features/phones/ask/AskPage"))
const PersonAcrossPage = lazy(() => import("@/features/phones/person/PersonAcrossPage").then((m) => ({ default: m.PersonAcrossPage })))
const BetweenPage = lazy(() => import("@/features/phones/between/BetweenPage").then((m) => ({ default: m.BetweenPage })))
const PhoneDayPage = lazy(() => import("@/features/phones/chronology/PhoneDayPage"))
const PhoneAppsPage = lazy(() => import("@/features/phones/apps/PhoneAppsPage"))
const MomentPage = lazy(() => import("@/features/phones/moment/MomentPage").then((m) => ({ default: m.MomentPage })))
const PhonesIndexPage = lazy(() => import("@/features/conversations/PhoneRoutes").then((m) => ({ default: m.PhonesIndexPage })))
const PhoneRecordsRoute = lazy(() => import("@/features/conversations/PhoneRoutes").then((m) => ({ default: m.PhoneRecordsRoute })))
const SearchResultsPage = lazy(() => import("@/features/search/components/SearchResultsPage"))
const PhoneSearchPage = lazy(() => import("@/features/phones/search/PhoneSearchPage"))
const AddPhonePage = lazy(() => import("@/features/phones/add/AddPhonePage"))
const RelationsPage = lazy(() => import("@/features/relations/RelationsPage"))
const KeywordListsPage = lazy(() => import("@/features/search/components/KeywordListsPage"))
const RecordByIdRoute = lazy(() => import("@/features/conversations/PhoneRoutes").then((m) => ({ default: m.RecordByIdRoute })))
const PhoneSummaryPage = lazy(() => import("@/features/phones/summary/PhoneSummaryPage"))
const MentionsPage = lazy(() => import("@/features/phones/mentions/MentionsPage"))
const DossiersPage = lazy(() =>
  import("@/features/dossiers/components/DossiersPage").then((m) => ({
    default: m.DossiersPage,
  }))
)

// Lazy-loaded feature pages
const ChatPage = lazy(() =>
  import("@/features/chat/components/ChatPage").then((m) => ({
    default: m.ChatPage,
  }))
)
const AgentPage = lazy(() =>
  import("@/features/agent/components/AgentPage").then((m) => ({
    default: m.AgentPage,
  }))
)
const WorkspacePage = lazy(() =>
  import("@/features/workspace/components/WorkspacePage").then((m) => ({
    default: m.WorkspacePage,
  }))
)
const ReportsPage = lazy(() =>
  import("@/features/reports/components/ReportsPage").then((m) => ({
    default: m.ReportsPage,
  }))
)
const TriagePage = lazy(() =>
  import("@/features/triage/components/TriagePage").then((m) => ({
    default: m.TriagePage,
  }))
)
const CaseSettingsPage = lazy(() =>
  import("@/features/cases/components/CaseSettingsPage").then((m) => ({
    default: m.CaseSettingsPage,
  }))
)

// Lazy-loaded admin pages
const AdminDashboardPage = lazy(() =>
  import("@/features/admin/components/AdminDashboardPage").then((m) => ({
    default: m.AdminDashboardPage,
  }))
)
const UserManagementPage = lazy(() =>
  import("@/features/admin/components/UserManagementPage").then((m) => ({
    default: m.UserManagementPage,
  }))
)
const ProfileManagementPage = lazy(() =>
  import("@/features/admin/components/ProfileManagementPage").then((m) => ({
    default: m.ProfileManagementPage,
  }))
)
const SystemLogsPage = lazy(() =>
  import("@/features/admin/components/SystemLogsPage").then((m) => ({
    default: m.SystemLogsPage,
  }))
)
const BackgroundTasksPage = lazy(() =>
  import("@/features/admin/components/BackgroundTasksPage").then((m) => ({
    default: m.BackgroundTasksPage,
  }))
)
const ActivityPage = lazy(() =>
  import("@/features/admin/components/ActivityPage").then((m) => ({
    default: m.ActivityPage,
  }))
)
const SpeedPage = lazy(() =>
  import("@/features/admin/components/SpeedPage").then((m) => ({
    default: m.SpeedPage,
  }))
)
const AICostsPage = lazy(() =>
  import("@/features/admin/components/AICostsPage").then((m) => ({
    default: m.AICostsPage,
  }))
)
const PhoneRegistryPage = lazy(() =>
  import("@/features/admin/components/PhoneRegistryPage").then((m) => ({
    default: m.PhoneRegistryPage,
  }))
)
const PlatformUpdatesPage = lazy(() =>
  import("@/features/admin/components/PlatformUpdatesPage").then((m) => ({
    default: m.PlatformUpdatesPage,
  }))
)

// Lazy-loaded settings
const SettingsPage = lazy(() =>
  import("@/features/settings/components/SettingsPage").then((m) => ({
    default: m.SettingsPage,
  }))
)
const SecurityPage = lazy(() =>
  import("@/features/settings/components/SecurityPage").then((m) => ({
    default: m.SecurityPage,
  }))
)
const CorroboratePage = lazy(() =>
  import("@/features/corroborate/page/CorroboratePage").then((m) => ({
    default: m.CorroboratePage,
  }))
)
const AISettingsPage = lazy(() =>
  import("@/features/settings/components/AISettingsPage").then((m) => ({
    default: m.AISettingsPage,
  }))
)
const McpAccessPage = lazy(() =>
  import("@/features/settings/components/McpAccessPage").then((m) => ({
    default: m.McpAccessPage,
  }))
)

/** A route page behind the loading panel. */
function LazyPage({ children }: { children: React.ReactNode }) {
  return <Suspense fallback={<PageLoading />}>{children}</Suspense>
}

/** Needs a decision moved to Phones › Set up (screen 6); a link to the old address keeps its query. */
function ToPhoneSetup() {
  const { search } = useLocation()
  return <Navigate to={{ pathname: "../phones/set-up", search }} replace />
}

/**
 * The app's route table. app/route-table.ts reads this same tree (react-router's matcher) to start a page's code
 * when its link is pointed at, so AppRoutes must stay free of hooks.
 */
export function AppRoutes() {
  return (
    <Routes>
      {/* Public */}
      <Route path="/login" element={<LoginPage />} />

      {/* Protected */}
      <Route element={<ProtectedRoute />}>
        <Route element={<AppLayout />}>
          <Route path="/" element={<Navigate to="/cases" replace />} />
          <Route path="/cases" element={<LazyPage><CaseManagementPage /></LazyPage>} />
          <Route path="/triage" element={<LazyPage><TriagePage /></LazyPage>} />

          {/* Case routes */}
          <Route path="/cases/:id" element={<CaseLayout />}>
            <Route index element={<Navigate to="workspace" replace />} />
            <Route path="graph" element={<LazyPage><GraphPage /></LazyPage>} />
            <Route path="timeline" element={<LazyPage><TimelinePage /></LazyPage>} />
            <Route path="map" element={<LazyPage><MapPage /></LazyPage>} />
            <Route path="table" element={<LazyPage><TablePage /></LazyPage>} />
            <Route path="financial" element={<LazyPage><FinancialPage /></LazyPage>} />
            <Route path="financial/around-event" element={<LazyPage><AroundEventPage /></LazyPage>} />
            <Route path="cellebrite" element={<Navigate to="../phones" replace />} />
            <Route path="phones-prototype/:view?" element={<LazyPage><PhonePrototypePage /></LazyPage>} />
            <Route path="phone-review" element={<ToPhoneSetup />} />
            <Route path="conversations" element={<LazyPage><ConversationsPage /></LazyPage>} />
            <Route path="phones" element={<LazyPage><PhonesIndexPage /></LazyPage>} />
            <Route path="phones/set-up" element={<LazyPage><PhoneSetupPage /></LazyPage>} />
            <Route path="phones/search" element={<LazyPage><PhoneSearchPage /></LazyPage>} />
            <Route path="phones/add" element={<LazyPage><AddPhonePage /></LazyPage>} />
            <Route path="phones/ask" element={<LazyPage><PhoneAskPage /></LazyPage>} />
            <Route path="phones/mentions" element={<LazyPage><MentionsPage /></LazyPage>} />
            <Route path="phones/person" element={<LazyPage><PersonAcrossPage /></LazyPage>} />
            <Route path="phones/between" element={<LazyPage><BetweenPage /></LazyPage>} />
            <Route path="phones/moment" element={<LazyPage><MomentPage /></LazyPage>} />
            <Route path="phones/translations" element={<LazyPage><TranslationsPage /></LazyPage>} />
            <Route path="phones/:extraction" element={<LazyPage><PhoneSummaryPage /></LazyPage>} />
            <Route path="phones/:extraction/complete" element={<LazyPage><PhoneCompletePage /></LazyPage>} />
            <Route path="phones/:extraction/day" element={<LazyPage><PhoneDayPage /></LazyPage>} />
            <Route path="phones/:extraction/apps/:list" element={<LazyPage><PhoneAppsPage /></LazyPage>} />
            <Route path="phones/:extraction/records/conversations" element={<LazyPage><ConversationsPage /></LazyPage>} />
            <Route path="phones/:extraction/records/media" element={<LazyPage><MediaPage /></LazyPage>} />
            <Route path="phones/:extraction/records/media/spread" element={<LazyPage><MediaSpreadPage /></LazyPage>} />
            <Route path="phones/:extraction/records/:recordType" element={<LazyPage><PhoneRecordsRoute /></LazyPage>} />
            <Route path="records/:recordUid" element={<LazyPage><RecordByIdRoute /></LazyPage>} />
            <Route path="relations/:selectionId" element={<LazyPage><RelationsPage /></LazyPage>} />
            <Route path="search" element={<LazyPage><SearchResultsPage /></LazyPage>} />
            <Route path="keyword-lists" element={<LazyPage><KeywordListsPage /></LazyPage>} />
            <Route path="phone-patterns" element={<LazyPage><PatternsPage /></LazyPage>} />
            <Route path="phone-money" element={<LazyPage><MoneySignalsPage /></LazyPage>} />
            <Route path="phone-analyses/deletions" element={<LazyPage><DeletionTimelinePage /></LazyPage>} />
            <Route path="phone-analyses/relationships" element={<LazyPage><RelationshipsPage /></LazyPage>} />
            <Route path="phone-analyses/groups" element={<LazyPage><GroupRolesPage /></LazyPage>} />
            <Route path="phone-analyses/typed-words" element={<LazyPage><TypedWordsPage /></LazyPage>} />
            <Route path="phone-analyses/searches" element={<LazyPage><IntentPage /></LazyPage>} />
            <Route path="phone-analyses/common-contacts" element={<LazyPage><CommonContactsPage /></LazyPage>} />
            <Route path="phone-analyses/who-contacts-whom" element={<LazyPage><ContactMatrixPage /></LazyPage>} />
            <Route path="phone-analyses/number-changes" element={<LazyPage><NumberSwitchingPage /></LazyPage>} />
            <Route path="phone-analyses/two-extractions" element={<LazyPage><ExtractionComparisonPage /></LazyPage>} />
            <Route path="phone-analyses/two-phones" element={<LazyPage><DeviceUsersPage /></LazyPage>} />
            <Route path="phone-analyses/devices-accounts" element={<LazyPage><OtherDevicesPage /></LazyPage>} />
            <Route path="phone-analyses/plans" element={<LazyPage><PlansPage /></LazyPage>} />
            <Route path="phone-analyses/monitoring-apps" element={<LazyPage><MonitoringAppsPage /></LazyPage>} />
            <Route path="phone-analyses/read-again" element={<LazyPage><ReparsePage /></LazyPage>} />
            <Route path="phone-analyses/messages" element={<LazyPage><MessagesAcrossPhonesPage /></LazyPage>} />
            <Route path="phone-analyses/incident-window" element={<LazyPage><IncidentWindowPage /></LazyPage>} />
            <Route path="phone-analyses" element={<LazyPage><AnalysesPage /></LazyPage>} />
            <Route path="profiles" element={<Navigate to="../dossiers" replace />} />
            <Route path="dossiers" element={<LazyPage><DossiersPage /></LazyPage>} />
            <Route path="corroborate" element={<LazyPage><CorroboratePage /></LazyPage>} />
            {/* Leads are a tab of the Corroborate page (lx-corroredo E) */}
            <Route path="leads" element={<Navigate to="../corroborate?tab=leads" replace />} />
            <Route path="evidence" element={<LazyPage><EvidenceExplorer /></LazyPage>} />
            <Route path="evidence/pictures" element={<LazyPage><PicturesPage /></LazyPage>} />
            <Route path="evidence/:fileId/text" element={<LazyPage><TextWorkbenchPage /></LazyPage>} />
            <Route path="chat" element={<LazyPage><ChatPage /></LazyPage>} />
            <Route path="agent" element={<LazyPage><AgentPage /></LazyPage>} />
            <Route path="workspace" element={<LazyPage><WorkspacePage /></LazyPage>} />
            <Route path="reports" element={<LazyPage><ReportsPage /></LazyPage>} />
            <Route path="settings" element={<LazyPage><CaseSettingsPage /></LazyPage>} />
          </Route>

          {/* Admin routes */}
          <Route path="/admin" element={<AdminLayout />}>
            <Route index element={<LazyPage><AdminDashboardPage /></LazyPage>} />
            <Route path="ai-costs" element={<LazyPage><AICostsPage /></LazyPage>} />
            <Route path="users" element={<LazyPage><UserManagementPage /></LazyPage>} />
            <Route path="profiles" element={<LazyPage><ProfileManagementPage /></LazyPage>} />
            <Route path="logs" element={<LazyPage><SystemLogsPage /></LazyPage>} />
            <Route path="activity" element={<LazyPage><ActivityPage /></LazyPage>} />
            <Route path="speed" element={<LazyPage><SpeedPage /></LazyPage>} />
            <Route path="tasks" element={<LazyPage><BackgroundTasksPage /></LazyPage>} />
            <Route path="updates" element={<LazyPage><PlatformUpdatesPage /></LazyPage>} />
            <Route path="phone-registry" element={<LazyPage><PhoneRegistryPage /></LazyPage>} />
            <Route path="usage" element={<Navigate to="/admin/ai-costs" replace />} />
          </Route>

          <Route path="/settings" element={<LazyPage><SettingsPage /></LazyPage>} />
          <Route path="/settings/security" element={<LazyPage><SecurityPage /></LazyPage>} />
          <Route path="/settings/ai" element={<LazyPage><AISettingsPage /></LazyPage>} />
          <Route path="/settings/mcp" element={<LazyPage><McpAccessPage /></LazyPage>} />
          <Route path="/guide/phones" element={<LazyPage><PhoneGuidePage /></LazyPage>} />
        </Route>
      </Route>
    </Routes>
  )
}
