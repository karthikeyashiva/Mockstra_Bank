import { useRef, useState, type FormEvent } from 'react';
import {
  CheckCircle2,
  Download,
  IndianRupee,
  Keyboard,
  Printer,
  ShieldAlert,
  UserCheck,
  X,
} from 'lucide-react';
import {
  AccountNumberBoxes,
  AlertBanner,
  Badge,
  Button,
  Input,
  ModuleIconBadge,
  ReceiptModal,
  WatermarkCard,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useNotifications } from '@/context/NotificationContext';
import { useToast } from '@/context/ToastContext';
import { useIdempotencyKey } from '@/hooks/useIdempotencyKey';
import { BankingLayout } from '@/layouts/BankingLayout';
import { ApiRequestError } from '@/services/apiClient';
import { transferService } from '@/services/transferService';
import type { LedgerTransaction, VerifiedRecipient } from '@/types';
import { formatInrFromPaise, paiseToIndianWords } from '@/utils/currency';
import { dmyToIso, formatIsoDateDisplay, getTodayIsoDate, isoToDmy } from '@/utils/dates';
import { accountNumberSchema, mockIfscSchema } from '@/utils/validation';

function maskAccountDisplay(acct?: string | null): string {
  if (!acct) return '•••• •••• •••• ••••';
  const digits = acct.replace(/\D/g, '');
  if (digits.length < 4) return '•••• •••• •••• ••••';
  return `•••• •••• •••• ${digits.slice(-4)}`;
}

function parseRupeesToPaise(raw: string): { paise: number | null; error: string | null } {
  const trimmed = raw.trim();
  if (!trimmed) return { paise: 0, error: null };
  if (/^(?:\d+\.\d{3,}|\.\d{3,})$/.test(trimmed)) {
    return { paise: null, error: 'Amount can have at most 2 decimal places (paise).' };
  }
  if (!/^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(trimmed)) {
    return { paise: null, error: 'Enter a valid positive numeric amount in INR.' };
  }
  const [wholeRaw, fracRaw = ''] = trimmed.split('.');
  const whole = Number(wholeRaw || '0');
  const frac = Number(fracRaw.padEnd(2, '0'));
  const paise = whole * 100 + frac;
  if (!Number.isSafeInteger(paise) || paise > 1_000_000_000) {
    return { paise: null, error: 'Entered transfer amount exceeds supported numeric range.' };
  }
  return { paise, error: null };
}

/** Screen 17: Privacy-safe Account-to-Account Money Transfer with manual INR amount. */
export function MoneyTransferPage() {
  const { profile, account, dashboardSummary, refreshAccountData } = useAuth();
  const { refreshNotifications } = useNotifications();
  const { pushToast } = useToast();
  const { idempotencyKey, rotateKey } = useIdempotencyKey();

  const [dateParts, setDateParts] = useState(() => isoToDmy(getTodayIsoDate()));
  const [recipientAcc, setRecipientAcc] = useState('');
  const [recipientIfsc, setRecipientIfsc] = useState('');
  const [verifiedRecipient, setVerifiedRecipient] = useState<VerifiedRecipient | null>(null);
  const [verifyingRecipient, setVerifyingRecipient] = useState(false);
  const verificationRequestRef = useRef(0);
  const submitLockRef = useRef(false);

  const [amountInput, setAmountInput] = useState('');
  const [description, setDescription] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [committedTx, setCommittedTx] = useState<LedgerTransaction | null>(null);
  const [receiptOpen, setReceiptOpen] = useState(false);

  const availableBalancePaise = dashboardSummary?.kpis.balancePaise ?? account?.balancePaise ?? 0;
  const isAccountDeactivated = account?.status === 'deactivated';
  const maskedSenderAcc = maskAccountDisplay(account?.accountNumber);

  const parsedAmount = parseRupeesToPaise(amountInput);
  const totalPaise = parsedAmount.paise ?? 0;
  const amountWords = totalPaise > 0 ? paiseToIndianWords(totalPaise) : 'Zero Rupees Only';

  const handleAccountChange = (nextAcc: string) => {
    verificationRequestRef.current += 1;
    setRecipientAcc(nextAcc);
    setVerifiedRecipient(null);
    setCommittedTx(null);
  };

  const handleIfscChange = (nextIfsc: string) => {
    verificationRequestRef.current += 1;
    setRecipientIfsc(nextIfsc);
    setVerifiedRecipient(null);
    setCommittedTx(null);
  };

  const handleAmountChange = (nextVal: string) => {
    setCommittedTx(null);
    setErrorMsg(null);
    setAmountInput(nextVal);
  };

  const handleVerifyRecipient = async () => {
    setErrorMsg(null);
    const parsedAcc = accountNumberSchema.safeParse(recipientAcc);
    if (!parsedAcc.success) {
      setErrorMsg('Enter a valid 16-digit recipient Account Number.');
      return;
    }
    const parsedIfsc = mockIfscSchema.safeParse(recipientIfsc.toUpperCase());
    if (!parsedIfsc.success) {
      setErrorMsg('Enter a valid 11-character recipient Mockstra IFSC code (e.g., MOCK0000002).');
      return;
    }
    if (account && parsedAcc.data === account.accountNumber) {
      setErrorMsg('Self-transfer is not allowed. Choose a different Mockstra recipient account.');
      return;
    }

    setVerifyingRecipient(true);
    const requestId = ++verificationRequestRef.current;
    try {
      const rec = await transferService.verifyRecipient({
        accountNumber: parsedAcc.data,
        mockIfscCode: parsedIfsc.data,
      });
      if (requestId === verificationRequestRef.current) {
        setVerifiedRecipient(rec);
      }
    } catch (err) {
      if (requestId === verificationRequestRef.current) {
        setVerifiedRecipient(null);
        setErrorMsg(
          err instanceof ApiRequestError ? err.message : 'Recipient lookup failed.'
        );
      }
    } finally {
      setVerifyingRecipient(false);
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (submitLockRef.current || submitting) return;
    setErrorMsg(null);

    const isoDate = dmyToIso(dateParts.day, dateParts.month, dateParts.year);
    if (!isoDate) {
      setErrorMsg('Enter a valid transfer date (DD / MM / YYYY).');
      return;
    }

    const parsedAcc = accountNumberSchema.safeParse(recipientAcc);
    if (!parsedAcc.success) {
      setErrorMsg('Enter a valid 16-digit recipient Account Number.');
      return;
    }
    const parsedIfsc = mockIfscSchema.safeParse(recipientIfsc.toUpperCase());
    if (!parsedIfsc.success) {
      setErrorMsg('Enter a valid 11-character recipient Mockstra IFSC code.');
      return;
    }

    if (account && parsedAcc.data === account.accountNumber) {
      setErrorMsg('Self-transfer is not permitted.');
      return;
    }

    if (!verifiedRecipient) {
      setErrorMsg('Please click Verify Recipient to confirm the beneficiary account first.');
      return;
    }

    if (verifiedRecipient.accountStatus !== 'active') {
      setErrorMsg('Recipient account is deactivated and cannot receive transfers.');
      return;
    }

    if (parsedAmount.error) {
      setErrorMsg(parsedAmount.error);
      return;
    }

    if (totalPaise <= 0) {
      setErrorMsg('Enter a transfer amount greater than ₹0.00.');
      return;
    }

    if (totalPaise > availableBalancePaise) {
      setErrorMsg(
        `Insufficient balance. Requested ${formatInrFromPaise(totalPaise)} exceeds available ${formatInrFromPaise(availableBalancePaise)}.`
      );
      return;
    }

    submitLockRef.current = true;
    setSubmitting(true);
    try {
      const tx = await transferService.transfer(
        {
          valueDate: isoDate,
          recipientAccountNumber: parsedAcc.data,
          recipientIfscCode: parsedIfsc.data,
          amountPaise: totalPaise,
          description: description.trim(),
        },
        idempotencyKey
      );
      setCommittedTx(tx);
      setAmountInput('');
      setDescription('');
      rotateKey();
      await Promise.all([refreshAccountData(), refreshNotifications()]);
      pushToast(
        'success',
        `${formatInrFromPaise(tx.amountPaise)} transferred to ${verifiedRecipient.recipientName}.`
      );
    } catch (err) {
      setCommittedTx(null);
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Money transfer failed.');
    } finally {
      submitLockRef.current = false;
      setSubmitting(false);
    }
  };

  const handleDownloadPdf = () => {
    if (!committedTx) return;
    void transferService
      .downloadReceiptPdf(committedTx.transactionUid)
      .catch((err) =>
        pushToast(
          'error',
          err instanceof ApiRequestError ? err.message : 'Could not download PDF receipt.'
        )
      );
  };

  const verifiedMaskedAcc = verifiedRecipient
    ? verifiedRecipient.maskedAccountNumber ??
      maskAccountDisplay(verifiedRecipient.accountNumber ?? recipientAcc)
    : '';

  return (
    <BankingLayout>
      <form onSubmit={handleSubmit} noValidate className="space-y-5">
        <div className="flex justify-center">
          <ModuleIconBadge module="transfer" label="Money Transfer" />
        </div>

        {isAccountDeactivated && (
          <AlertBanner
            tone="warning"
            title="Account Deactivated"
            message="Your bank account is deactivated. Money transfers are blocked until you reactivate your account in Profile & Security."
          />
        )}

        {errorMsg && <AlertBanner tone="error" title="Transfer Validation" message={errorMsg} />}

        <WatermarkCard className="p-5 sm:p-7">
          <div className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-mockstra-border/70 pb-4">
            <h2 className="text-xl font-extrabold text-mockstra-ink">Money Transfer Form</h2>
            <div className="flex flex-wrap items-center gap-3">
              <span className="rounded-full border border-mockstra-border bg-mockstra-bg-alt px-3.5 py-1 text-xs font-bold text-mockstra-ink">
                Available Balance: {formatInrFromPaise(availableBalancePaise)}
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-mockstra-gradient px-4 py-1.5 text-xs font-bold text-mockstra-ink shadow-soft">
                <Keyboard size={13} />
                Manual
              </span>
            </div>
          </div>

          <div className="grid gap-6 xl:grid-cols-12">
            {/* Column 1: Sender Summary & Transfer Date */}
            <section className="min-w-0 space-y-4 rounded-2xl border border-mockstra-border/70 bg-mockstra-bg-alt/40 p-4 xl:col-span-4">
              <h3 className="text-xs font-extrabold uppercase tracking-wider text-mockstra-muted">
                Sender Account
              </h3>

              <DateSplitInputs
                label="Transfer Date"
                day={dateParts.day}
                month={dateParts.month}
                year={dateParts.year}
                onChange={(part, val) => setDateParts((p) => ({ ...p, [part]: val }))}
              />

              <Input
                label="Sender Name"
                value={profile?.fullName ?? ''}
                readOnly
                className="font-semibold"
              />

              <Input
                label="Sender Account Number"
                value={maskedSenderAcc}
                readOnly
                className="font-mono text-xs"
              />

              <Input
                label="Sender IFSC Code"
                value={account?.mockIfscCode ?? ''}
                readOnly
                className="font-mono text-xs uppercase"
              />

              <div className="rounded-xl border border-mockstra-border/80 bg-white/90 p-3.5 text-xs space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-mockstra-muted">Transfer Amount</span>
                  <span className="font-extrabold text-mockstra-ink tabular-nums">
                    {formatInrFromPaise(totalPaise)}
                  </span>
                </div>
                {totalPaise > 0 && totalPaise <= availableBalancePaise && (
                  <div className="flex items-center justify-between border-t border-mockstra-border/50 pt-2">
                    <span className="font-semibold text-mockstra-muted">Balance After</span>
                    <span className="font-bold text-mockstra-success tabular-nums">
                      {formatInrFromPaise(availableBalancePaise - totalPaise)}
                    </span>
                  </div>
                )}
              </div>
            </section>

            {/* Column 2: Beneficiary Lookup & Read-Only Privacy-Safe Card */}
            <section className="min-w-0 space-y-4 xl:col-span-4">
              <h3 className="text-xs font-extrabold uppercase tracking-wider text-mockstra-muted">
                Beneficiary Verification
              </h3>

              <AccountNumberBoxes
                label="Beneficiary Account Number"
                value={recipientAcc}
                onChange={handleAccountChange}
              />

              <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
                <div className="min-w-0 flex-1">
                  <Input
                    label="Beneficiary IFSC Code (Mockstra Simulation)"
                    placeholder="MOCK0000001"
                    value={recipientIfsc}
                    onChange={(e) => handleIfscChange(e.target.value.toUpperCase())}
                    className="font-mono uppercase"
                  />
                </div>
                <Button
                  type="button"
                  variant="gradient"
                  size="md"
                  leftIcon={<UserCheck size={15} />}
                  loading={verifyingRecipient}
                  onClick={handleVerifyRecipient}
                  className="shrink-0"
                >
                  Verify Recipient
                </Button>
              </div>

              {verifiedRecipient ? (
                verifiedRecipient.accountStatus === 'active' ? (
                  <div
                    role="status"
                    aria-label="Verified Beneficiary Details"
                    className="rounded-2xl border border-mockstra-success/35 bg-mockstra-success-bg/70 p-4 text-xs"
                  >
                    <div className="mb-3 flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 font-extrabold text-[#1A6B4B]">
                        <CheckCircle2 size={16} />
                        <span>Verified Beneficiary: {verifiedRecipient.recipientName}</span>
                      </div>
                      <Badge tone="success">Active</Badge>
                    </div>
                    <dl className="space-y-1.5 text-mockstra-ink">
                      <div className="flex items-center justify-between gap-2">
                        <dt className="shrink-0 font-semibold text-mockstra-secondary">Beneficiary Name</dt>
                        <dd className="min-w-0 break-words text-right font-bold">{verifiedRecipient.recipientName}</dd>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <dt className="shrink-0 font-semibold text-mockstra-secondary">Account Number</dt>
                        <dd className="min-w-0 break-all text-right font-mono font-bold">{verifiedMaskedAcc}</dd>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <dt className="shrink-0 font-semibold text-mockstra-secondary">Mock IFSC</dt>
                        <dd className="min-w-0 text-right font-mono font-bold">{verifiedRecipient.mockIfscCode}</dd>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <dt className="shrink-0 font-semibold text-mockstra-secondary">Email</dt>
                        <dd className="min-w-0 break-all text-right font-semibold">{verifiedRecipient.recipientEmailMasked}</dd>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <dt className="shrink-0 font-semibold text-mockstra-secondary">Account Status</dt>
                        <dd className="font-bold text-mockstra-success">Active</dd>
                      </div>
                    </dl>
                  </div>
                ) : (
                  <div
                    role="status"
                    className="rounded-2xl border border-mockstra-danger/40 bg-mockstra-danger/10 p-4 text-xs text-mockstra-danger"
                  >
                    <p className="inline-flex items-center gap-1.5 font-bold">
                      <ShieldAlert size={14} />
                      Recipient Account Deactivated ({verifiedRecipient.recipientName})
                    </p>
                    <p className="mt-1 font-mono">
                      {verifiedMaskedAcc} ({verifiedRecipient.mockIfscCode}) • Status: Deactivated
                    </p>
                    <p className="mt-1">Transfers to deactivated accounts are blocked.</p>
                  </div>
                )
              ) : (
                <div className="rounded-2xl border border-dashed border-mockstra-border bg-mockstra-bg-alt/40 p-4 text-xs text-mockstra-muted">
                  <p className="inline-flex items-center gap-1.5 font-semibold">
                    <CheckCircle2 size={14} />
                    Enter beneficiary 16-digit account number & Mock IFSC, then click Verify Recipient.
                  </p>
                </div>
              )}
            </section>

            {/* Column 3: Manual Transfer Amount (INR) & Optional Description */}
            <section className="min-w-0 space-y-4 rounded-2xl border border-mockstra-border/70 bg-mockstra-bg-alt/40 p-4 xl:col-span-4">
              <h3 className="text-xs font-extrabold uppercase tracking-wider text-mockstra-muted">
                Amount & Remark
              </h3>

              <Input
                label="Transfer Amount (₹)"
                name="amountRupees"
                type="text"
                inputMode="decimal"
                placeholder="e.g. 2500 or 1500.50"
                leftIcon={<IndianRupee size={15} />}
                value={amountInput}
                error={parsedAmount.error ?? undefined}
                helperText="Enter exact INR amount (up to 2 decimal places for paise)."
                onChange={(e) => handleAmountChange(e.target.value)}
              />

              <div>
                <label className="mb-1.5 block text-xs font-semibold text-mockstra-ink">
                  Amount in Words
                </label>
                <div
                  data-testid="transfer-amount-words"
                  className="min-h-[54px] rounded-xl border border-mockstra-border bg-white px-3 py-2.5 text-xs font-semibold text-mockstra-ink"
                >
                  {amountWords}
                </div>
              </div>

              <Input
                label="Transaction Description (Optional)"
                name="description"
                placeholder="Optional remark (leave blank if none)"
                maxLength={200}
                value={description}
                onChange={(e) => {
                  setCommittedTx(null);
                  setDescription(e.target.value);
                }}
                rightAdornment={
                  description.length > 0 && !submitting ? (
                    <button
                      type="button"
                      aria-label="Clear transaction description"
                      onClick={() => {
                        setCommittedTx(null);
                        setDescription('');
                      }}
                      className="inline-flex h-6 w-6 items-center justify-center rounded-full text-mockstra-muted transition hover:bg-mockstra-bg-alt hover:text-mockstra-ink"
                    >
                      <X size={14} />
                    </button>
                  ) : undefined
                }
              />
            </section>
          </div>
        </WatermarkCard>

        <div className="flex flex-col items-center gap-4">
          <Button
            type="submit"
            variant="gradient"
            size="lg"
            loading={submitting}
            disabled={
              isAccountDeactivated ||
              submitting ||
              Boolean(verifiedRecipient && verifiedRecipient.accountStatus !== 'active')
            }
          >
            Complete Money Transfer
          </Button>

          {committedTx && (
            <div className="w-full space-y-4">
              <AlertBanner
                tone="success"
                title="Successfully Transferred"
                message={`Your account (${committedTx.maskedSenderAccount ?? maskedSenderAcc}) has been debited by ${formatInrFromPaise(committedTx.amountPaise)}. ${committedTx.beneficiaryName ?? committedTx.counterpartyName ?? 'Beneficiary'} (${committedTx.maskedBeneficiaryAccount ?? committedTx.counterpartyAccountNumber ?? ''}) has been credited by ${formatInrFromPaise(committedTx.amountPaise)}.`}
              />

              <WatermarkCard className="p-5 sm:p-6">
                <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-mockstra-border/70 pb-3">
                  <div>
                    <h3 className="text-base font-extrabold text-mockstra-ink">
                      Transfer Receipt Preview
                    </h3>
                    <p className="text-xs text-mockstra-muted">
                      Recorded on {formatIsoDateDisplay(committedTx.valueDate)}
                    </p>
                  </div>
                  <Badge tone="success">{committedTx.status.toUpperCase()}</Badge>
                </div>

                <dl className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-3">
                  <div>
                    <dt className="font-semibold text-mockstra-muted">Transaction ID</dt>
                    <dd className="mt-0.5 font-mono font-bold text-mockstra-ink">
                      {committedTx.transactionUid}
                    </dd>
                  </div>
                  <div>
                    <dt className="font-semibold text-mockstra-muted">Transfer Pair ID</dt>
                    <dd className="mt-0.5 font-mono font-bold text-mockstra-ink">
                      {committedTx.transferPairId ?? '—'}
                    </dd>
                  </div>
                  <div>
                    <dt className="font-semibold text-mockstra-muted">Amount Transferred</dt>
                    <dd className="mt-0.5 font-extrabold text-mockstra-ink tabular-nums">
                      {formatInrFromPaise(committedTx.amountPaise)}
                    </dd>
                  </div>
                  <div>
                    <dt className="font-semibold text-mockstra-muted">From (Sender)</dt>
                    <dd className="mt-0.5 font-bold text-mockstra-ink">
                      {committedTx.senderName ?? profile?.fullName ?? 'Account Holder'} (
                      {committedTx.maskedSenderAccount ?? maskedSenderAcc})
                    </dd>
                  </div>
                  <div>
                    <dt className="font-semibold text-mockstra-muted">To (Beneficiary)</dt>
                    <dd className="mt-0.5 font-bold text-mockstra-ink">
                      {committedTx.beneficiaryName ?? committedTx.counterpartyName ?? 'Beneficiary'} (
                      {committedTx.maskedBeneficiaryAccount ??
                        committedTx.counterpartyAccountNumber ??
                        '—'}
                      )
                    </dd>
                  </div>
                  <div>
                    <dt className="font-semibold text-mockstra-muted">Closing Balance</dt>
                    <dd className="mt-0.5 font-extrabold text-mockstra-success tabular-nums">
                      {formatInrFromPaise(committedTx.balanceAfterPaise)}
                    </dd>
                  </div>
                  <div className="sm:col-span-2">
                    <dt className="font-semibold text-mockstra-muted">Amount in Words</dt>
                    <dd className="mt-0.5 font-semibold text-mockstra-ink">
                      {committedTx.amountInWords}
                    </dd>
                  </div>
                  <div>
                    <dt className="font-semibold text-mockstra-muted">Description</dt>
                    <dd className="mt-0.5 font-semibold text-mockstra-ink">
                      {committedTx.description || '—'}
                    </dd>
                  </div>
                </dl>

                <div className="no-print mt-5 flex flex-wrap items-center gap-2 border-t border-mockstra-border/70 pt-4">
                  <Button
                    type="button"
                    variant="gradient"
                    size="sm"
                    leftIcon={<Printer size={14} />}
                    onClick={() => setReceiptOpen(true)}
                  >
                    View / Download Receipt
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    leftIcon={<Download size={14} />}
                    onClick={handleDownloadPdf}
                  >
                    Download PDF
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    leftIcon={<Printer size={14} />}
                    onClick={() => window.print()}
                  >
                    Print Receipt
                  </Button>
                </div>
              </WatermarkCard>
            </div>
          )}
        </div>
      </form>

      <ReceiptModal
        open={receiptOpen}
        onClose={() => setReceiptOpen(false)}
        transaction={committedTx}
        accountHolderName={committedTx?.senderName ?? profile?.fullName}
        accountNumberMasked={committedTx?.maskedSenderAccount ?? maskedSenderAcc}
        onDownloadPdf={committedTx ? handleDownloadPdf : undefined}
      />
    </BankingLayout>
  );
}

function DateSplitInputs({
  label,
  day,
  month,
  year,
  onChange,
}: {
  label: string;
  day: string;
  month: string;
  year: string;
  onChange: (part: 'day' | 'month' | 'year', value: string) => void;
}) {
  return (
    <div>
      <span className="mb-1.5 block text-xs font-semibold text-mockstra-ink">{label}</span>
      <div className="flex items-center gap-1.5">
        <Input
          aria-label="transfer day"
          placeholder="DD"
          maxLength={2}
          inputMode="numeric"
          value={day}
          onChange={(e) => onChange('day', e.target.value.replace(/\D/g, '').slice(0, 2))}
          className="text-center font-mono text-xs"
        />
        <span className="font-bold text-mockstra-muted">/</span>
        <Input
          aria-label="transfer month"
          placeholder="MM"
          maxLength={2}
          inputMode="numeric"
          value={month}
          onChange={(e) => onChange('month', e.target.value.replace(/\D/g, '').slice(0, 2))}
          className="text-center font-mono text-xs"
        />
        <span className="font-bold text-mockstra-muted">/</span>
        <Input
          aria-label="transfer year"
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
