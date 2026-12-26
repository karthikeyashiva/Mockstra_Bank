/** Denominations, immutable ledger transactions, ATM flows, and money transfer types. */

import type { IsoDate, IsoTimestamp, PaiseAmount } from './common';
import type { Gender } from './customer';

export const DENOMINATION_VALUES_RUPEES = [2000, 500, 200, 100, 50, 20, 10, 5, 1] as const;
export type DenominationRupee = (typeof DENOMINATION_VALUES_RUPEES)[number];
export type DenominationCounts = Record<DenominationRupee, number>;

export type TransactionType =
  | 'deposit'
  | 'withdrawal'
  | 'atm_deposit'
  | 'atm_withdrawal'
  | 'transfer_sent'
  | 'transfer_received'
  | 'adjustment'
  | 'reversal';

export type TransactionDirection = 'credit' | 'debit';
export type TransactionChannel = 'branch_sim' | 'atm' | 'online_transfer' | 'system';
export type EntryMode = 'auto' | 'manual' | 'atm';
export type AtmTransactionType = 'deposit' | 'withdrawal' | 'balance_enquiry';

export interface TransactionDenominationLine {
  denominationPaise: PaiseAmount;
  noteCount: number;
  lineTotalPaise: PaiseAmount;
}

export interface LedgerTransaction {
  id: number;
  transactionUid: string;
  accountId: number;
  customerId: number;
  cardId: number | null;
  counterpartyAccountNumber: string | null;
  counterpartyIfsc: string | null;
  counterpartyName: string | null;
  maskedSenderAccount?: string;
  maskedBeneficiaryAccount?: string;
  senderName?: string;
  beneficiaryName?: string;
  transferPairId: string | null;
  reversalOfTransactionId: number | null;
  txType: TransactionType;
  direction: TransactionDirection;
  amountPaise: PaiseAmount;
  balanceBeforePaise: PaiseAmount;
  balanceAfterPaise: PaiseAmount;
  amountInWords: string;
  channel: TransactionChannel;
  entryMode: EntryMode;
  valueDate: IsoDate;
  description: string;
  status: 'completed' | 'reversed';
  denominations: TransactionDenominationLine[];
  createdAt: IsoTimestamp;
}

export interface CashDepositRequest {
  valueDate: IsoDate;
  entryMode: 'auto' | 'manual';
  targetAccountNumber: string;
  targetIfscCode: string;
  denominations: Partial<Record<DenominationRupee, number>>;
  description?: string;
}

export interface CashWithdrawalRequest {
  valueDate: IsoDate;
  entryMode: 'auto' | 'manual';
  accountNumber: string;
  mockIfscCode: string;
  denominations: Partial<Record<DenominationRupee, number>>;
  description?: string;
}

export interface AtmVerifyPinRequest {
  cardId: number;
  pin: string;
}

export interface AtmVerifyPinResponse {
  verified: boolean;
  cardId: number;
  cardBlocked: boolean;
  attemptsRemaining: number;
  atmSessionToken?: string;
  cardholderName: string;
  cardholderEmail: string;
  message: string;
}

export interface AtmTransactionRequest {
  cardId: number;
  atmSessionToken: string;
  transactionType: AtmTransactionType;
  amountPaise?: PaiseAmount;
  denominations?: Partial<Record<DenominationRupee, number>>;
}

export interface AtmTransactionResponse {
  transactionType: AtmTransactionType;
  balancePaise: PaiseAmount;
  transaction: LedgerTransaction | null;
  enquiryUid: string | null;
  receiptAvailable: boolean;
  receiptUrl: string | null;
  message: string;
}

export interface VerifyRecipientRequest {
  accountNumber: string;
  mockIfscCode: string;
}

export interface VerifiedRecipient {
  maskedAccountNumber?: string;
  accountLast4?: string;
  accountNumber?: string;
  mockIfscCode: string;
  recipientName: string;
  recipientGender?: Gender;
  recipientMobileMasked?: string | null;
  recipientEmailMasked: string;
  recipientPhotoUrl?: string | null;
  accountStatus: 'active' | 'deactivated';
  verified: boolean;
}

export interface MoneyTransferRequest {
  valueDate: IsoDate;
  recipientAccountNumber: string;
  recipientIfscCode: string;
  amountPaise?: PaiseAmount;
  amountRupees?: string | number;
  denominations?: Partial<Record<DenominationRupee, number>>;
  description?: string;
}
