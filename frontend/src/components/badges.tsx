export function formatReason(code: string | null | undefined): string {
  if (!code) return '—';
  const map: Record<string, string> = {
    CUSTOMER_NOT_REACHABLE: 'Not Reachable',
    ADDRESS_ISSUE: 'Address Issue',
    FUTURE_DELIVERY_REQUESTED: 'Future Delivery',
    COD_NOT_READY: 'COD Not Ready',
    CUSTOMER_REFUSED: 'Customer Refused',
  };
  return map[code] ?? code.replace(/_/g, ' ');
}

export function formatLanguage(lang: string | null | undefined): string {
  if (!lang) return 'EN';
  const map: Record<string, string> = {
    en: 'EN',
    hi: 'HI (हिं)',
    hinglish: 'Hinglish',
    ta: 'TA (தமி)',
  };
  return map[lang.toLowerCase()] ?? lang.toUpperCase();
}

export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  const diffSec = Math.floor((Date.now() - date.getTime()) / 1000);
  if (diffSec < 60) return `${Math.max(0, diffSec)}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  return date.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' });
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString('en-IN', {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function StatusBadge({ status }: { status: string | null | undefined }) {
  const s = (status ?? 'none').toLowerCase();
  let classes = 'bg-slate-100 text-slate-700 ring-slate-200';
  let dot = 'bg-slate-400';

  if (s === 'resolved' || s === 'succeeded' || s === 'reattempt_scheduled' || s === 'address_updated') {
    classes = 'bg-emerald-50 text-emerald-700 ring-emerald-200';
    dot = 'bg-emerald-500';
  } else if (s === 'active' || s === 'in_flight' || s === 'prepaid_pending' || s === 'prepaid_link_sent') {
    classes = 'bg-indigo-50 text-indigo-700 ring-indigo-200';
    dot = 'bg-indigo-500';
  } else if (s === 'pending' || s === 'awaiting_confirmation' || s === 'human') {
    classes = 'bg-amber-50 text-amber-800 ring-amber-200';
    dot = 'bg-amber-500';
  } else if (
    s === 'escalated' ||
    s === 'failed' ||
    s === 'failed_permanent' ||
    s === 'uncertain' ||
    s === 'write_failed' ||
    s === 'opted_out' ||
    s === 'rejected'
  ) {
    classes = 'bg-rose-50 text-rose-700 ring-rose-200';
    dot = 'bg-rose-500';
  } else if (s === 'closed' || s === 'closed_politely' || s === 'rto_confirmed') {
    classes = 'bg-slate-100 text-slate-600 ring-slate-300';
    dot = 'bg-slate-500';
  }

  const label = s === 'none' ? 'No chat' : s.replace(/_/g, ' ');
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium capitalize ring-1 ring-inset ${classes}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />
      {label}
    </span>
  );
}

export function ActorBadge({ actor }: { actor: string }) {
  const a = actor.toLowerCase();
  const styles: Record<string, string> = {
    customer: 'bg-sky-50 text-sky-700 ring-sky-200',
    ai: 'bg-indigo-50 text-indigo-700 ring-indigo-200',
    human_agent: 'bg-amber-50 text-amber-800 ring-amber-200',
    system: 'bg-slate-100 text-slate-600 ring-slate-200',
  };
  const labels: Record<string, string> = {
    customer: 'Customer',
    ai: 'AI Agent',
    human_agent: 'Operator',
    system: 'System',
  };
  return (
    <span
      className={`inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset ${
        styles[a] ?? styles.system
      }`}
    >
      {labels[a] ?? actor}
    </span>
  );
}
