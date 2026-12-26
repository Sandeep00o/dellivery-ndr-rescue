import {
  AlertTriangle,
  ArrowRight,
  CalendarClock,
  CheckCircle2,
  CreditCard,
  Info,
  MapPin,
  MessageSquare,
  Package,
  TrendingUp,
} from 'lucide-react';
import type { OpsMetrics } from '../types/ops';

interface Props {
  metrics: OpsMetrics | null;
  loading: boolean;
  onFilterAttention: () => void;
}

interface CardDef {
  label: string;
  value: string;
  sub: string;
  tooltip?: string;
  unavailable?: boolean;
  icon: React.ComponentType<{ className?: string }>;
  iconColor: string;
  topAccent?: string;
}

export function MetricsOverview({ metrics, loading, onFilterAttention }: Props) {
  if (loading && !metrics) {
    return (
      <div className="space-y-3" aria-busy="true" aria-label="Loading operations metrics">
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
          {Array.from({ length: 8 }).map((_, i) => (
            <div key={i} className="surface-card rounded-xl p-3.5 animate-pulse">
              <div className="flex items-center justify-between mb-2.5">
                <div className="h-3 w-24 rounded bg-slate-200" />
                <div className="h-6.5 w-6.5 rounded-lg bg-slate-100" />
              </div>
              <div className="h-6 w-20 rounded bg-slate-200 mb-1.5" />
              <div className="h-2.5 w-32 rounded bg-slate-100" />
            </div>
          ))}
        </div>
        <div className="surface-card h-20 rounded-xl animate-pulse" />
      </div>
    );
  }

  const m = metrics;
  const hasAttention = Boolean(
    m && (m.escalated_conversations > 0 || m.failed_or_uncertain_writes > 0)
  );

  const kpiCards: CardDef[] = [
    {
      label: 'Total NDR Shipments',
      value: m ? m.total_ndr_shipments.toLocaleString('en-IN') : '—',
      sub: m ? 'Live PostgreSQL inventory' : 'Metric unavailable',
      unavailable: !m,
      icon: Package,
      iconColor: 'text-slate-700 bg-slate-100',
    },
    {
      label: 'Active Conversations',
      value: m ? m.active_conversations.toLocaleString('en-IN') : '—',
      sub: m
        ? `${m.human_controlled_conversations} under human control`
        : 'Metric unavailable',
      unavailable: !m,
      icon: MessageSquare,
      iconColor: 'text-indigo-700 bg-indigo-50',
      topAccent: 'border-t-2 border-t-indigo-500',
    },
    {
      label: 'Resolved Conversations',
      value: m ? m.resolved_conversations.toLocaleString('en-IN') : '—',
      sub: m
        ? `${m.rto_confirmed} RTO · ${m.opted_out_conversations} opted out`
        : 'Metric unavailable',
      unavailable: !m,
      icon: CheckCircle2,
      iconColor: 'text-emerald-700 bg-emerald-50',
      topAccent: 'border-t-2 border-t-emerald-500',
    },
    {
      label: 'Pending / Escalated',
      value: m ? `${m.pending_conversations} / ${m.escalated_conversations}` : '—',
      sub: m
        ? `${m.failed_or_uncertain_writes} failed/uncertain write${
            m.failed_or_uncertain_writes === 1 ? '' : 's'
          }`
        : 'Metric unavailable',
      tooltip:
        'Active conversations awaiting customer reply vs. escalated after an unanswered reminder. Attention badge counts distinct shipments across escalated and failed/uncertain writes.',
      unavailable: !m,
      icon: AlertTriangle,
      iconColor: hasAttention
        ? 'text-rose-700 bg-rose-50'
        : 'text-amber-700 bg-amber-50',
      topAccent: hasAttention ? 'border-t-2 border-t-rose-500' : 'border-t-2 border-t-amber-400',
    },
    {
      label: 'Reattempts Scheduled',
      value: m ? m.reattempts_scheduled.toLocaleString('en-IN') : '—',
      sub: m ? 'Confirmed TMS writes' : 'Metric unavailable',
      unavailable: !m,
      icon: CalendarClock,
      iconColor: 'text-indigo-700 bg-indigo-50',
    },
    {
      label: 'Address Corrections',
      value: m ? m.address_corrections.toLocaleString('en-IN') : '—',
      sub: m ? 'Pincode-verified updates' : 'Metric unavailable',
      unavailable: !m,
      icon: MapPin,
      iconColor: 'text-emerald-700 bg-emerald-50',
    },
    {
      label: 'Prepaid Conversions',
      value: m ? m.prepaid_conversions.toLocaleString('en-IN') : '—',
      sub: m ? 'COD → payment link sent' : 'Metric unavailable',
      unavailable: !m,
      icon: CreditCard,
      iconColor: 'text-blue-700 bg-blue-50',
    },
    {
      label: 'Rescue Rate & Median Time',
      value: m?.rescue_rate != null ? `${m.rescue_rate.toFixed(1)}%` : '—',
      sub:
        m?.median_resolution_minutes != null
          ? `Median resolution: ${m.median_resolution_minutes.toFixed(1)} min`
          : 'Median resolution: —',
      tooltip:
        'Rescue rate = distinct conversations rescued (reattempt, address correction, or prepaid) ÷ finalized conversations (excludes active chats and RTO). Median resolution excludes missing, invalid, and sub-second durations (< 1s).',
      unavailable: m?.rescue_rate == null,
      icon: TrendingUp,
      iconColor:
        m?.rescue_rate != null
          ? 'text-emerald-700 bg-emerald-50'
          : 'text-slate-400 bg-slate-100',
    },
  ];

  const totalActions =
    (m?.reattempts_scheduled ?? 0) +
    (m?.address_corrections ?? 0) +
    (m?.prepaid_conversions ?? 0) +
    (m?.rto_confirmed ?? 0);

  const outcomeRows = m
    ? [
        {
          label: 'Reattempt Scheduled',
          count: m.reattempts_scheduled,
          color: 'bg-indigo-600',
          dot: 'bg-indigo-600',
        },
        {
          label: 'Address Corrected',
          count: m.address_corrections,
          color: 'bg-emerald-500',
          dot: 'bg-emerald-500',
        },
        {
          label: 'COD → Prepaid Link',
          count: m.prepaid_conversions,
          color: 'bg-blue-500',
          dot: 'bg-blue-500',
        },
        {
          label: 'RTO Confirmed',
          count: m.rto_confirmed,
          color: 'bg-slate-400',
          dot: 'bg-slate-400',
        },
      ]
    : [];

  return (
    <section aria-label="Operations metrics" className="space-y-3">
      {/* Critical TMS Failure / Uncertain Alert Banner */}
      {m && m.failed_or_uncertain_writes > 0 && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50/90 px-4 py-2.5 text-rose-900"
        >
          <div className="flex items-start sm:items-center gap-3">
            <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-rose-100 text-rose-700">
              <AlertTriangle className="h-3.5 w-3.5" />
            </span>
            <div className="text-xs leading-snug">
              <p className="font-semibold text-rose-900">
                Action Required: {m.failed_or_uncertain_writes} failed or uncertain TMS write
                operation{m.failed_or_uncertain_writes === 1 ? '' : 's'}
              </p>
              <p className="text-rose-700">
                Inspect idempotency keys and shipment state before retrying or messaging the
                customer.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onFilterAttention}
            className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-medium text-white shadow-xs transition hover:bg-rose-700"
          >
            Review Attention Queue <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        {kpiCards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className={`surface-card rounded-xl px-3.5 py-3 transition hover:border-slate-300 ${
                card.topAccent ?? ''
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-[11.5px] font-medium text-slate-500 min-w-0">
                  <span className="truncate">{card.label}</span>
                  {card.tooltip && (
                    <span
                      title={card.tooltip}
                      aria-label={card.tooltip}
                      tabIndex={0}
                      className="inline-flex shrink-0 cursor-help text-slate-400 hover:text-slate-600 focus:text-indigo-600"
                    >
                      <Info className="h-3 w-3" />
                    </span>
                  )}
                </span>
                <span
                  className={`inline-flex h-6.5 w-6.5 shrink-0 items-center justify-center rounded-lg ${card.iconColor}`}
                >
                  <Icon className="h-3.5 w-3.5" />
                </span>
              </div>

              <div className="mt-1.5 flex items-baseline gap-2">
                <p
                  className={`text-[22px] leading-tight font-semibold tracking-tight tabular-nums ${
                    card.unavailable ? 'text-slate-400' : 'text-slate-900'
                  }`}
                >
                  {card.value}
                </p>
                {card.unavailable && (
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                    No data
                  </span>
                )}
              </div>
              <p className="mt-0.5 text-[11px] text-slate-500">{card.sub}</p>
            </div>
          );
        })}
      </div>

      {/* Outcome Distribution Panel */}
      {m && (
        <div className="surface-card rounded-xl px-4 py-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
            <div>
              <h3 className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-600">
                Confirmed TMS Outcome Distribution
                <span
                  title="Counts verified delivery actions only (reattempt, address correction, COD→prepaid, RTO). STOP opt-out compliance writes and uncertain/failed operations are tracked separately."
                  aria-label="Counts verified delivery actions only; STOP opt-out and uncertain operations are tracked separately."
                  tabIndex={0}
                  className="inline-flex cursor-help text-slate-400 hover:text-slate-600"
                >
                  <Info className="h-3.5 w-3.5" />
                </span>
              </h3>
              <p className="text-[11px] text-slate-400 mt-0.5">
                Verified delivery write-backs in PostgreSQL (excludes STOP opt-outs &amp; uncertain writes)
              </p>
            </div>
            <span className="rounded-md bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-700 tabular-nums">
              {totalActions.toLocaleString('en-IN')} confirmed action
              {totalActions === 1 ? '' : 's'}
            </span>
          </div>

          {totalActions === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50/70 px-4 py-5 text-center text-xs text-slate-500">
              No confirmed TMS write actions recorded yet. Distribution bars appear automatically as
              conversations resolve.
            </div>
          ) : (
            <div className="space-y-4">
              <div
                className="flex h-3 w-full overflow-hidden rounded-full bg-slate-100 p-0.5 gap-0.5"
                role="img"
                aria-label="Confirmed TMS outcome distribution bar"
              >
                {outcomeRows.map((row) => {
                  const pct = (row.count / totalActions) * 100;
                  if (pct <= 0) return null;
                  return (
                    <div
                      key={row.label}
                      title={`${row.label}: ${row.count} (${pct.toFixed(1)}%)`}
                      className={`${row.color} h-full first:rounded-l-full last:rounded-r-full transition-all duration-300`}
                      style={{ width: `${pct}%` }}
                    />
                  );
                })}
              </div>

              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                {outcomeRows.map((row) => {
                  const pct = totalActions > 0 ? (row.count / totalActions) * 100 : 0;
                  return (
                    <div
                      key={row.label}
                      className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/60 px-3 py-2"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <span className={`h-2.5 w-2.5 rounded-full shrink-0 ${row.dot}`} />
                        <span className="text-xs text-slate-600 truncate">{row.label}</span>
                      </div>
                      <div className="text-right pl-2 shrink-0 tabular-nums">
                        <span className="text-xs font-semibold text-slate-900">{row.count}</span>
                        <span className="ml-1.5 text-[11px] text-slate-400">
                          {pct.toFixed(0)}%
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
