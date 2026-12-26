import { useCallback, useEffect, useState } from 'react';
import { BarChart3, Download, Eye, FileSpreadsheet, FileText, RotateCcw, Search } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import {
  AlertBanner,
  Button,
  DataTable,
  Input,
  ModuleIconBadge,
  ReceiptModal,
  Select,
  maskAccountNumber,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useToast } from '@/context/ToastContext';
import { useDebounce } from '@/hooks/useDebounce';
import { BankingLayout } from '@/layouts/BankingLayout';
import { ApiRequestError } from '@/services/apiClient';
import { transactionService } from '@/services/transactionService';
import type { LedgerTransaction, TransactionType } from '@/types';
import { formatInrFromPaise } from '@/utils/currency';
import { formatIsoDateDisplay, formatTimestampDisplay } from '@/utils/dates';

const TX_TYPE_LABELS: Record<TransactionType, string> = {
  deposit: 'Cash Deposit',
  withdrawal: 'Cash Withdrawal',
  atm_deposit: 'ATM Deposit',
  atm_withdrawal: 'ATM Withdrawal',
  transfer_sent: 'Transfer Sent',
  transfer_received: 'Transfer Received',
  adjustment: 'Account Adjustment',
  reversal: 'Transaction Reversal',
};

/** Supporting Module: Searchable, Filterable SQLite Transaction History & PDF Receipts. */
export function TransactionHistoryPage() {
  const navigate = useNavigate();
  const { account, profile } = useAuth();
  const { pushToast } = useToast();

  const [txType, setTxType] = useState<'all' | TransactionType>('all');
  const [search, setSearch] = useState('');
  const debouncedSearch = useDebounce(search, 300);
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sortBy, setSortBy] = useState<'created_at' | 'value_date' | 'amount' | 'tx_type'>(
    'created_at'
  );
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [page, setPage] = useState(1);

  const [items, setItems] = useState<LedgerTransaction[]>([]);
  const [totalPages, setTotalPages] = useState(1);
  const [totalItems, setTotalItems] = useState(0);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [receiptTx, setReceiptTx] = useState<LedgerTransaction | null>(null);
  const [exportingFormat, setExportingFormat] = useState<'pdf' | 'csv' | null>(null);

  const loadTransactions = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await transactionService.listTransactions({
        txType,
        search: debouncedSearch,
        dateFrom: dateFrom || undefined,
        dateTo: dateTo || undefined,
        sortBy,
        sortDir,
        page,
        pageSize: 15,
      });
      setItems(res.items);
      setTotalPages(Math.max(1, res.totalPages));
      setTotalItems(res.total);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiRequestError ? err.message : 'Unable to fetch transaction ledger.'
      );
    } finally {
      setLoading(false);
    }
  }, [txType, debouncedSearch, dateFrom, dateTo, sortBy, sortDir, page]);

  useEffect(() => {
    void loadTransactions();
  }, [loadTransactions]);

  const handleResetFilters = () => {
    setTxType('all');
    setSearch('');
    setDateFrom('');
    setDateTo('');
    setSortBy('created_at');
    setSortDir('desc');
    setPage(1);
  };

  const handleDownloadPdf = async (tx: LedgerTransaction) => {
    try {
      await transactionService.downloadReceiptPdf(tx.transactionUid);
      pushToast('success', `Downloaded receipt PDF for ${tx.transactionUid}.`);
    } catch (err) {
      pushToast(
        'error',
        err instanceof ApiRequestError ? err.message : 'Could not download PDF receipt.'
      );
    }
  };

  const handleDownloadStatement = async (format: 'pdf' | 'csv') => {
    setErrorMsg(null);
    if (dateFrom && dateTo && dateFrom > dateTo) {
      const msg = 'Start date (From) must not be after end date (To).';
      setErrorMsg(msg);
      pushToast('error', msg);
      return;
    }

    setExportingFormat(format);
    try {
      await transactionService.downloadStatement(format, {
        txType,
        dateFrom: dateFrom || undefined,
        dateTo: dateTo || undefined,
      });
      pushToast(
        'success',
        format === 'pdf'
          ? 'Downloaded account statement PDF.'
          : 'Exported account statement CSV.'
      );
    } catch (err) {
      const msg =
        err instanceof ApiRequestError
          ? err.message
          : `Could not export account statement ${format.toUpperCase()}.`;
      setErrorMsg(msg);
      pushToast('error', msg);
    } finally {
      setExportingFormat(null);
    }
  };

  const columns = [
    {
      key: 'uid',
      header: 'Reference & Type',
      render: (row: LedgerTransaction) => (
        <div>
          <p className="font-mono text-xs font-bold text-mockstra-ink">{row.transactionUid}</p>
          <p className="text-[11px] font-semibold text-mockstra-muted">
            {TX_TYPE_LABELS[row.txType]}
          </p>
        </div>
      ),
    },
    {
      key: 'description',
      header: 'Details',
      render: (row: LedgerTransaction) => {
        const cleanDesc = row.description?.trim() ?? '';
        const maskedCpAccount = maskAccountNumber(row.counterpartyAccountNumber);
        return (
          <div className="space-y-0.5">
            {cleanDesc ? (
              <p className="break-words text-xs font-semibold text-mockstra-ink">{cleanDesc}</p>
            ) : !row.counterpartyName ? (
              <p className="text-xs font-medium text-mockstra-muted">—</p>
            ) : null}
            {row.counterpartyName && (
              <p className="text-[11px] text-mockstra-muted">
                Counterparty: {row.counterpartyName}
                {maskedCpAccount ? ` (${maskedCpAccount})` : ''}
              </p>
            )}
          </div>
        );
      },
    },
    {
      key: 'date',
      header: 'Value Date',
      render: (row: LedgerTransaction) => (
        <div>
          <p className="text-xs font-semibold text-mockstra-ink">
            {formatIsoDateDisplay(row.valueDate)}
          </p>
          <p className="text-[11px] text-mockstra-muted">
            {formatTimestampDisplay(row.createdAt)}
          </p>
        </div>
      ),
    },
    {
      key: 'amount',
      header: 'Amount',
      align: 'right' as const,
      render: (row: LedgerTransaction) => (
        <span
          className={`font-mono text-xs font-extrabold ${
            row.direction === 'credit' ? 'text-mockstra-success' : 'text-mockstra-danger'
          }`}
        >
          {row.direction === 'credit' ? '+' : '-'}
          {formatInrFromPaise(row.amountPaise)}
        </span>
      ),
    },
    {
      key: 'balanceAfter',
      header: 'Balance After',
      align: 'right' as const,
      render: (row: LedgerTransaction) => (
        <span className="font-mono text-xs font-bold text-mockstra-ink">
          {formatInrFromPaise(row.balanceAfterPaise)}
        </span>
      ),
    },
    {
      key: 'actions',
      header: 'Receipt',
      align: 'right' as const,
      render: (row: LedgerTransaction) => (
        <div className="inline-flex items-center gap-1.5">
          <Button
            variant="secondary"
            size="sm"
            leftIcon={<Eye size={13} />}
            onClick={() => setReceiptTx(row)}
          >
            View
          </Button>
          <Button
            variant="outlined"
            size="sm"
            aria-label={`Download PDF receipt for ${row.transactionUid}`}
            leftIcon={<Download size={13} />}
            onClick={() => void handleDownloadPdf(row)}
          >
            PDF
          </Button>
        </div>
      ),
    },
  ];

  return (
    <BankingLayout>
      <div className="space-y-6">
        <div className="flex justify-center">
          <ModuleIconBadge module="analytics" label="Transaction History" />
        </div>

        <section className="mockstra-surface-card space-y-5 p-5 sm:p-7">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-mockstra-border/70 pb-4">
            <div>
              <h2 className="text-xl font-extrabold text-mockstra-ink">
                Transaction History &amp; Receipts
              </h2>
              <p className="text-xs font-medium text-mockstra-muted">
                Immutable SQLite ledger records ({totalItems} total)
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="gradient"
                size="sm"
                loading={exportingFormat === 'pdf'}
                disabled={exportingFormat !== null}
                leftIcon={<FileText size={14} />}
                onClick={() => void handleDownloadStatement('pdf')}
              >
                Download Statement PDF
              </Button>
              <Button
                variant="outlined"
                size="sm"
                loading={exportingFormat === 'csv'}
                disabled={exportingFormat !== null}
                leftIcon={<FileSpreadsheet size={14} />}
                onClick={() => void handleDownloadStatement('csv')}
              >
                Export Statement CSV
              </Button>
              <Button
                variant="secondary"
                size="sm"
                leftIcon={<BarChart3 size={14} />}
                onClick={() => navigate('/analytics')}
              >
                Analytics Charts
              </Button>
            </div>
          </div>

          {/* Search & Filters */}
          <div className="grid gap-3 md:grid-cols-6">
            <div className="md:col-span-2">
              <Input
                label="Search"
                placeholder="Reference ID, name, or description..."
                leftIcon={<Search size={15} />}
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
              />
            </div>

            <Select
              label="Type"
              value={txType}
              options={[
                { value: 'all', label: 'All Types' },
                { value: 'deposit', label: 'Cash Deposit' },
                { value: 'withdrawal', label: 'Cash Withdrawal' },
                { value: 'atm_deposit', label: 'ATM Deposit' },
                { value: 'atm_withdrawal', label: 'ATM Withdrawal' },
                { value: 'transfer_sent', label: 'Transfer Sent' },
                { value: 'transfer_received', label: 'Transfer Received' },
              ]}
              onChange={(e) => {
                setTxType(e.target.value as 'all' | TransactionType);
                setPage(1);
              }}
            />

            <Input
              label="From"
              type="date"
              value={dateFrom}
              onChange={(e) => {
                setDateFrom(e.target.value);
                setPage(1);
              }}
            />

            <Input
              label="To"
              type="date"
              value={dateTo}
              onChange={(e) => {
                setDateTo(e.target.value);
                setPage(1);
              }}
            />

            <Select
              label="Sort"
              value={`${sortBy}:${sortDir}`}
              options={[
                { value: 'created_at:desc', label: 'Newest First' },
                { value: 'created_at:asc', label: 'Oldest First' },
                { value: 'amount:desc', label: 'Highest Amount' },
                { value: 'amount:asc', label: 'Lowest Amount' },
              ]}
              onChange={(e) => {
                const [by, dir] = e.target.value.split(':') as [
                  'created_at' | 'value_date' | 'amount' | 'tx_type',
                  'asc' | 'desc',
                ];
                setSortBy(by);
                setSortDir(dir);
                setPage(1);
              }}
            />
          </div>

          <div className="flex justify-end">
            <Button
              variant="outlined"
              size="sm"
              leftIcon={<RotateCcw size={13} />}
              onClick={handleResetFilters}
            >
              Reset Filters
            </Button>
          </div>

          {errorMsg && <AlertBanner tone="error" title="History Error" message={errorMsg} />}

          <DataTable<LedgerTransaction>
            columns={columns}
            rows={items}
            loading={loading}
            rowKey={(r) => r.transactionUid}
            emptyTitle="No ledger transactions match the selected filters."
          />

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-mockstra-border/70 pt-3">
            <span className="text-xs font-semibold text-mockstra-muted">
              Page {page} of {totalPages}
            </span>
            <div className="flex items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                Previous
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              >
                Next
              </Button>
            </div>
          </div>
        </section>
      </div>

      <ReceiptModal
        open={Boolean(receiptTx)}
        onClose={() => setReceiptTx(null)}
        transaction={receiptTx}
        accountHolderName={profile?.fullName}
        accountNumberMasked={maskAccountNumber(account?.accountNumber) ?? undefined}
        onDownloadPdf={
          receiptTx ? () => void handleDownloadPdf(receiptTx) : undefined
        }
      />
    </BankingLayout>
  );
}
