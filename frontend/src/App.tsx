import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  LayoutDashboard,
  ListFilter,
  LogOut,
  PackageCheck,
  RefreshCw,
  WifiOff,
} from 'lucide-react';
import {
  ApiError,
  fetchHealth,
  fetchMetrics,
  fetchQueue,
  fetchWorkspace,
  mergeMessages,
} from './api/opsClient';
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
  const [queueError, setQueueError] = useState<string | null>(null);
  const [workspaceError, setWorkspaceError] = useState<string | null>(null);
  const [isStale, setIsStale] = useState(false);
  const [lastSyncedAt, setLastSyncedAt] = useState<Date | null>(null);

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

  // Visibility-aware polling (6s for queue/metrics, 4s for open conversation)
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
  }

  function handleQueryChange(patch: Partial<QueueQuery>) {
    setQuery((prev) => ({ ...prev, ...patch }));
  }

  function openAttentionView() {
    setView('attention');
    setQuery((prev) => ({ ...prev, attention_only: true, page: 1 }));
  }

  if (!creds) {
    return <LoginView onAuthenticated={handleSignIn} />;
  }

  const attentionCount =
    (metrics?.escalated_conversations ?? 0) + (metrics?.failed_or_uncertain_writes ?? 0);

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      {/* Dark Enterprise Sidebar */}
      <aside className="hidden md:flex w-60 shrink-0 flex-col bg-slate-900 text-slate-300 border-r border-slate-800">
        <div className="flex items-center gap-2.5 px-5 py-5 border-b border-slate-800">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500 text-white shrink-0">
            <PackageCheck className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <p className="text-sm font-semibold text-white truncate">Dellivery NDR</p>
            <p className="text-[11px] text-slate-400 truncate">Rescue Operations</p>
          </div>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1">
          {[
            { id: 'overview' as NavView, label: 'Overview', icon: LayoutDashboard },
            { id: 'queue' as NavView, label: 'NDR Queue', icon: ListFilter },
            {
              id: 'attention' as NavView,
              label: 'Attention',
              icon: AlertTriangle,
              badge: attentionCount > 0 ? attentionCount : undefined,
            },
          ].map((item) => {
            const Icon = item.icon;
            const active = view === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setView(item.id);
                  if (item.id !== 'attention') {
                    setQuery((prev) => ({ ...prev, attention_only: false, page: 1 }));
                  } else {
                    setQuery((prev) => ({ ...prev, attention_only: true, page: 1 }));
                  }
                }}
                className={`w-full flex items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition ${
                  active
                    ? 'bg-slate-800 text-white'
                    : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-100'
                }`}
              >
                <span className="inline-flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  {item.label}
                </span>
                {item.badge !== undefined && (
                  <span className="rounded-full bg-rose-500/20 px-2 py-0.5 text-[11px] font-semibold text-rose-300 tabular-nums">
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {/* System Status & Operator Footer */}
        <div className="border-t border-slate-800 p-4 space-y-3">
          <div className="flex items-center gap-2 text-[11px]">
            <span
              className={`h-2 w-2 rounded-full ${
                health?.database === 'ok' && !isStale ? 'bg-emerald-400' : 'bg-amber-400'
              }`}
            />
            <span className="text-slate-400">
              {isStale
                ? 'Reconnecting…'
                : health?.database === 'ok'
                ? 'API & PostgreSQL healthy'
                : 'Checking health…'}
            </span>
          </div>

          <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-800">
            <div className="min-w-0">
              <p className="text-xs font-medium text-white truncate">{creds.operatorId}</p>
              <p className="text-[10px] text-slate-500">NDR Desk Operator</p>
            </div>
            <button
              type="button"
              onClick={handleSignOut}
              title="Sign out"
              className="rounded-md p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main Workspace */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white/95 backdrop-blur px-6 py-3.5">
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-slate-900">
              {view === 'overview'
                ? 'Operations Overview'
                : view === 'attention'
                ? 'Escalations & Failed Writes'
                : 'Live NDR Shipment Queue'}
            </h1>
            <p className="text-xs text-slate-500">
              Real-time PostgreSQL metrics · Masked PII · Auto-refresh active
              {lastSyncedAt ? ` · Updated ${lastSyncedAt.toLocaleTimeString('en-IN')}` : ''}
            </p>
          </div>

          <div className="flex items-center gap-2">
            {isStale && (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-200">
                <WifiOff className="h-3 w-3" /> Stale data
              </span>
            )}
            <button
              type="button"
              onClick={() => {
                void refreshAll();
                if (selectedAwb) void refreshWorkspace(selectedAwb);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 transition"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </button>
          </div>
        </header>

        <main className="flex-1 p-6 space-y-6 max-w-[1600px] w-full mx-auto">
          {view === 'overview' && (
            <MetricsOverview
              metrics={metrics}
              loading={loadingMetrics}
              onFilterAttention={openAttentionView}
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
    </div>
  );
}
