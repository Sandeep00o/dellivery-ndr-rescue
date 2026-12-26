import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  LayoutDashboard,
  ListFilter,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  WifiOff,
  X,
} from 'lucide-react';
import {
  ApiError,
  fetchHealth,
  fetchMetrics,
  fetchQueue,
  fetchWorkspace,
  mergeMessages,
} from './api/opsClient';
import { getInitials } from './components/badges';
import { BrandMark } from './components/BrandMark';
import { ConversationWorkspace } from './components/ConversationWorkspace';
import { LoginView } from './components/LoginView';
import { MetricsOverview } from './components/MetricsOverview';
import { ShipmentQueue } from './components/ShipmentQueue';
import { useVisibilityPolling } from './hooks/useVisibilityPolling';
import type {
  HealthResponse,
  OperatorCredentials,
  OpsMetrics,
  QueueListResponse,
  QueueQuery,
  ShipmentWorkspace,
} from './types/ops';

const CREDS_STORAGE_KEY = 'dellivery_ops_session';

type NavView = 'overview' | 'queue' | 'attention';

interface ToastState {
  message: string;
  tone: 'success' | 'info';
}

function loadSavedCreds(): OperatorCredentials | null {
  try {
    const raw = sessionStorage.getItem(CREDS_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<OperatorCredentials>;
    if (parsed.operatorId && parsed.token) {
      return { operatorId: parsed.operatorId, token: parsed.token };
    }
    return null;
  } catch {
    return null;
  }
}

export default function App() {
  const [creds, setCreds] = useState<OperatorCredentials | null>(() => loadSavedCreds());
  const [view, setView] = useState<NavView>('overview');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [metrics, setMetrics] = useState<OpsMetrics | null>(null);
  const [queueData, setQueueData] = useState<QueueListResponse | null>(null);
  const [query, setQuery] = useState<QueueQuery>({
    search: '',
    status: '',
    reason: '',
    language: '',
    control_mode: '',
    attention_only: false,
    sort_by: 'last_activity',
    sort_dir: 'desc',
    page: 1,
    per_page: 15,
  });
  const [debouncedSearch, setDebouncedSearch] = useState('');

  const [selectedAwb, setSelectedAwb] = useState<string | null>(null);
  const [workspace, setWorkspace] = useState<ShipmentWorkspace | null>(null);

  const [loadingMetrics, setLoadingMetrics] = useState(false);
  const [loadingQueue, setLoadingQueue] = useState(false);
  const [loadingWorkspace, setLoadingWorkspace] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [queueError, setQueueError] = useState<string | null>(null);
  const [workspaceError, setWorkspaceError] = useState<string | null>(null);
  const [isStale, setIsStale] = useState(false);
  const [lastSyncedAt, setLastSyncedAt] = useState<Date | null>(null);
  const [toast, setToast] = useState<ToastState | null>(null);

  const notify = useCallback((message: string, tone: 'success' | 'info' = 'success') => {
    setToast({ message, tone });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 2800);
    return () => window.clearTimeout(t);
  }, [toast]);

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedSearch(query.search ?? ''), 250);
    return () => window.clearTimeout(t);
  }, [query.search]);

  const handleAuthError = useCallback((err: unknown) => {
    if (err instanceof ApiError && err.status === 401) {
      sessionStorage.removeItem(CREDS_STORAGE_KEY);
      setCreds(null);
      return true;
    }
    return false;
  }, []);

  const refreshAll = useCallback(async (): Promise<boolean> => {
    if (!creds) return true;
    try {
      const [h, m, q] = await Promise.all([
        fetchHealth().catch(() => null),
        fetchMetrics(creds),
        fetchQueue(creds, {
          ...query,
          search: debouncedSearch,
          attention_only: view === 'attention' ? true : query.attention_only,
        }),
      ]);
      if (h) setHealth(h);
      setMetrics(m);
      setQueueData(q);
      setQueueError(null);
      setIsStale(false);
      setLastSyncedAt(new Date());
      return true;
    } catch (err) {
      if (handleAuthError(err)) return false;
      setQueueError(err instanceof Error ? err.message : 'Network error');
      setIsStale(true);
      return false;
    } finally {
      setLoadingMetrics(false);
      setLoadingQueue(false);
    }
  }, [creds, debouncedSearch, handleAuthError, query, view]);

  const refreshWorkspace = useCallback(
    async (awb: string): Promise<boolean> => {
      if (!creds) return true;
      try {
        const ws = await fetchWorkspace(creds, awb);
        setWorkspace((prev) => {
          if (prev && prev.awb === ws.awb) {
            return { ...ws, messages: mergeMessages(prev.messages, ws.messages) };
          }
          return ws;
        });
        setWorkspaceError(null);
        return true;
      } catch (err) {
        if (handleAuthError(err)) return false;
        setWorkspaceError(err instanceof Error ? err.message : 'Failed to load workspace');
        return false;
      } finally {
        setLoadingWorkspace(false);
      }
    },
    [creds, handleAuthError]
  );

  // Initial & query-driven loads
  useEffect(() => {
    if (!creds) return;
    setLoadingMetrics((prev) => prev || !metrics);
    setLoadingQueue((prev) => prev || !queueData);
    void refreshAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [creds, debouncedSearch, query.status, query.reason, query.language, query.control_mode, query.attention_only, query.sort_by, query.sort_dir, query.page, query.per_page, view]);

  useEffect(() => {
    if (!creds || !selectedAwb) {
      setWorkspace(null);
      return;
    }
    setLoadingWorkspace(true);
    void refreshWorkspace(selectedAwb);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [creds, selectedAwb]);

  // Visibility-aware polling
  useVisibilityPolling(refreshAll, 6000, Boolean(creds));
  useVisibilityPolling(
    async () => (selectedAwb ? refreshWorkspace(selectedAwb) : true),
    4000,
    Boolean(creds && selectedAwb)
  );

  function handleSignIn(nextCreds: OperatorCredentials) {
    sessionStorage.setItem(CREDS_STORAGE_KEY, JSON.stringify(nextCreds));
    setCreds(nextCreds);
  }

  function handleSignOut() {
    sessionStorage.removeItem(CREDS_STORAGE_KEY);
    setCreds(null);
    setMetrics(null);
    setQueueData(null);
    setSelectedAwb(null);
    setWorkspace(null);
    setMobileMenuOpen(false);
  }

  function handleQueryChange(patch: Partial<QueueQuery>) {
    setQuery((prev) => ({ ...prev, ...patch }));
  }

  function navigateTo(nextView: NavView) {
    setView(nextView);
    setMobileMenuOpen(false);
    setSelectedAwb(null);
    if (nextView === 'attention') {
      setQuery((prev) => ({ ...prev, attention_only: true, page: 1 }));
    } else {
      setQuery((prev) => ({ ...prev, attention_only: false, page: 1 }));
    }
  }

  async function handleManualRefresh() {
    setIsRefreshing(true);
    try {
      await Promise.all([
        refreshAll(),
        selectedAwb ? refreshWorkspace(selectedAwb) : Promise.resolve(true),
      ]);
    } finally {
      setIsRefreshing(false);
    }
  }

  if (!creds) {
    return <LoginView onAuthenticated={handleSignIn} />;
  }

  const attentionCount =
    metrics?.attention_shipments_count ??
    (metrics?.escalated_conversations ?? 0) + (metrics?.failed_or_uncertain_writes ?? 0);

  const navItems: {
    id: NavView;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    badge?: number;
  }[] = [
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    { id: 'queue', label: 'NDR Queue', icon: ListFilter },
    {
      id: 'attention',
      label: 'Attention',
      icon: AlertTriangle,
      badge: attentionCount > 0 ? attentionCount : undefined,
    },
  ];

  const isHealthy = health?.database === 'ok' && !isStale;
  const pageTitle = selectedAwb
    ? 'Conversation Workspace'
    : view === 'overview'
    ? 'Operations Overview'
    : view === 'attention'
    ? 'Escalations & Failed Writes'
    : 'Live NDR Shipment Queue';

  function renderSidebarContent(collapsed: boolean, operatorId: string, isMobile = false) {
    return (
      <>
        {/* Brand */}
        <div
          className={`flex items-center border-b border-slate-800/80 h-[62px] ${
            collapsed ? 'justify-center px-2' : 'justify-between px-4'
          }`}
        >
          <div className="flex items-center gap-2.5 min-w-0">
            <BrandMark size="md" inverted />
            {!collapsed && (
              <div className="min-w-0">
                <p className="text-[13.5px] font-semibold tracking-tight text-white truncate">
                  Dellivery
                </p>
                <p className="text-[10.5px] text-slate-400 truncate">NDR Rescue Console</p>
              </div>
            )}
          </div>
          {isMobile && (
            <button
              type="button"
              onClick={() => setMobileMenuOpen(false)}
              aria-label="Close navigation menu"
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* Navigation */}
        <nav aria-label="Main navigation" className="flex-1 px-2.5 py-4 space-y-1">
          {!collapsed && (
            <p className="px-2.5 pb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              Operations
            </p>
          )}
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = !selectedAwb && view === item.id;
            return (
              <button
                key={item.id}
                type="button"
                title={collapsed ? item.label : undefined}
                aria-current={active ? 'page' : undefined}
                onClick={() => navigateTo(item.id)}
                className={`relative w-full flex items-center rounded-lg text-[13px] font-medium transition ${
                  collapsed ? 'justify-center p-2.5' : 'justify-between px-3 py-2'
                } ${
                  active
                    ? 'bg-indigo-600/20 text-white ring-1 ring-inset ring-indigo-500/30'
                    : 'text-slate-400 hover:bg-slate-800/70 hover:text-slate-100'
                }`}
              >
                <span className={`inline-flex items-center ${collapsed ? '' : 'gap-2.5'}`}>
                  <Icon
                    className={`h-4 w-4 shrink-0 ${
                      active
                        ? 'text-indigo-400'
                        : item.id === 'attention' && item.badge
                        ? 'text-rose-400'
                        : ''
                    }`}
                  />
                  {!collapsed && <span>{item.label}</span>}
                </span>
                {!collapsed && item.badge !== undefined && (
                  <span
                    title="Distinct shipments escalated or with failed/uncertain TMS writes"
                    className="rounded-full bg-rose-500/20 px-2 py-0.5 text-[10.5px] font-semibold text-rose-300 ring-1 ring-inset ring-rose-500/30 tabular-nums"
                  >
                    {item.badge}
                  </span>
                )}
                {collapsed && item.badge !== undefined && (
                  <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-rose-500" />
                )}
              </button>
            );
          })}
        </nav>

        {/* Footer: System status, collapse toggle, operator identity */}
        <div className="border-t border-slate-800/80 p-3 space-y-2.5">
          {!isMobile && (
            <button
              type="button"
              onClick={() => setSidebarCollapsed((prev) => !prev)}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              className={`w-full flex items-center rounded-lg px-2.5 py-1.5 text-xs text-slate-400 transition hover:bg-slate-800/70 hover:text-slate-100 ${
                collapsed ? 'justify-center' : 'gap-2'
              }`}
            >
              {collapsed ? (
                <PanelLeftOpen className="h-4 w-4" />
              ) : (
                <>
                  <PanelLeftClose className="h-4 w-4" />
                  <span>Collapse sidebar</span>
                </>
              )}
            </button>
          )}

          <div
            className={`flex items-center rounded-lg bg-slate-900/90 border border-slate-800 ${
              collapsed ? 'justify-center p-2' : 'gap-2 px-2.5 py-2'
            }`}
            title={
              isStale
                ? 'Connection degraded — retrying'
                : isHealthy
                ? 'API & PostgreSQL healthy'
                : 'Checking API health…'
            }
          >
            <span
              className={`h-2 w-2 shrink-0 rounded-full ${
                isHealthy ? 'bg-emerald-400' : isStale ? 'bg-rose-400' : 'bg-amber-400'
              }`}
            />
            {!collapsed && (
              <span className="text-[11px] font-medium text-slate-300 truncate">
                {isStale
                  ? 'Reconnecting…'
                  : isHealthy
                  ? 'API & DB Healthy'
                  : 'Checking health…'}
              </span>
            )}
          </div>

          <div
            className={`flex items-center pt-1.5 border-t border-slate-800/80 ${
              collapsed ? 'flex-col gap-2' : 'justify-between gap-2'
            }`}
          >
            <div className={`flex items-center min-w-0 ${collapsed ? '' : 'gap-2.5'}`}>
              <div className="relative shrink-0">
                <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-indigo-500/20 text-[11px] font-semibold text-indigo-200 ring-1 ring-inset ring-indigo-400/30">
                  {getInitials(operatorId)}
                </span>
                <span className="absolute bottom-0 right-0 h-2.5 w-2.5 rounded-full bg-emerald-400 ring-2 ring-[#0b1120]" />
              </div>
              {!collapsed && (
                <div className="min-w-0">
                  <p className="text-xs font-semibold text-white truncate">{operatorId}</p>
                  <p className="text-[10.5px] text-slate-400">Online · NDR Desk</p>
                </div>
              )}
            </div>
            <button
              type="button"
              onClick={handleSignOut}
              aria-label="Sign out"
              title="Sign out"
              className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-white"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </>
    );
  }

  return (
    <div className="min-h-screen flex bg-[#f6f7f9] text-slate-900">
      {/* Desktop Collapsible Sidebar */}
      <aside
        className={`hidden md:flex shrink-0 flex-col bg-[#0b1120] text-slate-300 border-r border-slate-800/90 transition-[width] duration-200 ease-out ${
          sidebarCollapsed ? 'w-[72px]' : 'w-60'
        }`}
      >
        {renderSidebarContent(sidebarCollapsed, creds.operatorId)}
      </aside>

      {/* Mobile Slide-Over Sidebar */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <div
            className="fixed inset-0 bg-slate-950/50 backdrop-blur-[1px]"
            onClick={() => setMobileMenuOpen(false)}
          />
          <aside className="relative z-50 flex w-64 max-w-[82vw] flex-col bg-[#0b1120] text-slate-300 shadow-2xl">
            {renderSidebarContent(false, creds.operatorId, true)}
          </aside>
        </div>
      )}

      {/* Main Content Shell */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200/90 bg-white/95 backdrop-blur px-4 sm:px-6 min-h-[62px] py-2.5">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open navigation menu"
              className="md:hidden inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="min-w-0">
              <div className="flex items-center gap-2 text-[11px] text-slate-400">
                <span>Operations</span>
                <span>/</span>
                <span className="font-medium text-slate-600 truncate">
                  {selectedAwb ? selectedAwb : pageTitle}
                </span>
              </div>
              <h1 className="text-[16px] font-semibold tracking-tight text-slate-900 truncate">
                {pageTitle}
              </h1>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            {isStale ? (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2.5 py-1 text-[11px] font-semibold text-rose-700 ring-1 ring-inset ring-rose-200">
                <WifiOff className="h-3 w-3" /> Stale data
              </span>
            ) : (
              <span className="hidden sm:inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200/80">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                Live
                {lastSyncedAt && (
                  <span className="text-emerald-600/80 tabular-nums">
                    · {lastSyncedAt.toLocaleTimeString('en-IN')}
                  </span>
                )}
              </span>
            )}

            <button
              type="button"
              disabled={isRefreshing}
              onClick={() => void handleManualRefresh()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-2xs transition hover:bg-slate-50 disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isRefreshing ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 space-y-5 max-w-[1600px] w-full mx-auto">
          {view === 'overview' && !selectedAwb && (
            <MetricsOverview
              metrics={metrics}
              loading={loadingMetrics}
              onFilterAttention={() => navigateTo('attention')}
            />
          )}

          {selectedAwb ? (
            <ConversationWorkspace
              workspace={workspace}
              loading={loadingWorkspace}
              error={workspaceError}
              creds={creds}
              onClose={() => setSelectedAwb(null)}
              onRefresh={async () => {
                await Promise.all([refreshWorkspace(selectedAwb), refreshAll()]);
              }}
              onNotify={notify}
            />
          ) : (
            <ShipmentQueue
              data={queueData}
              query={{
                ...query,
                attention_only: view === 'attention' ? true : query.attention_only,
              }}
              loading={loadingQueue}
              error={queueError}
              selectedAwb={selectedAwb}
              onQueryChange={handleQueryChange}
              onSelectAwb={(awb) => setSelectedAwb(awb)}
              onRetry={() => void refreshAll()}
            />
          )}
        </main>
      </div>

      {/* Subtle Action Feedback Toast */}
      {toast && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-5 right-5 z-50 flex items-center gap-2 rounded-lg bg-[#0b1120] px-3.5 py-2.5 text-xs font-medium text-white shadow-lg ring-1 ring-white/10"
        >
          <CheckCircle2
            className={`h-4 w-4 shrink-0 ${
              toast.tone === 'success' ? 'text-emerald-400' : 'text-blue-400'
            }`}
          />
          <span>{toast.message}</span>
        </div>
      )}
    </div>
  );
}
