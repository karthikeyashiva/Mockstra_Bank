import { Link, useInRouterContext } from 'react-router-dom';
import {
  Activity,
  ArrowLeftRight,
  BarChart3,
  Bot,
  CreditCard,
  Download,
  FileSearch,
  Landmark,
  LayoutDashboard,
  Menu,
  ShieldAlert,
  ShieldCheck,
  TicketCheck,
  Upload,
  Users,
  X,
} from 'lucide-react';

export interface SidebarItem {
  id: string;
  label: string;
  path: string;
  icon: 'dashboard' | 'deposit' | 'withdraw' | 'atm' | 'cards' | 'transfer' | 'analytics' | 'ai' | 'admin';
}

export type AdminModuleId =
  | 'activation'
  | 'summary'
  | 'customers'
  | 'transactions'
  | 'analytics'
  | 'support'
  | 'security'
  | 'audit';

export interface AdminSidebarSubItem {
  id: AdminModuleId;
  label: string;
  path: string;
}

export const ADMIN_MODULE_SIDEBAR_ITEMS: AdminSidebarSubItem[] = [
  { id: 'activation', label: 'Owner Activation', path: '/admin/activation' },
  { id: 'summary', label: 'Summary', path: '/admin/summary' },
  { id: 'customers', label: 'Customer Directory', path: '/admin/customers' },
  { id: 'transactions', label: 'Transactions', path: '/admin/transactions' },
  { id: 'analytics', label: 'Analytics', path: '/admin/analytics' },
  { id: 'support', label: 'Support Tickets', path: '/admin/support' },
  { id: 'security', label: 'Security Logs', path: '/admin/security' },
  { id: 'audit', label: 'Owner Audit Log', path: '/admin/audit' },
];

export const ADMIN_MODULE_ICONS: Record<AdminModuleId, typeof ShieldCheck> = {
  activation: ShieldCheck,
  summary: Activity,
  customers: Users,
  transactions: CreditCard,
  analytics: BarChart3,
  support: TicketCheck,
  security: ShieldAlert,
  audit: FileSearch,
};

export const DEFAULT_SIDEBAR_ITEMS: SidebarItem[] = [
  { id: 'dashboard', label: 'Dashboard', path: '/dashboard', icon: 'dashboard' },
  { id: 'deposit', label: 'Deposit', path: '/deposit', icon: 'deposit' },
  { id: 'withdraw', label: 'Withdraw', path: '/withdraw', icon: 'withdraw' },
  { id: 'atm', label: 'ATM', path: '/atm', icon: 'atm' },
  { id: 'cards', label: 'Cards', path: '/cards', icon: 'cards' },
  { id: 'analytics', label: 'Transaction Analytics', path: '/analytics', icon: 'analytics' },
  { id: 'transfer', label: 'Money Transfer', path: '/transfer', icon: 'transfer' },
];

export const AI_SIDEBAR_ITEM: SidebarItem = {
  id: 'ai',
  label: 'AI Assistant',
  path: '/ai',
  icon: 'ai',
};

const ICON_COMPONENTS = {
  dashboard: LayoutDashboard,
  deposit: Download,
  withdraw: Upload,
  atm: Landmark,
  cards: CreditCard,
  transfer: ArrowLeftRight,
  analytics: BarChart3,
  ai: Bot,
  admin: ShieldCheck,
} as const;

export interface SidebarProps {
  activeId: string;
  onNavigate: (path: string, item: SidebarItem) => void;
  items?: SidebarItem[];
  aiItem?: SidebarItem;
  showAdminModules?: boolean;
  activeAdminModule?: AdminModuleId | null;
  collapsed?: boolean;
  onToggleCollapse?: () => void;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
}

/**
 * Persistent floating white left sidebar matching PDF pages 9–18,
 * including Transaction Analytics, bottom AI Assistant button, and eligible Owner Admin links.
 */
export function Sidebar({
  activeId,
  onNavigate,
  items = DEFAULT_SIDEBAR_ITEMS,
  aiItem = AI_SIDEBAR_ITEM,
  showAdminModules = false,
  activeAdminModule = null,
  collapsed = false,
  onToggleCollapse,
  mobileOpen = false,
  onCloseMobile,
}: SidebarProps) {
  const inRouter = useInRouterContext();
  const renderNavButton = (item: SidebarItem) => {
    const Icon = ICON_COMPONENTS[item.icon];
    const active = activeId === item.id;
    return (
      <button
        key={item.id}
        type="button"
        onClick={() => {
          onNavigate(item.path, item);
          onCloseMobile?.();
        }}
        title={collapsed ? item.label : undefined}
        aria-current={active ? 'page' : undefined}
        className={`flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-left text-sm font-semibold transition ${
          active
            ? 'bg-mockstra-gradient-h text-mockstra-ink shadow-pill'
            : 'text-mockstra-ink hover:bg-mockstra-gradient-soft hover:text-mockstra-purple-deep'
        } ${collapsed ? 'justify-center px-2' : ''}`}
      >
        <Icon size={18} strokeWidth={2} className="shrink-0" />
        {!collapsed && <span className="truncate">{item.label}</span>}
      </button>
    );
  };

  const renderInnerContent = (isMobileDrawer: boolean) => (
    <div className="flex h-full flex-col justify-between gap-4">
      <div className="space-y-2">
        <div className="flex items-center justify-between border-b border-mockstra-border/70 px-2 pb-2.5">
          {isMobileDrawer ? (
            <span className="inline-flex items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-mockstra-ink">
              <Menu size={17} />
              <span>MENU</span>
            </span>
          ) : (
            <button
              type="button"
              onClick={onToggleCollapse}
              aria-label={collapsed ? 'Expand sidebar menu' : 'Collapse sidebar menu'}
              className="inline-flex items-center gap-2 text-xs font-extrabold uppercase tracking-wider text-mockstra-ink hover:text-mockstra-purple-deep"
            >
              <Menu size={17} />
              {!collapsed && <span>MENU</span>}
            </button>
          )}
          {isMobileDrawer && onCloseMobile && (
            <button
              type="button"
              onClick={onCloseMobile}
              aria-label="Close navigation drawer"
              className="rounded-lg p-1 text-mockstra-muted hover:bg-mockstra-bg-alt lg:hidden"
            >
              <X size={18} />
            </button>
          )}
        </div>
        <nav aria-label={isMobileDrawer ? 'Mobile banking modules' : 'Banking modules'} className="space-y-1">
          {items.map(renderNavButton)}
        </nav>

        {showAdminModules && (
          <nav
            aria-label={isMobileDrawer ? 'Mobile admin modules' : 'Admin sidebar modules'}
            className={`space-y-1 border-t border-mockstra-border/60 pt-2 ${
              collapsed && !isMobileDrawer ? '' : 'pl-2'
            }`}
          >
            {!(collapsed && !isMobileDrawer) && (
              <p className="px-2 pb-1 text-[10px] font-extrabold uppercase tracking-wider text-mockstra-muted">
                Admin Modules
              </p>
            )}
            {ADMIN_MODULE_SIDEBAR_ITEMS.map((sub) => {
              const SubIcon = ADMIN_MODULE_ICONS[sub.id];
              const subActive = activeId === 'admin' && activeAdminModule === sub.id;
              const cls = `flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
                subActive
                  ? 'bg-mockstra-gradient-soft text-mockstra-purple-deep shadow-soft'
                  : 'text-mockstra-muted hover:bg-mockstra-bg-alt hover:text-mockstra-ink'
              } ${collapsed && !isMobileDrawer ? 'justify-center px-1.5' : ''}`;
              return inRouter ? (
                <Link
                  key={sub.id}
                  to={sub.path}
                  title={collapsed && !isMobileDrawer ? sub.label : undefined}
                  aria-label={sub.label}
                  aria-current={subActive ? 'page' : undefined}
                  onClick={() => onCloseMobile?.()}
                  className={cls}
                >
                  <SubIcon size={14} strokeWidth={2} className="shrink-0" />
                  {!(collapsed && !isMobileDrawer) && <span className="truncate">{sub.label}</span>}
                </Link>
              ) : (
                <a
                  key={sub.id}
                  href={sub.path}
                  title={collapsed && !isMobileDrawer ? sub.label : undefined}
                  aria-label={sub.label}
                  aria-current={subActive ? 'page' : undefined}
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate(sub.path, { id: 'admin', label: sub.label, path: sub.path, icon: 'admin' });
                    onCloseMobile?.();
                  }}
                  className={cls}
                >
                  <SubIcon size={14} strokeWidth={2} className="shrink-0" />
                  {!(collapsed && !isMobileDrawer) && <span className="truncate">{sub.label}</span>}
                </a>
              );
            })}
          </nav>
        )}
      </div>

      <div className="border-t border-mockstra-border/70 pt-3">
        {renderNavButton(aiItem)}
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop persistent floating sidebar */}
      <aside
        className={`no-print hidden shrink-0 lg:block transition-all duration-200 ${
          collapsed ? 'w-[76px]' : 'w-[244px]'
        }`}
      >
        <div className="mockstra-surface-card sticky top-24 min-h-[calc(100vh-8rem)] p-3">
          {renderInnerContent(false)}
        </div>
      </aside>

      {/* Mobile slide-over drawer */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 flex lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Mobile navigation"
        >
          <div
            className="fixed inset-0 bg-mockstra-ink/35 backdrop-blur-[2px]"
            onClick={onCloseMobile}
          />
          <div className="relative z-10 flex h-full w-64 max-w-[82vw] flex-col overflow-y-auto bg-white p-4 shadow-card-hover">
            {renderInnerContent(true)}
          </div>
        </div>
      )}
    </>
  );
}
