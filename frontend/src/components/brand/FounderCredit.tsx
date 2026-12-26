import { MOCKSTRA_THEME } from '@/styles/theme';

export interface FounderCreditProps {
  size?: 'sm' | 'md';
  className?: string;
}

/** Displays mandatory brand ownership credit matching PDF pages 1 & 2. */
export function FounderCredit({ size = 'md', className = '' }: FounderCreditProps) {
  const labelClass = size === 'sm' ? 'text-xs' : 'text-sm';
  const nameClass = size === 'sm' ? 'text-base sm:text-lg' : 'text-lg sm:text-xl';

  return (
    <div className={`text-center ${className}`}>
      <p className={`${labelClass} font-medium text-mockstra-secondary`}>
        {MOCKSTRA_THEME.brand.founderLabel}
      </p>
      <p className={`${nameClass} font-extrabold tracking-tight text-mockstra-ink`}>
        {MOCKSTRA_THEME.brand.founderName}
      </p>
    </div>
  );
}
