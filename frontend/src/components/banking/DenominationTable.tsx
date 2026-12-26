import { DENOMINATION_VALUES_RUPEES, type DenominationCounts, type DenominationRupee } from '@/types';
import {
  calculateDenominationTotalPaise,
  formatInrFromPaise,
  paiseToIndianWords,
} from '@/utils/currency';

export interface DenominationTableProps {
  counts: DenominationCounts;
  onChange: (next: DenominationCounts) => void;
  includeOneRupee?: boolean;
  readOnly?: boolean;
  showTotalRow?: boolean;
  showAmountInWords?: boolean;
  compact?: boolean;
  error?: string;
}

/**
 * Single reusable cash denomination engine shared across Deposit, Withdrawal,
 * ATM Deposit, ATM Withdrawal, and Money Transfer.
 * Rejects negative and fractional note counts; computes totals in integer paise.
 */
export function DenominationTable({
  counts,
  onChange,
  includeOneRupee = false,
  readOnly = false,
  showTotalRow = true,
  showAmountInWords = true,
  compact = false,
  error,
}: DenominationTableProps) {
  const rows: DenominationRupee[] = DENOMINATION_VALUES_RUPEES.filter(
    (d) => d !== 1 || includeOneRupee
  );
  const totalPaise = calculateDenominationTotalPaise(counts, includeOneRupee);
  const amountWords = paiseToIndianWords(totalPaise);

  const handleCountChange = (denom: DenominationRupee, raw: string) => {
    if (readOnly) return;
    const trimmed = raw.trim();
    if (trimmed === '') {
      onChange({ ...counts, [denom]: 0 });
      return;
    }
    // Reject negative signs, decimals, and non-digit characters
    if (!/^\d+$/.test(trimmed)) return;
    const parsed = Number.parseInt(trimmed, 10);
    if (!Number.isSafeInteger(parsed) || parsed < 0 || parsed > 100_000) return;
    onChange({ ...counts, [denom]: parsed });
  };

  const cellPad = compact ? 'px-2 py-1' : 'px-3 py-1.5';

  return (
    <div className="w-full space-y-2">
      <div className="overflow-hidden rounded-xl border border-mockstra-border bg-white">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-mockstra-border bg-mockstra-bg-alt text-mockstra-secondary">
              <th className={`${cellPad} text-left font-bold`}>Cash Notes</th>
              <th className={`${cellPad} w-24 text-center font-bold`}>Count</th>
              <th className={`${cellPad} text-right font-bold`}>Amount</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-mockstra-border/60">
            {rows.map((denom) => {
              const count = counts[denom] ?? 0;
              const linePaise = denom * 100 * count;
              return (
                <tr key={denom} className="hover:bg-mockstra-bg-alt/40">
                  <td className={`${cellPad} font-semibold text-mockstra-ink tabular-nums`}>
                    ₹{denom}
                  </td>
                  <td className={`${cellPad} text-center`}>
                    {readOnly ? (
                      <span className="font-semibold tabular-nums text-mockstra-ink">{count}</span>
                    ) : (
                      <input
                        type="text"
                        inputMode="numeric"
                        aria-label={`Count for ₹${denom} notes`}
                        value={count === 0 ? '' : String(count)}
                        placeholder="0"
                        onChange={(e) => handleCountChange(denom, e.target.value)}
                        className="h-7 w-16 rounded-md border border-mockstra-border bg-white px-2 text-center text-xs font-semibold tabular-nums text-mockstra-ink focus:border-mockstra-periwinkle focus:outline-none focus:ring-2 focus:ring-mockstra-periwinkle/25"
                      />
                    )}
                  </td>
                  <td
                    className={`${cellPad} text-right font-semibold tabular-nums text-mockstra-ink`}
                    data-testid={`denom-amount-${denom}`}
                  >
                    {formatInrFromPaise(linePaise)}
                  </td>
                </tr>
              );
            })}
          </tbody>
          {showTotalRow && (
            <tfoot>
              <tr className="border-t-2 border-mockstra-border bg-mockstra-gradient-soft font-bold text-mockstra-ink">
                <td className={`${cellPad} text-left`} colSpan={2}>
                  Total
                </td>
                <td
                  className={`${cellPad} text-right text-sm tabular-nums`}
                  data-testid="denom-total"
                >
                  {formatInrFromPaise(totalPaise)}
                </td>
              </tr>
            </tfoot>
          )}
        </table>
      </div>

      {showAmountInWords && (
        <div className="rounded-xl border border-mockstra-border bg-mockstra-bg-alt/70 px-3 py-2">
          <div className="text-[10px] font-bold uppercase tracking-wide text-mockstra-muted">
            Amount in Words
          </div>
          <p
            className="mt-0.5 text-xs font-semibold text-mockstra-ink"
            data-testid="denom-amount-words"
          >
            {amountWords}
          </p>
        </div>
      )}

      {error && (
        <p role="alert" className="text-xs font-medium text-mockstra-danger">
          {error}
        </p>
      )}
    </div>
  );
}
