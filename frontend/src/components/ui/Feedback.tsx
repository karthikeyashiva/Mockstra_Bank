import type { ReactNode } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Inbox,
  Info,
  X,
} from 'lucide-react';

export function Skeleton({ className = '' }: { className?: string }) {
  return <div className={`mockstra-skeleton rounded-lg ${className}`} aria-hidden="true" />;
}

export function TableSkeleton({ rows = 4, cols = 4 }: { rows?: number; cols?: number }) {
  return (
    <div className="space-y-2 rounded-2xl border border-mockstra-border bg-white p-4" aria-busy="true">
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} className="grid gap-3" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
          {Array.from({ length: cols }, (_, c) => (
            <Skeleton key={c} className="h-6 w-full" />
          ))}
        </div>
      ))}
    </div>
  );
}

export interface EmptyStateProps {
  title: string;
  description: string;
  icon?: ReactNode;
  action?: ReactNode;
}

export function EmptyState({ title, description, icon, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-mockstra-border bg-mockstra-bg-alt/50 px-6 py-10 text-center">
      <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-mockstra-gradient-soft text-mockstra-purple-deep">
        {icon ?? <Inbox size={24} />}
      </div>
      <h3 className="text-sm font-bold text-mockstra-ink">{title}</h3>
      <p className="mt-1 max-w-sm text-xs text-mockstra-secondary">{description}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export type AlertTone = 'info' | 'success' | 'warning' | 'error';

const ALERT_STYLES: Record<AlertTone, { wrap: string; Icon: typeof Info }> = {
  info: {
    wrap: 'border-mockstra-periwinkle/50 bg-[#F0F4FE] text-mockstra-ink',
    Icon: Info,
  },
  success: {
    wrap: 'border-mockstra-success/35 bg-mockstra-success-bg text-[#1A6B4B]',
    Icon: CheckCircle2,
  },
  warning: {
    wrap: 'border-mockstra-warning/35 bg-mockstra-warning-bg text-[#8C5B12]',
    Icon: AlertTriangle,
  },
  error: {
    wrap: 'border-mockstra-danger/35 bg-mockstra-danger-bg text-[#A62835]',
    Icon: AlertCircle,
  },
};

export interface AlertBannerProps {
  tone: AlertTone;
  title?: string;
  message: string;
  onDismiss?: () => void;
  className?: string;
}

export function AlertBanner({ tone, title, message, onDismiss, className = '' }: AlertBannerProps) {
  const { wrap, Icon } = ALERT_STYLES[tone];
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={`flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-xs ${wrap} ${className}`}
    >
      <Icon size={16} className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1 break-words leading-relaxed">
        {title && <p className="font-bold">{title}</p>}
        <p>{message}</p>
      </div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss message"
          className="rounded p-0.5 opacity-70 hover:opacity-100"
        >
          <X size={14} />
        </button>
      )}
    </div>
  );
}

export type BadgeTone = 'neutral' | 'success' | 'warning' | 'danger' | 'gradient';

const BADGE_MAP: Record<BadgeTone, string> = {
  neutral: 'bg-mockstra-bg-alt text-mockstra-secondary border border-mockstra-border',
  success: 'bg-mockstra-success-bg text-mockstra-success border border-mockstra-success/25',
  warning: 'bg-mockstra-warning-bg text-mockstra-warning border border-mockstra-warning/25',
  danger: 'bg-mockstra-danger-bg text-mockstra-danger border border-mockstra-danger/25',
  gradient: 'bg-mockstra-gradient-h text-mockstra-ink border border-transparent',
};

export function Badge({
  tone = 'neutral',
  children,
  className = '',
}: {
  tone?: BadgeTone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${BADGE_MAP[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

/** Confirmation pill shown beneath Deposit/Withdraw/ATM/Transfer forms ONLY after backend success. */
export function StatusChip({
  tone = 'success',
  label,
}: {
  tone?: 'success' | 'warning' | 'error' | 'info';
  label: string;
}) {
  const { wrap, Icon } = ALERT_STYLES[tone];
  return (
    <div
      role="status"
      className={`inline-flex items-center gap-2 rounded-full border px-4 py-1.5 text-xs font-semibold shadow-soft ${wrap}`}
    >
      <Icon size={14} />
      <span>{label}</span>
    </div>
  );
}

export interface ToastItem {
  id: string;
  tone: AlertTone;
  title?: string;
  message: string;
}

export function ToastContainer({
  toasts,
  onDismiss,
}: {
  toasts: ToastItem[];
  onDismiss: (id: string) => void;
}) {
  if (toasts.length === 0) return null;
  return (
    <div
      aria-live="polite"
      className="fixed bottom-4 right-4 z-50 flex w-full max-w-sm flex-col gap-2"
    >
      {toasts.map((t) => (
        <AlertBanner
          key={t.id}
          tone={t.tone}
          title={t.title}
          message={t.message}
          onDismiss={() => onDismiss(t.id)}
          className="shadow-card"
        />
      ))}
    </div>
  );
}
