import type {
  AccountStatus,
  AtmTransactionRequest,
  AtmTransactionResponse,
  AtmVerifyPinRequest,
  AtmVerifyPinResponse,
  BankCard,
  LedgerTransaction,
} from '@/types';
import { apiRequest } from './apiClient';

export interface AtmEligibleCard extends BankCard {
  cashAdvanceEnabled: boolean;
}

export interface AtmCardsResponse {
  eligibleCards: AtmEligibleCard[];
  activeCardsCount: number;
  deactivatedCardsCount: number;
  accountStatus: AccountStatus;
}

export const atmService = {
  async getEligibleCards(): Promise<AtmCardsResponse> {
    const { data } = await apiRequest<AtmCardsResponse>('/api/atm/cards');
    return data;
  },

  async verifyPin(payload: AtmVerifyPinRequest): Promise<AtmVerifyPinResponse> {
    const { data } = await apiRequest<AtmVerifyPinResponse>('/api/atm/verify-pin', {
      method: 'POST',
      body: payload,
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async executeTransaction(
    payload: AtmTransactionRequest,
    idempotencyKey: string
  ): Promise<AtmTransactionResponse> {
    const { data } = await apiRequest<AtmTransactionResponse>('/api/atm/transaction', {
      method: 'POST',
      body: payload,
      idempotencyKey,
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async getBalance(cardId: number, atmSessionToken: string) {
    const { data } = await apiRequest<{
      balancePaise: number;
      balanceFormatted: string;
      accountNumber: string;
      maskedCardNumber: string;
    }>(`/api/atm/balance?cardId=${cardId}`, {
      headers: { 'X-ATM-Session-Token': atmSessionToken },
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async getMiniStatement(cardId: number, atmSessionToken: string, limit = 10) {
    const { data } = await apiRequest<{ items: LedgerTransaction[] }>(
      `/api/atm/mini-statement?cardId=${cardId}&limit=${limit}`,
      {
        headers: { 'X-ATM-Session-Token': atmSessionToken },
        skipUnauthorizedRedirect: true,
      }
    );
    return data.items;
  },
};
