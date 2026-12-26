import type {
  CashDepositRequest,
  CashWithdrawalRequest,
  LedgerTransaction,
  MoneyTransferRequest,
  PaginatedResult,
  TransactionType,
  VerifiedRecipient,
  VerifyRecipientRequest,
} from '@/types';
import { apiDownloadBlob, apiRequest } from './apiClient';

export interface TransactionQueryParams {
  txType?: TransactionType | 'all';
  search?: string;
  dateFrom?: string;
  dateTo?: string;
  sortBy?: 'created_at' | 'value_date' | 'amount' | 'tx_type';
  sortDir?: 'asc' | 'desc';
  page?: number;
  pageSize?: number;
}

export type StatementFormat = 'pdf' | 'csv';

export interface StatementExportParams {
  txType?: TransactionType | 'all';
  dateFrom?: string;
  dateTo?: string;
}

export const transactionService = {
  async deposit(payload: CashDepositRequest, idempotencyKey: string): Promise<LedgerTransaction> {
    const { data } = await apiRequest<LedgerTransaction>('/api/deposit', {
      method: 'POST',
      body: {
        ...payload,
        description: payload.description !== undefined ? payload.description.trim() : '',
      },
      idempotencyKey,
    });
    return data;
  },

  async withdraw(
    payload: CashWithdrawalRequest,
    idempotencyKey: string
  ): Promise<LedgerTransaction> {
    const { data } = await apiRequest<LedgerTransaction>('/api/withdraw', {
      method: 'POST',
      body: {
        ...payload,
        description: payload.description !== undefined ? payload.description.trim() : '',
      },
      idempotencyKey,
    });
    return data;
  },

  async verifyRecipient(payload: VerifyRecipientRequest): Promise<VerifiedRecipient> {
    const { data } = await apiRequest<VerifiedRecipient>('/api/transfer/verify-recipient', {
      method: 'POST',
      body: payload,
    });
    return data;
  },

  async transfer(
    payload: MoneyTransferRequest,
    idempotencyKey: string
  ): Promise<LedgerTransaction> {
    const { data } = await apiRequest<LedgerTransaction>('/api/transfer', {
      method: 'POST',
      body: payload,
      idempotencyKey,
    });
    return data;
  },

  async listTransactions(
    params: TransactionQueryParams = {}
  ): Promise<PaginatedResult<LedgerTransaction>> {
    const qs = new URLSearchParams();
    if (params.txType && params.txType !== 'all') qs.set('txType', params.txType);
    if (params.search?.trim()) qs.set('search', params.search.trim());
    if (params.dateFrom) qs.set('dateFrom', params.dateFrom);
    if (params.dateTo) qs.set('dateTo', params.dateTo);
    if (params.sortBy) qs.set('sortBy', params.sortBy);
    if (params.sortDir) qs.set('sortDir', params.sortDir);
    if (params.page) qs.set('page', String(params.page));
    if (params.pageSize) qs.set('pageSize', String(params.pageSize));
    const query = qs.toString();
    const { data } = await apiRequest<PaginatedResult<LedgerTransaction>>(
      `/api/transactions${query ? `?${query}` : ''}`
    );
    return data;
  },

  async getTransactionDetail(transactionUid: string): Promise<LedgerTransaction> {
    const { data } = await apiRequest<LedgerTransaction>(`/api/transactions/${transactionUid}`);
    return data;
  },

  async downloadReceiptPdf(transactionUid: string): Promise<void> {
    await apiDownloadBlob(
      `/api/transactions/${transactionUid}/receipt`,
      `Mockstra_Receipt_${transactionUid}.pdf`
    );
  },

  async downloadStatement(
    format: StatementFormat,
    params: StatementExportParams = {}
  ): Promise<void> {
    const qs = new URLSearchParams();
    qs.set('format', format);
    if (params.txType && params.txType !== 'all') qs.set('txType', params.txType);
    if (params.dateFrom) qs.set('dateFrom', params.dateFrom);
    if (params.dateTo) qs.set('dateTo', params.dateTo);
    const ext = format === 'csv' ? 'csv' : 'pdf';
    await apiDownloadBlob(
      `/api/transactions/statement?${qs.toString()}`,
      `Mockstra_Statement.${ext}`
    );
  },
};
