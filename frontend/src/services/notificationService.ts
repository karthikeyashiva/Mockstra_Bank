import type { BankingNotification, NotificationListResponse } from '@/types';
import { apiRequest } from './apiClient';

export const notificationService = {
  async list(limit = 50): Promise<NotificationListResponse> {
    const { data } = await apiRequest<NotificationListResponse>(
      `/api/notifications?limit=${limit}`
    );
    return data;
  },

  async markRead(notificationId: number): Promise<BankingNotification> {
    const { data } = await apiRequest<BankingNotification>(
      `/api/notifications/${notificationId}/read`,
      { method: 'PATCH', body: {} }
    );
    return data;
  },

  async markAllRead(): Promise<{ markedCount: number }> {
    const { data } = await apiRequest<{ markedCount: number }>('/api/notifications/read-all', {
      method: 'PATCH',
      body: {},
    });
    return data;
  },
};
