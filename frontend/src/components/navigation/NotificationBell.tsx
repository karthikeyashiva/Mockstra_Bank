import { useEffect, useRef, useState } from 'react';
import { Bell, CheckCheck } from 'lucide-react';
import type { BankingNotification } from '@/types';
import { formatTimestampDisplay } from '@/utils/dates';

export interface NotificationBellProps {
  notifications: BankingNotification[];
  unreadCount: number;
  onMarkRead: (id: number) => void;
  onMarkAllRead: () => void;
  onViewAll: () => void;
}

/** Persistent notification bell dropdown matching PDF pages 9–18. */
export function NotificationBell({
  notifications,
  unreadCount,
  onMarkRead,
  onMarkAllRead,
  onViewAll,
}: NotificationBellProps) {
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

  const previewItems = notifications.slice(0, 6);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={`Notifications${unreadCount > 0 ? `, ${unreadCount} unread` : ''}`}
        aria-expanded={open}
        aria-haspopup="menu"
        className="relative inline-flex h-10 w-10 items-center justify-center rounded-full border border-mockstra-border bg-white text-mockstra-ink shadow-soft transition hover:shadow-card-hover"
      >
        <Bell size={18} strokeWidth={2} />
        {unreadCount > 0 && (
          <span
            data-testid="notif-unread-badge"
            className="absolute -right-0.5 -top-0.5 flex h-5 min-w-[1.25rem] items-center justify-center rounded-full bg-mockstra-danger px-1 text-[10px] font-bold text-white shadow-sm"
          >
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div
          role="menu"
          className="animate-fade-in absolute right-0 top-full z-40 mt-2 w-80 max-w-[90vw] overflow-hidden rounded-2xl border border-mockstra-border bg-white shadow-card-hover"
        >
          <div className="flex items-center justify-between border-b border-mockstra-border px-4 py-3">
            <span className="text-xs font-bold text-mockstra-ink">
              Notifications ({unreadCount} unread)
            </span>
            {unreadCount > 0 && (
              <button
                type="button"
                onClick={onMarkAllRead}
                className="inline-flex items-center gap-1 text-[11px] font-semibold text-mockstra-purple-deep hover:underline"
              >
                <CheckCheck size={13} />
                <span>Mark all read</span>
              </button>
            )}
          </div>

          <div className="max-h-80 divide-y divide-mockstra-border/70 overflow-y-auto">
            {previewItems.length === 0 ? (
              <p className="px-4 py-6 text-center text-xs text-mockstra-muted">
                No notifications yet.
              </p>
            ) : (
              previewItems.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    if (!item.isRead) onMarkRead(item.id);
                  }}
                  className={`flex w-full items-start gap-2.5 px-4 py-3 text-left transition hover:bg-mockstra-bg-alt ${
                    !item.isRead ? 'bg-mockstra-gradient-soft/45' : 'bg-white'
                  }`}
                >
                  <span
                    className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                      item.isRead ? 'bg-transparent' : 'bg-mockstra-purple-deep'
                    }`}
                  />
                  <div className="min-w-0 flex-1">
                    <div className="text-xs font-bold text-mockstra-ink">{item.title}</div>
                    <p className="mt-0.5 line-clamp-2 text-[11px] text-mockstra-secondary">
                      {item.message}
                    </p>
                    <p className="mt-1 text-[10px] text-mockstra-muted">
                      {formatTimestampDisplay(item.createdAt)}
                    </p>
                  </div>
                </button>
              ))
            )}
          </div>

          <button
            type="button"
            onClick={() => {
              setOpen(false);
              onViewAll();
            }}
            className="w-full border-t border-mockstra-border bg-mockstra-bg-alt/70 px-4 py-2.5 text-center text-xs font-semibold text-mockstra-purple-deep hover:bg-mockstra-gradient-soft"
          >
            View all notifications
          </button>
        </div>
      )}
    </div>
  );
}
