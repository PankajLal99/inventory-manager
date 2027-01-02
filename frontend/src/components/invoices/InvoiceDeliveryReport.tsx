import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  AlertTriangle,
  XCircle,
  Clock,
  MessageSquare,
  Loader2,
  MinusCircle,
  RotateCw,
} from 'lucide-react';
import { wabaApi } from '../../lib/api';
import { formatAppDate, formatNumber } from '../../lib/utils';

type DeliveryChannel = 'pos' | 'repair' | 'replacement';
type DeliveryStatus = 'sent' | 'failed' | 'skipped' | 'logged_offline' | 'pending' | 'dry_run' | 'not_sent';

interface DeliveryBucket {
  total: number;
  sent: number;
  not_sent: number;
  failed: number;
  skipped: number;
  pending: number;
  logged_offline: number;
  dry_run: number;
}

interface DeliveryStepLog {
  event_type: string | null;
  step_label: string;
  status: DeliveryStatus;
  recipient: string;
  group_name: string;
  message_text: string;
  reason: string;
  sent_at: string | null;
}

interface DeliveryReportItem {
  id: number;
  invoice_number: string;
  created_at: string | null;
  store_name: string;
  customer_name: string;
  invoice_type: string;
  status: string;
  total: string;
  channel: DeliveryChannel;
  delivery_status: DeliveryStatus;
  event_type: string | null;
  group_name: string;
  recipient: string;
  sent_at: string | null;
  reason: string;
  message_text?: string;
  steps?: DeliveryStepLog[];
  attempts: number;
}

interface DeliveryReportResponse {
  date_from: string | null;
  date_to: string | null;
  summary: DeliveryBucket;
  by_channel: Record<DeliveryChannel, DeliveryBucket>;
  results: DeliveryReportItem[];
  count: number;
}

interface Props {
  dateFrom?: string;
  dateTo?: string;
  pageDate?: string | null;
  storeId?: number | null;
  search?: string;
}

const CHANNEL_META: Record<DeliveryChannel, { label: string; className: string }> = {
  pos: { label: 'POS', className: 'bg-blue-50 text-blue-700 border-blue-200' },
  repair: { label: 'Repair', className: 'bg-purple-50 text-purple-700 border-purple-200' },
  replacement: { label: 'Replacement', className: 'bg-indigo-50 text-indigo-700 border-indigo-200' },
};

const getStatusBadge = (status: DeliveryStatus) => {
  switch (status) {
    case 'sent':
      return {
        label: 'Sent',
        className: 'bg-emerald-50 text-emerald-700 border-emerald-200',
        Icon: CheckCircle2,
      };
    case 'failed':
      return {
        label: 'Failed',
        className: 'bg-red-50 text-red-700 border-red-200',
        Icon: XCircle,
      };
    case 'skipped':
      return {
        label: 'Skipped',
        className: 'bg-amber-50 text-amber-800 border-amber-200',
        Icon: AlertTriangle,
      };
    case 'logged_offline':
      return {
        label: 'Offline',
        className: 'bg-orange-50 text-orange-800 border-orange-200',
        Icon: AlertTriangle,
      };
    case 'pending':
      return {
        label: 'Queued',
        className: 'bg-blue-50 text-blue-700 border-blue-200',
        Icon: Clock,
      };
    case 'dry_run':
      return {
        label: 'Dry Run',
        className: 'bg-gray-100 text-gray-700 border-gray-200',
        Icon: MinusCircle,
      };
    default:
      return {
        label: 'Not Sent',
        className: 'bg-slate-100 text-slate-600 border-slate-200',
        Icon: MinusCircle,
      };
  }
};

export default function InvoiceDeliveryReport({
  dateFrom,
  dateTo,
  pageDate,
  storeId,
  search,
}: Props) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [expanded, setExpanded] = useState(false);
  const [channelFilter, setChannelFilter] = useState<'all' | DeliveryChannel>('all');
  const [statusFilter, setStatusFilter] = useState<'all' | 'sent' | 'not_sent_any' | 'pending' | 'failed' | 'skipped'>('all');
  const [retryingIds, setRetryingIds] = useState<Set<number>>(() => new Set());
  const [retryFeedback, setRetryFeedback] = useState<{ invoiceNumber: string; ok: boolean; text: string } | null>(null);
  const [selectedMessageItem, setSelectedMessageItem] = useState<DeliveryReportItem | null>(null);
  const autoRetriedKeyRef = useRef<string>('');

  const handleRetry = async (e: React.MouseEvent, item: DeliveryReportItem) => {
    e.stopPropagation();
    if (retryingIds.has(item.id)) return;
    setRetryFeedback(null);
    setRetryingIds((prev) => new Set(prev).add(item.id));
    try {
      const res = await wabaApi.autoDispatchPosInvoice(item.id, { force: true });
      const data = res?.data || {};
      const dispatched = Number(data.dispatched_count ?? 0);
      setRetryFeedback({
        invoiceNumber: item.invoice_number,
        ok: dispatched > 0 && !data.skipped,
        text: data.skipped
          ? `Skipped (${String(data.skipped)})`
          : dispatched > 0
            ? `Retried (${dispatched} dispatch${dispatched === 1 ? '' : 'es'})`
            : 'No dispatch sent (check group mapping)',
      });
      await queryClient.invalidateQueries({ queryKey: ['waba-invoice-delivery-report'] });
    } catch (err: any) {
      const msg =
        err?.response?.data?.error ||
        err?.response?.data?.detail ||
        err?.message ||
        'Retry failed';
      setRetryFeedback({
        invoiceNumber: item.invoice_number,
        ok: false,
        text: String(msg),
      });
    } finally {
      setRetryingIds((prev) => {
        const next = new Set(prev);
        next.delete(item.id);
        return next;
      });
    }
  };

  const handleSummaryBadgeClick = (
    e: React.MouseEvent,
    target: 'sent' | 'not_sent_any' | 'pending' | 'failed' | 'skipped'
  ) => {
    e.stopPropagation();
    if (expanded && statusFilter === target) {
      setStatusFilter('all');
    } else {
      setStatusFilter(target);
      setExpanded(true);
    }
  };

  const effectiveFrom = dateFrom || pageDate || undefined;
  const effectiveTo = dateTo || pageDate || undefined;

  const { data, isLoading, isError } = useQuery({
    queryKey: ['waba-invoice-delivery-report', effectiveFrom, effectiveTo, storeId, search],
    queryFn: () =>
      wabaApi.invoiceDeliveryReport({
        date_from: effectiveFrom,
        date_to: effectiveTo,
        store: storeId ?? undefined,
        search: search?.trim() || undefined,
      }),
    enabled: Boolean(effectiveFrom || effectiveTo || search?.trim()),
    staleTime: 30_000,
  });

  const report: DeliveryReportResponse | undefined = data?.data;

  useEffect(() => {
    if (!report || !Array.isArray(report.results) || report.results.length === 0) return;
    const loadKey = `${effectiveFrom || ''}|${effectiveTo || ''}|${storeId ?? ''}|${search?.trim() || ''}`;
    if (autoRetriedKeyRef.current === loadKey) return;

    const retryable = report.results
      .filter(
        (item) =>
          (item.delivery_status === 'failed' || item.delivery_status === 'logged_offline') &&
          item.attempts < 5
      )
      .slice(0, 1);
    if (retryable.length === 0) return;

    autoRetriedKeyRef.current = loadKey;
    let cancelled = false;

    (async () => {
      let retriedCount = 0;
      for (const item of retryable) {
        if (cancelled) break;
        setRetryingIds((prev) => new Set(prev).add(item.id));
        try {
          const res = await wabaApi.autoDispatchPosInvoice(item.id, { auto_retry: true });
          const dispatched = Number(res?.data?.dispatched_count ?? 0);
          if (dispatched > 0 && !res?.data?.skipped) {
            retriedCount += 1;
          } else if (
            res?.data?.skipped &&
            ['already_sent', 'already_queued', 'auto_retry_cooldown', 'auto_retry_in_flight', 'auto_retry_global_cooldown', 'manual_retry_cooldown'].includes(
              String(res.data.skipped)
            )
          ) {
            continue;
          } else {
            break;
          }
        } catch {
          break;
        } finally {
          setRetryingIds((prev) => {
            const next = new Set(prev);
            next.delete(item.id);
            return next;
          });
        }
      }
      if (!cancelled && retriedCount > 0) {
        setRetryFeedback({
          invoiceNumber: 'Auto-retry',
          ok: true,
          text: `Retried ${retriedCount} failed WhatsApp dispatch${retriedCount === 1 ? '' : 'es'}.`,
        });
        await queryClient.invalidateQueries({ queryKey: ['waba-invoice-delivery-report'] });
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [report, effectiveFrom, effectiveTo, storeId, search, queryClient]);

  if (isError) return null;
  if (!isLoading && (!report || report.summary.total === 0)) return null;

  const summary = report?.summary;
  const byChannel = report?.by_channel;
  const notSentTotal = summary
    ? summary.not_sent + summary.failed + summary.skipped + summary.pending + summary.logged_offline + summary.dry_run
    : 0;

  const filteredItems = (report?.results || []).filter((item) => {
    if (channelFilter !== 'all' && item.channel !== channelFilter) return false;
    if (statusFilter === 'sent') return item.delivery_status === 'sent';
    if (statusFilter === 'not_sent_any') return item.delivery_status !== 'sent';
    if (statusFilter === 'pending') return item.delivery_status === 'pending';
    if (statusFilter === 'failed') return item.delivery_status === 'failed';
    if (statusFilter === 'skipped') return item.delivery_status === 'skipped';
    return true;
  });

  const dateLabel =
    effectiveFrom && effectiveTo && effectiveFrom === effectiveTo
      ? formatAppDate(effectiveFrom, { includeTime: false, empty: '' })
      : effectiveFrom || effectiveTo
        ? `${effectiveFrom ? formatAppDate(effectiveFrom, { includeTime: false, empty: '' }) : '...'} – ${effectiveTo ? formatAppDate(effectiveTo, { includeTime: false, empty: '' }) : '...'}`
        : '';

  return (
    <div className="rounded-xl border border-gray-200 bg-white shadow-sm overflow-hidden">
      <div
        role="button"
        tabIndex={0}
        onClick={() => setExpanded((v) => !v)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            setExpanded((v) => !v);
          }
        }}
        className="w-full px-4 py-3 flex flex-wrap items-center justify-between gap-3 hover:bg-gray-50 transition-colors text-left cursor-pointer"
      >
        <div className="flex flex-wrap items-center gap-2.5 min-w-0">
          <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-gray-900">
            <MessageSquare className="h-4 w-4 text-emerald-600 shrink-0" />
            WhatsApp Delivery Report
          </span>
          {dateLabel && (
            <span className="text-xs font-medium text-gray-500">({dateLabel})</span>
          )}
          {isLoading ? (
            <Loader2 className="h-4 w-4 animate-spin text-gray-400" />
          ) : summary ? (
            <div className="flex flex-wrap items-center gap-1.5 text-xs font-semibold">
              <button
                type="button"
                onClick={(e) => handleSummaryBadgeClick(e, 'sent')}
                aria-pressed={statusFilter === 'sent'}
                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border transition-all cursor-pointer ${
                  statusFilter === 'sent'
                    ? 'bg-emerald-600 text-white border-emerald-600 ring-2 ring-emerald-200'
                    : 'bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-100'
                }`}
              >
                <CheckCircle2 className="h-3 w-3" />
                Sent: {summary.sent}
              </button>
              <button
                type="button"
                onClick={(e) => handleSummaryBadgeClick(e, 'not_sent_any')}
                aria-pressed={statusFilter === 'not_sent_any'}
                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border transition-all cursor-pointer ${
                  statusFilter === 'not_sent_any'
                    ? 'bg-slate-700 text-white border-slate-700 ring-2 ring-slate-200'
                    : 'bg-slate-100 text-slate-700 border-slate-200 hover:bg-slate-200'
                }`}
              >
                Not Sent: {notSentTotal}
              </button>
              {summary.pending > 0 && (
                <button
                  type="button"
                  onClick={(e) => handleSummaryBadgeClick(e, 'pending')}
                  aria-pressed={statusFilter === 'pending'}
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border transition-all cursor-pointer ${
                    statusFilter === 'pending'
                      ? 'bg-blue-600 text-white border-blue-600 ring-2 ring-blue-200'
                      : 'bg-blue-50 text-blue-700 border-blue-200 hover:bg-blue-100'
                  }`}
                >
                  <Clock className="h-3 w-3" />
                  Queued: {summary.pending}
                </button>
              )}
              {summary.failed > 0 && (
                <button
                  type="button"
                  onClick={(e) => handleSummaryBadgeClick(e, 'failed')}
                  aria-pressed={statusFilter === 'failed'}
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border transition-all cursor-pointer ${
                    statusFilter === 'failed'
                      ? 'bg-red-600 text-white border-red-600 ring-2 ring-red-200'
                      : 'bg-red-50 text-red-700 border-red-200 hover:bg-red-100'
                  }`}
                >
                  Failed: {summary.failed}
                </button>
              )}
              {summary.skipped > 0 && (
                <button
                  type="button"
                  onClick={(e) => handleSummaryBadgeClick(e, 'skipped')}
                  aria-pressed={statusFilter === 'skipped'}
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border transition-all cursor-pointer ${
                    statusFilter === 'skipped'
                      ? 'bg-amber-600 text-white border-amber-600 ring-2 ring-amber-200'
                      : 'bg-amber-50 text-amber-800 border-amber-200 hover:bg-amber-100'
                  }`}
                >
                  Skipped: {summary.skipped}
                </button>
              )}
            </div>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {byChannel && (
            <div className="hidden sm:flex items-center gap-1.5 text-[11px] font-medium">
              {(['pos', 'repair', 'replacement'] as DeliveryChannel[]).map((ch) => {
                const b = byChannel[ch];
                if (!b || b.total === 0) return null;
                return (
                  <span
                    key={ch}
                    className={`px-2 py-0.5 rounded border ${CHANNEL_META[ch].className}`}
                  >
                    {CHANNEL_META[ch].label}: {b.sent}/{b.total}
                  </span>
                );
              })}
            </div>
          )}
          <span className="inline-flex items-center gap-1 text-xs font-semibold text-blue-700">
            {expanded ? 'Hide' : 'View Details'}
            {expanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </span>
        </div>
      </div>

      {expanded && summary && byChannel && (
        <div className="border-t border-gray-200 bg-gray-50/40 px-4 py-3 space-y-3">
          {/* Channel summary cards */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
            {(['pos', 'repair', 'replacement'] as DeliveryChannel[]).map((ch) => {
              const b = byChannel[ch];
              const meta = CHANNEL_META[ch];
              const chNotSent = b.not_sent + b.failed + b.skipped + b.pending + b.logged_offline + b.dry_run;
              const active = channelFilter === ch;
              return (
                <button
                  key={ch}
                  type="button"
                  onClick={() => setChannelFilter((prev) => (prev === ch ? 'all' : ch))}
                  className={`rounded-lg border px-3 py-2 text-left transition-all ${
                    active
                      ? 'bg-white border-blue-400 ring-1 ring-blue-300 shadow-sm'
                      : 'bg-white border-gray-200 hover:border-gray-300'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className={`px-1.5 py-0.5 rounded text-[11px] font-semibold border ${meta.className}`}>
                      {meta.label}
                    </span>
                    <span className="text-xs font-semibold text-gray-500">Total: {b.total}</span>
                  </div>
                  <div className="mt-1.5 flex items-center gap-3 text-xs">
                    <span className="font-semibold text-emerald-700">Sent: {b.sent}</span>
                    <span className="font-semibold text-slate-600">Not Sent: {chNotSent}</span>
                    {b.failed > 0 && <span className="font-semibold text-red-600">Failed: {b.failed}</span>}
                    {b.skipped > 0 && <span className="font-semibold text-amber-700">Skipped: {b.skipped}</span>}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Filter pills */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              {([
                ['all', `All (${report?.results.length ?? 0})`],
                ['pos', `POS (${byChannel.pos.total})`],
                ['repair', `Repair (${byChannel.repair.total})`],
                ['replacement', `Replacement (${byChannel.replacement.total})`],
              ] as const).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setChannelFilter(key)}
                  className={`px-2.5 py-1 rounded-full border font-medium transition-colors ${
                    channelFilter === key
                      ? 'bg-gray-900 text-white border-gray-900'
                      : 'bg-white text-gray-700 border-gray-200 hover:bg-gray-100'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              {([
                ['all', 'All Status'],
                ['sent', `Sent (${summary.sent})`],
                ['not_sent_any', `Not Sent (${notSentTotal})`],
                ...(summary.pending > 0 ? [['pending', `Queued (${summary.pending})`] as const] : []),
                ...(summary.failed > 0 ? [['failed', `Failed (${summary.failed})`] as const] : []),
                ...(summary.skipped > 0 ? [['skipped', `Skipped (${summary.skipped})`] as const] : []),
              ] as const).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setStatusFilter(key)}
                  className={`px-2.5 py-1 rounded-full border font-medium transition-colors ${
                    statusFilter === key
                      ? 'bg-emerald-700 text-white border-emerald-700'
                      : 'bg-white text-gray-700 border-gray-200 hover:bg-gray-100'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {/* Detail table */}
          {retryFeedback && (
            <div
              className={`rounded-lg border px-3 py-2 text-xs flex items-center justify-between gap-2 ${
                retryFeedback.ok
                  ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                  : 'bg-amber-50 border-amber-200 text-amber-800'
              }`}
            >
              <span>
                <span className="font-mono font-semibold">{retryFeedback.invoiceNumber}</span>: {retryFeedback.text}
              </span>
              <button
                type="button"
                onClick={() => setRetryFeedback(null)}
                className="text-[11px] font-semibold underline shrink-0"
              >
                Dismiss
              </button>
            </div>
          )}
          <div className="max-h-96 overflow-auto rounded-lg border border-gray-200 bg-white">
            {filteredItems.length === 0 ? (
              <div className="px-4 py-6 text-center text-xs text-gray-500">
                No invoices match the selected delivery filter.
              </div>
            ) : (
              <table className="w-full text-xs">
                <thead className="bg-gray-50 text-gray-600 sticky top-0 border-b border-gray-200">
                  <tr>
                    <th className="text-left font-semibold px-3 py-2">Invoice #</th>
                    <th className="text-left font-semibold px-3 py-2">Channel</th>
                    <th className="text-left font-semibold px-3 py-2">Customer</th>
                    <th className="text-left font-semibold px-3 py-2">Type</th>
                    <th className="text-right font-semibold px-3 py-2">Amount</th>
                    <th className="text-left font-semibold px-3 py-2">WA Status</th>
                    <th className="text-left font-semibold px-3 py-2">Group / Details</th>
                    <th className="text-left font-semibold px-3 py-2">Messages</th>
                    <th className="text-right font-semibold px-3 py-2">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {filteredItems.map((item) => {
                    const ch = CHANNEL_META[item.channel];
                    const sb = getStatusBadge(item.delivery_status);
                    const StatusIcon = sb.Icon;
                    const amt = parseFloat(item.total || '0');
                    return (
                      <tr
                        key={item.id}
                        onClick={() => navigate(`/invoices/${item.id}`)}
                        className="hover:bg-blue-50/40 cursor-pointer transition-colors"
                      >
                        <td className="px-3 py-2 font-mono font-semibold text-gray-900 whitespace-nowrap">
                          {item.invoice_number}
                        </td>
                        <td className="px-3 py-2 whitespace-nowrap">
                          <span className={`px-1.5 py-0.5 rounded text-[11px] font-semibold border ${ch.className}`}>
                            {ch.label}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-gray-800 max-w-[180px] truncate" title={item.customer_name}>
                          {item.customer_name}
                        </td>
                        <td className="px-3 py-2 text-gray-600 uppercase text-[11px] whitespace-nowrap">
                          {item.invoice_type || item.status}
                        </td>
                        <td className="px-3 py-2 text-right font-medium text-gray-900 whitespace-nowrap">
                          ₹{formatNumber(Number.isFinite(amt) ? amt : 0)}
                        </td>
                        <td className="px-3 py-2 whitespace-nowrap">
                          <span
                            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold border ${sb.className}`}
                            title={item.reason || undefined}
                          >
                            <StatusIcon className="h-3 w-3 shrink-0" />
                            {sb.label}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-gray-600 max-w-[260px] truncate">
                          {item.delivery_status === 'sent' ? (
                            <span title={`${item.group_name || item.recipient || ''}${item.sent_at ? ` @ ${formatAppDate(item.sent_at, { includeTime: true, empty: '' })}` : ''}`}>
                              {item.group_name || item.recipient || 'WhatsApp'}
                              {item.sent_at ? ` · ${formatAppDate(item.sent_at, { includeTime: true, empty: '' })}` : ''}
                            </span>
                          ) : item.reason ? (
                            <span className="text-amber-800" title={item.reason}>{item.reason}</span>
                          ) : (
                            <span className="text-gray-400">—</span>
                          )}
                        </td>
                        <td className="px-3 py-2 whitespace-nowrap">
                          {(item.steps && item.steps.length > 0) || item.message_text ? (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setSelectedMessageItem(item);
                              }}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-gray-200 bg-gray-50 hover:bg-blue-50 hover:border-blue-300 text-gray-700 text-[11px] font-medium"
                              title={item.message_text || 'View step messages'}
                            >
                              <MessageSquare className="h-3 w-3 text-blue-600" />
                              View ({item.steps?.length || 1})
                            </button>
                          ) : (
                            <span className="text-gray-400">—</span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right whitespace-nowrap">
                          {item.delivery_status !== 'sent' ? (
                            <button
                              type="button"
                              disabled={retryingIds.has(item.id)}
                              onClick={(e) => handleRetry(e, item)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-blue-200 bg-white text-blue-700 hover:bg-blue-50 disabled:opacity-50 disabled:cursor-not-allowed text-[11px] font-semibold transition-colors"
                            >
                              <RotateCw className={`h-3 w-3 ${retryingIds.has(item.id) ? 'animate-spin' : ''}`} />
                              {retryingIds.has(item.id) ? 'Sending...' : 'Retry'}
                            </button>
                          ) : (
                            <span className="text-gray-300">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {selectedMessageItem && (
        <div
          className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4"
          onClick={() => setSelectedMessageItem(null)}
        >
          <div
            className="bg-white rounded-xl shadow-xl border border-gray-200 max-w-xl w-full max-h-[80vh] flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-4 py-3 border-b border-gray-200 flex items-center justify-between bg-gray-50">
              <div>
                <div className="text-sm font-bold text-gray-900">
                  WhatsApp Messages — {selectedMessageItem.invoice_number}
                </div>
                <div className="text-xs text-gray-500">{selectedMessageItem.customer_name}</div>
              </div>
              <button
                type="button"
                onClick={() => setSelectedMessageItem(null)}
                className="text-xs font-semibold text-gray-500 hover:text-gray-900 px-2 py-1 rounded border border-gray-200 bg-white"
              >
                Close
              </button>
            </div>
            <div className="p-4 overflow-y-auto space-y-3">
              {(selectedMessageItem.steps && selectedMessageItem.steps.length > 0
                ? selectedMessageItem.steps
                : [
                    {
                      event_type: selectedMessageItem.event_type,
                      step_label: 'WhatsApp Dispatch',
                      status: selectedMessageItem.delivery_status,
                      recipient: selectedMessageItem.recipient,
                      group_name: selectedMessageItem.group_name,
                      message_text: selectedMessageItem.message_text || '',
                      reason: selectedMessageItem.reason,
                      sent_at: selectedMessageItem.sent_at,
                    },
                  ]
              ).map((st, idx) => {
                const sb = getStatusBadge(st.status);
                const StIcon = sb.Icon;
                return (
                  <div key={idx} className="rounded-lg border border-gray-200 p-3 bg-gray-50/50 space-y-1.5">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="text-xs font-bold text-gray-900">{st.step_label}</span>
                      <div className="flex items-center gap-2">
                        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold border ${sb.className}`}>
                          <StIcon className="h-3 w-3" />
                          {sb.label}
                        </span>
                        {st.sent_at && (
                          <span className="text-[11px] text-gray-500">
                            {formatAppDate(st.sent_at, { includeTime: true, empty: '' })}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="text-[11px] text-gray-600">
                      To: <span className="font-mono">{st.group_name || st.recipient || '—'}</span>
                      {st.reason ? <span className="ml-2 text-amber-700">({st.reason})</span> : null}
                    </div>
                    <pre className="whitespace-pre-wrap font-sans text-xs text-gray-800 bg-white border border-gray-200 rounded p-2.5">
                      {st.message_text || '(Image / no text caption)'}
                    </pre>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
