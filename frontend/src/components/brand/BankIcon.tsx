import { useId, type ReactNode } from 'react';
import {
  ArrowLeftRight,
  BarChart3,
  Bot,
  CreditCard,
  Download,
  Landmark,
  LayoutDashboard,
  ShieldCheck,
  Upload,
} from 'lucide-react';

export interface BankIconProps {
  size?: number;
  color?: 'gradient' | 'white' | 'muted' | 'ink';
  className?: string;
}

/** Crisp line-art Mockstra Bank pillar icon matching PDF pages 2, 3, 4–8, and 9. */
export function BankIcon({ size = 48, color = 'gradient', className = '' }: BankIconProps) {
  const gradId = useId();
  const stroke =
    color === 'ink'
      ? '#172033'
      : color === 'white'
        ? '#FFFFFF'
        : color === 'muted'
          ? '#646E82'
          : `url(#${gradId})`;

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      {color === 'gradient' && (
        <defs>
          <linearGradient id={gradId} x1="6" y1="8" x2="58" y2="56" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#C48AF2" />
            <stop offset="50%" stopColor="#9BB7F4" />
            <stop offset="100%" stopColor="#72DFD1" />
          </linearGradient>
        </defs>
      )}
      <path
        d="M8 24L32 9L56 24H8Z"
        stroke={stroke}
        strokeWidth="2.8"
        strokeLinejoin="round"
      />
      <circle cx="32" cy="18.5" r="2.2" stroke={stroke} strokeWidth="2.4" />
      <path d="M12 24V28H52V24" stroke={stroke} strokeWidth="2.4" strokeLinejoin="round" />
      <path d="M16 28V46M26.5 28V46M37.5 28V46M48 28V46" stroke={stroke} strokeWidth="2.8" strokeLinecap="round" />
      <path d="M10 46H54V51H10V46Z" stroke={stroke} strokeWidth="2.6" strokeLinejoin="round" />
      <path d="M6 55H58" stroke={stroke} strokeWidth="2.8" strokeLinecap="round" />
    </svg>
  );
}

export type ModuleIconName =
  | 'dashboard'
  | 'deposit'
  | 'withdraw'
  | 'atm'
  | 'cards'
  | 'transfer'
  | 'analytics'
  | 'admin'
  | 'ai';

const MODULE_ICONS = {
  dashboard: LayoutDashboard,
  deposit: Download,
  withdraw: Upload,
  atm: Landmark,
  cards: CreditCard,
  transfer: ArrowLeftRight,
  analytics: BarChart3,
  admin: ShieldCheck,
  ai: Bot,
} as const;

export interface ModuleIconBadgeProps {
  module: ModuleIconName;
  label: string;
  size?: 'md' | 'lg';
}

/** Centered square gradient icon badge + module title shown atop Deposit/Withdraw/ATM/Cards/Transfer/AI pages. */
export function ModuleIconBadge({ module, label, size = 'lg' }: ModuleIconBadgeProps) {
  const Icon = MODULE_ICONS[module];
  const boxClass = size === 'lg' ? 'h-14 w-14 rounded-2xl' : 'h-10 w-10 rounded-xl';
  const iconSize = size === 'lg' ? 28 : 20;

  return (
    <div className="flex flex-col items-center gap-2 text-center">
      <div
        className={`${boxClass} flex items-center justify-center bg-mockstra-gradient text-mockstra-ink shadow-glow ring-4 ring-white/80`}
      >
        <Icon size={iconSize} strokeWidth={2} />
      </div>
      <h1 className="text-lg font-bold tracking-tight text-mockstra-ink sm:text-xl">{label}</h1>
    </div>
  );
}

/**
 * Centered gradient pill subheader matching PDF pages 4–8
 * (Create Account Form, Review Details, Modify Details, Sign In, Forgot Password).
 */
export function PagePillBadge({
  icon,
  label,
  asHeading = true,
  className = '',
}: {
  icon?: ReactNode;
  label: string;
  asHeading?: boolean;
  className?: string;
}) {
  return (
    <div
      className={`inline-flex items-center gap-2 rounded-full bg-mockstra-gradient-h px-5 py-2 text-sm font-extrabold tracking-tight text-mockstra-ink shadow-pill ${className}`}
    >
      {icon && <span className="shrink-0">{icon}</span>}
      {asHeading ? <h1>{label}</h1> : <span>{label}</span>}
    </div>
  );
}

/** Numbered gradient circle step indicator (1..6) matching PDF pages 4–6 & 8. */
export function StepNumberBadge({ step }: { step: number }) {
  return (
    <span
      aria-hidden="true"
      className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-mockstra-gradient text-xs font-extrabold text-mockstra-ink shadow-soft"
    >
      {step}
    </span>
  );
}
