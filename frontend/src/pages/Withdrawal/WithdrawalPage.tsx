import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Wand2 } from 'lucide-react';
import { ReceiptModal, maskAccountNumber } from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useNotifications } from '@/context/NotificationContext';
import { useToast } from '@/context/ToastContext';
import { useIdempotencyKey } from '@/hooks/useIdempotencyKey';
import { BankingLayout } from '@/layouts/BankingLayout';
import { ApiRequestError } from '@/services/apiClient';
import { transactionService } from '@/services/transactionService';
import type { DenominationCounts, Gender, LedgerTransaction } from '@/types';
import {
  calculateDenominationTotalPaise,
  createEmptyDenominationCounts,
  formatInrFromPaise,
} from '@/utils/currency';
import { dmyToIso, getTodayIsoDate, isoToDmy } from '@/utils/dates';
import { accountNumberSchema, mockIfscSchema } from '@/utils/validation';
import { TransactionSlipScaffold } from '../Transactions/TransactionSlipScaffold';

/** Screen 11: Cash Withdrawal with sufficient-balance enforcement & atomic debit. */
export function WithdrawalPage() {
  const { profile, account, dashboardSummary, refreshAccountData } = useAuth();
  const { refreshNotifications } = useNotifications();
  const { pushToast } = useToast();
  const { idempotencyKey, rotateKey } = useIdempotencyKey();

  const entryMode: 'auto' = 'auto';
  const [dateParts, setDateParts] = useState(() => isoToDmy(getTodayIsoDate()));
  const [manualName, setManualName] = useState('');
  const [manualEmail, setManualEmail] = useState('');
  const [manualGender, setManualGender] = useState<Gender | ''>('');
  const [manualAccDigits, setManualAccDigits] = useState('');
  const [manualIfsc, setManualIfsc] = useState('');

  const [counts, setCounts] = useState<DenominationCounts>(createEmptyDenominationCounts);
  const [description, setDescription] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const submitInFlightRef = useRef(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [committedTx, setCommittedTx] = useState<LedgerTransaction | null>(null);
  const [receiptOpen, setReceiptOpen] = useState(false);

  useEffect(() => {
    if (entryMode === 'auto' && profile && account) {
      setManualName(profile.fullName);
      setManualEmail(profile.email);
      setManualGender(profile.gender);
      setManualAccDigits(account.accountNumber);
      setManualIfsc(account.mockIfscCode);
    }
  }, [entryMode, profile, account]);

  const totalPaise = calculateDenominationTotalPaise(counts, true);
  const availableBalancePaise = dashboardSummary?.kpis.balancePaise ?? account?.balancePaise ?? 0;
  const isAuto = entryMode === 'auto';
  const activeName = isAuto ? profile?.fullName ?? '' : manualName;
  const activeEmail = isAuto ? profile?.email ?? '' : manualEmail;
  const activeGender: Gender | '' = isAuto ? profile?.gender ?? '' : manualGender;
  const activeAcc = isAuto ? account?.accountNumber ?? '' : manualAccDigits;
  const activeIfsc = isAuto ? account?.mockIfscCode ?? '' : manualIfsc;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (submitInFlightRef.current || submitting) {
      return;
    }
    setErrorMsg(null);

    const isoDate = dmyToIso(dateParts.day, dateParts.month, dateParts.year);
    if (!isoDate) {
      setErrorMsg('Enter a valid withdrawal date (DD / MM / YYYY).');
      return;
    }

    const parsedAcc = accountNumberSchema.safeParse(activeAcc);
    if (!parsedAcc.success) {
      setErrorMsg('Enter your valid 16-digit Mockstra Account Number.');
      return;
    }

    const parsedIfsc = mockIfscSchema.safeParse(activeIfsc.toUpperCase());
    if (!parsedIfsc.success) {
      setErrorMsg('Enter a valid 11-character Mockstra IFSC code (e.g., MOCK0000001).');
      return;
    }

    if (totalPaise <= 0) {
      setErrorMsg('Enter at least one currency note count to withdraw.');
      return;
    }

    if (totalPaise > availableBalancePaise) {
      setErrorMsg(
        `Insufficient balance. Requested ${formatInrFromPaise(totalPaise)} exceeds available ${formatInrFromPaise(availableBalancePaise)}.`
      );
      return;
    }

    submitInFlightRef.current = true;
    setSubmitting(true);
    try {
      const tx = await transactionService.withdraw(
        {
          valueDate: isoDate,
          entryMode,
          accountNumber: parsedAcc.data,
          mockIfscCode: parsedIfsc.data,
          denominations: counts,
          description: description.trim(),
        },
        idempotencyKey
      );
      setCommittedTx(tx);
      setCounts(createEmptyDenominationCounts());
      setDescription('');
      rotateKey();
      await Promise.all([refreshAccountData(), refreshNotifications()]);
      pushToast('success', `${formatInrFromPaise(tx.amountPaise)} withdrawn successfully.`);
    } catch (err) {
      setCommittedTx(null);
      setErrorMsg(
        err instanceof ApiRequestError ? err.message : 'Cash withdrawal transaction failed.'
      );
    } finally {
      submitInFlightRef.current = false;
      setSubmitting(false);
    }
  };

  return (
    <BankingLayout>
      <TransactionSlipScaffold
        moduleKind="withdraw"
        moduleTitle="Cash Withdrawal"
        formTitle="Withdrawal Form"
        topRightSlot={
          <div className="flex flex-wrap items-center gap-3">
            <span className="rounded-full border border-mockstra-border bg-mockstra-bg-alt px-3.5 py-1 text-xs font-bold text-mockstra-ink">
              Available Balance: {formatInrFromPaise(availableBalancePaise)}
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-mockstra-gradient px-3.5 py-1.5 text-xs font-bold text-mockstra-ink shadow-soft">
              <Wand2 size={13} />
              Auto
            </span>
          </div>
        }
        profile={profile}
        account={account}
        dobParts={dateParts}
        onDatePartChange={(part, val) => setDateParts((p) => ({ ...p, [part]: val }))}
        slipCustomerName={activeName}
        onSlipCustomerNameChange={setManualName}
        slipEmail={activeEmail}
        onSlipEmailChange={setManualEmail}
        slipGender={activeGender}
        onSlipGenderChange={setManualGender}
        editableIdentityFields={false}
        accountNumberDigits={activeAcc}
        onAccountNumberDigitsChange={setManualAccDigits}
        accountNumberEditable={false}
        mockIfscCode={activeIfsc}
        onMockIfscChange={setManualIfsc}
        mockIfscEditable={false}
        counts={counts}
        onCountsChange={(next) => {
          setCommittedTx(null);
          setCounts(next);
        }}
        totalPaise={totalPaise}
        description={description}
        onDescriptionChange={setDescription}
        submitLabel="Complete Withdrawal Transaction"
        submitting={submitting}
        onSubmit={handleSubmit}
        errorMsg={errorMsg}
        successBadgeText={committedTx ? 'Successfully Withdrawn' : null}
        committedTx={committedTx}
        onOpenReceipt={() => setReceiptOpen(true)}
      />

      <ReceiptModal
        open={receiptOpen}
        onClose={() => setReceiptOpen(false)}
        transaction={committedTx}
        accountHolderName={profile?.fullName}
        accountNumberMasked={maskAccountNumber(account?.accountNumber) ?? undefined}
        onDownloadPdf={
          committedTx
            ? () =>
                void transactionService
                  .downloadReceiptPdf(committedTx.transactionUid)
                  .catch((err) =>
                    pushToast(
                      'error',
                      err instanceof ApiRequestError ? err.message : 'Could not download PDF receipt.'
                    )
                  )
            : undefined
        }
      />
    </BankingLayout>
  );
}
