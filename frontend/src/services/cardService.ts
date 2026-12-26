import type {
  ApplyCardRequest,
  BankCard,
  CardListSummary,
  CardReactivateRequest,
  CardRecoveryVerifyRequest,
  CardRecoveryVerifyResponse,
  CardResetPinRequest,
} from '@/types';
import { apiRequest } from './apiClient';

export const cardService = {
  async listCards(status?: 'active' | 'deactivated'): Promise<CardListSummary> {
    const qs = status ? `?status=${status}` : '';
    const { data } = await apiRequest<CardListSummary>(`/api/cards${qs}`);
    return data;
  },

  async applyCard(payload: ApplyCardRequest) {
    const { data, message } = await apiRequest<{ card: BankCard; applicationUid: string }>(
      '/api/cards/apply',
      {
        method: 'POST',
        body: payload,
      }
    );
    return { ...data, message };
  },

  async updateLimit(cardId: number, dailyLimitPaise: number): Promise<BankCard> {
    const { data } = await apiRequest<BankCard>('/api/cards/limit', {
      method: 'PATCH',
      body: { cardId, dailyLimitPaise },
    });
    return data;
  },

  async deactivateCard(cardId: number, reason?: string): Promise<BankCard> {
    const { data } = await apiRequest<BankCard>('/api/cards/deactivate', {
      method: 'POST',
      body: { cardId, reason },
    });
    return data;
  },

  async verifyRecoveryIdentity(
    payload: CardRecoveryVerifyRequest
  ): Promise<CardRecoveryVerifyResponse> {
    const { data } = await apiRequest<CardRecoveryVerifyResponse>('/api/cards/recovery/verify', {
      method: 'POST',
      body: payload,
    });
    return data;
  },

  async invalidateRecoveryToken(payload: {
    cardId?: number;
    recoveryToken?: string;
  }): Promise<{ revoked: number }> {
    const { data } = await apiRequest<{ revoked: number }>('/api/cards/recovery/invalidate', {
      method: 'POST',
      body: payload,
    });
    return data;
  },

  async reactivateCard(payload: CardReactivateRequest): Promise<{ card: BankCard; message: string }> {
    const { data, message } = await apiRequest<BankCard>('/api/cards/reactivate', {
      method: 'POST',
      body: payload,
    });
    return {
      card: data,
      message:
        message ??
        'Your card has been successfully reactivated and your new PIN has been set.',
    };
  },

  async resetPin(payload: CardResetPinRequest): Promise<BankCard> {
    const { data } = await apiRequest<BankCard>('/api/cards/reset-pin', {
      method: 'POST',
      body: payload,
    });
    return data;
  },
};
