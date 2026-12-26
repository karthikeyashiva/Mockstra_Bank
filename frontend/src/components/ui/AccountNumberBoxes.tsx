import { useRef, type ClipboardEvent, type KeyboardEvent } from 'react';

export interface AccountNumberBoxesProps {
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  readOnly?: boolean;
  label?: string;
  error?: string;
}

const TOTAL_BOXES = 16;

/**
 * Exact 16-digit Mockstra Bank account number boxes (482916375028XXXX).
 * Resolves PDF p.10–11 box-count discrepancy to strictly 16 numeric boxes.
 */
export function AccountNumberBoxes({
  value,
  onChange,
  disabled = false,
  readOnly = false,
  label = 'Account Number',
  error,
}: AccountNumberBoxesProps) {
  const inputRefs = useRef<Array<HTMLInputElement | null>>([]);
  const digits = value.replace(/\D/g, '').slice(0, TOTAL_BOXES);

  const updateAt = (index: number, nextDigit: string) => {
    const arr = Array.from({ length: TOTAL_BOXES }, (_, i) => digits[i] ?? '');
    arr[index] = nextDigit;
    onChange(arr.join('').replace(/\s+/g, ''));
  };

  const handleKeyDown = (index: number, e: KeyboardEvent<HTMLInputElement>) => {
    if (readOnly || disabled) return;
    if (e.key === 'Backspace' && !digits[index] && index > 0) {
      inputRefs.current[index - 1]?.focus();
    } else if (e.key === 'ArrowLeft' && index > 0) {
      inputRefs.current[index - 1]?.focus();
    } else if (e.key === 'ArrowRight' && index < TOTAL_BOXES - 1) {
      inputRefs.current[index + 1]?.focus();
    }
  };

  const handlePaste = (e: ClipboardEvent<HTMLInputElement>) => {
    if (readOnly || disabled) return;
    const pasted = e.clipboardData.getData('text').replace(/\D/g, '').slice(0, TOTAL_BOXES);
    if (pasted) {
      e.preventDefault();
      onChange(pasted);
      const focusIdx = Math.min(pasted.length, TOTAL_BOXES - 1);
      inputRefs.current[focusIdx]?.focus();
    }
  };

  return (
    <div className="w-full">
      {label && (
        <div className="mb-1.5 flex items-center justify-between">
          <span className="text-xs font-semibold text-mockstra-ink">{label}</span>
          <span className="text-[10px] font-medium text-mockstra-muted">16 digits</span>
        </div>
      )}
      <div
        role="group"
        aria-label={`${label} (16 digits)`}
        className="account-number-grid"
      >
        {Array.from({ length: TOTAL_BOXES }, (_, idx) => (
          <input
            key={idx}
            ref={(el) => {
              inputRefs.current[idx] = el;
            }}
            type="text"
            inputMode="numeric"
            maxLength={1}
            readOnly={readOnly}
            disabled={disabled}
            aria-label={`Account digit ${idx + 1}`}
            value={digits[idx] ?? ''}
            onPaste={handlePaste}
            onKeyDown={(e) => handleKeyDown(idx, e)}
            onChange={(e) => {
              const d = e.target.value.replace(/\D/g, '').slice(-1);
              updateAt(idx, d);
              if (d && idx < TOTAL_BOXES - 1) {
                inputRefs.current[idx + 1]?.focus();
              }
            }}
            className={`h-8 w-full min-w-0 rounded-md border text-center text-xs font-bold tabular-nums transition focus:border-mockstra-periwinkle focus:outline-none focus:ring-2 focus:ring-mockstra-periwinkle/25 ${
              error ? 'border-mockstra-danger' : 'border-mockstra-border'
            } ${
              readOnly || disabled
                ? 'bg-mockstra-bg-alt text-mockstra-ink'
                : 'bg-white text-mockstra-ink'
            } ${idx === 11 ? 'border-r-2 border-r-mockstra-purple/60' : ''}`}
          />
        ))}
      </div>
      {error && (
        <p role="alert" className="mt-1 text-xs font-medium text-mockstra-danger">
          {error}
        </p>
      )}
    </div>
  );
}
