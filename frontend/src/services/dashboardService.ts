import type { DashboardSummary } from '@/types';
import { apiRequest } from './apiClient';

export const dashboardService = {
  async getSummary(): Promise<DashboardSummary> {
    const { data } = await apiRequest<DashboardSummary>('/api/dashboard/summary');
    return data;
  },
};
