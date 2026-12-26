import { Check, X } from 'lucide-react';
import { evaluatePasswordStrength } from '@/utils/validation';

export interface PasswordStrengthBarProps {
  password: string;
  showChecklist?: boolean;
}

const BAR_COLORS: Record<number, string> = {
  0: 'bg-mockstra-border',
  1: 'bg-mockstra-danger',
  2: 'bg-mockstra-warning',
  3: 'bg-mockstra-periwinkle',
  4: 'bg-mockstra-success',
};

export function PasswordStrengthBar({
  password,
  showChecklist = true,
}: PasswordStrengthBarProps) {
  const result = evaluatePasswordStrength(password);

  if (!password) {
    return (
      <p className="mt-1 text-[11px] text-mockstra-muted">
        Minimum 12 characters with uppercase, lowercase, number, and special character.
      </p>
    );
  }

  return (
    <div className="mt-1.5 space-y-1.5">
      <div className="flex items-center gap-2">
        <div className="grid flex-1 grid-cols-4 gap-1">
          {[1, 2, 3, 4].map((step) => (
            <div
              key={step}
              className={`h-1.5 rounded-full transition-colors ${
                step <= result.score ? BAR_COLORS[result.score] : 'bg-mockstra-border'
              }`}
            />
          ))}
        </div>
        <span
          className={`text-[11px] font-semibold ${
            result.isStrong
              ? 'text-mockstra-success'
              : result.score <= 1
                ? 'text-mockstra-danger'
                : 'text-mockstra-warning'
          }`}
        >
          {result.label} password
        </span>
      </div>
      {showChecklist && (
        <ul className="grid grid-cols-2 gap-x-2 gap-y-0.5 text-[11px]">
          {[
            { ok: result.checks.minLength, text: '12+ chars' },
            { ok: result.checks.uppercase, text: 'Uppercase' },
            { ok: result.checks.lowercase, text: 'Lowercase' },
            { ok: result.checks.number, text: 'Number' },
            { ok: result.checks.special, text: 'Special char' },
          ].map((item) => (
            <li
              key={item.text}
              className={`flex items-center gap-1 ${
                item.ok ? 'text-mockstra-success' : 'text-mockstra-muted'
              }`}
            >
              {item.ok ? <Check size={11} /> : <X size={11} />}
              <span>{item.text}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
