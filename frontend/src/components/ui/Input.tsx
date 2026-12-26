import { forwardRef, useId, useState, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from 'react';
import { Eye, EyeOff } from 'lucide-react';

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: string;
  helperText?: string;
  leftIcon?: ReactNode;
  rightAdornment?: ReactNode;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, error, helperText, leftIcon, rightAdornment, id, className = '', ...rest },
  ref
) {
  const autoId = useId();
  const inputId = id ?? autoId;

  return (
    <div className="w-full min-w-0">
      {label && (
        <label htmlFor={inputId} className="mb-1.5 block text-xs font-semibold text-mockstra-ink">
          {label}
          {rest.required && <span className="ml-0.5 text-mockstra-danger">*</span>}
        </label>
      )}
      <div
        className={`flex h-10 min-w-0 items-center gap-2 rounded-xl border bg-white px-3 transition focus-within:ring-2 ${
          error
            ? 'border-mockstra-danger focus-within:ring-mockstra-danger/20'
            : 'border-mockstra-border focus-within:border-mockstra-periwinkle focus-within:ring-mockstra-periwinkle/25'
        } ${rest.disabled ? 'bg-mockstra-bg-alt text-mockstra-muted' : ''}`}
      >
        {leftIcon && <span className="shrink-0 text-mockstra-muted">{leftIcon}</span>}
        <input
          ref={ref}
          id={inputId}
          aria-invalid={Boolean(error)}
          className={`w-full min-w-0 bg-transparent text-sm text-mockstra-ink placeholder:text-mockstra-muted focus:outline-none disabled:cursor-not-allowed ${className}`}
          {...rest}
        />
        {rightAdornment && <span className="shrink-0">{rightAdornment}</span>}
      </div>
      {error && (
        <p role="alert" className="mt-1 text-xs font-medium text-mockstra-danger">
          {error}
        </p>
      )}
      {!error && helperText && <p className="mt-1 text-xs text-mockstra-muted">{helperText}</p>}
    </div>
  );
});

export interface PasswordInputProps extends Omit<InputProps, 'type' | 'rightAdornment'> {
  revealAriaLabel?: string;
}

/**
 * Password field with a single external toggle eye button positioned immediately to the right
 * of the input border ([ Input Box ] [ Eye Icon ]), aligned vertically across breakpoints.
 */
export const PasswordInput = forwardRef<HTMLInputElement, PasswordInputProps>(function PasswordInput(
  {
    label,
    error,
    helperText,
    leftIcon,
    revealAriaLabel,
    id,
    className = '',
    autoComplete,
    disabled,
    required,
    ...rest
  },
  ref
) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const [visible, setVisible] = useState(false);

  const computedAriaLabel =
    revealAriaLabel ?? (visible ? 'Hide secret visibility' : 'Show secret visibility');

  return (
    <div className="w-full">
      {label && (
        <label htmlFor={inputId} className="mb-1.5 block text-xs font-semibold text-mockstra-ink">
          {label}
          {required && <span className="ml-0.5 text-mockstra-danger">*</span>}
        </label>
      )}
      <div className="flex items-center gap-2">
        <div
          className={`flex h-10 min-w-0 flex-1 items-center gap-2 rounded-xl border bg-white px-3 transition focus-within:ring-2 ${
            error
              ? 'border-mockstra-danger focus-within:ring-mockstra-danger/20'
              : 'border-mockstra-border focus-within:border-mockstra-periwinkle focus-within:ring-mockstra-periwinkle/25'
          } ${disabled ? 'bg-mockstra-bg-alt text-mockstra-muted' : ''}`}
        >
          {leftIcon && <span className="shrink-0 text-mockstra-muted">{leftIcon}</span>}
          <input
            ref={ref}
            id={inputId}
            type={visible ? 'text' : 'password'}
            autoComplete={autoComplete ?? 'new-password'}
            disabled={disabled}
            required={required}
            aria-invalid={Boolean(error)}
            className={`w-full min-w-0 bg-transparent text-sm text-mockstra-ink placeholder:text-mockstra-muted focus:outline-none disabled:cursor-not-allowed ${className}`}
            {...rest}
          />
        </div>
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          disabled={disabled}
          aria-pressed={visible}
          aria-label={computedAriaLabel}
          className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-mockstra-border bg-white text-mockstra-muted shadow-soft transition hover:bg-mockstra-bg-alt hover:text-mockstra-ink disabled:cursor-not-allowed disabled:opacity-60"
        >
          {visible ? <EyeOff size={17} /> : <Eye size={17} />}
        </button>
      </div>
      {error && (
        <p role="alert" className="mt-1 text-xs font-medium text-mockstra-danger">
          {error}
        </p>
      )}
      {!error && helperText && <p className="mt-1 text-xs text-mockstra-muted">{helperText}</p>}
    </div>
  );
});

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label?: string;
  error?: string;
  options: SelectOption[];
  placeholder?: string;
}

export function Select({
  label,
  error,
  options,
  placeholder,
  id,
  className = '',
  ...rest
}: SelectProps) {
  const autoId = useId();
  const selectId = id ?? autoId;

  return (
    <div className="w-full min-w-0">
      {label && (
        <label htmlFor={selectId} className="mb-1.5 block text-xs font-semibold text-mockstra-ink">
          {label}
          {rest.required && <span className="ml-0.5 text-mockstra-danger">*</span>}
        </label>
      )}
      <select
        id={selectId}
        aria-invalid={Boolean(error)}
        className={`h-10 w-full min-w-0 rounded-xl border bg-white px-3 text-sm text-mockstra-ink transition focus:border-mockstra-periwinkle focus:outline-none focus:ring-2 focus:ring-mockstra-periwinkle/25 disabled:cursor-not-allowed disabled:bg-mockstra-bg-alt ${
          error ? 'border-mockstra-danger' : 'border-mockstra-border'
        } ${className}`}
        {...rest}
      >
        {placeholder && (
          <option value="" disabled={rest.required}>
            {placeholder}
          </option>
        )}
        {options.map((opt) => (
          <option key={opt.value} value={opt.value} disabled={opt.disabled}>
            {opt.label}
          </option>
        ))}
      </select>
      {error && (
        <p role="alert" className="mt-1 text-xs font-medium text-mockstra-danger">
          {error}
        </p>
      )}
    </div>
  );
}

export interface CheckboxProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  disabled?: boolean;
  id?: string;
}

export function Checkbox({ checked, onChange, label, disabled, id }: CheckboxProps) {
  const autoId = useId();
  const inputId = id ?? autoId;

  return (
    <label
      htmlFor={inputId}
      className={`inline-flex max-w-full cursor-pointer select-none items-center gap-2 text-xs font-medium text-mockstra-secondary ${
        disabled ? 'cursor-not-allowed opacity-60' : ''
      }`}
    >
      <input
        id={inputId}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="h-4 w-4 shrink-0 rounded border-mockstra-border text-mockstra-purple-deep accent-[#A96AE8] focus:ring-mockstra-periwinkle"
      />
      <span className="min-w-0 break-words">{label}</span>
    </label>
  );
}

export interface RadioPillOption<T extends string> {
  value: T;
  label: string;
  icon?: ReactNode;
}

export interface RadioPillGroupProps<T extends string> {
  name: string;
  value: T | '';
  onChange: (val: T) => void;
  options: RadioPillOption<T>[];
  disabled?: boolean;
  label?: string;
}

export function RadioPillGroup<T extends string>({
  name,
  value,
  onChange,
  options,
  disabled = false,
  label,
}: RadioPillGroupProps<T>) {
  return (
    <div role="radiogroup" aria-label={label ?? name}>
      {label && <span className="mb-1.5 block text-xs font-semibold text-mockstra-ink">{label}</span>}
      <div className="flex flex-wrap gap-2">
        {options.map((opt) => {
          const active = value === opt.value;
          return (
            <button
              key={opt.value}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={disabled}
              onClick={() => onChange(opt.value)}
              className={`inline-flex h-9 items-center gap-1.5 rounded-full border px-4 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-60 ${
                active
                  ? 'border-transparent bg-mockstra-gradient-h text-mockstra-ink shadow-soft'
                  : 'border-mockstra-border bg-white text-mockstra-ink hover:bg-mockstra-bg-alt'
              }`}
            >
              {opt.icon}
              <span>{opt.label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export interface DateDobInputProps {
  day: string;
  month: string;
  year: string;
  onChange: (next: { day: string; month: string; year: string }) => void;
  label?: string;
  error?: string;
  disabled?: boolean;
}

/** DD / MM / YYYY split input matching PDF pages 4–6 and 10–11. */
export function DateDobInput({
  day,
  month,
  year,
  onChange,
  label,
  error,
  disabled = false,
}: DateDobInputProps) {
  const onlyDigits = (s: string, max: number) => s.replace(/\D/g, '').slice(0, max);

  const boxClass =
    'h-10 rounded-xl border border-mockstra-border bg-white text-center text-sm font-semibold text-mockstra-ink placeholder:font-normal placeholder:text-mockstra-muted focus:border-mockstra-periwinkle focus:outline-none focus:ring-2 focus:ring-mockstra-periwinkle/25 disabled:bg-mockstra-bg-alt';

  return (
    <div>
      {label && <span className="mb-1.5 block text-xs font-semibold text-mockstra-ink">{label}</span>}
      <div className="flex items-center gap-1.5">
        <div className="flex flex-col items-center">
          <input
            type="text"
            inputMode="numeric"
            placeholder="DD"
            aria-label={`${label ?? 'Date'} day`}
            value={day}
            disabled={disabled}
            onChange={(e) => onChange({ day: onlyDigits(e.target.value, 2), month, year })}
            className={`${boxClass} w-14`}
          />
          <span className="mt-0.5 text-[10px] text-mockstra-muted">Day</span>
        </div>
        <span className="mb-4 text-sm font-bold text-mockstra-muted">/</span>
        <div className="flex flex-col items-center">
          <input
            type="text"
            inputMode="numeric"
            placeholder="MM"
            aria-label={`${label ?? 'Date'} month`}
            value={month}
            disabled={disabled}
            onChange={(e) => onChange({ day, month: onlyDigits(e.target.value, 2), year })}
            className={`${boxClass} w-14`}
          />
          <span className="mt-0.5 text-[10px] text-mockstra-muted">Mon</span>
        </div>
        <span className="mb-4 text-sm font-bold text-mockstra-muted">/</span>
        <div className="flex flex-col items-center">
          <input
            type="text"
            inputMode="numeric"
            placeholder="YYYY"
            aria-label={`${label ?? 'Date'} year`}
            value={year}
            disabled={disabled}
            onChange={(e) => onChange({ day, month, year: onlyDigits(e.target.value, 4) })}
            className={`${boxClass} w-[4.5rem]`}
          />
          <span className="mt-0.5 text-[10px] text-mockstra-muted">Year</span>
        </div>
      </div>
      {error && (
        <p role="alert" className="mt-1 text-xs font-medium text-mockstra-danger">
          {error}
        </p>
      )}
    </div>
  );
}

export interface SegmentedOption<T extends string> {
  value: T;
  label: string;
  icon?: ReactNode;
}

export interface SegmentedToggleProps<T extends string> {
  value: T;
  onChange: (value: T) => void;
  options: [SegmentedOption<T>, SegmentedOption<T>, ...SegmentedOption<T>[]];
  ariaLabel: string;
  disabled?: boolean;
  size?: 'sm' | 'md';
}

/**
 * Pill segmented toggle matching PDF pages 9 (Active / Deactive),
 * 10–12 & 17 (Auto / Manual), and 13 (Active / Deactive).
 */
export function SegmentedToggle<T extends string>({
  value,
  onChange,
  options,
  ariaLabel,
  disabled = false,
  size = 'sm',
}: SegmentedToggleProps<T>) {
  const padClass = size === 'sm' ? 'h-7 px-3 text-xs' : 'h-9 px-4 text-xs';

  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className="inline-flex items-center rounded-full border border-mockstra-border bg-mockstra-bg-alt p-0.5 shadow-soft"
    >
      {options.map((opt) => {
        const active = value === opt.value;
        return (
          <button
            key={opt.value}
            type="button"
            disabled={disabled}
            aria-pressed={active}
            onClick={() => onChange(opt.value)}
            className={`inline-flex items-center gap-1.5 rounded-full font-bold transition disabled:cursor-not-allowed disabled:opacity-60 ${padClass} ${
              active
                ? 'bg-mockstra-gradient-h text-mockstra-ink shadow-soft'
                : 'bg-transparent text-mockstra-secondary hover:text-mockstra-ink'
            }`}
          >
            {opt.icon}
            <span>{opt.label}</span>
          </button>
        );
      })}
    </div>
  );
}
