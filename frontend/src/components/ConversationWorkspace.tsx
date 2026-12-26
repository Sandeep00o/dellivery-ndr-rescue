import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Bot,
  Check,
  Clock,
  Copy,
  Lock,
  PauseCircle,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldBan,
  UserCheck,
} from 'lucide-react';
import {
  handbackConversation,
  sendHumanMessage,
  takeoverConversation,
} from '../api/opsClient';
import type { OperatorCredentials, ShipmentWorkspace } from '../types/ops';
import {
  ActorBadge,
  formatLanguageFull,
  formatReason,
  formatShortTime,
  formatTimestamp,
  StatusBadge,
} from './badges';
import { ConfirmDialog } from './ConfirmDialog';

interface Props {
  workspace: ShipmentWorkspace | null;
  loading: boolean;
  error: string | null;
  creds: OperatorCredentials;
  onClose: () => void;
  onRefresh: () => Promise<void>;
  onNotify?: (message: string, tone?: 'success' | 'info') => void;
}

type InspectorTab = 'details' | 'actions' | 'timeline';

export function ConversationWorkspace({
  workspace,
  loading,
  error,
  creds,
  onClose,
  onRefresh,
  onNotify,
}: Props) {
  const [tab, setTab] = useState<InspectorTab>('details');
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [confirmKind, setConfirmKind] = useState<'takeover' | 'handback' | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const conv = workspace?.conversation ?? null;
  const isOptedOut = Boolean(workspace?.opted_out || conv?.opted_out);
  const isHuman = conv?.control_mode === 'human';
  const heldByMe = isHuman && conv?.assigned_operator === creds.operatorId;
  const heldByOther = isHuman && conv?.assigned_operator !== creds.operatorId;

  useEffect(() => {
    setActionError(null);
    setConfirmKind(null);
  }, [workspace?.awb]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [workspace?.messages.length]);

  async function copyText(id: string, value: string, label: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedId(id);
      onNotify?.(`${label} copied`, 'info');
      window.setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1800);
    } catch {
      // Clipboard API unavailable in restricted contexts
    }
  }

  async function executeTakeover() {
    if (!conv) return;
    setBusy(true);
    setActionError(null);
    try {
      await takeoverConversation(creds, conv.id);
      await onRefresh();
      setConfirmKind(null);
      onNotify?.('Human control active — AI replies paused', 'success');
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Takeover failed.');
      setConfirmKind(null);
    } finally {
      setBusy(false);
    }
  }

  async function executeHandback() {
    if (!conv) return;
    setBusy(true);
    setActionError(null);
    try {
      await handbackConversation(creds, conv.id);
      await onRefresh();
      setConfirmKind(null);
      onNotify?.('Conversation handed back to AI agent', 'success');
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Hand-back failed.');
      setConfirmKind(null);
    } finally {
      setBusy(false);
    }
  }

  async function handleSend(e?: React.FormEvent) {
    e?.preventDefault();
    if (!conv || !draft.trim() || !heldByMe || isOptedOut || busy) return;
    setBusy(true);
    setActionError(null);
    try {
      await sendHumanMessage(creds, conv.id, draft.trim());
      setDraft('');
      await onRefresh();
      onNotify?.('Operator message sent', 'success');
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to send message.');
    } finally {
      setBusy(false);
    }
  }

  if (loading && !workspace) {
    return (
      <div className="surface-card rounded-xl p-6 space-y-4 animate-pulse">
        <div className="flex items-center justify-between border-b border-slate-100 pb-4">
          <div className="space-y-2">
            <div className="h-5 w-40 rounded bg-slate-200" />
            <div className="h-3 w-64 rounded bg-slate-100" />
          </div>
          <div className="h-8 w-28 rounded-lg bg-slate-200" />
        </div>
        <div className="grid lg:grid-cols-12 gap-4">
          <div className="lg:col-span-7 space-y-3">
            <div className="h-14 w-3/4 rounded-xl bg-slate-100" />
            <div className="ml-auto h-14 w-2/3 rounded-xl bg-slate-200/70" />
            <div className="h-12 w-1/2 rounded-xl bg-slate-100" />
          </div>
          <div className="lg:col-span-5 h-64 rounded-xl bg-slate-100" />
        </div>
      </div>
    );
  }

  if (error && !workspace) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="font-semibold">Could not load shipment workspace</p>
            <p className="mt-1 text-xs text-rose-700">{error}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-rose-200 bg-white px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-100/50"
          >
            Back to Queue
          </button>
        </div>
      </div>
    );
  }

  if (!workspace) return null;

  const failedOpCount = workspace.tms_operations.filter(
    (o) => o.status === 'failed_permanent' || o.status === 'uncertain'
  ).length;

  return (
    <>
      <div className="surface-card rounded-xl overflow-hidden flex flex-col min-h-[560px] lg:h-[calc(100vh-146px)]">
        {/* Workspace Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 sm:px-5 py-3.5">
          <div className="flex items-start gap-3 min-w-0">
            <button
              type="button"
              onClick={onClose}
              title="Back to shipment queue"
              className="mt-0.5 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-slate-900"
            >
              <ArrowLeft className="h-4 w-4" />
            </button>

            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="font-mono text-[15px] font-semibold tracking-tight text-slate-900">
                  {workspace.awb}
                </h2>
                <button
                  type="button"
                  onClick={() => void copyText('awb', workspace.awb, 'AWB')}
                  title="Copy AWB"
                  className="inline-flex h-6 w-6 items-center justify-center rounded text-slate-400 hover:bg-slate-100 hover:text-slate-700 transition"
                >
                  {copiedId === 'awb' ? (
                    <Check className="h-3.5 w-3.5 text-emerald-600" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                </button>
                <StatusBadge status={conv?.status ?? workspace.status} />
                {conv && (
                  <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                    {conv.state.replace(/_/g, ' ')}
                  </span>
                )}
              </div>

              <p className="mt-0.5 text-xs text-slate-500">
                <span className="font-medium text-slate-700">{workspace.brand}</span>
                {' · '}
                <span className="font-mono">{workspace.customer_phone_masked ?? 'Phone masked'}</span>
                {' · '}
                <span>{workspace.city ?? '—'}{workspace.pincode ? ` (${workspace.pincode})` : ''}</span>
                {' · '}
                <span>{formatLanguageFull(conv?.language ?? workspace.preferred_language)}</span>
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {conv && !isOptedOut && !isHuman && (
              <button
                type="button"
                disabled={busy}
                onClick={() => setConfirmKind('takeover')}
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-amber-700 disabled:opacity-60"
              >
                <UserCheck className="h-3.5 w-3.5" /> Take Over Conversation
              </button>
            )}
            {conv && heldByMe && (
              <button
                type="button"
                disabled={busy}
                onClick={() => setConfirmKind('handback')}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 shadow-xs transition hover:bg-slate-50 disabled:opacity-60"
              >
                <Bot className="h-3.5 w-3.5 text-indigo-600" /> Hand Back to AI
              </button>
            )}
            <button
              type="button"
              onClick={() => void onRefresh()}
              title="Refresh conversation & timeline"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-slate-900"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>

        {/* High-Visibility Control & Compliance Banners */}
        {isOptedOut && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-2 border-b border-rose-300 bg-rose-600 px-5 py-2.5 text-white"
          >
            <div className="flex items-center gap-2.5 text-xs">
              <ShieldBan className="h-4 w-4 shrink-0" />
              <span className="font-bold tracking-wide uppercase">
                Permanent Opt-Out · STOP
              </span>
              <span className="text-rose-100">
                All automated outreach and operator messaging controls are permanently disabled.
              </span>
            </div>
            <span className="inline-flex items-center gap-1 rounded bg-white/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider">
              <Lock className="h-3 w-3" /> Locked
            </span>
          </div>
        )}

        {!isOptedOut && heldByMe && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-amber-300 bg-amber-50 px-5 py-2.5">
            <div className="flex flex-wrap items-center gap-2.5 text-xs text-amber-950">
              <span className="inline-flex items-center gap-1.5 rounded-md bg-amber-600 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-white">
                <span className="h-1.5 w-1.5 rounded-full bg-white animate-pulse" />
                Human Control Active
              </span>
              <span className="inline-flex items-center gap-1 rounded-md bg-white px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-900 ring-1 ring-inset ring-amber-300">
                <PauseCircle className="h-3 w-3 text-amber-700" /> AI Paused
              </span>
              <span>
                Controlled by <strong>{creds.operatorId}</strong> (you) · Automated replies &
                reminders suspended.
              </span>
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => setConfirmKind('handback')}
              className="text-xs font-semibold text-amber-900 underline decoration-amber-400 underline-offset-2 hover:text-amber-700 disabled:opacity-50"
            >
              Hand back to AI
            </button>
          </div>
        )}

        {!isOptedOut && heldByOther && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-200 bg-amber-50/90 px-5 py-2.5 text-xs text-amber-950">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1 rounded-md bg-amber-200/80 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-amber-900">
                <Lock className="h-3 w-3" /> Human Control Active
              </span>
              <span className="inline-flex items-center gap-1 rounded-md bg-white px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-900 ring-1 ring-inset ring-amber-200">
                <PauseCircle className="h-3 w-3 text-amber-700" /> AI Paused
              </span>
              <span>
                Locked by operator <strong>{conv?.assigned_operator}</strong>. Only the controlling
                operator can send messages or hand back.
              </span>
            </div>
          </div>
        )}

        {/* Main Split Layout */}
        <div className="grid lg:grid-cols-12 flex-1 min-h-0 overflow-hidden">
          {/* Left: Conversation Transcript & Composer */}
          <div className="lg:col-span-7 flex flex-col min-h-0 border-b lg:border-b-0 lg:border-r border-slate-200">
            <div className="flex-1 overflow-y-auto px-5 py-5 space-y-4 bg-[#f8f9fb]">
              {workspace.messages.length === 0 ? (
                <div className="py-16 text-center">
                  <p className="text-xs font-medium text-slate-600">
                    No conversation messages recorded yet
                  </p>
                  <p className="mt-1 text-[11px] text-slate-400">
                    Messages appear here once outreach starts for this shipment.
                  </p>
                </div>
              ) : (
                workspace.messages.map((msg) => {
                  if (msg.role === 'system') {
                    return (
                      <div key={msg.id} className="flex items-center gap-3 py-1">
                        <div className="h-px flex-1 bg-slate-200" />
                        <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3 py-1 text-[11px] font-medium text-slate-500">
                          {msg.text}
                          <span className="text-[10px] text-slate-400 tabular-nums">
                            {formatShortTime(msg.created_at)}
                          </span>
                        </span>
                        <div className="h-px flex-1 bg-slate-200" />
                      </div>
                    );
                  }

                  const isCustomer = msg.role === 'customer';
                  const isHumanMsg = msg.role === 'human_agent';

                  return (
                    <div
                      key={msg.id}
                      className={`flex flex-col ${isCustomer ? 'items-start' : 'items-end'}`}
                    >
                      <div className="flex flex-wrap items-center gap-1.5 mb-1.5 px-0.5 text-[11px] text-slate-400">
                        {isCustomer ? (
                          <ActorBadge actor="customer" />
                        ) : isHumanMsg ? (
                          <span className="inline-flex items-center gap-1 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-amber-900 ring-1 ring-inset ring-amber-300">
                            <UserCheck className="h-2.5 w-2.5" />
                            Operator{msg.operator_id ? ` · ${msg.operator_id}` : ''}
                          </span>
                        ) : (
                          <ActorBadge actor="ai" />
                        )}
                        {msg.intent && (
                          <span className="rounded bg-slate-200/60 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                            {msg.intent}
                          </span>
                        )}
                        <span className="tabular-nums" title={formatTimestamp(msg.created_at)}>
                          {formatShortTime(msg.created_at)}
                        </span>
                      </div>

                      <div
                        className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-[13.5px] leading-relaxed ${
                          isCustomer
                            ? 'rounded-tl-sm border border-slate-200/90 bg-white text-slate-900 shadow-[0_1px_2px_rgba(15,23,42,0.03)]'
                            : isHumanMsg
                            ? 'rounded-tr-sm border border-amber-300 bg-amber-50 text-amber-950 shadow-[0_1px_2px_rgba(217,119,6,0.08)]'
                            : 'rounded-tr-sm bg-[#0b1120] text-slate-50 shadow-xs'
                        }`}
                      >
                        {msg.text}
                      </div>
                    </div>
                  );
                })
              )}
              <div ref={messagesEndRef} />
            </div>

            {/* Composer */}
            <div className="border-t border-slate-200 bg-white p-3.5 sm:px-5 sm:py-4">
              {actionError && (
                <div
                  role="alert"
                  className="mb-3 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700"
                >
                  <ShieldAlert className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{actionError}</span>
                </div>
              )}

              <form onSubmit={handleSend} className="space-y-2">
                <div className="flex items-end gap-2">
                  <textarea
                    rows={2}
                    maxLength={2000}
                    disabled={!heldByMe || isOptedOut || busy}
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault();
                        void handleSend();
                      }
                    }}
                    placeholder={
                      isOptedOut
                        ? 'Messaging permanently disabled — customer opted out (STOP).'
                        : heldByMe
                        ? 'Reply as human operator… (Enter to send, Shift+Enter for newline)'
                        : heldByOther
                        ? `Locked by operator ${conv?.assigned_operator}.`
                        : 'Click "Take Over Conversation" above to pause AI and reply.'
                    }
                    className="flex-1 resize-none rounded-lg border border-slate-200 bg-slate-50/70 px-3.5 py-2 text-sm text-slate-900 placeholder-slate-400 transition focus:border-indigo-500 focus:bg-white disabled:cursor-not-allowed disabled:opacity-65"
                  />
                  <button
                    type="submit"
                    disabled={!heldByMe || isOptedOut || busy || !draft.trim()}
                    className="inline-flex h-[42px] shrink-0 items-center gap-1.5 rounded-lg bg-[#0b1120] px-4 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-35"
                  >
                    <Send className="h-3.5 w-3.5" />
                    {busy ? 'Sending…' : 'Send'}
                  </button>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-slate-400">
                  <span>
                    Safety policy active: never promise refunds, discounts, free delivery, or
                    unconfirmed TMS writes.
                  </span>
                  {heldByMe && !isOptedOut && (
                    <span className="tabular-nums font-mono">{draft.length}/2000</span>
                  )}
                </div>
              </form>
            </div>
          </div>

          {/* Right: Shipment Inspector, TMS Actions & Timeline */}
          <div className="lg:col-span-5 flex flex-col min-h-0 bg-white">
            <div
              role="tablist"
              aria-label="Shipment inspector tabs"
              className="flex border-b border-slate-200 px-3 bg-slate-50/50"
            >
              {(
                [
                  { id: 'details', label: 'Details' },
                  {
                    id: 'actions',
                    label: `TMS Actions`,
                    count: workspace.tms_operations.length,
                    alert: failedOpCount > 0,
                  },
                  {
                    id: 'timeline',
                    label: `Timeline`,
                    count: workspace.timeline.length,
                  },
                ] as { id: InspectorTab; label: string; count?: number; alert?: boolean }[]
              ).map((t) => {
                const active = tab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setTab(t.id)}
                    className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-xs font-semibold transition ${
                      active
                        ? 'border-indigo-600 text-indigo-700'
                        : 'border-transparent text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    {t.label}
                    {t.count !== undefined && (
                      <span
                        className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold tabular-nums ${
                          t.alert
                            ? 'bg-rose-100 text-rose-700'
                            : active
                            ? 'bg-indigo-100 text-indigo-700'
                            : 'bg-slate-200/80 text-slate-600'
                        }`}
                      >
                        {t.count}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            <div className="flex-1 overflow-y-auto p-4 sm:p-5 text-xs space-y-5">
              {tab === 'details' && (
                <>
                  <section className="space-y-2.5">
                    <h4 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Shipment Snapshot
                    </h4>
                    <dl className="grid grid-cols-2 gap-y-2.5 gap-x-4 rounded-xl border border-slate-200/80 bg-slate-50/60 p-3.5">
                      <div>
                        <dt className="text-[10.5px] text-slate-500">TMS Status</dt>
                        <dd className="mt-0.5 font-semibold text-slate-900">
                          {workspace.status.replace(/_/g, ' ')}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10.5px] text-slate-500">Payment Mode</dt>
                        <dd className="mt-0.5 font-semibold text-slate-900">
                          {workspace.payment_mode}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10.5px] text-slate-500">COD Amount</dt>
                        <dd className="mt-0.5 font-semibold text-slate-900 tabular-nums">
                          {workspace.cod_amount != null
                            ? `₹${workspace.cod_amount.toLocaleString('en-IN')}`
                            : '—'}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10.5px] text-slate-500">Attempts</dt>
                        <dd className="mt-0.5 font-semibold text-slate-900 tabular-nums">
                          {workspace.latest_attempt_no ?? workspace.ndr_records.length}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10.5px] text-slate-500">Destination</dt>
                        <dd className="mt-0.5 font-medium text-slate-900">
                          {workspace.city ?? '—'}
                          {workspace.pincode ? ` · ${workspace.pincode}` : ''}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-[10.5px] text-slate-500">Customer Phone</dt>
                        <dd className="mt-0.5 font-mono font-medium text-slate-900">
                          {workspace.customer_phone_masked ?? 'Masked'}
                        </dd>
                      </div>
                      <div className="col-span-2 pt-2 border-t border-slate-200/70 flex items-center justify-between">
                        <dt className="text-[10.5px] text-slate-500">Opt-Out Compliance (STOP)</dt>
                        <dd
                          className={`font-semibold ${
                            isOptedOut ? 'text-rose-700' : 'text-emerald-700'
                          }`}
                        >
                          {isOptedOut ? 'Opted Out (Locked)' : 'Eligible'}
                        </dd>
                      </div>
                    </dl>
                  </section>

                  <section className="space-y-2.5">
                    <h4 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      NDR Records ({workspace.ndr_records.length})
                    </h4>
                    {workspace.ndr_records.length === 0 ? (
                      <p className="rounded-lg border border-dashed border-slate-200 px-3 py-4 text-center text-slate-400">
                        No NDR records linked to this shipment.
                      </p>
                    ) : (
                      workspace.ndr_records.map((ndr) => (
                        <div
                          key={ndr.ndr_id}
                          className="rounded-xl border border-slate-200 bg-white p-3.5 space-y-1.5"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-slate-900">
                              {formatReason(ndr.reason_code)}
                            </span>
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10.5px] font-semibold text-slate-600 tabular-nums">
                              Attempt #{ndr.attempt_no}
                            </span>
                          </div>
                          {ndr.courier_remark && (
                            <p className="text-slate-600 leading-snug">{ndr.courier_remark}</p>
                          )}
                          <p className="font-mono text-[10px] text-slate-400">
                            {ndr.ndr_id} · {formatTimestamp(ndr.attempted_at)}
                          </p>
                        </div>
                      ))
                    )}
                  </section>
                </>
              )}

              {tab === 'actions' && (
                <div className="space-y-3">
                  {workspace.tms_operations.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-slate-200 px-4 py-10 text-center text-slate-400">
                      No TMS write operations recorded for this shipment yet.
                    </div>
                  ) : (
                    workspace.tms_operations.map((op) => {
                      const isBad =
                        op.status === 'failed_permanent' || op.status === 'uncertain';
                      return (
                        <div
                          key={op.id}
                          className={`rounded-xl border p-3.5 space-y-2 ${
                            isBad
                              ? 'border-rose-200 bg-rose-50/45'
                              : 'border-slate-200 bg-white'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-slate-900 capitalize">
                              {op.operation_type.replace(/_/g, ' ')}
                            </span>
                            <StatusBadge status={op.status} />
                          </div>

                          <div className="flex items-center justify-between gap-2 rounded-md bg-slate-50 px-2 py-1 border border-slate-100">
                            <span className="font-mono text-[10px] text-slate-600 truncate">
                              {op.idempotency_key}
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                void copyText(op.id, op.idempotency_key, 'Idempotency key')
                              }
                              title="Copy Idempotency-Key"
                              className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-slate-200/70 hover:text-slate-700"
                            >
                              {copiedId === op.id ? (
                                <Check className="h-3 w-3 text-emerald-600" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                            </button>
                          </div>

                          <p className="text-[11px] text-slate-500 tabular-nums">
                            Attempts: <strong>{op.attempt_count}</strong>
                            {op.last_http_status ? ` · HTTP ${op.last_http_status}` : ''} ·{' '}
                            {formatTimestamp(op.updated_at)}
                          </p>

                          {op.last_error_message && (
                            <div className="flex items-start gap-1.5 rounded-lg bg-rose-100/80 px-2.5 py-2 text-[11px] text-rose-900">
                              <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5 text-rose-700" />
                              <span>{op.last_error_message}</span>
                            </div>
                          )}
                          {op.verification_note && (
                            <p className="text-[11px] text-slate-600 italic leading-snug">
                              {op.verification_note}
                            </p>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
              )}

              {tab === 'timeline' && (
                <div className="relative pl-5 space-y-4 border-l-2 border-slate-200/90 ml-2">
                  {workspace.timeline.length === 0 ? (
                    <p className="py-10 text-center text-slate-400">
                      No timeline events recorded yet.
                    </p>
                  ) : (
                    workspace.timeline.map((ev) => {
                      const evLow = ev.event_type.toLowerCase();
                      const dotRing =
                        evLow.includes('failed') ||
                        evLow.includes('uncertain') ||
                        evLow.includes('opt')
                          ? 'ring-rose-500'
                          : evLow.includes('completed') ||
                            evLow.includes('resolved') ||
                            evLow.includes('confirmed')
                          ? 'ring-emerald-500'
                          : evLow.includes('human')
                          ? 'ring-amber-500'
                          : 'ring-indigo-500';

                      return (
                        <div key={ev.id} className="relative">
                          <span
                            className={`absolute -left-[25px] top-1 h-2.5 w-2.5 rounded-full bg-white ring-2 ${dotRing}`}
                          />
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-[11px] font-semibold text-slate-900">
                              {ev.event_type.replace(/_/g, ' ')}
                            </span>
                            <ActorBadge actor={ev.actor} />
                          </div>
                          {ev.description && (
                            <p className="mt-1 text-slate-600 leading-relaxed">{ev.description}</p>
                          )}
                          <div className="mt-1 flex flex-wrap items-center gap-2 text-[10px] text-slate-400 tabular-nums">
                            <span className="inline-flex items-center gap-1">
                              <Clock className="h-2.5 w-2.5" />
                              {formatTimestamp(ev.occurred_at ?? ev.created_at)}
                            </span>
                            <span className="rounded bg-slate-100 px-1 py-0.5 text-slate-500">
                              {ev.source}
                            </span>
                            {ev.operation_id && (
                              <span className="font-mono text-slate-500">
                                op:{ev.operation_id.slice(0, 8)}
                              </span>
                            )}
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Confirmation Dialogs */}
      <ConfirmDialog
        open={confirmKind === 'takeover'}
        title="Take over this conversation?"
        description={`You (${creds.operatorId}) will assume exclusive control of ${workspace.awb}. Automated AI replies and reminders will pause immediately until you hand control back.`}
        confirmLabel="Confirm Takeover"
        tone="amber"
        busy={busy}
        onConfirm={() => void executeTakeover()}
        onCancel={() => setConfirmKind(null)}
      />

      <ConfirmDialog
        open={confirmKind === 'handback'}
        title="Hand conversation back to AI?"
        description={`The AI recovery agent will resume managing ${workspace.awb} from its current state. This transition will be recorded on the shipment timeline.`}
        confirmLabel="Hand Back to AI"
        tone="indigo"
        busy={busy}
        onConfirm={() => void executeHandback()}
        onCancel={() => setConfirmKind(null)}
      />
    </>
  );
}
