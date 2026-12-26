import { useEffect, useRef, useState, type ClipboardEvent, type KeyboardEvent } from 'react';
import { Eye, EyeOff } from 'lucide-react';

export interface PinBoxesProps {
  length: 4 | 6;
  value: string;
  onChange: (value: string) => void;
  masked?: boolean;
  disabled?: boolean;
  label?: string;
  error?: string;
  ariaPrefix?: string;
}

/**
 * Reusable 4-digit ATM/Card PIN boxes (masked with 1 external right eye button) or 6-digit OTP boxes (0 eye buttons).
 */
export function PinBoxes({
  length,
  value,
  onChange,
  masked = true,
  disabled = false,
  label,
  error,
  ariaPrefix = 'Digit',
}: PinBoxesProps) {
  const refs = useRef<Array<HTMLInputElement | null>>([]);
  const [revealed, setRevealed] = useState(false);
  const digits = value.replace(/\D/g, '').slice(0, length);

  const [slots, setSlots] = useState<string[]>(() =>
    Array.from({ length }, (_, i) => digits[i] ?? '')
  );

  useEffect(() => {
    setSlots((prev) => {
      const joinedPrev = prev.join('');
      if (prev.length === length && joinedPrev === digits) {
        return prev;
      }
      return Array.from({ length }, (_, i) => digits[i] ?? '');
    });
  }, [digits, length]);

  const setDigit = (index: number, next: string) => {
    const nextSlots = Array.from({ length }, (_, i) => slots[i] ?? '');
    nextSlots[index] = next;
    setSlots(nextSlots);
    onChange(nextSlots.join(''));
  };

  const onKeyDown = (index: number, e: KeyboardEvent<HTMLInputElement>) => {
    if (disabled) return;
    if (e.key === 'Backspace' && !slots[index] && index > 0) {
      refs.current[index - 1]?.focus();
    } else if (e.key === 'ArrowLeft' && index > 0) {
      refs.current[index - 1]?.focus();
    } else if (e.key === 'ArrowRight' && index < length - 1) {
      refs.current[index + 1]?.focus();
    }
  };

  const onPaste = (e: ClipboardEvent<HTMLInputElement>) => {
    if (disabled) return;
    const pasted = e.clipboardData.getData('text').replace(/\D/g, '').slice(0, length);
    if (pasted) {
      e.preventDefault();
      setSlots(Array.from({ length }, (_, i) => pasted[i] ?? ''));
      onChange(pasted);
      refs.current[Math.min(pasted.length, length - 1)]?.focus();
    }
  };

  return (
    <div>
      {label && <span className="mb-1.5 block text-xs font-semibold text-mockstra-ink">{label}</span>}
      <div className="flex items-center gap-2" role="group" aria-label={label ?? `${length}-digit input`}>
        {Array.from({ length }, (_, idx) => (
          <input
            key={idx}
            ref={(el) => {
              refs.current[idx] = el;
            }}
            type={masked && !revealed ? 'password' : 'text'}
            inputMode="numeric"
            autoComplete={masked ? 'new-password' : 'one-time-code'}
            maxLength={1}
            disabled={disabled}
            aria-label={`${ariaPrefix} ${idx + 1}`}
            value={slots[idx] ?? ''}
            onPaste={onPaste}
            onKeyDown={(e) => onKeyDown(idx, e)}
            onChange={(e) => {
              const d = e.target.value.replace(/\D/g, '').slice(-1);
              setDigit(idx, d);
              if (d && idx < length - 1) {
                refs.current[idx + 1]?.focus();
              }
            }}
            className={`h-10 w-9 rounded-xl border text-center text-base font-bold shadow-soft transition focus:border-mockstra-periwinkle focus:outline-none focus:ring-2 focus:ring-mockstra-periwinkle/25 disabled:cursor-not-allowed disabled:bg-mockstra-bg-alt sm:h-11 sm:w-11 sm:text-lg ${
              error ? 'border-mockstra-danger' : 'border-mockstra-border bg-white'
            }`}
          />
        ))}
        {masked && (
          <button
            type="button"
            onClick={() => setRevealed((visible) => !visible)}
            disabled={disabled}
            aria-pressed={revealed}
            aria-label={revealed ? 'Hide PIN' : 'Show PIN'}
            className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-mockstra-border bg-white text-mockstra-muted shadow-soft transition hover:bg-mockstra-bg-alt hover:text-mockstra-ink disabled:cursor-not-allowed disabled:opacity-60 sm:h-11 sm:w-11"
          >
            {revealed ? <EyeOff size={18} /> : <Eye size={18} />}
          </button>
        )}
      </div>
      {error && (
        <p role="alert" className="mt-1 text-xs font-medium text-mockstra-danger">
          {error}
        </p>
      )}
    </div>
  );
}
