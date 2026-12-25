import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  CreditCard,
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
  sub?: string;
  icon: React.ComponentType<{ className?: string }>;
  accent: string;
}

export function MetricsOverview({ metrics, loading, onFilterAttention }: Props) {
  if (loading && !metrics) {
    return (
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {Array.from({ length: 8 }).map((_, i) => (
          <div
            key={i}
            className="h-24 rounded-xl border border-slate-200 bg-white p-4 animate-pulse"
          >
            <div className="h-3 w-24 rounded bg-slate-200 mb-4" />
            <div className="h-6 w-16 rounded bg-slate-200" />
          </div>
        ))}
      </div>
    );
  }

  const m = metrics;
  const primaryCards: CardDef[] = [
    {
      label: 'Total NDR Shipments',
      value: m ? m.total_ndr_shipments.toLocaleString('en-IN') : '—',
      sub: 'Live PostgreSQL count',
      icon: Package,
      accent: 'text-slate-700 bg-slate-100',
    },
    {
      label: 'Active Conversations',
      value: m ? m.active_conversations.toLocaleString('en-IN') : '—',
      sub: m ? `${m.human_controlled_conversations} under human control` : undefined,
      icon: MessageSquare,
      accent: 'text-indigo-700 bg-indigo-50',
    },
    {
      label: 'Resolved',
      value: m ? m.resolved_conversations.toLocaleString('en-IN') : '—',
      sub: m ? `${m.rto_confirmed} RTO · ${m.opted_out_conversations} opted out` : undefined,
      icon: CheckCircle2,
      accent: 'text-emerald-700 bg-emerald-50',
    },
    {
      label: 'Pending / Escalated',
      value: m ? `${m.pending_conversations} / ${m.escalated_conversations}` : '—',
      sub: m ? `${m.failed_or_uncertain_writes} failed/uncertain writes` : undefined,
      icon: AlertTriangle,
      accent:
        m && (m.escalated_conversations > 0 || m.failed_or_uncertain_writes > 0)
          ? 'text-rose-700 bg-rose-50'
          : 'text-amber-700 bg-amber-50',
    },
    {
      label: 'Reattempts Scheduled',
      value: m ? m.reattempts_scheduled.toLocaleString('en-IN') : '—',
      sub: 'Confirmed TMS writes',
      icon: CalendarClock,
      accent: 'text-sky-700 bg-sky-50',
    },
    {
      label: 'Address Corrections',
      value: m ? m.address_corrections.toLocaleString('en-IN') : '—',
      sub: 'Pincode-verified updates',
      icon: MapPin,
      accent: 'text-teal-700 bg-teal-50',
    },
    {
      label: 'Prepaid Conversions',
      value: m ? m.prepaid_conversions.toLocaleString('en-IN') : '—',
      sub: 'COD → payment link',
      icon: CreditCard,
      accent: 'text-violet-700 bg-violet-50',
    },
    {
      label: 'Rescue Rate / Median Time',
      value: m?.rescue_rate != null ? `${m.rescue_rate.toFixed(1)}%` : '—',
      sub:
        m?.median_resolution_minutes != null
          ? `Median ${m.median_resolution_minutes.toFixed(1)} min`
          : 'Insufficient resolved data',
      icon: TrendingUp,
      accent: 'text-emerald-700 bg-emerald-50',
    },
  ];

  const totalActions =
    (m?.reattempts_scheduled ?? 0) +
    (m?.address_corrections ?? 0) +
    (m?.prepaid_conversions ?? 0) +
    (m?.rto_confirmed ?? 0);

  return (
    <div className="space-y-4">
      {m && m.failed_or_uncertain_writes > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <div className="flex items-center gap-2.5">
            <AlertTriangle className="h-4 w-4 text-rose-600 shrink-0" />
            <span>
              <strong>{m.failed_or_uncertain_writes}</strong> TMS write operation
              {m.failed_or_uncertain_writes === 1 ? '' : 's'} failed or returned an uncertain
              outcome and require operator review.
            </span>
          </div>
          <button
            type="button"
            onClick={onFilterAttention}
            className="rounded-md bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-700 transition"
          >
            View Attention Queue
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        {primaryCards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className="rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-500">{card.label}</span>
                <span className={`inline-flex h-7 w-7 items-center justify-center rounded-lg ${card.accent}`}>
                  <Icon className="h-3.5 w-3.5" />
                </span>
              </div>
              <p className="mt-2.5 text-2xl font-semibold tracking-tight text-slate-900 tabular-nums">
                {card.value}
              </p>
              {card.sub && <p className="mt-1 text-[11px] text-slate-500">{card.sub}</p>}
            </div>
          );
        })}
      </div>

      {m && totalActions > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Confirmed TMS Outcome Mix ({totalActions} actions)
            </h3>
            <div className="flex flex-wrap gap-4 text-[11px] text-slate-600">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-indigo-500" /> Reattempt ({m.reattempts_scheduled})
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-teal-500" /> Address ({m.address_corrections})
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-violet-500" /> Prepaid ({m.prepaid_conversions})
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-slate-400" /> RTO ({m.rto_confirmed})
              </span>
            </div>
          </div>
          <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
            <div
              className="bg-indigo-500"
              style={{ width: `${(m.reattempts_scheduled / totalActions) * 100}%` }}
            />
            <div
              className="bg-teal-500"
              style={{ width: `${(m.address_corrections / totalActions) * 100}%` }}
            />
            <div
              className="bg-violet-500"
              style={{ width: `${(m.prepaid_conversions / totalActions) * 100}%` }}
            />
            <div
              className="bg-slate-400"
              style={{ width: `${(m.rto_confirmed / totalActions) * 100}%` }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
