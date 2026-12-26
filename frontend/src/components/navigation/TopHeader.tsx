import { Menu } from 'lucide-react';
import { MockstraLogo } from '@/components/brand/MockstraLogo';
import { NotificationBell, type NotificationBellProps } from './NotificationBell';
import { ProfileDropdown, type ProfileDropdownProps } from './ProfileDropdown';

export interface TopHeaderProps {
  notificationProps: NotificationBellProps;
  profileProps: ProfileDropdownProps;
  onOpenMobileMenu?: () => void;
  onLogoClick?: () => void;
}

/** Persistent banking header bar matching PDF pages 9–18. */
export function TopHeader({
  notificationProps,
  profileProps,
  onOpenMobileMenu,
  onLogoClick,
}: TopHeaderProps) {
  return (
    <header className="no-print sticky top-0 z-30 border-b border-mockstra-border/50 bg-mockstra-bg/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-2 px-4 py-3 sm:gap-3 sm:px-6">
        <div className="flex min-w-0 items-center gap-2 sm:gap-2.5">
          {onOpenMobileMenu && (
            <button
              type="button"
              onClick={onOpenMobileMenu}
              aria-label="Open navigation menu"
              className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-mockstra-border bg-white text-mockstra-ink shadow-soft lg:hidden"
            >
              <Menu size={20} />
            </button>
          )}
          {onLogoClick ? (
            <button
              type="button"
              onClick={onLogoClick}
              className="min-w-0 max-w-full text-left focus:outline-none"
            >
              <MockstraLogo variant="pill-header" />
            </button>
          ) : (
            <MockstraLogo variant="pill-header" />
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2 sm:gap-3">
          <NotificationBell {...notificationProps} />
          <ProfileDropdown {...profileProps} />
        </div>
      </div>
    </header>
  );
}
