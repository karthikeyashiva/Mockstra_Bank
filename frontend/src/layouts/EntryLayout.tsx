import type { ReactNode } from 'react';
import { MockstraLogo, PagePillBadge } from '@/components';
import { MOCKSTRA_THEME } from '@/styles/theme';

export interface EntryLayoutProps {
  children: ReactNode;
  showBankHeader?: boolean;
  pillLabel?: string;
  pillIcon?: ReactNode;
  topLeftSlot?: ReactNode;
  maxWidthClass?: string;
}

/** Shared ambient backdrop & auth header layout for screens 1–8. */
export function EntryLayout({
  children,
  showBankHeader = false,
  pillLabel,
  pillIcon,
  topLeftSlot,
  maxWidthClass = 'max-w-4xl',
}: EntryLayoutProps) {
  return (
    <div className="mockstra-canvas flex min-h-screen flex-col justify-between px-4 py-6 sm:px-6">
      {topLeftSlot && <div className="mx-auto w-full max-w-[1440px] pb-4">{topLeftSlot}</div>}

      <main className={`mx-auto flex w-full flex-1 flex-col items-center justify-center ${maxWidthClass}`}>
        {showBankHeader && (
          <div className="mb-5 flex flex-col items-center gap-3.5 text-center">
            <MockstraLogo variant="auth-header" />
            {pillLabel && <PagePillBadge icon={pillIcon} label={pillLabel} />}
          </div>
        )}
        {children}
      </main>

      <footer className="mt-8 text-center text-[11px] font-medium text-mockstra-muted">
        {MOCKSTRA_THEME.brand.simulationNote}
      </footer>
    </div>
  );
}
