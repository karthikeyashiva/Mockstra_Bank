/** Cards management, applications, PIN security, and reactivation types. */

import type { IsoTimestamp, PaiseAmount } from './common';

export type CardCategory = 'debit' | 'credit' | 'shopping' | 'prepaid';
export type CardStatus = 'active' | 'deactivated' | 'blocked_pin';

export const CARD_CATEGORY_LABELS: Readonly<Record<CardCategory, string>> = {
  debit: 'Debit Card',
  credit: 'Credit Card',
  shopping: 'Shopping Card',
  prepaid: 'Prepaid Card',
};

export interface BankCard {
  id: number;
  cardUid: string;
  customerId: number;
  accountId: number;
  cardCategory: CardCategory;
  displayName: string;
  cardLast4: string;
  maskedNumber: string; // Fictional 9000-series masked number
  cardNetworkLabel: string; // "Mockstra Sim"
  expiryMonth: number;
  expiryYear: number;
  dailyLimitPaise: PaiseAmount;
  status: CardStatus;
  consecutivePinFailures: number;
  blockedAt: IsoTimestamp | null;
  reactivatedAt: IsoTimestamp | null;
  createdAt: IsoTimestamp;
}

export interface CardApplicationFormState {
  cardCategory: CardCategory;
  fullName: string;
  accountNumber: string; // 16 digits
  mockIfscCode: string; // 11 chars
  email: string;
  emailVerified: boolean;
  pin: string; // Kept strictly in memory; never persisted or displayed in review
  confirmPin: string;
  pinConfigured: boolean;
  dailyLimitPaise: PaiseAmount;
}

export interface ApplyCardRequest {
  cardCategory: CardCategory;
  pin: string;
  confirmPin: string;
  dailyLimitPaise?: PaiseAmount;
}

export interface CardRecoveryVerifyRequest {
  cardId: number;
  verificationMode: 'otp' | 'recovery_questions';
  purpose?: 'reactivate' | 'reset_pin';
  otp?: string;
  recoveryAnswers?: Array<{ questionNumber: 1 | 2 | 3; answer: string }>;
}

export interface CardRecoveryVerifyResponse {
  recoveryToken: string;
  cardId: number;
  verificationMode: 'otp' | 'recovery_questions';
  purpose: 'reactivate' | 'reset_pin';
  expiresInSeconds: number;
  verified: boolean;
  message: string;
}

export interface CardReactivateRequest {
  cardId: number;
  verificationMode: 'otp' | 'recovery_questions';
  recoveryToken?: string;
  otp?: string;
  recoveryAnswers?: Array<{ questionNumber: 1 | 2 | 3; answer: string }>;
  newPin: string;
  confirmNewPin: string;
}

export interface CardResetPinRequest {
  cardId: number;
  currentPin?: string;
  verificationMode?: 'current_pin' | 'otp' | 'recovery_questions';
  recoveryToken?: string;
  otp?: string;
  recoveryAnswers?: Array<{ questionNumber: 1 | 2 | 3; answer: string }>;
  newPin: string;
  confirmNewPin: string;
}

export interface CardListSummary {
  activeCards: BankCard[];
  deactivatedCards: BankCard[];
  counts: {
    activated: number;
    deactivated: number;
    blockedPin: number;
    total: number;
  };
}
