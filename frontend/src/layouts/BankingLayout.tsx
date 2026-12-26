import { useEffect, useState, type ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  ADMIN_MODULE_SIDEBAR_ITEMS,
  DEFAULT_SIDEBAR_ITEMS,
  Modal,
  Sidebar,
  TopHeader,
  type AdminModuleId,
  type SidebarItem,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useNotifications } from '@/context/NotificationContext';
import { resolveApiUrl } from '@/services/apiClient';
import { MOCKSTRA_THEME } from '@/styles/theme';
import { adminService } from '@/services/adminService';

export function resolveActiveSidebarId(pathname: string, availableIds?: string[]): string {
  if (pathname.startsWith('/deposit')) return 'deposit';
  if (pathname.startsWith('/withdraw')) return 'withdraw';
  if (pathname.startsWith('/atm')) return 'atm';
  if (pathname.startsWith('/cards')) return 'cards';
  if (pathname.startsWith('/transfer')) return 'transfer';
  if (pathname.startsWith('/transactions')) {
    return availableIds?.includes('transactions') ? 'transactions' : 'analytics';
  }
  if (pathname.startsWith('/analytics')) return 'analytics';
  if (pathname.startsWith('/ai')) return 'ai';
  if (pathname.startsWith('/admin')) return 'admin';
  return 'dashboard';
}

function resolveActiveAdminModule(pathname: string, setupRequired?: boolean): AdminModuleId | null {
  if (!pathname.startsWith('/admin')) return null;
  const match = /^\/admin\/([a-z-]+)\/?$/i.exec(pathname);
  if (match) {
    const slug = match[1].toLowerCase() as AdminModuleId;
    if (ADMIN_MODULE_SIDEBAR_ITEMS.some((item) => item.id === slug)) {
      return slug;
    }
  }
  return setupRequired ? 'activation' : 'summary';
}

/** Persistent authenticated shell matching reference screens 9–18. */
export function BankingLayout({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const location = useLocation();
  const { profile, session, signOut } = useAuth();
  const { notifications, unreadCount, markRead, markAllRead } = useNotifications();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [photoPreviewOpen, setPhotoPreviewOpen] = useState(false);
  const [ownerState, setOwnerState] = useState<{ setupRequired: boolean } | null>(null);

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!session?.customerId) {
      setOwnerState(null);
      return;
    }
    let cancelled = false;
    const syncOwnerVisibility = () => {
      void adminService
        .getAccessStatus()
        .then((res) => {
          if (cancelled) return;
          if (res?.eligible) {
            setOwnerState({ setupRequired: Boolean(res.setupRequired) });
          } else {
            setOwnerState(null);
          }
        })
        .catch(() => {
          if (!cancelled) setOwnerState(null);
        });
    };
    syncOwnerVisibility();
    window.addEventListener('mockstra-owner-updated', syncOwnerVisibility);
    return () => {
      cancelled = true;
      window.removeEventListener('mockstra-owner-updated', syncOwnerVisibility);
    };
  }, [session?.customerId]);

  const sidebarItems: SidebarItem[] = ownerState
    ? [
        ...DEFAULT_SIDEBAR_ITEMS,
        {
          id: 'admin',
          label: 'Admin',
          path: '/admin',
          icon: 'admin',
        },
      ]
    : DEFAULT_SIDEBAR_ITEMS;
  const activeId = resolveActiveSidebarId(
    location.pathname,
    sidebarItems.map((item) => item.id)
  );
  const activeAdminModule = ownerState
    ? resolveActiveAdminModule(location.pathname, ownerState.setupRequired)
    : null;
  const photoUrl = profile?.profilePhotoUrl ? resolveApiUrl(profile.profilePhotoUrl) : null;

  return (
    <div className="mockstra-canvas flex min-h-screen flex-col overflow-x-clip">
      <TopHeader
        onOpenMobileMenu={() => setMobileOpen(true)}
        onLogoClick={() => navigate('/dashboard')}
        notificationProps={{
          notifications,
          unreadCount,
          onMarkRead: (id) => {
            void markRead(id);
          },
          onMarkAllRead: () => {
            void markAllRead();
          },
          onViewAll: () => navigate('/notifications'),
        }}
        profileProps={{
          fullName: profile?.fullName || session?.fullName || 'Verified Customer',
          email: profile?.email || session?.email || '',
          gender: profile?.gender,
          photoUrl,
          onProfile: () => navigate('/profile'),
          onNotifications: () => navigate('/notifications'),
          onSecurity: () => navigate('/profile?tab=security'),
          onSignOut: async () => {
            await signOut();
            navigate('/sign-in', { replace: true });
          },
          onPhotoClick: photoUrl ? () => setPhotoPreviewOpen(true) : undefined,
        }}
      />

      <div className="mx-auto flex w-full max-w-[1440px] flex-1 gap-6 px-4 py-6 sm:px-6">
        <Sidebar
          activeId={activeId}
          items={sidebarItems}
          showAdminModules={Boolean(ownerState)}
          activeAdminModule={activeAdminModule}
          collapsed={sidebarCollapsed}
          mobileOpen={mobileOpen}
          onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
          onCloseMobile={() => setMobileOpen(false)}
          onNavigate={(path) => navigate(path)}
        />

        <main className="min-w-0 flex-1 space-y-6">{children}</main>
      </div>

      {photoUrl && (
        <Modal
          open={photoPreviewOpen}
          onClose={() => setPhotoPreviewOpen(false)}
          title="Profile Photograph"
          subtitle={profile?.fullName ?? 'Customer'}
          size="lg"
        >
          <img
            src={photoUrl}
            alt={`${profile?.fullName ?? 'Customer'} profile photograph`}
            className="mx-auto max-h-[70vh] max-w-full object-contain"
          />
        </Modal>
      )}

      <footer className="no-print border-t border-mockstra-border/40 py-3 text-center text-[11px] font-medium text-mockstra-muted">
        {MOCKSTRA_THEME.brand.simulationNote} • {MOCKSTRA_THEME.brand.founderLabel}{' '}
        <span className="font-bold text-mockstra-ink">{MOCKSTRA_THEME.brand.founderName}</span>
      </footer>
    </div>
  );
}
