/** Bank account identifiers (16-digit Acct# & 11-char Mock IFSC) and dashboard summary. */

import type { IsoTimestamp, PaiseAmount } from './common';
import type { CustomerProfile } from './customer';

export type AccountStatus = 'active' | 'deactivated';
export type AccountType = 'savings';

export interface BankAccount {
  id: number;
  customerId: number;
  accountNumber: string; // Exactly 16 numeric digits: 482916375028XXXX
  mockIfscCode: string; // Exactly 11 uppercase chars: MOCK0XXXXXX (Simulation)
  accountType: AccountType;
  currency: 'INR';
  balancePaise: PaiseAmount;
  status: AccountStatus;
  deactivatedAt: IsoTimestamp | null;
  deactivationReason: string | null;
  dailyWithdrawalLimitPaise: PaiseAmount;
  dailyTransferLimitPaise: PaiseAmount;
  createdAt: IsoTimestamp;
  updatedAt: IsoTimestamp;
}

export interface DashboardCardCounts {
  activeCards: number;
  deactivatedCards: number;
  blockedPinCards: number;
  totalCards: number;
}

export interface DashboardKpis {
  balancePaise: PaiseAmount;
  totalDepositPaise: PaiseAmount;
  totalWithdrawalPaise: PaiseAmount;
  totalAtmDepositPaise: PaiseAmount;
  totalAtmWithdrawalPaise: PaiseAmount;
  totalMoneySentPaise: PaiseAmount;
  totalMoneyReceivedPaise: PaiseAmount;
  totalCardCount: number;
  moneyTransactionCount: number;
}

export interface DashboardSummary {
  profile: CustomerProfile;
  account: BankAccount;
  cardCounts: DashboardCardCounts;
  kpis: DashboardKpis;
  unreadNotifications: number;
  primaryCardPreview: {
    cardUid: string;
    cardCategory: 'debit' | 'credit' | 'shopping' | 'prepaid';
    maskedNumber: string;
    expiryMonth: number;
    expiryYear: number;
    status: 'active' | 'deactivated' | 'blocked_pin';
  } | null;
  deactivatedCardPreview?: {
    cardUid: string;
    cardCategory: 'debit' | 'credit' | 'shopping' | 'prepaid';
    maskedNumber: string;
    expiryMonth: number;
    expiryYear: number;
    status: 'active' | 'deactivated' | 'blocked_pin';
  } | null;
}

export interface AccountStatusChangeRequest {
  action: 'deactivate' | 'reactivate';
  reason?: string;
  verificationMode?: 'otp' | 'recovery_questions';
  otp?: string;
  recoveryAnswers?: Array<{ questionNumber: 1 | 2 | 3; answer: string }>;
}
