import type { ReactNode } from 'react';
import { CheckCircle2, Mail, Printer, User, X } from 'lucide-react';
import {
  AccountNumberBoxes,
  AlertBanner,
  Button,
  DenominationTable,
  Input,
  ModuleIconBadge,
  RadioPillGroup,
  WatermarkCard,
} from '@/components';
import { resolveApiUrl } from '@/services/apiClient';
import {
  GENDER_OPTIONS,
  type BankAccount,
  type CustomerProfile,
  type DenominationCounts,
  type Gender,
  type LedgerTransaction,
} from '@/types';
import { paiseToIndianWords } from '@/utils/currency';

export interface TransactionSlipScaffoldProps {
  moduleKind: 'dashboard' | 'deposit' | 'withdraw' | 'atm' | 'cards' | 'transfer' | 'analytics' | 'ai';
  moduleTitle: string;
  formTitle: string;
  topRightSlot?: ReactNode;
  profile: CustomerProfile | null;
  account: BankAccount | null;
  dobParts: { day: string; month: string; year: string };
  onDatePartChange: (part: 'day' | 'month' | 'year', value: string) => void;
  slipCustomerName: string;
  onSlipCustomerNameChange?: (value: string) => void;
  slipEmail: string;
  onSlipEmailChange?: (value: string) => void;
  slipGender: Gender | '';
  onSlipGenderChange?: (value: Gender) => void;
  editableIdentityFields: boolean;
  accountNumberDigits: string;
  onAccountNumberDigitsChange: (value: string) => void;
  accountNumberEditable: boolean;
  mockIfscCode: string;
  onMockIfscChange: (value: string) => void;
  mockIfscEditable: boolean;
  ifscRightSlot?: ReactNode;
  rightPanelExtraSlot?: ReactNode;
  counts: DenominationCounts;
  onCountsChange: (counts: DenominationCounts) => void;
  totalPaise: number;
  description: string;
  onDescriptionChange: (value: string) => void;
  submitLabel: string;
  submitting: boolean;
  submitDisabled?: boolean;
  onSubmit: (e: React.FormEvent) => void;
  errorMsg: string | null;
  successBadgeText: string | null;
  committedTx: LedgerTransaction | null;
  onOpenReceipt: () => void;
}

/**
 * Shared 3-column Cash Deposit / Cash Withdrawal / Money Transfer slip architecture
 * matching visual references #10, #11, and #17.
 */
export function TransactionSlipScaffold({
  moduleKind,
  moduleTitle,
  formTitle,
  topRightSlot,
  profile,
  account,
  dobParts,
  onDatePartChange,
  slipCustomerName,
  onSlipCustomerNameChange,
  slipEmail,
  onSlipEmailChange,
  slipGender,
  onSlipGenderChange,
  editableIdentityFields,
  accountNumberDigits,
  onAccountNumberDigitsChange,
  accountNumberEditable,
  mockIfscCode,
  onMockIfscChange,
  mockIfscEditable,
  ifscRightSlot,
  rightPanelExtraSlot,
  counts,
  onCountsChange,
  totalPaise,
  description,
  onDescriptionChange,
  submitLabel,
  submitting,
  submitDisabled = false,
  onSubmit,
  errorMsg,
  successBadgeText,
  committedTx,
  onOpenReceipt,
}: TransactionSlipScaffoldProps) {
  const amountWords = totalPaise > 0 ? paiseToIndianWords(totalPaise) : 'Zero Rupees Only';
  const signatureImgUrl = profile?.signature?.imageUrl
    ? resolveApiUrl(profile.signature.imageUrl)
    : null;
  const isAccountDeactivated = account?.status === 'deactivated';

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-5">
      <div className="flex justify-center">
        <ModuleIconBadge module={moduleKind} label={moduleTitle} />
      </div>

      {isAccountDeactivated && (
        <AlertBanner
          tone="warning"
          title="Account Deactivated"
          message="Your bank account is deactivated. Financial transactions are blocked until you reactivate your account in Profile & Security."
        />
      )}

      {errorMsg && <AlertBanner tone="error" title="Transaction Validation" message={errorMsg} />}

      <WatermarkCard className="p-5 sm:p-7">
        {/* Card Header */}
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-mockstra-border/70 pb-4">
          <h2 className="text-xl font-extrabold text-mockstra-ink">{formTitle}</h2>
          {topRightSlot}
        </div>

        {/* 3-Column Reference Slip Layout */}
        <div className="grid gap-6 xl:grid-cols-12">
          {/* Column 1: Left Slip Summary */}
          <div className="min-w-0 space-y-4 rounded-2xl border border-mockstra-border/70 bg-mockstra-bg-alt/40 p-4 xl:col-span-4">
            <DateSplitInputs
              label="Date"
              prefix="left"
              day={dobParts.day}
              month={dobParts.month}
              year={dobParts.year}
              onChange={onDatePartChange}
            />

            <Input
              label="Name"
              value={slipCustomerName}
              readOnly={!editableIdentityFields}
              onChange={(e) => onSlipCustomerNameChange?.(e.target.value)}
            />

            <Input
              label="Account Number"
              value={accountNumberDigits}
              readOnly
              className="font-mono text-xs"
            />

            <div>
              <p className="mb-1.5 text-xs font-semibold text-mockstra-muted">
                Denomination Summary
              </p>
              <DenominationTable
                compact
                readOnly
                counts={counts}
                onChange={onCountsChange}
                showTotalRow
                showAmountInWords={false}
              />
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-semibold text-mockstra-muted">
                Amount in Words
              </label>
              <div className="min-h-[42px] rounded-xl border border-mockstra-border bg-white px-3 py-2 text-xs font-semibold text-mockstra-ink">
                {amountWords}
              </div>
            </div>
          </div>

          {/* Column 2: Center Details */}
          <div className="min-w-0 space-y-4 xl:col-span-4">
            <DateSplitInputs
              label="Date"
              prefix="center"
              day={dobParts.day}
              month={dobParts.month}
              year={dobParts.year}
              onChange={onDatePartChange}
            />

            <Input
              label="Name"
              placeholder="Enter full name"
              leftIcon={<User size={15} />}
              value={slipCustomerName}
              readOnly={!editableIdentityFields}
              onChange={(e) => onSlipCustomerNameChange?.(e.target.value)}
            />

            <Input
              label="Email"
              type="email"
              placeholder="Enter email address"
              leftIcon={<Mail size={15} />}
              value={slipEmail}
              readOnly={!editableIdentityFields}
              onChange={(e) => onSlipEmailChange?.(e.target.value)}
            />

            <Input
              label="Amount in Words"
              value={amountWords}
              readOnly
              placeholder="Auto-calculated from denominations"
            />

            <RadioPillGroup
              name={`${moduleKind}-gender`}
              label="GENDER"
              value={slipGender}
              onChange={(v) => {
                if (editableIdentityFields && onSlipGenderChange) {
                  onSlipGenderChange(v);
                }
              }}
              options={GENDER_OPTIONS.map((g) => ({ value: g.value, label: g.label }))}
            />

            <div>
              <span className="mb-1.5 block text-xs font-semibold text-mockstra-ink">
                Signature
              </span>
              <div className="flex min-h-[76px] items-center justify-center rounded-xl border border-mockstra-border bg-white/90 px-4 py-2">
                {signatureImgUrl ? (
                  <img
                    src={signatureImgUrl}
                    alt="Verified customer signature"
                    className="max-h-14 w-auto object-contain"
                  />
                ) : (
                  <span className="font-signature text-2xl font-bold text-mockstra-ink">
                    {profile?.signature?.typedText || slipCustomerName || 'Signature'}
                  </span>
                )}
              </div>
            </div>

            <Input
              label="Transaction Description"
              placeholder="Optional description / remark"
              maxLength={200}
              value={description}
              onChange={(e) => onDescriptionChange(e.target.value)}
              rightAdornment={
                description.length > 0 && !submitting ? (
                  <button
                    type="button"
                    aria-label="Clear transaction description"
                    onClick={() => onDescriptionChange('')}
                    className="inline-flex h-6 w-6 items-center justify-center rounded-full text-mockstra-muted transition hover:bg-mockstra-bg-alt hover:text-mockstra-ink"
                  >
                    <X size={14} />
                  </button>
                ) : undefined
              }
            />
          </div>

          {/* Column 3: Right Account & Interactive Denomination Calculator */}
          <div className="min-w-0 space-y-4 xl:col-span-4">
            <AccountNumberBoxes
              label="Account Number (16 digits)"
              value={accountNumberDigits}
              onChange={onAccountNumberDigitsChange}
              readOnly={!accountNumberEditable}
            />

            <div className="space-y-2">
              <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
                <div className="min-w-0 flex-1">
                  <Input
                    label="IFSC Code (Mockstra Simulation)"
                    placeholder="MOCK0000001"
                    value={mockIfscCode}
                    readOnly={!mockIfscEditable}
                    onChange={(e) => onMockIfscChange(e.target.value.toUpperCase())}
                    className="font-mono uppercase"
                  />
                </div>
                {ifscRightSlot}
              </div>
              {rightPanelExtraSlot}
            </div>

            <div>
              <p className="mb-1.5 text-sm font-bold text-mockstra-ink">Denomination Table</p>
              <DenominationTable
                includeOneRupee
                counts={counts}
                onChange={onCountsChange}
                showTotalRow
                showAmountInWords={false}
              />
            </div>
          </div>
        </div>
      </WatermarkCard>

      {/* Submit + Real Server Commit Status Footer */}
      <div className="flex flex-col items-center gap-3">
        <Button
          type="submit"
          variant="gradient"
          size="lg"
          loading={submitting}
          disabled={isAccountDeactivated || submitDisabled}
        >
          {submitLabel}
        </Button>

        {committedTx && successBadgeText && (
          <div className="flex flex-wrap items-center justify-center gap-3">
            <span className="inline-flex items-center gap-2 rounded-full border border-mockstra-success/30 bg-white px-4 py-2 text-xs font-bold text-mockstra-success shadow-soft">
              <CheckCircle2 size={15} />
              {successBadgeText}
            </span>
            <Button
              variant="secondary"
              size="sm"
              leftIcon={<Printer size={14} />}
              onClick={onOpenReceipt}
            >
              View / Download Receipt
            </Button>
          </div>
        )}
      </div>
    </form>
  );
}

function DateSplitInputs({
  label,
  prefix,
  day,
  month,
  year,
  onChange,
}: {
  label: string;
  prefix: string;
  day: string;
  month: string;
  year: string;
  onChange: (part: 'day' | 'month' | 'year', value: string) => void;
}) {
  return (
    <div>
      <span className="mb-1.5 block text-sm font-bold text-mockstra-ink">{label}</span>
      <div className="flex items-center gap-1.5">
        <Input
          aria-label={`${prefix} day`}
          placeholder="DD"
          maxLength={2}
          inputMode="numeric"
          value={day}
          onChange={(e) => onChange('day', e.target.value.replace(/\D/g, '').slice(0, 2))}
          className="text-center font-mono text-xs"
        />
        <span className="font-bold text-mockstra-muted">/</span>
        <Input
          aria-label={`${prefix} month`}
          placeholder="MM"
          maxLength={2}
          inputMode="numeric"
          value={month}
          onChange={(e) => onChange('month', e.target.value.replace(/\D/g, '').slice(0, 2))}
          className="text-center font-mono text-xs"
        />
        <span className="font-bold text-mockstra-muted">/</span>
        <Input
          aria-label={`${prefix} year`}
          placeholder="YYYY"
          maxLength={4}
          inputMode="numeric"
          value={year}
          onChange={(e) => onChange('year', e.target.value.replace(/\D/g, '').slice(0, 4))}
          className="text-center font-mono text-xs"
        />
      </div>
    </div>
  );
}
