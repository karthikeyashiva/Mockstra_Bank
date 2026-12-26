import { MOCKSTRA_THEME } from '@/styles/theme';
import { BankIcon } from './BankIcon';

export type MockstraLogoVariant = 'square-lg' | 'square-sm' | 'pill-header' | 'auth-header';

export interface MockstraLogoProps {
  variant?: MockstraLogoVariant;
  className?: string;
}

/**
 * Exact Mockstra logo variations derived from PDF pages 1, 2, 4–8, and 9–18.
 */
export function MockstraLogo({ variant = 'square-lg', className = '' }: MockstraLogoProps) {
  if (variant === 'square-lg') {
    return (
      <div
        className={`flex h-44 w-44 sm:h-52 sm:w-52 select-none items-center justify-center rounded-[2rem] bg-mockstra-gradient shadow-glow ${className}`}
        aria-label={MOCKSTRA_THEME.brand.name}
      >
        <span className="text-4xl font-extrabold tracking-tight text-mockstra-ink sm:text-[2.6rem]">
          {MOCKSTRA_THEME.brand.name}
        </span>
      </div>
    );
  }

  if (variant === 'square-sm') {
    return (
      <div
        className={`flex h-28 w-28 select-none items-center justify-center rounded-3xl bg-mockstra-gradient shadow-glow ${className}`}
        aria-label={MOCKSTRA_THEME.brand.name}
      >
        <span className="text-2xl font-extrabold tracking-tight text-mockstra-ink">
          {MOCKSTRA_THEME.brand.name}
        </span>
      </div>
    );
  }

  if (variant === 'pill-header') {
    return (
      <div
        className={`flex min-w-0 max-w-full items-center gap-2 rounded-2xl bg-mockstra-gradient-h px-3 py-2 text-mockstra-ink shadow-pill sm:gap-3 sm:px-4 sm:py-2.5 ${className}`}
      >
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-white/35 backdrop-blur-sm sm:h-9 sm:w-9">
          <BankIcon size={22} color="ink" />
        </div>
        <div className="min-w-0 leading-tight">
          <div className="truncate text-sm font-extrabold tracking-tight sm:text-lg">
            {MOCKSTRA_THEME.brand.bankName}
          </div>
          <div className="truncate text-[10px] font-semibold text-mockstra-ink sm:text-[11px]">
            {MOCKSTRA_THEME.brand.tagline}
          </div>
        </div>
      </div>
    );
  }

  // 'auth-header' — centered white pill card above Create Account / Review / Modify / Sign In / Forgot Password
  return (
    <div
      className={`mockstra-gradient-border-soft inline-flex items-center gap-4 rounded-2xl px-6 py-3.5 shadow-card ${className}`}
    >
      <BankIcon size={40} color="gradient" />
      <div className="text-left leading-tight">
        <div className="text-xl font-extrabold tracking-tight text-mockstra-ink sm:text-2xl">
          {MOCKSTRA_THEME.brand.bankName}
        </div>
        <div className="text-xs font-medium text-mockstra-secondary">
          {MOCKSTRA_THEME.brand.tagline}
        </div>
      </div>
    </div>
  );
}

/** Top-left "Mockstra hub" frosted pill seen on PDF page 2. */
export function MockstraHubBadge({ onClick }: { onClick?: () => void }) {
  const baseClass =
    'mockstra-gradient-border-soft inline-flex items-center gap-1 rounded-full px-5 py-2 text-sm shadow-soft transition hover:shadow-card-hover';
  if (onClick) {
    return (
      <button type="button" onClick={onClick} className={baseClass}>
        <span className="font-bold text-mockstra-ink">Mockstra</span>
        <span className="font-normal text-mockstra-secondary">hub</span>
      </button>
    );
  }
  return (
    <div className={baseClass}>
      <span className="font-bold text-mockstra-ink">Mockstra</span>
      <span className="font-normal text-mockstra-secondary">hub</span>
    </div>
  );
}
