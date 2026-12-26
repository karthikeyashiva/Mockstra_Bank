/** Transaction analytics summaries and time-series structures. */

import type { IsoDate, PaiseAmount } from './common';
import type { LedgerTransaction } from './transaction';

export type AnalyticsPeriod = 'daily' | 'monthly' | 'yearly' | 'custom';

export interface AnalyticsCategorySummary {
  category:
    | 'deposit'
    | 'withdrawal'
    | 'atm_withdrawal'
    | 'atm_deposit'
    | 'transfer_sent'
    | 'transfer_received';
  label: string;
  totalPaise: PaiseAmount;
  count: number;
  direction: 'credit' | 'debit';
}

export interface AnalyticsTimeSeriesPoint {
  bucketLabel: string; // Date, month, or year label
  creditPaise: PaiseAmount;
  debitPaise: PaiseAmount;
  netFlowPaise: PaiseAmount;
}

export interface AnalyticsReport {
  period: AnalyticsPeriod;
  startDate: IsoDate;
  endDate: IsoDate;
  startingBalancePaise: PaiseAmount;
  closingBalancePaise: PaiseAmount;
  totalCreditPaise: PaiseAmount;
  totalDebitPaise: PaiseAmount;
  netCashFlowPaise: PaiseAmount;
  totalTransactionCount: number;
  categories: AnalyticsCategorySummary[];
  series: AnalyticsTimeSeriesPoint[];
  transactions: LedgerTransaction[];
}
