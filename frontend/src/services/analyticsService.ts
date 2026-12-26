import type { AnalyticsPeriod, AnalyticsReport } from '@/types';
import { apiRequest } from './apiClient';

export const analyticsService = {
  async getAnalytics(
    period: AnalyticsPeriod,
    dateFrom?: string,
    dateTo?: string
  ): Promise<AnalyticsReport> {
    const qs = new URLSearchParams();
    if (dateFrom) qs.set('dateFrom', dateFrom);
    if (dateTo) qs.set('dateTo', dateTo);
    const query = qs.toString();
    const { data } = await apiRequest<AnalyticsReport>(
      `/api/analytics/${period}${query ? `?${query}` : ''}`
    );
    return data;
  },
};
