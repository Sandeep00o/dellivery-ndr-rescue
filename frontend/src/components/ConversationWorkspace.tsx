import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  Clock,
  Lock,
  PauseCircle,
  RefreshCw,
  Send,
  ShieldAlert,
  UserCheck,
  X,
} from 'lucide-react';
import {
  handbackConversation,
  sendHumanMessage,
  takeoverConversation,
} from '../api/opsClient';
import type { OperatorCredentials, ShipmentWorkspace } from '../types/ops';
import { ActorBadge, formatLanguage, formatReason, formatTimestamp, StatusBadge } from './badges';

interface Props {
  workspace: ShipmentWorkspace | null;
  loading: boolean;
  error: string | null;
  creds: OperatorCredentials;
  onClose: () => void;
  onRefresh: () => Promise<void>;
}

type InspectorTab = 'details' | 'actions' | 'timeline';

export function ConversationWorkspace({
  workspace,
  loading,
  error,
  creds,
  onClose,
  onRefresh,
}: Props) {
  const [tab, setTab] = useState<InspectorTab>('details');
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const conv = workspace?.conversation ?? null;
  const isOptedOut = Boolean(workspace?.opted_out || conv?.opted_out);
  const isHuman = conv?.control_mode === 'human';
  const heldByMe = isHuman && conv?.assigned_operator === creds.operatorId;
  const heldByOther = isHuman && conv?.assigned_operator !== creds.operatorId;

  useEffect(() => {
    setActionError(null);
  }, [workspace?.awb]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [workspace?.messages.length]);

  async function handleTakeover() {
    if (!conv) return;
    setBusy(true);
    setActionError(null);
    try {
      await takeoverConversation(creds, conv.id);
      await onRefresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Takeover failed.');
    } finally {
      setBusy(false);
    }
  }

  async function handleHandback() {
    if (!conv) return;
    setBusy(true);
    setActionError(null);
    try {
      await handbackConversation(creds, conv.id);
      await onRefresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Hand-back failed.');
    } finally {
      setBusy(false);
    }
  }

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    if (!conv || !draft.trim()) return;
    setBusy(true);
    setActionError(null);
    try {
      await sendHumanMessage(creds, conv.id, draft.trim());
      setDraft('');
      await onRefresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to send message.');
    } finally {
      setBusy(false);
    }
  }

  if (loading && !workspace) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        Loading conversation workspace…
      </div>
    );
  }

  if (error && !workspace) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
        <p className="font-medium">Could not load shipment workspace</p>
        <p className="mt-1 text-xs">{error}</p>
      </div>
    );
  }

  if (!workspace) return null;

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden flex flex-col max-h-[calc(100vh-140px)]">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/70 px-5 py-3.5">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="font-mono text-base font-semibold text-slate-900">{workspace.awb}</h2>
            <StatusBadge status={conv?.status ?? workspace.status} />
            {conv && (
              <span className="rounded bg-white px-2 py-0.5 text-[11px] font-medium text-slate-600 ring-1 ring-inset ring-slate-200">
                State: {conv.state.replace(/_/g, ' ')}
              </span>
            )}
            <span className="rounded bg-slate-200/70 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
              {formatLanguage(conv?.language ?? workspace.preferred_language)}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            {workspace.brand} · {workspace.customer_phone_masked ?? 'Phone masked'} ·{' '}
            {workspace.city ?? '—'} {workspace.pincode ? `(${workspace.pincode})` : ''}
          </p>
        </div>

        <div className="flex items-center gap-2">
          {conv && !isOptedOut && !isHuman && (
            <button
              type="button"
              disabled={busy}
              onClick={handleTakeover}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-700 disabled:opacity-60 transition"
            >
              <UserCheck className="h-3.5 w-3.5" /> Take Over
            </button>
          )}
          {conv && heldByMe && (
            <button
              type="button"
              disabled={busy}
              onClick={handleHandback}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 transition"
            >
              <Bot className="h-3.5 w-3.5" /> Hand Back to AI
            </button>
          )}
          <button
            type="button"
            onClick={() => void onRefresh()}
            title="Refresh workspace"
            className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-600 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={onClose}
            title="Close workspace"
            className="rounded-lg border border-slate-200 bg-white p-1.5 text-slate-600 hover:bg-slate-50"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Control / STOP status banners */}
      {isOptedOut && (
        <div className="flex items-center gap-2 border-b border-rose-200 bg-rose-50 px-5 py-2 text-xs font-medium text-rose-800">
          <Lock className="h-3.5 w-3.5 text-rose-600 shrink-0" />
          Customer sent STOP. Messaging and automated outreach are permanently disabled.
        </div>
      )}
      {!isOptedOut && heldByMe && (
        <div className="flex items-center gap-2 border-b border-amber-200 bg-amber-50 px-5 py-2 text-xs font-medium text-amber-900">
          <PauseCircle className="h-3.5 w-3.5 text-amber-600 shrink-0" />
          You have taken over this conversation. Automated AI replies and reminders are paused.
        </div>
      )}
      {!isOptedOut && heldByOther && (
        <div className="flex items-center gap-2 border-b border-amber-200 bg-amber-50 px-5 py-2 text-xs font-medium text-amber-900">
          <Lock className="h-3.5 w-3.5 text-amber-600 shrink-0" />
          Locked by operator <strong>{conv?.assigned_operator}</strong>. AI responses are paused.
        </div>
      )}

      {/* Body split */}
      <div className="grid lg:grid-cols-12 flex-1 min-h-0 overflow-hidden">
        {/* Left: Conversation transcript + composer */}
        <div className="lg:col-span-7 flex flex-col min-h-0 border-b lg:border-b-0 lg:border-r border-slate-200">
          <div className="flex-1 overflow-y-auto p-5 space-y-3 bg-slate-50/40">
            {workspace.messages.length === 0 ? (
              <div className="py-12 text-center text-xs text-slate-400">
                No conversation messages recorded yet for this shipment.
              </div>
            ) : (
              workspace.messages.map((msg) => {
                if (msg.role === 'system') {
                  return (
                    <div key={msg.id} className="text-center">
                      <span className="inline-block rounded-full bg-slate-200/70 px-3 py-1 text-[11px] text-slate-600">
                        {msg.text}
                      </span>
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
                    <div className="flex items-center gap-1.5 mb-1 text-[11px] text-slate-400">
                      {isCustomer ? (
                        <ActorBadge actor="customer" />
                      ) : isHumanMsg ? (
                        <span className="inline-flex items-center gap-1 rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 ring-1 ring-inset ring-amber-200">
                          Operator{msg.operator_id ? ` · ${msg.operator_id}` : ''}
                        </span>
                      ) : (
                        <ActorBadge actor="ai" />
                      )}
                      {msg.intent && <span className="font-mono text-[10px]">{msg.intent}</span>}
                      <span>{formatTimestamp(msg.created_at)}</span>
                    </div>
                    <div
                      className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed shadow-xs ${
                        isCustomer
                          ? 'rounded-tl-sm border border-slate-200 bg-white text-slate-900'
                          : isHumanMsg
                          ? 'rounded-tr-sm bg-amber-600 text-white'
                          : 'rounded-tr-sm bg-slate-900 text-white'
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
          <div className="border-t border-slate-200 bg-white p-3.5">
            {actionError && (
              <div className="mb-2.5 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                <ShieldAlert className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                <span>{actionError}</span>
              </div>
            )}

            <form onSubmit={handleSend} className="flex items-center gap-2">
              <input
                type="text"
                disabled={!heldByMe || isOptedOut || busy}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder={
                  isOptedOut
                    ? 'Customer opted out (STOP)'
                    : heldByMe
                    ? 'Write a reply to the customer… (no discounts/refund promises)'
                    : heldByOther
                    ? `Controlled by ${conv?.assigned_operator}`
                    : 'Click "Take Over" above to reply as a human operator'
                }
                className="flex-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
              />
              <button
                type="submit"
                disabled={!heldByMe || isOptedOut || busy || !draft.trim()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40 transition"
              >
                <Send className="h-3.5 w-3.5" /> Send
              </button>
            </form>
          </div>
        </div>

        {/* Right: Inspector tabs */}
        <div className="lg:col-span-5 flex flex-col min-h-0 bg-white">
          <div className="flex border-b border-slate-200 px-4">
            {(['details', 'actions', 'timeline'] as InspectorTab[]).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTab(t)}
                className={`border-b-2 px-3 py-2.5 text-xs font-medium capitalize transition ${
                  tab === t
                    ? 'border-indigo-600 text-indigo-600'
                    : 'border-transparent text-slate-500 hover:text-slate-800'
                }`}
              >
                {t === 'actions'
                  ? `TMS Actions (${workspace.tms_operations.length})`
                  : t === 'timeline'
                  ? `Timeline (${workspace.timeline.length})`
                  : 'Details'}
              </button>
            ))}
          </div>

          <div className="flex-1 overflow-y-auto p-4 text-xs space-y-4">
            {tab === 'details' && (
              <>
                <section className="space-y-2">
                  <h4 className="font-semibold uppercase tracking-wider text-[11px] text-slate-400">
                    Shipment Summary
                  </h4>
                  <dl className="grid grid-cols-2 gap-y-2 gap-x-3 rounded-lg border border-slate-100 bg-slate-50/60 p-3">
                    <dt className="text-slate-500">Status</dt>
                    <dd className="font-medium text-slate-900">{workspace.status}</dd>
                    <dt className="text-slate-500">Payment Mode</dt>
                    <dd className="font-medium text-slate-900">{workspace.payment_mode}</dd>
                    <dt className="text-slate-500">COD Amount</dt>
                    <dd className="font-medium text-slate-900 tabular-nums">
                      {workspace.cod_amount != null ? `INR ${workspace.cod_amount}` : '—'}
                    </dd>
                    <dt className="text-slate-500">City / Pincode</dt>
                    <dd className="font-medium text-slate-900">
                      {workspace.city ?? '—'} {workspace.pincode ? `· ${workspace.pincode}` : ''}
                    </dd>
                    <dt className="text-slate-500">Masked Phone</dt>
                    <dd className="font-mono text-slate-900">
                      {workspace.customer_phone_masked ?? '—'}
                    </dd>
                    <dt className="text-slate-500">Opt-out (STOP)</dt>
                    <dd className={isOptedOut ? 'font-semibold text-rose-700' : 'text-slate-700'}>
                      {isOptedOut ? 'Yes (Locked)' : 'No'}
                    </dd>
                  </dl>
                </section>

                <section className="space-y-2">
                  <h4 className="font-semibold uppercase tracking-wider text-[11px] text-slate-400">
                    NDR Records ({workspace.ndr_records.length})
                  </h4>
                  {workspace.ndr_records.length === 0 ? (
                    <p className="text-slate-400">No NDR records linked.</p>
                  ) : (
                    workspace.ndr_records.map((ndr) => (
                      <div key={ndr.ndr_id} className="rounded-lg border border-slate-200 p-3 space-y-1">
                        <div className="flex items-center justify-between">
                          <span className="font-medium text-slate-900">
                            {formatReason(ndr.reason_code)}
                          </span>
                          <span className="text-[11px] text-slate-500">
                            Attempt #{ndr.attempt_no}
                          </span>
                        </div>
                        {ndr.courier_remark && (
                          <p className="text-slate-600">{ndr.courier_remark}</p>
                        )}
                        <p className="text-[11px] text-slate-400">
                          {ndr.ndr_id} · {formatTimestamp(ndr.attempted_at)}
                        </p>
                      </div>
                    ))
                  )}
                </section>
              </>
            )}

            {tab === 'actions' && (
              <div className="space-y-2.5">
                {workspace.tms_operations.length === 0 ? (
                  <p className="py-8 text-center text-slate-400">
                    No TMS write operations recorded for this shipment.
                  </p>
                ) : (
                  workspace.tms_operations.map((op) => (
                    <div
                      key={op.id}
                      className={`rounded-lg border p-3 space-y-1.5 ${
                        op.status === 'failed_permanent' || op.status === 'uncertain'
                          ? 'border-rose-200 bg-rose-50/40'
                          : 'border-slate-200 bg-white'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-900 capitalize">
                          {op.operation_type.replace(/_/g, ' ')}
                        </span>
                        <StatusBadge status={op.status} />
                      </div>
                      <p className="font-mono text-[10px] text-slate-500 break-all">
                        Key: {op.idempotency_key}
                      </p>
                      <p className="text-[11px] text-slate-500">
                        Attempts: {op.attempt_count}
                        {op.last_http_status ? ` · HTTP ${op.last_http_status}` : ''} ·{' '}
                        {formatTimestamp(op.updated_at)}
                      </p>
                      {op.last_error_message && (
                        <div className="flex items-start gap-1.5 rounded bg-rose-100/70 px-2 py-1.5 text-[11px] text-rose-800">
                          <AlertTriangle className="h-3 w-3 shrink-0 mt-0.5" />
                          <span>{op.last_error_message}</span>
                        </div>
                      )}
                      {op.verification_note && (
                        <p className="text-[11px] text-slate-600 italic">{op.verification_note}</p>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}

            {tab === 'timeline' && (
              <div className="relative pl-4 space-y-3 border-l border-slate-200 ml-1.5">
                {workspace.timeline.length === 0 ? (
                  <p className="py-8 text-center text-slate-400">No timeline events yet.</p>
                ) : (
                  workspace.timeline.map((ev) => (
                    <div key={ev.id} className="relative">
                      <span className="absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full bg-white ring-2 ring-indigo-500" />
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-slate-900 text-[11px]">
                          {ev.event_type.replace(/_/g, ' ')}
                        </span>
                        <ActorBadge actor={ev.actor} />
                      </div>
                      {ev.description && (
                        <p className="mt-0.5 text-slate-600 leading-snug">{ev.description}</p>
                      )}
                      <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[10px] text-slate-400">
                        <span className="inline-flex items-center gap-1">
                          <Clock className="h-2.5 w-2.5" />
                          {formatTimestamp(ev.occurred_at ?? ev.created_at)}
                        </span>
                        <span>src: {ev.source}</span>
                        {ev.operation_id && (
                          <span className="font-mono">op: {ev.operation_id.slice(0, 8)}</span>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
