import { Download, Printer } from 'lucide-react';
import type { LedgerTransaction } from '@/types';
import { formatInrFromPaise } from '@/utils/currency';
import { formatIsoDateDisplay, formatTimestampDisplay } from '@/utils/dates';
import { Modal } from '@/components/ui/Modal';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Feedback';
import { BankIcon } from '@/components/brand/BankIcon';

export interface ReceiptModalProps {
  open: boolean;
  onClose: () => void;
  transaction: LedgerTransaction | null;
  accountNumberMasked?: string;
  accountHolderName?: string;
  onDownloadPdf?: () => void;
}

const TX_TITLES: Record<LedgerTransaction['txType'], string> = {
  deposit: 'Cash Deposit',
  withdrawal: 'Cash Withdrawal',
  atm_deposit: 'ATM Deposit',
  atm_withdrawal: 'ATM Withdrawal',
  transfer_sent: 'Money Transfer (Sent)',
  transfer_received: 'Money Transfer (Received)',
  adjustment: 'Account Adjustment',
  reversal: 'Transaction Reversal',
};

/** Mask any full or pre-masked account number cleanly to •••• •••• •••• <last4>. */
export function maskAccountNumber(value?: string | null): string | null {
  if (!value) return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  const digits = trimmed.replace(/\D/g, '');
  if (digits.length >= 4) {
    return `•••• •••• •••• ${digits.slice(-4)}`;
  }
  return trimmed;
}

/**
 * Printable receipt modal for committed backend ledger transactions.
 * Never exposes sensitive PINs, passwords, or unmasked full account/card numbers.
 */
export function ReceiptModal({
  open,
  onClose,
  transaction,
  accountNumberMasked,
  accountHolderName,
  onDownloadPdf,
}: ReceiptModalProps) {
  if (!transaction) return null;

  const isTransferSent = transaction.txType === 'transfer_sent';
  const isTransferReceived = transaction.txType === 'transfer_received';
  const isCredit = transaction.direction === 'credit';
  const maskedOwnAccount = maskAccountNumber(accountNumberMasked);
  const maskedCounterpartyAccount = maskAccountNumber(transaction.counterpartyAccountNumber);
  const cleanDescription = transaction.description?.trim() ?? '';
  const holderName = accountHolderName?.trim() || '';

  const confirmationLabel = isTransferSent
    ? 'DEBIT CONFIRMED — Amount Debited from Sender'
    : isTransferReceived
      ? 'CREDIT CONFIRMED — Amount Credited to Beneficiary'
      : isCredit
        ? 'CREDIT CONFIRMED — Amount Credited to Account'
        : 'DEBIT CONFIRMED — Amount Debited from Account';

  const rows: Array<[string, string] | null> = [
    ['Transaction ID', transaction.transactionUid],
    ['Value Date', formatIsoDateDisplay(transaction.valueDate)],
    ['Date & Time', formatTimestampDisplay(transaction.createdAt)],
    ['Debit / Credit', isCredit ? 'Credit (Amount Credited)' : 'Debit (Amount Debited)'],
    ['Channel', transaction.channel.replace(/_/g, ' ')],
  ];

  if (isTransferSent) {
    rows.push(
      ['Sender Name', holderName || 'Verified Account Holder'],
      maskedOwnAccount ? ['Sender Account', maskedOwnAccount] : null,
      transaction.counterpartyName ? ['Beneficiary Name', transaction.counterpartyName] : null,
      maskedCounterpartyAccount ? ['Beneficiary Account', maskedCounterpartyAccount] : null,
      transaction.counterpartyIfsc ? ['Beneficiary Mock IFSC', transaction.counterpartyIfsc] : null
    );
  } else if (isTransferReceived) {
    rows.push(
      transaction.counterpartyName ? ['Sender Name', transaction.counterpartyName] : null,
      maskedCounterpartyAccount ? ['Sender Account', maskedCounterpartyAccount] : null,
      transaction.counterpartyIfsc ? ['Sender Mock IFSC', transaction.counterpartyIfsc] : null,
      ['Beneficiary Name', holderName || 'Verified Account Holder'],
      maskedOwnAccount ? ['Beneficiary Account', maskedOwnAccount] : null
    );
  } else {
    rows.push(
      holderName ? ['Account Holder', holderName] : null,
      maskedOwnAccount ? ['Account Number', maskedOwnAccount] : null,
      transaction.counterpartyName ? ['Counterparty', transaction.counterpartyName] : null,
      maskedCounterpartyAccount ? ['Counterparty Account', maskedCounterpartyAccount] : null,
      transaction.counterpartyIfsc ? ['Mock IFSC', transaction.counterpartyIfsc] : null
    );
  }

  if (cleanDescription) {
    rows.push(['Description', cleanDescription]);
  }
  rows.push(['Balance After', formatInrFromPaise(transaction.balanceAfterPaise)]);

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Transaction Receipt"
      subtitle="Mockstra Bank — Simulated Digital Banking Ledger"
      size="md"
      footer={
        <div className="no-print flex flex-wrap gap-2">
          <Button variant="secondary" size="sm" leftIcon={<Printer size={14} />} onClick={() => window.print()}>
            Print
          </Button>
          {onDownloadPdf && (
            <Button variant="gradient" size="sm" leftIcon={<Download size={14} />} onClick={onDownloadPdf}>
              Download PDF
            </Button>
          )}
        </div>
      }
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-mockstra-border pb-3">
          <div className="flex items-center gap-2.5">
            <BankIcon size={28} color="gradient" />
            <div>
              <div className="text-sm font-extrabold text-mockstra-ink">Mockstra Bank</div>
              <div className="text-[11px] text-mockstra-muted">Simulation Receipt</div>
            </div>
          </div>
          <Badge tone={transaction.status === 'completed' ? 'success' : 'warning'}>
            {transaction.status.toUpperCase()}
          </Badge>
        </div>

        <div className="rounded-xl bg-mockstra-gradient-soft p-4 text-center">
          <div className="text-[11px] font-bold uppercase tracking-wide text-mockstra-secondary">
            {TX_TITLES[transaction.txType] ?? transaction.txType.replace(/_/g, ' ')} ({transaction.direction})
          </div>
          <div className="mt-1 text-2xl font-extrabold text-mockstra-ink tabular-nums">
            {formatInrFromPaise(transaction.amountPaise)}
          </div>
          <div className="mt-1 text-xs font-medium text-mockstra-secondary">
            {transaction.amountInWords}
          </div>
          <div className="mt-2 inline-flex rounded-full bg-white/85 px-3 py-1 text-[11px] font-bold text-mockstra-ink">
            {confirmationLabel}
          </div>
        </div>

        <dl className="divide-y divide-mockstra-border/70 text-xs">
          {rows
            .filter((row): row is [string, string] => row !== null)
            .map(([k, v]) => (
              <div key={k} className="flex items-start justify-between gap-4 py-2">
                <dt className="shrink-0 font-medium text-mockstra-secondary">{k}</dt>
                <dd className="max-w-[65%] break-words text-right font-semibold text-mockstra-ink tabular-nums">
                  {v}
                </dd>
              </div>
            ))}
        </dl>

        <p className="text-center text-[10px] text-mockstra-muted">
          No sensitive card PINs, passwords, or full unmasked account/card numbers are displayed on receipts.
        </p>
      </div>
    </Modal>
  );
}
