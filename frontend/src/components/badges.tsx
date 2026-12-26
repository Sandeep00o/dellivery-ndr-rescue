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
    hi: 'HI',
    hinglish: 'Hinglish',
    ta: 'TA',
  };
  return map[lang.toLowerCase()] ?? lang.toUpperCase();
}

export function formatLanguageFull(lang: string | null | undefined): string {
  if (!lang) return 'English';
  const map: Record<string, string> = {
    en: 'English',
    hi: 'Hindi (हिन्दी)',
    hinglish: 'Hinglish',
    ta: 'Tamil (தமிழ்)',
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

export function formatShortTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleTimeString('en-IN', {
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function getInitials(name: string): string {
  const parts = name.trim().split(/[\s._@-]+/).filter(Boolean);
  if (parts.length === 0) return 'OP';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
}

export function StatusBadge({ status }: { status: string | null | undefined }) {
  const s = (status ?? 'none').toLowerCase();
  let classes = 'bg-slate-100 text-slate-700 ring-slate-200/80';
  let dot = 'bg-slate-400';

  if (
    s === 'resolved' ||
    s === 'succeeded' ||
    s === 'reattempt_scheduled' ||
    s === 'address_updated'
  ) {
    classes = 'bg-emerald-50 text-emerald-700 ring-emerald-200/80';
    dot = 'bg-emerald-500';
  } else if (
    s === 'active' ||
    s === 'in_flight' ||
    s === 'prepaid_pending' ||
    s === 'prepaid_link_sent'
  ) {
    classes = 'bg-indigo-50 text-indigo-700 ring-indigo-200/80';
    dot = 'bg-indigo-500';
  } else if (s === 'pending' || s === 'awaiting_confirmation' || s === 'human') {
    classes = 'bg-amber-50 text-amber-800 ring-amber-200/80';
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
    classes = 'bg-rose-50 text-rose-700 ring-rose-200/80';
    dot = 'bg-rose-500';
  } else if (s === 'closed' || s === 'closed_politely' || s === 'rto_confirmed') {
    classes = 'bg-slate-100 text-slate-600 ring-slate-300/80';
    dot = 'bg-slate-500';
  }

  const label =
    s === 'none'
      ? 'No chat'
      : s === 'opted_out'
      ? 'Opted Out'
      : s.replace(/_/g, ' ');

  const title =
    s === 'opted_out' ? 'Permanently opted out (STOP)' : label;

  return (
    <span
      title={title}
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-medium capitalize ring-1 ring-inset whitespace-nowrap ${classes}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full shrink-0 ${dot}`} />
      {label}
    </span>
  );
}

export function ActorBadge({ actor }: { actor: string }) {
  const a = actor.toLowerCase();
  const styles: Record<string, string> = {
    customer: 'bg-sky-50 text-sky-700 ring-sky-200/80',
    ai: 'bg-indigo-50 text-indigo-700 ring-indigo-200/80',
    human_agent: 'bg-amber-50 text-amber-800 ring-amber-200/80',
    system: 'bg-slate-100 text-slate-600 ring-slate-200/80',
  };
  const labels: Record<string, string> = {
    customer: 'Customer',
    ai: 'AI Agent',
    human_agent: 'Operator',
    system: 'System',
  };
  return (
    <span
      className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ring-1 ring-inset ${
        styles[a] ?? styles.system
      }`}
    >
      {labels[a] ?? actor}
    </span>
  );
}
