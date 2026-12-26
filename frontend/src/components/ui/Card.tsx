import type { ReactNode } from 'react';
import { BankIcon } from '@/components/brand/BankIcon';

export interface SurfaceCardProps {
  children: ReactNode;
  className?: string;
  padding?: 'none' | 'sm' | 'md' | 'lg';
}

const PAD_MAP = {
  none: '',
  sm: 'p-4',
  md: 'p-5 sm:p-6',
  lg: 'p-6 sm:p-8',
};

export function SurfaceCard({ children, className = '', padding = 'md' }: SurfaceCardProps) {
  return (
    <div className={`mockstra-surface-card ${PAD_MAP[padding]} ${className}`}>{children}</div>
  );
}

export function GradientBorderCard({
  children,
  className = '',
  padding = 'lg',
}: SurfaceCardProps) {
  return (
    <div
      className={`mockstra-gradient-border rounded-[1.5rem] shadow-card ${PAD_MAP[padding]} ${className}`}
    >
      {children}
    </div>
  );
}

/** Main banking form card with the subtle centered Mockstra Bank watermark (PDF pages 10–12, 17–18). */
export function WatermarkCard({
  children,
  className = '',
  padding = 'md',
}: SurfaceCardProps) {
  return (
    <div className={`mockstra-surface-card mockstra-watermark ${PAD_MAP[padding]} ${className}`}>
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center opacity-[0.06] select-none"
      >
        <BankIcon size={120} color="muted" />
        <span className="mt-2 text-2xl font-extrabold tracking-wide text-mockstra-ink">
          Mockstra Bank
        </span>
      </div>
      <div className="relative z-10">{children}</div>
    </div>
  );
}

export interface KpiCardProps {
  label: string;
  value: string;
  sublabel?: string;
  icon: ReactNode;
  className?: string;
}

/** Bottom Dashboard KPI card matching PDF page 9. */
export function KpiCard({ label, value, sublabel, icon, className = '' }: KpiCardProps) {
  return (
    <div
      className={`mockstra-surface-card flex flex-col justify-between gap-3 p-4 transition hover:shadow-card-hover sm:p-5 ${className}`}
    >
      <div className="flex items-center gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-mockstra-gradient-soft text-mockstra-purple-deep">
          {icon}
        </div>
        <span className="text-sm font-semibold leading-tight text-mockstra-secondary">{label}</span>
      </div>
      <div>
        <div className="text-2xl font-extrabold tracking-tight text-mockstra-ink tabular-nums sm:text-[1.7rem]">
          {value}
        </div>
        {sublabel && <p className="mt-0.5 text-xs text-mockstra-muted">{sublabel}</p>}
      </div>
    </div>
  );
}
