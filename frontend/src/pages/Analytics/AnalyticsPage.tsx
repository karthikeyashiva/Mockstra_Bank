import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  BarChart3,
  CalendarRange,
  History,
  TrendingDown,
  TrendingUp,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  AlertBanner,
  Button,
  EmptyState,
  Input,
  ModuleIconBadge,
  Skeleton,
} from '@/components';
import { BankingLayout } from '@/layouts/BankingLayout';
import { analyticsService } from '@/services/analyticsService';
import { ApiRequestError } from '@/services/apiClient';
import type { AnalyticsPeriod, AnalyticsReport } from '@/types';
import { formatInrFromPaise } from '@/utils/currency';
import { formatIsoDateDisplay, getTodayIsoDate } from '@/utils/dates';

const PERIOD_TABS: Array<{ id: AnalyticsPeriod; label: string }> = [
  { id: 'daily', label: 'Daily' },
  { id: 'monthly', label: 'Monthly' },
  { id: 'yearly', label: 'Yearly' },
  { id: 'custom', label: 'Custom Range' },
];

function getThirtyDaysAgoIso(): string {
  const dt = new Date();
  dt.setDate(dt.getDate() - 29);
  return dt.toISOString().slice(0, 10);
}

/** Supporting Module: SQLite-backed Transaction Analytics with Daily, Monthly, Yearly & Custom Views. */
export function AnalyticsPage() {
  const navigate = useNavigate();

  const [period, setPeriod] = useState<AnalyticsPeriod>('daily');
  const [customFrom, setCustomFrom] = useState<string>(getThirtyDaysAgoIso);
  const [customTo, setCustomTo] = useState<string>(getTodayIsoDate);
  const [report, setReport] = useState<AnalyticsReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const fetchAnalytics = useCallback(
    async (targetPeriod: AnalyticsPeriod, from?: string, to?: string) => {
      setLoading(true);
      setErrorMsg(null);
      try {
        const data = await analyticsService.getAnalytics(
          targetPeriod,
          targetPeriod === 'custom' ? from : undefined,
          targetPeriod === 'custom' ? to : undefined
        );
        setReport(data);
      } catch (err) {
        setErrorMsg(
          err instanceof ApiRequestError
            ? err.message
            : 'Unable to compute transaction analytics.'
        );
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    void fetchAnalytics(period, customFrom, customTo);
    // Custom range updates when user clicks Apply Range so incomplete typing doesn't spam API.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [period]);

  const chartData = useMemo(
    () =>
      (report?.series ?? []).map((item) => ({
        bucket: item.bucketLabel,
        Credits: Number((item.creditPaise / 100).toFixed(2)),
        Debits: Number((item.debitPaise / 100).toFixed(2)),
        NetFlow: Number((item.netFlowPaise / 100).toFixed(2)),
      })),
    [report]
  );

  return (
    <BankingLayout>
      <div className="space-y-6">
        <div className="flex justify-center">
          <ModuleIconBadge module="analytics" label="Transaction Analytics" />
        </div>

        <section className="mockstra-surface-card space-y-5 p-5 sm:p-7">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-mockstra-border/70 pb-4">
            <div>
              <h2 className="text-xl font-extrabold text-mockstra-ink">
                Transaction Analytics
              </h2>
              <p className="text-xs font-medium text-mockstra-muted">
                {report
                  ? `Showing SQLite ledger data from ${formatIsoDateDisplay(report.startDate)} to ${formatIsoDateDisplay(report.endDate)}`
                  : 'Real-time credits, debits, net cash flow, and category share'}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div
                role="tablist"
                aria-label="Analytics period selector"
                className="inline-flex flex-wrap rounded-full border border-mockstra-border bg-mockstra-bg-alt p-1"
              >
                {PERIOD_TABS.map((tab) => (
                  <button
                    key={tab.id}
                    role="tab"
                    type="button"
                    aria-selected={period === tab.id}
                    onClick={() => setPeriod(tab.id)}
                    className={`rounded-full px-3.5 py-1.5 text-xs font-bold transition ${
                      period === tab.id
                        ? 'bg-mockstra-gradient text-mockstra-ink shadow-soft'
                        : 'text-mockstra-muted hover:text-mockstra-ink'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              <Button
                variant="secondary"
                size="sm"
                leftIcon={<History size={14} />}
                onClick={() => navigate('/transactions')}
              >
                Full History
              </Button>
            </div>
          </div>

          {period === 'custom' && (
            <div className="flex flex-wrap items-end gap-3 rounded-2xl border border-mockstra-border/80 bg-mockstra-bg-alt/50 p-4">
              <Input
                label="From Date"
                type="date"
                value={customFrom}
                onChange={(e) => setCustomFrom(e.target.value)}
                className="w-44"
              />
              <Input
                label="To Date"
                type="date"
                value={customTo}
                onChange={(e) => setCustomTo(e.target.value)}
                className="w-44"
              />
              <Button
                variant="gradient"
                size="md"
                leftIcon={<CalendarRange size={15} />}
                onClick={() => void fetchAnalytics('custom', customFrom, customTo)}
              >
                Apply Date Range
              </Button>
            </div>
          )}

          {errorMsg && <AlertBanner tone="error" title="Analytics Error" message={errorMsg} />}

          {loading ? (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Skeleton className="h-24 w-full rounded-2xl" />
              <Skeleton className="h-24 w-full rounded-2xl" />
              <Skeleton className="h-24 w-full rounded-2xl" />
              <Skeleton className="h-24 w-full rounded-2xl" />
            </div>
          ) : report ? (
            <>
              {/* Analytics KPI Row */}
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
                <AnalyticsKpiCard
                  label="Opening Balance"
                  value={formatInrFromPaise(report.startingBalancePaise)}
                />
                <AnalyticsKpiCard
                  label="Total Credits"
                  value={formatInrFromPaise(report.totalCreditPaise)}
                  icon={<TrendingUp size={15} className="text-mockstra-success" />}
                />
                <AnalyticsKpiCard
                  label="Total Debits"
                  value={formatInrFromPaise(report.totalDebitPaise)}
                  icon={<TrendingDown size={15} className="text-mockstra-danger" />}
                />
                <AnalyticsKpiCard
                  label="Net Cash Flow"
                  value={formatInrFromPaise(report.netCashFlowPaise)}
                />
                <AnalyticsKpiCard
                  label="Closing Balance"
                  value={`${formatInrFromPaise(report.closingBalancePaise)} (${report.totalTransactionCount} tx)`}
                />
              </div>

              {/* Charts */}
              {chartData.length === 0 ? (
                <EmptyState
                  icon={<BarChart3 size={26} />}
                  title="No Transactions in Selected Window"
                  description="Complete a Cash Deposit, ATM transaction, or Money Transfer to view interactive inflows and outflows here."
                  action={
                    <Button variant="gradient" size="sm" onClick={() => navigate('/deposit')}>
                      Make a Cash Deposit
                    </Button>
                  }
                />
              ) : (
                <div className="grid gap-6 lg:grid-cols-2">
                  <div className="rounded-2xl border border-mockstra-border/80 bg-white p-4">
                    <h3 className="mb-3 text-sm font-extrabold text-mockstra-ink">
                      Credits vs Debits (INR)
                    </h3>
                    <div className="h-64 w-full">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={chartData}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                          <XAxis dataKey="bucket" tick={{ fontSize: 11, fill: '#172033' }} />
                          <YAxis tick={{ fontSize: 11, fill: '#172033' }} />
                          <Tooltip
                            formatter={(val: unknown) =>
                              formatInrFromPaise(Math.round(Number(val || 0) * 100))
                            }
                          />
                          <Legend />
                          <Bar dataKey="Credits" fill="#76DED0" radius={[6, 6, 0, 0]} />
                          <Bar dataKey="Debits" fill="#C78BEF" radius={[6, 6, 0, 0]} />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  </div>

                  <div className="rounded-2xl border border-mockstra-border/80 bg-white p-4">
                    <h3 className="mb-3 text-sm font-extrabold text-mockstra-ink">
                      Net Cash Flow Trend (INR)
                    </h3>
                    <div className="h-64 w-full">
                      <ResponsiveContainer width="100%" height="100%">
                        <LineChart data={chartData}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                          <XAxis dataKey="bucket" tick={{ fontSize: 11, fill: '#172033' }} />
                          <YAxis tick={{ fontSize: 11, fill: '#172033' }} />
                          <Tooltip
                            formatter={(val: unknown) =>
                              formatInrFromPaise(Math.round(Number(val || 0) * 100))
                            }
                          />
                          <Legend />
                          <Line
                            type="monotone"
                            dataKey="NetFlow"
                            name="Net Cash Flow"
                            stroke="#172033"
                            strokeWidth={2.5}
                            dot={{ r: 4, fill: '#C78BEF' }}
                          />
                        </LineChart>
                      </ResponsiveContainer>
                    </div>
                  </div>
                </div>
              )}

              {/* Category Breakdown */}
              <div className="space-y-3">
                <h3 className="text-sm font-extrabold text-mockstra-ink">
                  Category Breakdown
                </h3>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {report.categories.map((cat) => (
                    <div
                      key={cat.category}
                      className="flex items-center justify-between rounded-xl border border-mockstra-border bg-mockstra-bg-alt/50 px-4 py-3"
                    >
                      <div>
                        <p className="text-xs font-bold text-mockstra-ink">{cat.label}</p>
                        <p className="text-[11px] font-medium text-mockstra-muted">
                          {cat.count} {cat.count === 1 ? 'transaction' : 'transactions'} •{' '}
                          {cat.direction === 'credit' ? 'Credit' : 'Debit'}
                        </p>
                      </div>
                      <span className="font-mono text-sm font-extrabold text-mockstra-ink">
                        {formatInrFromPaise(cat.totalPaise)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </>
          ) : null}
        </section>
      </div>
    </BankingLayout>
  );
}

function AnalyticsKpiCard({
  label,
  value,
  icon,
}: {
  label: string;
  value: string;
  icon?: React.ReactNode;
}) {
  return (
    <div className="rounded-2xl border border-mockstra-border/80 bg-mockstra-bg-alt/50 p-4">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-bold uppercase tracking-wide text-mockstra-muted">
          {label}
        </span>
        {icon}
      </div>
      <p className="mt-1.5 text-base font-extrabold text-mockstra-ink">{value}</p>
    </div>
  );
}
