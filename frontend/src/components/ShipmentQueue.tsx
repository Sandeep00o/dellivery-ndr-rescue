import {
  AlertTriangle,
  ArrowUpDown,
  Bot,
  ChevronLeft,
  ChevronRight,
  Search,
  UserCheck,
  X,
} from 'lucide-react';
import type { QueueListResponse, QueueQuery } from '../types/ops';
import { formatLanguage, formatReason, formatRelativeTime, StatusBadge } from './badges';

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

  const hasFilters = Boolean(
    query.search || query.status || query.reason || query.language || query.control_mode || query.attention_only
  );

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.03)] overflow-hidden">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2.5 border-b border-slate-200 bg-white px-4 py-3">
        <div className="relative flex-1 min-w-[200px] max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={query.search ?? ''}
            onChange={(e) => onQueryChange({ search: e.target.value, page: 1 })}
            placeholder="Search AWB…"
            className="w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-3 text-xs text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/15"
          />
        </div>

        <select
          aria-label="Filter by status"
          value={query.status ?? ''}
          onChange={(e) => onQueryChange({ status: e.target.value, page: 1 })}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-indigo-500 focus:outline-none"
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
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All NDR reasons</option>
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
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All languages</option>
          {languages.map((l) => (
            <option key={l} value={l}>
              {formatLanguage(l)}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by control mode"
          value={query.control_mode ?? ''}
          onChange={(e) =>
            onQueryChange({
              control_mode: e.target.value as '' | 'ai' | 'human',
              page: 1,
            })
          }
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-indigo-500 focus:outline-none"
        >
          <option value="">AI & Human</option>
          <option value="human">Human control</option>
          <option value="ai">AI managed</option>
        </select>

        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-700 hover:bg-slate-50">
          <input
            type="checkbox"
            checked={Boolean(query.attention_only)}
            onChange={(e) => onQueryChange({ attention_only: e.target.checked, page: 1 })}
            className="h-3.5 w-3.5 rounded border-slate-300 text-rose-600 focus:ring-rose-500"
          />
          <span>Needs attention</span>
        </label>

        {hasFilters && (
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
            className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-3.5 w-3.5" /> Clear
          </button>
        )}
      </div>

      {/* Table */}
      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <th className="px-4 py-2.5">
                <button
                  type="button"
                  onClick={() => toggleSort('awb')}
                  className="inline-flex items-center gap-1 hover:text-slate-800"
                >
                  AWB <ArrowUpDown className="h-3 w-3" />
                </button>
              </th>
              <th className="px-4 py-2.5">Customer</th>
              <th className="px-4 py-2.5">NDR Reason</th>
              <th className="px-4 py-2.5">
                <button
                  type="button"
                  onClick={() => toggleSort('status')}
                  className="inline-flex items-center gap-1 hover:text-slate-800"
                >
                  Status <ArrowUpDown className="h-3 w-3" />
                </button>
              </th>
              <th className="px-4 py-2.5">Lang</th>
              <th className="px-4 py-2.5 text-right">
                <button
                  type="button"
                  onClick={() => toggleSort('attempt_no')}
                  className="inline-flex items-center gap-1 hover:text-slate-800"
                >
                  Attempt <ArrowUpDown className="h-3 w-3" />
                </button>
              </th>
              <th className="px-4 py-2.5">Handler</th>
              <th className="px-4 py-2.5 text-right">
                <button
                  type="button"
                  onClick={() => toggleSort('last_activity')}
                  className="inline-flex items-center gap-1 hover:text-slate-800"
                >
                  Last Activity <ArrowUpDown className="h-3 w-3" />
                </button>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 text-xs">
            {error && !data ? (
              <tr>
                <td colSpan={8} className="px-4 py-12 text-center">
                  <div className="mx-auto max-w-sm space-y-2">
                    <p className="font-medium text-rose-700">Failed to load NDR queue</p>
                    <p className="text-slate-500">{error}</p>
                    <button
                      type="button"
                      onClick={onRetry}
                      className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
                    >
                      Retry
                    </button>
                  </div>
                </td>
              </tr>
            ) : loading && !data ? (
              Array.from({ length: 6 }).map((_, idx) => (
                <tr key={idx} className="animate-pulse">
                  <td colSpan={8} className="px-4 py-3.5">
                    <div className="h-4 rounded bg-slate-100" />
                  </td>
                </tr>
              ))
            ) : !data || data.items.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-14 text-center">
                  <p className="font-medium text-slate-700">No NDR shipments match your filters</p>
                  <p className="mt-1 text-slate-500">
                    Sync NDR events from the TMS or adjust your search criteria.
                  </p>
                </td>
              </tr>
            ) : (
              data.items.map((item) => {
                const isSelected = selectedAwb === item.awb;
                return (
                  <tr
                    key={item.awb}
                    onClick={() => onSelectAwb(item.awb)}
                    className={`cursor-pointer transition ${
                      isSelected ? 'bg-indigo-50/70' : 'hover:bg-slate-50'
                    }`}
                  >
                    <td className="px-4 py-3 whitespace-nowrap">
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-medium text-slate-900">{item.awb}</span>
                        {item.has_failed_write && (
                          <span title="Failed or uncertain TMS write">
                            <AlertTriangle className="h-3.5 w-3.5 text-rose-500" />
                          </span>
                        )}
                      </div>
                      <span className="text-[11px] text-slate-400">{item.brand}</span>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <span className="font-mono text-slate-700">
                        {item.customer_phone_masked ?? 'Masked'}
                      </span>
                      {item.city && <div className="text-[11px] text-slate-400">{item.city}</div>}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-slate-700">
                      {formatReason(item.reason_code)}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <StatusBadge status={item.conversation_status ?? item.shipment_status} />
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
                        {formatLanguage(item.language)}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap tabular-nums text-slate-700">
                      {item.attempt_no ?? '—'}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      {item.control_mode === 'human' ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 ring-1 ring-inset ring-amber-200">
                          <UserCheck className="h-3 w-3" />
                          {item.assigned_operator ?? 'Operator'}
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                          <Bot className="h-3 w-3" /> AI
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap tabular-nums text-slate-500">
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
      <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50/50 px-4 py-2.5 text-xs text-slate-600">
        <span className="tabular-nums">
          {total === 0
            ? '0 results'
            : `Showing ${(page - 1) * perPage + 1}–${Math.min(page * perPage, total)} of ${total}`}
        </span>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => onQueryChange({ page: page - 1 })}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <ChevronLeft className="h-3.5 w-3.5" /> Prev
          </button>
          <span className="px-2 tabular-nums">
            Page {page} / {totalPages}
          </span>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => onQueryChange({ page: page + 1 })}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Next <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
