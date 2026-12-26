import { useEffect, useRef, useState } from 'react';
import { Bell, ChevronDown, Image as ImageIcon, LogOut, Shield, User } from 'lucide-react';
import type { Gender } from '@/types';
import { CustomerAvatar } from '../brand/CustomerAvatar';

export interface ProfileDropdownProps {
  fullName: string;
  email: string;
  gender?: Gender | '' | string | null;
  photoUrl?: string | null;
  onProfile: () => void;
  onNotifications: () => void;
  onSecurity?: () => void;
  onSignOut: () => void;
  onPhotoClick?: () => void;
}

/** Profile avatar + "Profile ⌄" gradient pill dropdown (always accessible on mobile & desktop). */
export function ProfileDropdown({
  fullName,
  email,
  gender,
  photoUrl,
  onProfile,
  onNotifications,
  onSecurity,
  onSignOut,
  onPhotoClick,
}: ProfileDropdownProps) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onOutside = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onOutside);
    return () => document.removeEventListener('mousedown', onOutside);
  }, [open]);

  return (
    <div ref={ref} className="relative flex items-center gap-2.5">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label="Open profile menu"
        aria-expanded={open}
        aria-haspopup="menu"
        className="mockstra-gradient-ring flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-full shadow-soft transition hover:shadow-card-hover"
      >
        <CustomerAvatar
          photoUrl={photoUrl}
          gender={gender}
          name={fullName}
          sizeClass="h-full w-full border-0 shadow-none"
        />
      </button>

      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="menu"
        className="hidden h-9 items-center gap-1.5 rounded-full bg-mockstra-gradient-h px-4 text-xs font-bold text-mockstra-ink shadow-pill transition hover:brightness-[1.03] sm:inline-flex"
      >
        <span>Profile</span>
        <ChevronDown size={14} />
      </button>

      {open && (
        <div
          role="menu"
          className="animate-fade-in absolute right-0 top-full z-40 mt-2 w-60 overflow-hidden rounded-2xl border border-mockstra-border bg-white shadow-card-hover"
        >
          <div className="border-b border-mockstra-border bg-mockstra-bg-alt/60 px-4 py-3">
            <div className="truncate text-sm font-bold text-mockstra-ink">{fullName}</div>
            <div className="truncate text-xs text-mockstra-secondary">{email}</div>
          </div>

          <div className="p-1.5 text-xs font-semibold">
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                onProfile();
              }}
              className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-mockstra-ink hover:bg-mockstra-gradient-soft"
            >
              <User size={15} className="text-mockstra-purple-deep" />
              <span>My Profile</span>
            </button>
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                onNotifications();
              }}
              className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-mockstra-ink hover:bg-mockstra-gradient-soft"
            >
              <Bell size={15} className="text-mockstra-purple-deep" />
              <span>Notifications</span>
            </button>
            {onSecurity && (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false);
                  onSecurity();
                }}
                className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-mockstra-ink hover:bg-mockstra-gradient-soft"
              >
                <Shield size={15} className="text-mockstra-purple-deep" />
                <span>Account Status & Security</span>
              </button>
            )}
            {onPhotoClick && photoUrl && (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false);
                  onPhotoClick();
                }}
                className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-mockstra-ink hover:bg-mockstra-gradient-soft"
              >
                <ImageIcon size={15} className="text-mockstra-purple-deep" />
                <span>View Profile Photo</span>
              </button>
            )}
            <div className="my-1 border-t border-mockstra-border" />
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                onSignOut();
              }}
              className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-mockstra-danger hover:bg-mockstra-danger-bg"
            >
              <LogOut size={15} />
              <span>Sign Out</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
