import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { Loader2 } from 'lucide-react';

export type ButtonVariant = 'gradient' | 'outlined' | 'secondary' | 'danger' | 'ghost';
export type ButtonSize = 'sm' | 'md' | 'lg';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  pill?: boolean;
  loading?: boolean;
  leftIcon?: ReactNode;
  rightIcon?: ReactNode;
  fullWidth?: boolean;
}

const VARIANT_STYLES: Record<ButtonVariant, string> = {
  gradient:
    'bg-mockstra-gradient-h text-mockstra-ink font-bold shadow-pill hover:brightness-[1.03] active:brightness-95',
  outlined:
    'mockstra-gradient-border text-mockstra-ink font-semibold shadow-soft hover:shadow-card-hover',
  secondary:
    'bg-white text-mockstra-ink font-medium border border-mockstra-border shadow-soft hover:bg-mockstra-bg-alt',
  danger:
    'bg-mockstra-danger text-white font-semibold shadow-soft hover:brightness-105',
  ghost:
    'bg-transparent text-mockstra-secondary font-medium hover:bg-mockstra-bg-alt hover:text-mockstra-ink',
};

const SIZE_STYLES: Record<ButtonSize, string> = {
  sm: 'min-h-9 h-auto py-1.5 px-3.5 text-xs gap-1.5',
  md: 'min-h-11 h-auto py-2 px-5 text-sm gap-2',
  lg: 'min-h-12 h-auto py-2.5 px-6 sm:px-7 text-base gap-2.5',
};

export function Button({
  variant = 'gradient',
  size = 'md',
  pill = true,
  loading = false,
  disabled,
  leftIcon,
  rightIcon,
  fullWidth = false,
  className = '',
  children,
  type = 'button',
  ...rest
}: ButtonProps) {
  const isDisabled = disabled || loading;

  return (
    <button
      type={type}
      disabled={isDisabled}
      className={`inline-flex max-w-full items-center justify-center whitespace-normal text-center leading-snug transition duration-150 disabled:cursor-not-allowed disabled:opacity-55 ${
        pill ? 'rounded-full' : 'rounded-xl'
      } ${VARIANT_STYLES[variant]} ${SIZE_STYLES[size]} ${fullWidth ? 'w-full' : ''} ${className}`}
      {...rest}
    >
      {loading ? (
        <Loader2 size={16} className="shrink-0 animate-spin" />
      ) : (
        leftIcon && <span className="inline-flex shrink-0 items-center">{leftIcon}</span>
      )}
      <span className="min-w-0 break-words">{children}</span>
      {!loading && rightIcon && (
        <span className="inline-flex shrink-0 items-center">{rightIcon}</span>
      )}
    </button>
  );
}
