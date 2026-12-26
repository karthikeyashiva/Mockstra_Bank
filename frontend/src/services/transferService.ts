import type {
  LedgerTransaction,
  MoneyTransferRequest,
  PaginatedResult,
  VerifiedRecipient,
  VerifyRecipientRequest,
} from '@/types';
import { apiDownloadBlob, apiRequest } from './apiClient';

export interface TransferHistoryParams {
  page?: number;
  pageSize?: number;
  dateFrom?: string;
  dateTo?: string;
}

export const transferService = {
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

  async listTransferHistory(
    params: TransferHistoryParams = {}
  ): Promise<PaginatedResult<LedgerTransaction>> {
    const qs = new URLSearchParams();
    if (params.page) qs.set('page', String(params.page));
    if (params.pageSize) qs.set('pageSize', String(params.pageSize));
    if (params.dateFrom) qs.set('dateFrom', params.dateFrom);
    if (params.dateTo) qs.set('dateTo', params.dateTo);
    const query = qs.toString();
    const { data } = await apiRequest<PaginatedResult<LedgerTransaction>>(
      `/api/transfer/history${query ? `?${query}` : ''}`
    );
    return data;
  },

  async downloadReceiptPdf(transactionUid: string): Promise<void> {
    await apiDownloadBlob(
      `/api/transactions/${transactionUid}/receipt`,
      `Mockstra_Receipt_${transactionUid}.pdf`
    );
  },
};
