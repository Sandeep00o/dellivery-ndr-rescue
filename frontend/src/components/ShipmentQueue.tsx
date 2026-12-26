import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Bot,
  ChevronLeft,
  ChevronRight,
  Inbox,
  Search,
  UserCheck,
  X,
} from 'lucide-react';
import type { QueueListResponse, QueueQuery } from '../types/ops';
import {
  formatLanguage,
  formatReason,
  formatRelativeTime,
  formatTimestamp,
  StatusBadge,
} from './badges';

interface Props {
  data: QueueListResponse | null;
  query: QueueQuery;
  loading: boolean;
  error: string | null;
  selectedAwb: string | null;
  onQueryChange: (patch: Partial<QueueQuery>) => void;
  onSelectAwb: (awb: string) => void;
  onRetry: () => void;
}

export function ShipmentQueue({
  data,
  query,
  loading,
  error,
  selectedAwb,
  onQueryChange,
  onSelectAwb,
  onRetry,
}: Props) {
  const total = data?.total ?? 0;
  const page = query.page ?? 1;
  const perPage = query.per_page ?? 15;
  const totalPages = Math.max(1, Math.ceil(total / perPage));
  const reasons = data?.facets.reasons ?? [];
  const languages = data?.facets.languages ?? [];
  const statuses = data?.facets.statuses ?? [];

  function toggleSort(field: NonNullable<QueueQuery['sort_by']>) {
    if (query.sort_by === field) {
      onQueryChange({ sort_dir: query.sort_dir === 'asc' ? 'desc' : 'asc', page: 1 });
    } else {
      onQueryChange({ sort_by: field, sort_dir: field === 'awb' ? 'asc' : 'desc', page: 1 });
    }
  }

  function renderSortIcon(field: NonNullable<QueueQuery['sort_by']>) {
    if (query.sort_by !== field) {
      return <ArrowUpDown className="h-3 w-3 text-slate-300" />;
    }
    return query.sort_dir === 'asc' ? (
      <ArrowUp className="h-3 w-3 text-indigo-600" />
    ) : (
      <ArrowDown className="h-3 w-3 text-indigo-600" />
    );
  }

  const activeFilterCount = [
    query.search,
    query.status,
    query.reason,
    query.language,
    query.control_mode,
    query.attention_only ? '1' : '',
  ].filter(Boolean).length;

  return (
    <section
      aria-label="NDR Shipment Queue"
      className="surface-card rounded-xl overflow-hidden"
    >
      {/* Header & Toolbar */}
      <div className="border-b border-slate-200 bg-white px-4 py-3.5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <h2 className="text-sm font-semibold text-slate-900">NDR Shipment Queue</h2>
            <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600 tabular-nums">
              {total.toLocaleString('en-IN')} total
            </span>
            {activeFilterCount > 0 && (
              <span className="rounded-md bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700 ring-1 ring-inset ring-indigo-200/70">
                {activeFilterCount} filter{activeFilterCount === 1 ? '' : 's'} active
              </span>
            )}
          </div>
          {activeFilterCount > 0 && (
            <button
              type="button"
              onClick={() =>
                onQueryChange({
                  search: '',
                  status: '',
                  reason: '',
                  language: '',
                  control_mode: '',
                  attention_only: false,
                  page: 1,
                })
              }
              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-800 transition"
            >
              <X className="h-3.5 w-3.5" /> Reset filters
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative flex-1 min-w-[220px] max-w-sm">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              aria-label="Search shipments by AWB"
              value={query.search ?? ''}
              onChange={(e) => onQueryChange({ search: e.target.value, page: 1 })}
              placeholder="Search by AWB number…"
              className="w-full rounded-lg border border-slate-200 bg-slate-50/70 py-1.5 pl-8.5 pr-8 text-xs text-slate-900 placeholder-slate-400 transition focus:border-indigo-500 focus:bg-white"
            />
            {query.search && (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => onQueryChange({ search: '', page: 1 })}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-slate-400 hover:bg-slate-200/70 hover:text-slate-600"
              >
                <X className="h-3 w-3" />
              </button>
            )}
          </div>

          <select
            aria-label="Filter by status"
            value={query.status ?? ''}
            onChange={(e) => onQueryChange({ status: e.target.value, page: 1 })}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 transition hover:border-slate-300 focus:border-indigo-500"
          >
            <option value="">All statuses</option>
            {statuses.map((s) => (
              <option key={s} value={s}>
                {s.replace(/_/g, ' ')}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by NDR reason"
            value={query.reason ?? ''}
            onChange={(e) => onQueryChange({ reason: e.target.value, page: 1 })}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 transition hover:border-slate-300 focus:border-indigo-500"
          >
            <option value="">All reasons</option>
            {reasons.map((r) => (
              <option key={r} value={r}>
                {formatReason(r)}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by language"
            value={query.language ?? ''}
            onChange={(e) => onQueryChange({ language: e.target.value, page: 1 })}
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 transition hover:border-slate-300 focus:border-indigo-500"
          >
            <option value="">All languages</option>
            {languages.map((l) => (
              <option key={l} value={l}>
                {formatLanguage(l)}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by handler mode"
            value={query.control_mode ?? ''}
            onChange={(e) =>
              onQueryChange({
                control_mode: e.target.value as '' | 'ai' | 'human',
                page: 1,
              })
            }
            className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 transition hover:border-slate-300 focus:border-indigo-500"
          >
            <option value="">AI & Human</option>
            <option value="human">Human control</option>
            <option value="ai">AI managed</option>
          </select>

          <button
            type="button"
            aria-pressed={Boolean(query.attention_only)}
            onClick={() =>
              onQueryChange({ attention_only: !query.attention_only, page: 1 })
            }
            className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium ring-1 ring-inset transition ${
              query.attention_only
                ? 'bg-rose-50 text-rose-700 ring-rose-300'
                : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50'
            }`}
          >
            <AlertTriangle
              className={`h-3.5 w-3.5 ${
                query.attention_only ? 'text-rose-600' : 'text-slate-400'
              }`}
            />
            Needs attention
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] text-left border-collapse">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50/90 text-[10.5px] font-semibold uppercase tracking-wider text-slate-500">
              <th className="py-2.5 pl-4 pr-3">
                <button
                  type="button"
                  onClick={() => toggleSort('awb')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 whitespace-nowrap"
                >
                  Shipment / AWB {renderSortIcon('awb')}
                </button>
              </th>
              <th className="px-2.5 py-2.5 whitespace-nowrap">Customer</th>
              <th className="px-2.5 py-2.5 whitespace-nowrap">NDR Reason</th>
              <th className="px-2.5 py-2.5 whitespace-nowrap">
                <button
                  type="button"
                  onClick={() => toggleSort('status')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 whitespace-nowrap"
                >
                  Status {renderSortIcon('status')}
                </button>
              </th>
              <th className="hidden lg:table-cell px-2.5 py-2.5 whitespace-nowrap">Lang</th>
              <th
                className="hidden md:table-cell px-2 py-2.5 text-right whitespace-nowrap"
                title="Delivery attempt number"
              >
                <button
                  type="button"
                  onClick={() => toggleSort('attempt_no')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 whitespace-nowrap"
                >
                  Att. {renderSortIcon('attempt_no')}
                </button>
              </th>
              <th className="px-2.5 py-2.5 whitespace-nowrap">Handler</th>
              <th className="py-2.5 pl-2.5 pr-4 text-right whitespace-nowrap">
                <button
                  type="button"
                  onClick={() => toggleSort('last_activity')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 whitespace-nowrap"
                >
                  Updated {renderSortIcon('last_activity')}
                </button>
              </th>
            </tr>
          </thead>

          <tbody className="divide-y divide-slate-100 text-xs">
            {error && !data ? (
              <tr>
                <td colSpan={8} className="px-4 py-14 text-center">
                  <div className="mx-auto max-w-sm space-y-2.5">
                    <span className="mx-auto inline-flex h-10 w-10 items-center justify-center rounded-xl bg-rose-50 text-rose-600">
                      <AlertTriangle className="h-5 w-5" />
                    </span>
                    <p className="text-sm font-semibold text-slate-900">
                      Unable to load NDR queue
                    </p>
                    <p className="text-xs text-slate-500">{error}</p>
                    <button
                      type="button"
                      onClick={onRetry}
                      className="rounded-lg bg-[#0b1120] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-slate-800 transition"
                    >
                      Try again
                    </button>
                  </div>
                </td>
              </tr>
            ) : loading && !data ? (
              Array.from({ length: 7 }).map((_, idx) => (
                <tr key={idx} className="animate-pulse">
                  <td className="px-4 py-3.5"><div className="h-3.5 w-28 rounded bg-slate-200 mb-1.5" /><div className="h-2.5 w-16 rounded bg-slate-100" /></td>
                  <td className="px-4 py-3.5"><div className="h-3.5 w-24 rounded bg-slate-100" /></td>
                  <td className="px-4 py-3.5"><div className="h-3.5 w-24 rounded bg-slate-100" /></td>
                  <td className="px-4 py-3.5"><div className="h-5 w-20 rounded-md bg-slate-100" /></td>
                  <td className="px-4 py-3.5"><div className="h-5 w-10 rounded bg-slate-100" /></td>
                  <td className="px-4 py-3.5"><div className="ml-auto h-3.5 w-6 rounded bg-slate-100" /></td>
                  <td className="px-4 py-3.5"><div className="h-5 w-16 rounded-full bg-slate-100" /></td>
                  <td className="px-4 py-3.5"><div className="ml-auto h-3.5 w-14 rounded bg-slate-100" /></td>
                </tr>
              ))
            ) : !data || data.items.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-16 text-center">
                  <span className="mx-auto mb-3 inline-flex h-11 w-11 items-center justify-center rounded-xl bg-slate-100 text-slate-400">
                    <Inbox className="h-5 w-5" />
                  </span>
                  <p className="text-sm font-semibold text-slate-800">
                    {activeFilterCount > 0
                      ? 'No shipments match your active filters'
                      : 'No NDR shipments ingested yet'}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    {activeFilterCount > 0
                      ? 'Try clearing one or more filters to broaden your view.'
                      : 'Seed demo workflows or sync NDR events from the TMS API.'}
                  </p>
                </td>
              </tr>
            ) : (
              data.items.map((item) => {
                const isSelected = selectedAwb === item.awb;
                const needsAttention =
                  item.has_failed_write ||
                  item.conversation_status === 'escalated' ||
                  item.conversation_state === 'write_failed';
                const isHuman = item.control_mode === 'human';

                return (
                  <tr
                    key={item.awb}
                    tabIndex={0}
                    onClick={() => onSelectAwb(item.awb)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        onSelectAwb(item.awb);
                      }
                    }}
                    className={`cursor-pointer transition-colors ${
                      isSelected
                        ? 'bg-indigo-50/70 shadow-[inset_3px_0_0_#4f46e5]'
                        : needsAttention
                        ? 'bg-rose-50/25 shadow-[inset_3px_0_0_#e11d48] hover:bg-rose-50/55'
                        : 'hover:bg-slate-50/90'
                    }`}
                  >
                    <td className="py-2.5 pl-4 pr-3 whitespace-nowrap">
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono text-[12px] font-semibold text-slate-900">
                          {item.awb}
                        </span>
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10.5px] text-slate-400">
                        <span>{item.brand}</span>
                        {item.cod_amount != null && item.payment_mode.toUpperCase() === 'COD' && (
                          <>
                            <span>·</span>
                            <span className="tabular-nums text-slate-500">
                              ₹{item.cod_amount.toLocaleString('en-IN')} COD
                            </span>
                          </>
                        )}
                        {item.has_failed_write && (
                          <span
                            title="Failed or uncertain TMS write requires review"
                            className="inline-flex items-center gap-0.5 rounded bg-rose-100 px-1.5 py-0 text-[10px] font-semibold text-rose-700"
                          >
                            <AlertTriangle className="h-2.5 w-2.5" /> Write Alert
                          </span>
                        )}
                      </div>
                    </td>

                    <td className="px-2.5 py-2.5 whitespace-nowrap">
                      <span className="font-mono text-[11px] text-slate-700">
                        {item.customer_phone_masked ?? 'Masked'}
                      </span>
                      {item.city && (
                        <div className="mt-0.5 text-[10.5px] text-slate-400 truncate max-w-[120px]">
                          {item.city}
                        </div>
                      )}
                    </td>

                    <td className="px-2.5 py-2.5 whitespace-nowrap">
                      <span className="text-slate-700 font-medium text-[11.5px]">
                        {formatReason(item.reason_code)}
                      </span>
                    </td>

                    <td className="px-2.5 py-2.5 whitespace-nowrap">
                      <StatusBadge status={item.conversation_status ?? item.shipment_status} />
                    </td>

                    <td className="hidden lg:table-cell px-2.5 py-2.5 whitespace-nowrap">
                      <span className="inline-flex rounded bg-slate-100 px-1.5 py-0.5 text-[10.5px] font-semibold text-slate-600">
                        {formatLanguage(item.language)}
                      </span>
                    </td>

                    <td className="hidden md:table-cell px-2 py-2.5 text-right whitespace-nowrap tabular-nums">
                      <span className="inline-flex h-5 min-w-5 items-center justify-center rounded bg-slate-100/90 px-1.5 text-[11px] font-semibold text-slate-700">
                        {item.attempt_no ?? '—'}
                      </span>
                    </td>

                    <td className="px-2.5 py-2.5 whitespace-nowrap">
                      {isHuman ? (
                        <span
                          title={`Human control active: ${item.assigned_operator ?? 'Operator'} (AI paused)`}
                          className="inline-flex max-w-[115px] items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800 ring-1 ring-inset ring-amber-300"
                        >
                          <UserCheck className="h-3 w-3 shrink-0 text-amber-700" />
                          <span className="truncate">{item.assigned_operator ?? 'Operator'}</span>
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                          <Bot className="h-3 w-3 text-slate-500" /> AI
                        </span>
                      )}
                    </td>

                    <td
                      className="py-2.5 pl-2.5 pr-4 text-right whitespace-nowrap tabular-nums text-[11.5px] text-slate-500"
                      title={formatTimestamp(item.last_activity_at)}
                    >
                      {formatRelativeTime(item.last_activity_at)}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50/70 px-4 py-2.5 text-xs text-slate-600">
        <span className="tabular-nums">
          {total === 0
            ? 'No shipments to display'
            : `Showing ${(page - 1) * perPage + 1}–${Math.min(
                page * perPage,
                total
              )} of ${total.toLocaleString('en-IN')}`}
        </span>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => onQueryChange({ page: page - 1 })}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <ChevronLeft className="h-3.5 w-3.5" /> Prev
          </button>
          <span className="px-2.5 font-medium text-slate-700 tabular-nums">
            Page {page} <span className="text-slate-400">of {totalPages}</span>
          </span>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => onQueryChange({ page: page + 1 })}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Next <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </section>
  );
}
