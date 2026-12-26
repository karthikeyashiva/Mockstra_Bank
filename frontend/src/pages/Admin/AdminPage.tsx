import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  CreditCard,
  Download,
  FileSearch,
  LogOut,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  TicketCheck,
  Users,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  AlertBanner,
  Button,
  Checkbox,
  Input,
  ModuleIconBadge,
  PasswordInput,
  PinBoxes,
  Select,
  TableSkeleton,
  WatermarkCard,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { BankingLayout } from '@/layouts/BankingLayout';
import {
  adminService,
  clearStoredOwnerSessions,
  loadStoredOwnerSessionToken,
  removeStoredOwnerSessionToken,
  saveStoredOwnerSessionToken,
  type AdminAuditItem,
  type AdminCustomerDetail,
  type AdminCustomerItem,
  type AdminSummary,
  type AdminSupportRequestItem,
  type AdminTransactionItem,
  type OwnerIdentity,
} from '@/services/adminService';
import { ApiRequestError } from '@/services/apiClient';
import { formatInrFromPaise } from '@/utils/currency';
import { formatTimestampDisplay } from '@/utils/dates';

type AdminWorkspaceTab =
  | 'activation'
  | 'summary'
  | 'customers'
  | 'transactions'
  | 'analytics'
  | 'support'
  | 'security'
  | 'audit';

const ADMIN_MODULES: Array<{
  id: AdminWorkspaceTab;
  label: string;
  path: string;
  icon: typeof ShieldCheck;
}> = [
  { id: 'activation', label: 'Owner Activation', path: '/admin/activation', icon: ShieldCheck },
  { id: 'summary', label: 'Summary', path: '/admin/summary', icon: Activity },
  { id: 'customers', label: 'Customer Directory', path: '/admin/customers', icon: Users },
  { id: 'transactions', label: 'Transactions', path: '/admin/transactions', icon: CreditCard },
  { id: 'analytics', label: 'Analytics', path: '/admin/analytics', icon: BarChart3 },
  { id: 'support', label: 'Support Tickets', path: '/admin/support', icon: TicketCheck },
  { id: 'security', label: 'Security Logs', path: '/admin/security', icon: ShieldAlert },
  { id: 'audit', label: 'Owner Audit Log', path: '/admin/audit', icon: FileSearch },
];

function resolveAdminTabFromPath(pathname: string): AdminWorkspaceTab | null {
  const match = /^\/admin\/([a-z-]+)\/?$/i.exec(pathname);
  if (!match) return null;
  const slug = match[1].toLowerCase();
  const found = ADMIN_MODULES.find((item) => item.id === slug);
  return found ? found.id : null;
}

/** Strict singleton-owner activation, Database 2 OTP/recovery verification, and complete Admin Dashboard. */
export function AdminPage() {
  const { session, isLoading: authLoading } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [identity, setIdentity] = useState<OwnerIdentity | null>(null);
  const [loadingIdentity, setLoadingIdentity] = useState(true);
  const [otp, setOtp] = useState('');
  const [cooldownSec, setCooldownSec] = useState(0);
  const [otpVerified, setOtpVerified] = useState(false);
  const [ownerSessionToken, setOwnerSessionToken] = useState('');
  const [approveProvision, setApproveProvision] = useState(false);
  const [bootstrapSecret, setBootstrapSecret] = useState('');
  const [provisioning, setProvisioning] = useState(false);

  // DB2 Owner Recovery Fallback (unlocked only when daily Admin OTP quota exhausted)
  const [recoveryUnlocked, setRecoveryUnlocked] = useState(false);
  const [recoveryQuestions, setRecoveryQuestions] = useState<
    Array<{ questionNumber: number; questionText: string }>
  >([]);
  const [recoveryAnswers, setRecoveryAnswers] = useState<Record<number, string>>({ 1: '', 2: '', 3: '' });
  const [recoveryStepToken, setRecoveryStepToken] = useState('');
  const [recoveryBootstrapSecret, setRecoveryBootstrapSecret] = useState('');
  const [recovering, setRecovering] = useState(false);

  const [dashboard, setDashboard] = useState<AdminSummary | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [openingDashboard, setOpeningDashboard] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [loadingModule, setLoadingModule] = useState(false);
  const [loadingCustomerId, setLoadingCustomerId] = useState<number | null>(null);

  const initialRouteTab = resolveAdminTabFromPath(location.pathname);
  const [workspace, setWorkspace] = useState<AdminWorkspaceTab>(initialRouteTab ?? 'activation');
  const [customers, setCustomers] = useState<AdminCustomerItem[]>([]);
  const [customerSearch, setCustomerSearch] = useState('');
  const [customerStatus, setCustomerStatus] = useState('');
  const [selectedCustomer, setSelectedCustomer] = useState<AdminCustomerDetail | null>(null);

  const [transactions, setTransactions] = useState<AdminTransactionItem[]>([]);
  const [txSearch, setTxSearch] = useState('');
  const [txType, setTxType] = useState('');
  const [txStatus, setTxStatus] = useState('');
  const [txDateFrom, setTxDateFrom] = useState('');
  const [txDateTo, setTxDateTo] = useState('');

  const [analyticsPeriod, setAnalyticsPeriod] = useState<'daily' | 'monthly' | 'yearly'>('monthly');
  const [analytics, setAnalytics] = useState<{
    period: string;
    transactions: Array<{
      period: string;
      transaction_count: number;
      credit_paise: number;
      debit_paise: number;
    }>;
    registrations: Array<{ period: string; customer_count: number }>;
  } | null>(null);

  const [supportTickets, setSupportTickets] = useState<AdminSupportRequestItem[]>([]);
  const [platformAuditLogs, setPlatformAuditLogs] = useState<AdminAuditItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<AdminAuditItem[]>([]);

  const skipPathSyncRef = useRef<string | null>(null);
  const prevPathRef = useRef<string>(location.pathname);
  const locationPathnameRef = useRef<string>(location.pathname);
  locationPathnameRef.current = location.pathname;
  const workspaceRef = useRef<AdminWorkspaceTab>(workspace);
  workspaceRef.current = workspace;
  const ownerSessionTokenRef = useRef(ownerSessionToken);
  ownerSessionTokenRef.current = ownerSessionToken;
  const dashboardRef = useRef(dashboard);
  dashboardRef.current = dashboard;
  const identityRef = useRef(identity);
  identityRef.current = identity;
  const fetchModuleLiveDataRef = useRef<
    ((next: AdminWorkspaceTab, tokenOverride?: string) => Promise<void>) | null
  >(null);
  const handleAdminApiErrorRef = useRef<((err: unknown, fallbackMessage: string) => void) | null>(null);

  const resetAdminSessionState = useCallback(() => {
    setDashboard(null);
    setOwnerSessionToken('');
    ownerSessionTokenRef.current = '';
    setOtpVerified(false);
    setOtp('');
    setSelectedCustomer(null);
    setRecoveryUnlocked(false);
    setRecoveryQuestions([]);
    setRecoveryAnswers({ 1: '', 2: '', 3: '' });
    setRecoveryStepToken('');
    setRecoveryBootstrapSecret('');
    setApproveProvision(false);
    setBootstrapSecret('');
  }, []);

  useEffect(() => {
    setIdentity(null);
    identityRef.current = null;
    resetAdminSessionState();
    setCustomers([]);
    setTransactions([]);
    setAnalytics(null);
    setSupportTickets([]);
    setPlatformAuditLogs([]);
    setAuditLogs([]);
    setMessage(null);
    setError(null);

    if (authLoading) {
      return;
    }

    if (!session?.customerId) {
      clearStoredOwnerSessions();
      setLoadingIdentity(false);
      return;
    }

    const activeCustomerId = session.customerId;
    const activeAuthExpiresAt = session.expiresAt;
    clearStoredOwnerSessions(activeCustomerId);

    let cancelled = false;
    setLoadingIdentity(true);
    void (async () => {
      try {
        const res = await adminService.getIdentity();
        if (cancelled) return;
        setIdentity(res);
        identityRef.current = res;

        const storedToken = loadStoredOwnerSessionToken(activeCustomerId, activeAuthExpiresAt);
        if (!storedToken) return;

        try {
          const sessStatus = await adminService.getSessionStatus(storedToken);
          if (cancelled) return;
          if (!sessStatus.active) {
            removeStoredOwnerSessionToken(activeCustomerId);
            return;
          }

          const syncedIdentity: OwnerIdentity = {
            ...res,
            provisioned: sessStatus.provisioned,
            setupRequired: sessStatus.setupRequired,
          };
          setIdentity(syncedIdentity);
          identityRef.current = syncedIdentity;
          setOwnerSessionToken(storedToken);
          ownerSessionTokenRef.current = storedToken;
          setOtpVerified(true);

          if (sessStatus.provisioned && !sessStatus.setupRequired) {
            const dash = await adminService.getDashboard(storedToken);
            if (cancelled) return;
            setDashboard(dash);
            const routeTab = resolveAdminTabFromPath(locationPathnameRef.current);
            const targetTab: AdminWorkspaceTab = routeTab ?? 'summary';
            setWorkspace(targetTab);
            if (targetTab !== 'activation' && targetTab !== 'summary' && fetchModuleLiveDataRef.current) {
              setLoadingModule(true);
              try {
                await fetchModuleLiveDataRef.current(targetTab, storedToken);
              } finally {
                if (!cancelled) setLoadingModule(false);
              }
            }
          }
        } catch (restoreErr: unknown) {
          if (cancelled) return;
          removeStoredOwnerSessionToken(activeCustomerId);
          resetAdminSessionState();
          if (
            restoreErr instanceof ApiRequestError &&
            restoreErr.status === 403 &&
            ['ADMIN_FORBIDDEN', 'OWNER_REVOKED', 'OWNER_EMAIL_UNVERIFIED'].includes(restoreErr.code)
          ) {
            setIdentity(null);
            identityRef.current = null;
            window.dispatchEvent(new Event('mockstra-owner-updated'));
            setError(restoreErr.message);
          }
        }
      } catch (err: unknown) {
        if (!cancelled) {
          removeStoredOwnerSessionToken(activeCustomerId);
          setError(
            err instanceof ApiRequestError
              ? err.message
              : 'Owner verification is unavailable for this account.'
          );
        }
      } finally {
        if (!cancelled) setLoadingIdentity(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [authLoading, session?.customerId, session?.expiresAt, resetAdminSessionState]);

  useEffect(() => {
    const pathname = location.pathname;
    const prevPathname = prevPathRef.current;
    prevPathRef.current = pathname;

    if (skipPathSyncRef.current === pathname) {
      skipPathSyncRef.current = null;
      return;
    }

    const routeTab = resolveAdminTabFromPath(pathname);
    if (routeTab) {
      setError(null);
      setWorkspace(routeTab);
      if (
        routeTab === 'activation' ||
        !ownerSessionTokenRef.current ||
        identityRef.current?.setupRequired ||
        !fetchModuleLiveDataRef.current
      ) {
        return;
      }
      let cancelled = false;
      setLoadingModule(true);
      void fetchModuleLiveDataRef
        .current(routeTab, ownerSessionTokenRef.current)
        .catch((err: unknown) => {
          if (!cancelled && handleAdminApiErrorRef.current) {
            handleAdminApiErrorRef.current(err, 'Unable to load admin workspace tab.');
          }
        })
        .finally(() => {
          if (!cancelled) setLoadingModule(false);
        });
      return () => {
        cancelled = true;
      };
    }

    if (prevPathname !== pathname && /^\/admin\/?$/i.test(pathname)) {
      setWorkspace(dashboardRef.current ? 'summary' : 'activation');
    }
  }, [location.pathname]);

  useEffect(() => {
    if (cooldownSec <= 0) return;
    const timer = window.setInterval(() => setCooldownSec((value) => Math.max(0, value - 1)), 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSec]);

  const sendOtp = async () => {
    if (cooldownSec > 0) {
      setError(`OTP resend cooldown active. Please wait ${cooldownSec}s before requesting a new OTP.`);
      return;
    }
    setError(null);
    setMessage(null);
    setOtpVerified(false);
    setOwnerSessionToken('');
    ownerSessionTokenRef.current = '';
    removeStoredOwnerSessionToken(session?.customerId);
    setSending(true);
    try {
      const result = await adminService.sendOtp();
      setOtp('');
      setCooldownSec(result.resendCooldownSeconds || 60);
      setMessage(result.message || 'OTP Sent Successfully via Brevo SMTP.');
    } catch (err) {
      if (
        err instanceof ApiRequestError &&
        err.code === 'OTP_COOLDOWN' &&
        typeof err.details?.retryAfterSeconds === 'number' &&
        err.details.retryAfterSeconds > 0
      ) {
        setCooldownSec(err.details.retryAfterSeconds);
      } else if (err instanceof ApiRequestError && err.code === 'OTP_DAILY_LIMIT_REACHED') {
        try {
          const opts = await adminService.getRecoveryOptions();
          if (opts.fallbackAvailable && opts.questions.length === 3) {
            setRecoveryUnlocked(true);
            setRecoveryQuestions(opts.questions);
          }
        } catch {
          // keep error below
        }
      }
      setError(err instanceof ApiRequestError ? err.message : 'Owner OTP delivery failed.');
    } finally {
      setSending(false);
    }
  };

  const confirmOtpForm = async (event: FormEvent) => {
    event.preventDefault();
    if (verifying) return;
    if (!identity || !/^\d{6}$/.test(otp)) {
      setError('Enter the 6-digit owner verification OTP.');
      return;
    }
    setVerifying(true);
    setError(null);
    try {
      const result = await adminService.verifyOtp(identity.email, otp);
      setOtpVerified(true);
      setOwnerSessionToken(result.ownerSessionToken);
      ownerSessionTokenRef.current = result.ownerSessionToken;
      if (session?.customerId) {
        saveStoredOwnerSessionToken(
          session.customerId,
          result.ownerSessionToken,
          session.expiresAt
        );
      }
      if (
        typeof result.provisioned === 'boolean' &&
        typeof result.setupRequired === 'boolean'
      ) {
        const synced = {
          ...identity,
          provisioned: result.provisioned,
          setupRequired: result.setupRequired,
        };
        setIdentity(synced);
        identityRef.current = synced;
      }
      setMessage('Email OTP Verified Successfully.');
    } catch (err) {
      removeStoredOwnerSessionToken(session?.customerId);
      setOtpVerified(false);
      setOwnerSessionToken('');
      ownerSessionTokenRef.current = '';
      setError(
        err instanceof ApiRequestError && err.code === 'INVALID_OTP'
          ? 'Incorrect OTP. Please enter the correct OTP.'
          : err instanceof ApiRequestError
            ? err.message
            : 'Owner OTP verification failed.'
      );
    } finally {
      setVerifying(false);
    }
  };

  const handleRecoveryVerifyStep1 = async () => {
    const a1 = recoveryAnswers[1]?.trim() || '';
    const a2 = recoveryAnswers[2]?.trim() || '';
    const a3 = recoveryAnswers[3]?.trim() || '';
    if (!a1 || !a2 || !a3) {
      setError('Please answer all 3 Owner Recovery Questions.');
      return;
    }
    setError(null);
    setRecovering(true);
    try {
      const res = await adminService.verifyRecoveryQuestions([
        { questionNumber: 1, answer: a1 },
        { questionNumber: 2, answer: a2 },
        { questionNumber: 3, answer: a3 },
      ]);
      setRecoveryStepToken(res.recoveryStepToken);
      setMessage(res.message);
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : 'Owner recovery verification failed.');
    } finally {
      setRecovering(false);
    }
  };

  const handleRecoveryCompleteStep2 = async () => {
    if (!recoveryStepToken || !recoveryBootstrapSecret.trim()) return;
    setError(null);
    setRecovering(true);
    try {
      const res = await adminService.completeRecoveryWithBootstrap(
        recoveryStepToken,
        recoveryBootstrapSecret.trim()
      );
      setOwnerSessionToken(res.ownerSessionToken);
      ownerSessionTokenRef.current = res.ownerSessionToken;
      if (session?.customerId) {
        saveStoredOwnerSessionToken(session.customerId, res.ownerSessionToken, session.expiresAt);
      }
      setOtpVerified(true);
      setRecoveryUnlocked(false);
      setRecoveryStepToken('');
      setRecoveryAnswers({ 1: '', 2: '', 3: '' });
      setRecoveryBootstrapSecret('');
      setMessage(res.message);
      // Unprovisioned owners must complete explicit one-time provisioning before opening /dashboard.
      if (!identity?.setupRequired) {
        await openDashboard(res.ownerSessionToken);
      }
    } catch (err) {
      if (
        err instanceof ApiRequestError &&
        (err.code === 'OWNER_RECOVERY_STEP1_INVALID' ||
          err.code === 'OWNER_RECOVERY_STEP1_REQUIRED')
      ) {
        setRecoveryStepToken('');
        setRecoveryBootstrapSecret('');
      }
      setError(err instanceof ApiRequestError ? err.message : 'Owner bootstrap confirmation failed.');
    } finally {
      setRecovering(false);
    }
  };

  const handleAdminApiError = useCallback(
    (err: unknown, fallbackMessage: string) => {
      if (
        err instanceof ApiRequestError &&
        (err.status === 401 || err.code.startsWith('OWNER_SESSION'))
      ) {
        removeStoredOwnerSessionToken(session?.customerId);
        resetAdminSessionState();
        setError('Fresh Owner Email OTP verification is required to load live Admin records.');
        return;
      }
      if (
        err instanceof ApiRequestError &&
        err.status === 403 &&
        ['ADMIN_FORBIDDEN', 'OWNER_REVOKED', 'OWNER_EMAIL_UNVERIFIED'].includes(err.code)
      ) {
        removeStoredOwnerSessionToken(session?.customerId);
        resetAdminSessionState();
        setIdentity(null);
        identityRef.current = null;
        window.dispatchEvent(new Event('mockstra-owner-updated'));
        setError(err.message);
        return;
      }
      if (err instanceof ApiRequestError && err.status === 403 && err.code === 'OWNER_NOT_PROVISIONED') {
        setDashboard(null);
        setIdentity((prev) =>
          prev ? { ...prev, provisioned: false, setupRequired: true } : prev
        );
        if (identityRef.current) {
          identityRef.current = {
            ...identityRef.current,
            provisioned: false,
            setupRequired: true,
          };
        }
        setError(err.message);
        return;
      }
      setError(err instanceof ApiRequestError ? err.message : fallbackMessage);
    },
    [resetAdminSessionState, session?.customerId]
  );

  const openDashboard = async (tokenToUse: string) => {
    setDashboard(await adminService.getDashboard(tokenToUse));
    setWorkspace('summary');
    if (locationPathnameRef.current !== '/admin/summary') {
      skipPathSyncRef.current = '/admin/summary';
      navigate('/admin/summary');
    }
  };

  const handleProvisionAndContinue = async () => {
    const activeToken = ownerSessionTokenRef.current;
    if (!activeToken) {
      setError('Verify your 6-digit Owner Email OTP first.');
      return;
    }
    if (identity?.bootstrapRequired && !bootstrapSecret.trim()) {
      setError('Enter the Owner Bootstrap Authorization Secret created in terminal setup.');
      return;
    }
    if (!approveProvision) {
      setError('Please check the one-time Owner provisioning approval box to continue.');
      return;
    }
    setProvisioning(true);
    setError(null);
    try {
      const res = await adminService.provisionOwner(
        activeToken,
        identity?.bootstrapRequired ? bootstrapSecret.trim() : undefined
      );
      setIdentity(res.owner);
      identityRef.current = res.owner;
      setBootstrapSecret('');
      setMessage('Owner Verification Successful.');
      window.dispatchEvent(new Event('mockstra-owner-updated'));
      await openDashboard(activeToken);
    } catch (err) {
      handleAdminApiError(err, 'Unable to complete one-time owner provisioning.');
    } finally {
      setProvisioning(false);
    }
  };

  const continueToDashboard = async () => {
    const activeToken = ownerSessionTokenRef.current;
    if (!activeToken) return;
    setError(null);
    setOpeningDashboard(true);
    try {
      await openDashboard(activeToken);
    } catch (err) {
      handleAdminApiError(err, 'Unable to open owner dashboard.');
    } finally {
      setOpeningDashboard(false);
    }
  };

  const loadCustomers = useCallback(
    async (searchVal = customerSearch, statusVal = customerStatus) => {
      setError(null);
      setLoadingModule(true);
      try {
        const result = await adminService.getCustomers(ownerSessionTokenRef.current, {
          search: searchVal || undefined,
          status: statusVal || undefined,
        });
        setCustomers(result.items);
      } catch (err) {
        handleAdminApiError(err, 'Unable to load customers.');
      } finally {
        setLoadingModule(false);
      }
    },
    [customerSearch, customerStatus, handleAdminApiError]
  );

  const loadTransactions = useCallback(
    async (overrides?: {
      search?: string;
      txType?: string;
      status?: string;
      dateFrom?: string;
      dateTo?: string;
    }) => {
      setError(null);
      setLoadingModule(true);
      try {
        const result = await adminService.getTransactions(ownerSessionTokenRef.current, {
          search: overrides?.search ?? (txSearch || undefined),
          txType: overrides?.txType ?? (txType || undefined),
          status: overrides?.status ?? (txStatus || undefined),
          dateFrom: overrides?.dateFrom ?? (txDateFrom || undefined),
          dateTo: overrides?.dateTo ?? (txDateTo || undefined),
        });
        setTransactions(result.items);
      } catch (err) {
        handleAdminApiError(err, 'Unable to load transactions.');
      } finally {
        setLoadingModule(false);
      }
    },
    [txSearch, txType, txStatus, txDateFrom, txDateTo, handleAdminApiError]
  );

  const loadAnalytics = useCallback(
    async (period: 'daily' | 'monthly' | 'yearly' = analyticsPeriod) => {
      setError(null);
      setAnalyticsPeriod(period);
      setLoadingModule(true);
      try {
        setAnalytics(await adminService.getAnalytics(ownerSessionTokenRef.current, period));
      } catch (err) {
        handleAdminApiError(err, 'Unable to load admin analytics.');
      } finally {
        setLoadingModule(false);
      }
    },
    [analyticsPeriod, handleAdminApiError]
  );

  const fetchModuleLiveData = useCallback(
    async (next: AdminWorkspaceTab, tokenOverride?: string) => {
      const tokenToUse = tokenOverride ?? ownerSessionTokenRef.current;
      if (next === 'customers') {
        const result = await adminService.getCustomers(tokenToUse, {
          search: customerSearch || undefined,
          status: customerStatus || undefined,
        });
        setCustomers(result.items);
      } else if (next === 'transactions') {
        const result = await adminService.getTransactions(tokenToUse, {
          search: txSearch || undefined,
          txType: txType || undefined,
          status: txStatus || undefined,
          dateFrom: txDateFrom || undefined,
          dateTo: txDateTo || undefined,
        });
        setTransactions(result.items);
      } else if (next === 'analytics') {
        setAnalytics(await adminService.getAnalytics(tokenToUse, analyticsPeriod));
      } else if (next === 'support') {
        const res = await adminService.getSupportRequests(tokenToUse);
        setSupportTickets(res.items);
      } else if (next === 'security') {
        const res = await adminService.getPlatformAuditLogs(tokenToUse);
        setPlatformAuditLogs(res.items);
      } else if (next === 'audit') {
        const res = await adminService.getAuditLogs(tokenToUse);
        setAuditLogs(res.items);
      } else if (next === 'summary') {
        setDashboard(await adminService.getDashboard(tokenToUse));
      }
    },
    [
      customerSearch,
      customerStatus,
      txSearch,
      txType,
      txStatus,
      txDateFrom,
      txDateTo,
      analyticsPeriod,
    ]
  );

  fetchModuleLiveDataRef.current = fetchModuleLiveData;
  handleAdminApiErrorRef.current = handleAdminApiError;

  const openWorkspace = async (next: AdminWorkspaceTab) => {
    setError(null);
    setWorkspace(next);
    const mod = ADMIN_MODULES.find((item) => item.id === next);
    if (mod && location.pathname !== mod.path) {
      skipPathSyncRef.current = mod.path;
      navigate(mod.path);
    }
    if (
      next === 'activation' ||
      !ownerSessionTokenRef.current ||
      identityRef.current?.setupRequired
    ) {
      return;
    }
    setLoadingModule(true);
    try {
      await fetchModuleLiveData(next, ownerSessionTokenRef.current);
    } catch (err) {
      handleAdminApiError(err, 'Unable to load admin workspace tab.');
    } finally {
      setLoadingModule(false);
    }
  };

  const verifyBackendModuleAccess = async (next: AdminWorkspaceTab) => {
    setError(null);
    setLoadingModule(true);
    try {
      await fetchModuleLiveData(next === 'activation' ? 'summary' : next, ownerSessionTokenRef.current);
      setMessage('Backend authorization confirmed and live SQLite records loaded.');
    } catch (err) {
      handleAdminApiError(err, 'Backend authorization check failed.');
    } finally {
      setLoadingModule(false);
    }
  };

  const handleInspectCustomer = async (customerId: number) => {
    setError(null);
    setLoadingCustomerId(customerId);
    try {
      setSelectedCustomer(
        await adminService.getCustomerDetail(ownerSessionTokenRef.current, customerId)
      );
    } catch (err) {
      handleAdminApiError(err, 'Unable to load customer detail.');
    } finally {
      setLoadingCustomerId(null);
    }
  };

  const handleExport = async (
    type: 'customers' | 'transactions' | 'analytics' | 'audit' | 'platform_audit' | 'support_requests',
    params?: Record<string, string | undefined>
  ) => {
    setExporting(true);
    setError(null);
    try {
      const { blob, filename } = await adminService.exportCsv(
        ownerSessionTokenRef.current,
        type,
        params
      );
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      handleAdminApiError(err, 'CSV export failed.');
    } finally {
      setExporting(false);
    }
  };

  const handleEndSession = async () => {
    try {
      await adminService.logoutAdmin();
    } catch {
      // Ignore if session already expired
    }
    removeStoredOwnerSessionToken(session?.customerId);
    resetAdminSessionState();
    setWorkspace('activation');
    if (location.pathname !== '/admin/activation') {
      skipPathSyncRef.current = '/admin/activation';
      navigate('/admin/activation');
    }
    setMessage('Admin session ended. Verify via Email OTP in Owner Activation to reopen.');
  };

  const chartData =
    analytics?.transactions
      .slice()
      .reverse()
      .map((item) => ({
        period: item.period,
        Credits: Math.round((item.credit_paise || 0) / 100),
        Debits: Math.round((item.debit_paise || 0) / 100),
      })) ?? [];

  return (
    <BankingLayout>
      <div className="space-y-5">
        <div className="flex justify-center">
          <ModuleIconBadge
            module="admin"
            label={identity?.setupRequired ? 'Owner Setup' : 'Admin'}
          />
        </div>

        <WatermarkCard className="min-w-0 max-w-full overflow-hidden p-5 sm:p-7">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-mockstra-border/70 pb-4">
            <div>
              <h1 className="text-xl font-extrabold text-mockstra-ink">
                {identity?.setupRequired && !dashboard
                  ? 'Owner Setup & Identity Provisioning'
                  : dashboard
                    ? 'Mockstra Bank Admin Dashboard'
                    : 'Owner Verification'}
              </h1>
              <p className="text-xs text-mockstra-muted">
                Read-only operational monitoring backed by physically separated Database 1 &amp; Database 2.
              </p>
            </div>
            {(dashboard || ownerSessionToken) && (
              <div className="flex flex-wrap items-center gap-2">
                {identity?.ownerPrincipalId && (
                  <span className="rounded-full border border-mockstra-border bg-white px-3 py-1 text-[11px] font-bold text-mockstra-ink">
                    Principal: {identity.ownerPrincipalId}
                  </span>
                )}
                <Button
                  variant="secondary"
                  size="sm"
                  leftIcon={<LogOut size={14} />}
                  onClick={() => void handleEndSession()}
                >
                  End Admin Session
                </Button>
              </div>
            )}
          </div>

          {error && <AlertBanner tone="error" title="Owner Access" message={error} className="mt-4" />}

          {loadingIdentity ? (
            <p className="mt-4 text-xs text-mockstra-muted">Verifying singleton owner identity...</p>
          ) : !identity ? (
            <p className="mt-4 text-xs text-mockstra-muted">
              Only the authenticated platform owner matching the encrypted Database 2 Owner Principal can access this workspace.
            </p>
          ) : (
            <div className="mt-5 space-y-6">
              {/* Persistent Admin Module Navigation — all modules, pages, and icons visible even before Owner activation */}
              <nav
                aria-label="Admin portal modules"
                className="flex flex-wrap gap-2 border-b border-mockstra-border/70 pb-3"
              >
                {ADMIN_MODULES.map((mod) => {
                  const Icon = mod.icon;
                  return (
                    <Button
                      key={mod.id}
                      type="button"
                      variant={workspace === mod.id ? 'gradient' : 'secondary'}
                      size="sm"
                      leftIcon={<Icon size={14} />}
                      onClick={() => void openWorkspace(mod.id)}
                    >
                      {mod.label}
                    </Button>
                  );
                })}
              </nav>

              {!dashboard && workspace !== 'activation' && (
                <div
                  className={`space-y-3 rounded-xl border p-4 ${
                    identity.setupRequired
                      ? 'border-amber-200 bg-amber-50/70'
                      : 'border-mockstra-periwinkle/40 bg-[#F0F4FE]/70'
                  }`}
                >
                  <AlertBanner
                    tone={identity.setupRequired ? 'warning' : 'info'}
                    title={
                      identity.setupRequired
                        ? ownerSessionToken
                          ? 'OTP Verified — Complete Initial Owner Provisioning'
                          : 'Awaiting Owner Action — Live Operational Data Enforced by Backend'
                        : 'Owner Verification Required for Live SQLite Records'
                    }
                    message={
                      identity.setupRequired
                        ? ownerSessionToken
                          ? 'Your Email OTP is verified. Return to Owner Activation, enter your private Bootstrap Authorization Secret, and approve one-time provisioning to unlock live SQLite records (protected backend endpoints enforce 403 OWNER_NOT_PROVISIONED).'
                          : 'All Admin pages are visible and navigable. Complete Email OTP verification and supply your private Bootstrap Secret in Owner Activation before loading live records (protected backend endpoints enforce 403 OWNER_NOT_PROVISIONED).'
                        : 'All Admin pages are visible and navigable. Complete Brevo Email OTP verification in Owner Activation to load live Database 1 & Database 2 records.'
                    }
                  />
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      variant="gradient"
                      size="sm"
                      leftIcon={<ShieldCheck size={14} />}
                      onClick={() => void openWorkspace('activation')}
                    >
                      Open Owner Activation
                    </Button>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      leftIcon={<Activity size={14} />}
                      onClick={() => void verifyBackendModuleAccess(workspace)}
                    >
                      Verify Backend Authorization
                    </Button>
                  </div>
                </div>
              )}

              {/* Overview KPIs visible across operational Summary or whenever live dashboard is active */}
              {(dashboard || workspace === 'summary') && (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                  {[
                    {
                      label: 'Total Customers',
                      value: dashboard ? dashboard.total_customers : 'Ready',
                      sub: dashboard
                        ? `${dashboard.active_customers} Active • ${dashboard.inactive_customers} Inactive`
                        : 'Awaiting Owner session',
                    },
                    {
                      label: 'Total Accounts',
                      value: dashboard ? dashboard.total_accounts : 'Ready',
                      sub: dashboard
                        ? `${dashboard.active_accounts} Active • Balance ${formatInrFromPaise(dashboard.total_balance_paise ?? 0)}`
                        : 'Awaiting Owner session',
                    },
                    {
                      label: 'Cash Deposits',
                      value: dashboard ? dashboard.deposits_count ?? 0 : 'Ready',
                      sub: dashboard ? formatInrFromPaise(dashboard.deposits_paise ?? 0) : 'Awaiting Owner session',
                    },
                    {
                      label: 'Cash Withdrawals',
                      value: dashboard ? dashboard.withdrawals_count ?? 0 : 'Ready',
                      sub: dashboard ? formatInrFromPaise(dashboard.withdrawals_paise ?? 0) : 'Awaiting Owner session',
                    },
                    {
                      label: 'ATM Transactions',
                      value: dashboard ? dashboard.atm_transactions_count ?? 0 : 'Ready',
                      sub: dashboard ? formatInrFromPaise(dashboard.atm_transactions_paise ?? 0) : 'Awaiting Owner session',
                    },
                    {
                      label: 'Cards',
                      value: dashboard ? dashboard.total_cards : 'Ready',
                      sub: dashboard
                        ? `${dashboard.active_cards ?? 0} Active • ${dashboard.deactivated_cards ?? 0} Deactivated (${dashboard.blocked_pin_cards ?? 0} PIN locked)`
                        : 'Awaiting Owner session',
                    },
                    {
                      label: 'Money Transfers',
                      value: dashboard ? dashboard.money_transfers_count ?? 0 : 'Ready',
                      sub: dashboard ? formatInrFromPaise(dashboard.money_transfers_paise ?? 0) : 'Awaiting Owner session',
                    },
                    {
                      label: 'Total Transaction Volume',
                      value: dashboard ? formatInrFromPaise(dashboard.total_transaction_volume_paise ?? 0) : 'Ready',
                      sub: dashboard ? `${dashboard.total_transactions} ledger entries` : 'Awaiting Owner session',
                    },
                    {
                      label: 'AI Assistant Usage',
                      value: dashboard ? dashboard.ai_usage : 'Ready',
                      sub: dashboard
                        ? `${dashboard.ai_messages_count ?? 0} messages • ${dashboard.ai_documents_count ?? 0} docs`
                        : 'Awaiting Owner session',
                    },
                    {
                      label: 'Support & Security Alerts',
                      value: dashboard ? `${dashboard.support_requests_open ?? 0} Open` : 'Ready',
                      sub: dashboard
                        ? `${dashboard.support_requests_total ?? 0} tickets • ${dashboard.security_alerts_count ?? 0} alerts`
                        : 'Awaiting Owner session',
                    },
                  ].map((kpi) => (
                    <div
                      key={kpi.label}
                      className="rounded-xl border border-mockstra-border/80 bg-white/90 p-3.5 shadow-soft"
                    >
                      <p className="text-[11px] font-bold uppercase tracking-wide text-mockstra-muted">
                        {kpi.label}
                      </p>
                      <p className="mt-1 text-xl font-black text-mockstra-ink">{kpi.value}</p>
                      <p className="mt-0.5 text-[11px] text-mockstra-muted">{kpi.sub}</p>
                    </div>
                  ))}
                </div>
              )}

              {workspace === 'summary' && (
                <div className="grid gap-4 md:grid-cols-2">
                  <div className="min-w-0 rounded-xl border border-mockstra-border bg-white p-4">
                    <h3 className="text-sm font-extrabold text-mockstra-ink">
                      Verified Owner Identity (Read-Only)
                    </h3>
                    <dl className="mt-3 grid grid-cols-2 gap-2 text-xs">
                      <dt className="min-w-0 text-mockstra-muted">Full Name</dt>
                      <dd className="min-w-0 break-words font-semibold text-mockstra-ink">{identity.fullName}</dd>
                      <dt className="min-w-0 text-mockstra-muted">Age / DOB</dt>
                      <dd className="min-w-0 break-words font-semibold text-mockstra-ink">
                        {identity.age ?? '—'} yrs ({identity.dateOfBirth})
                      </dd>
                      <dt className="min-w-0 text-mockstra-muted">Registered Email</dt>
                      <dd className="min-w-0 break-all font-semibold text-mockstra-ink">{identity.email}</dd>
                      <dt className="min-w-0 text-mockstra-muted">Active Account Number</dt>
                      <dd className="min-w-0 break-all font-mono font-semibold text-mockstra-ink">
                        {identity.accountNumber || '—'}
                      </dd>
                      <dt className="min-w-0 text-mockstra-muted">IFSC Code</dt>
                      <dd className="min-w-0 break-all font-mono font-semibold text-mockstra-ink">
                        {identity.mockIfscCode || '—'}
                      </dd>
                      <dt className="min-w-0 text-mockstra-muted">Activation Status</dt>
                      <dd className="min-w-0 break-words font-semibold text-mockstra-ink">
                        {identity.setupRequired ? 'Awaiting Owner Action (pending_provisioning)' : 'ACTIVE'}
                      </dd>
                      {dashboard?.databaseDiagnostics && (
                        <>
                          <dt className="min-w-0 text-mockstra-muted">DB1 Customer UUID</dt>
                          <dd className="min-w-0 break-all font-mono text-[11px] font-semibold text-mockstra-ink">
                            {dashboard.databaseDiagnostics.customerBankingDb?.databaseInstanceUuid ??
                              dashboard.databaseDiagnostics.databaseInstanceUuid}
                          </dd>
                          <dt className="min-w-0 text-mockstra-muted">DB2 Admin UUID</dt>
                          <dd className="min-w-0 break-all font-mono text-[11px] font-semibold text-mockstra-ink">
                            {dashboard.databaseDiagnostics.ownerAdminSecurityDb?.databaseInstanceUuid ?? '—'}
                          </dd>
                          <dt className="min-w-0 text-mockstra-muted">Physical Separation</dt>
                          <dd className="min-w-0 break-words font-mono font-semibold text-mockstra-success">
                            {dashboard.databaseDiagnostics.physicallySeparated ? '2 Physical SQLite DBs Verified' : 'Check DB Config'}
                          </dd>
                        </>
                      )}
                    </dl>
                  </div>
                  <div className="min-w-0 rounded-xl border border-mockstra-border bg-white p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-sm font-extrabold text-mockstra-ink">
                        Quick Filtered CSV Exports
                      </h3>
                      {dashboard && (
                        <Button
                          variant="secondary"
                          size="sm"
                          loading={loadingModule}
                          leftIcon={<RefreshCw size={14} />}
                          onClick={() => void verifyBackendModuleAccess('summary')}
                        >
                          Refresh Summary
                        </Button>
                      )}
                    </div>
                    <p className="mt-1 text-xs text-mockstra-muted">
                      Downloads SQLite-backed CSV snapshots with formula-injection neutralization through authenticated Admin APIs.
                    </p>
                    <div className="mt-4 flex flex-wrap gap-2">
                      <Button
                        variant="outlined"
                        size="sm"
                        loading={exporting}
                        leftIcon={<Download size={14} />}
                        onClick={() => void handleExport('customers')}
                      >
                        Customers CSV
                      </Button>
                      <Button
                        variant="outlined"
                        size="sm"
                        loading={exporting}
                        leftIcon={<Download size={14} />}
                        onClick={() => void handleExport('transactions')}
                      >
                        Transactions CSV
                      </Button>
                      <Button
                        variant="outlined"
                        size="sm"
                        loading={exporting}
                        leftIcon={<Download size={14} />}
                        onClick={() => void handleExport('analytics', { period: analyticsPeriod })}
                      >
                        Analytics CSV
                      </Button>
                      <Button
                        variant="outlined"
                        size="sm"
                        loading={exporting}
                        leftIcon={<Download size={14} />}
                        onClick={() => void handleExport('support_requests')}
                      >
                        Support Tickets CSV
                      </Button>
                      <Button
                        variant="outlined"
                        size="sm"
                        loading={exporting}
                        leftIcon={<Download size={14} />}
                        onClick={() => void handleExport('platform_audit')}
                      >
                        Security Events CSV
                      </Button>
                      <Button
                        variant="outlined"
                        size="sm"
                        loading={exporting}
                        leftIcon={<Download size={14} />}
                        onClick={() => void handleExport('audit')}
                      >
                        Owner Audit CSV
                      </Button>
                    </div>
                  </div>
                </div>
              )}

              {workspace === 'customers' && (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-end justify-between gap-3">
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        void loadCustomers(customerSearch, customerStatus);
                      }}
                      className="flex flex-wrap items-end gap-2"
                    >
                      <Input
                        label="Search Customers"
                        placeholder="Name, email, code, account..."
                        value={customerSearch}
                        onChange={(e) => setCustomerSearch(e.target.value)}
                      />
                      <Select
                        label="Status"
                        value={customerStatus}
                        options={[
                          { value: '', label: 'All Statuses' },
                          { value: 'active', label: 'Active' },
                          { value: 'inactive', label: 'Inactive' },
                        ]}
                        onChange={(e) => setCustomerStatus(e.target.value)}
                      />
                      <Button
                        type="submit"
                        variant="gradient"
                        size="sm"
                        loading={loadingModule}
                      >
                        Apply
                      </Button>
                    </form>
                    <Button
                      variant="outlined"
                      size="sm"
                      loading={exporting}
                      leftIcon={<Download size={14} />}
                      onClick={() =>
                        void handleExport('customers', {
                          search: customerSearch || undefined,
                          status: customerStatus || undefined,
                        })
                      }
                    >
                      Export Filtered Customers
                    </Button>
                  </div>

                  {loadingModule ? (
                    <TableSkeleton rows={4} cols={6} />
                  ) : (
                  <div className="overflow-x-auto rounded-xl border border-mockstra-border bg-white">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-mockstra-bg-alt/70 text-[11px] uppercase text-mockstra-muted">
                        <tr>
                          <th className="p-3">Customer</th>
                          <th className="p-3">Email</th>
                          <th className="p-3">Account &amp; IFSC</th>
                          <th className="p-3">Balance</th>
                          <th className="p-3">Status</th>
                          <th className="p-3">Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {customers.map((customer) => (
                          <tr key={customer.id} className="border-t border-mockstra-border">
                            <td className="p-3 font-semibold text-mockstra-ink">
                              {[customer.first_name, customer.middle_name, customer.last_name]
                                .filter(Boolean)
                                .join(' ') || '—'}
                              <div className="text-[11px] font-normal text-mockstra-muted">
                                {customer.customer_code}
                              </div>
                            </td>
                            <td className="p-3">{customer.email}</td>
                            <td className="p-3 font-mono">
                              <div>{customer.account_number || '—'}</div>
                              <div className="text-[11px] text-mockstra-muted">
                                {customer.mock_ifsc_code || '—'} • {customer.status || '—'}
                              </div>
                            </td>
                            <td className="p-3 font-semibold">
                              {customer.balance_paise != null
                                ? formatInrFromPaise(customer.balance_paise)
                                : '—'}
                            </td>
                            <td className="p-3">{customer.is_active ? 'Active' : 'Inactive'}</td>
                            <td className="p-3">
                              <Button
                                variant="secondary"
                                size="sm"
                                loading={loadingCustomerId === customer.id}
                                onClick={() => void handleInspectCustomer(customer.id)}
                              >
                                Inspect
                              </Button>
                            </td>
                          </tr>
                        ))}
                        {customers.length === 0 && (
                          <tr>
                            <td colSpan={6} className="p-5 text-center text-mockstra-muted">
                              No matching customers found.
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                  )}

                  {selectedCustomer && (
                    <div className="rounded-xl border border-mockstra-purple/40 bg-mockstra-bg-alt/40 p-4 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h3 className="text-sm font-extrabold text-mockstra-ink">
                          Customer Detail (Read-Only):{' '}
                          {[
                            selectedCustomer.customer.first_name,
                            selectedCustomer.customer.middle_name,
                            selectedCustomer.customer.last_name,
                          ]
                            .filter(Boolean)
                            .join(' ')}
                        </h3>
                        <Button variant="secondary" size="sm" onClick={() => setSelectedCustomer(null)}>
                          Close
                        </Button>
                      </div>
                      <div className="grid gap-2 text-xs sm:grid-cols-3">
                        <div className="min-w-0 break-words">
                          <span className="text-mockstra-muted">Code: </span>
                          <strong>{selectedCustomer.customer.customer_code}</strong>
                        </div>
                        <div className="min-w-0 break-words">
                          <span className="text-mockstra-muted">Email: </span>
                          <strong className="break-all">
                            {selectedCustomer.customer.email} (
                            {selectedCustomer.customer.email_verified ? 'Verified' : 'Unverified'})
                          </strong>
                        </div>
                        <div className="min-w-0 break-words">
                          <span className="text-mockstra-muted">DOB / Age: </span>
                          <strong>
                            {selectedCustomer.customer.date_of_birth} ({selectedCustomer.customer.age ?? '—'} yrs)
                          </strong>
                        </div>
                        <div className="min-w-0 break-words">
                          <span className="text-mockstra-muted">Account Number: </span>
                          <strong className="break-all font-mono">
                            {selectedCustomer.customer.account_number || '—'}
                          </strong>
                        </div>
                        <div className="min-w-0 break-words">
                          <span className="text-mockstra-muted">IFSC Code: </span>
                          <strong className="font-mono">
                            {selectedCustomer.customer.mock_ifsc_code || '—'}
                          </strong>
                        </div>
                        <div className="min-w-0 break-words">
                          <span className="text-mockstra-muted">Account Balance: </span>
                          <strong>
                            {selectedCustomer.customer.balance_paise != null
                              ? formatInrFromPaise(selectedCustomer.customer.balance_paise)
                              : '—'}
                          </strong>
                        </div>
                        <div className="min-w-0 break-words">
                          <span className="text-mockstra-muted">Account Status: </span>
                          <strong>{selectedCustomer.customer.account_status || '—'}</strong>
                        </div>
                        <div className="min-w-0 break-words">
                          <span className="text-mockstra-muted">AI Conversations: </span>
                          <strong>{selectedCustomer.aiConversationCount}</strong>
                        </div>
                        <div className="min-w-0 break-words">
                          <span className="text-mockstra-muted">Cards / Txns: </span>
                          <strong>
                            {selectedCustomer.cards.length} card(s) • {selectedCustomer.transactions.length} txn(s)
                          </strong>
                        </div>
                      </div>

                      <div className="space-y-1.5">
                        <h4 className="text-xs font-bold uppercase tracking-wide text-mockstra-muted">
                          Cards ({selectedCustomer.cards.length})
                        </h4>
                        {selectedCustomer.cards.length > 0 ? (
                          <div className="overflow-x-auto rounded-lg border border-mockstra-border bg-white">
                            <table className="w-full text-left text-xs">
                              <thead className="bg-mockstra-bg-alt/70 text-[11px] uppercase text-mockstra-muted">
                                <tr>
                                  <th className="p-2">Card UID</th>
                                  <th className="p-2">Category</th>
                                  <th className="p-2">Masked Number</th>
                                  <th className="p-2">Status</th>
                                  <th className="p-2">Daily Limit</th>
                                  <th className="p-2">PIN Failures</th>
                                </tr>
                              </thead>
                              <tbody>
                                {selectedCustomer.cards.map((card) => (
                                  <tr key={card.card_uid} className="border-t border-mockstra-border">
                                    <td className="p-2 font-mono">{card.card_uid}</td>
                                    <td className="p-2 capitalize">{card.card_category}</td>
                                    <td className="p-2 font-mono">{card.masked_number}</td>
                                    <td className="p-2">{card.status}</td>
                                    <td className="p-2">{formatInrFromPaise(card.daily_limit_paise)}</td>
                                    <td className="p-2">{card.consecutive_pin_failures}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        ) : (
                          <p className="text-xs text-mockstra-muted">No cards issued for this customer.</p>
                        )}
                      </div>

                      <div className="space-y-1.5">
                        <h4 className="text-xs font-bold uppercase tracking-wide text-mockstra-muted">
                          Recent Transactions ({selectedCustomer.transactions.length})
                        </h4>
                        {selectedCustomer.transactions.length > 0 ? (
                          <div className="overflow-x-auto rounded-lg border border-mockstra-border bg-white">
                            <table className="w-full text-left text-xs">
                              <thead className="bg-mockstra-bg-alt/70 text-[11px] uppercase text-mockstra-muted">
                                <tr>
                                  <th className="p-2">UID</th>
                                  <th className="p-2">Type</th>
                                  <th className="p-2">Direction</th>
                                  <th className="p-2">Amount</th>
                                  <th className="p-2">Status</th>
                                  <th className="p-2">Value Date</th>
                                </tr>
                              </thead>
                              <tbody>
                                {selectedCustomer.transactions.map((tx) => (
                                  <tr key={tx.transaction_uid} className="border-t border-mockstra-border">
                                    <td className="p-2 font-mono">{tx.transaction_uid}</td>
                                    <td className="p-2">{tx.tx_type}</td>
                                    <td className="p-2">{tx.direction}</td>
                                    <td className="p-2 font-semibold">{formatInrFromPaise(tx.amount_paise)}</td>
                                    <td className="p-2">{tx.status}</td>
                                    <td className="p-2">{tx.value_date}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        ) : (
                          <p className="text-xs text-mockstra-muted">No transactions recorded for this customer.</p>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {workspace === 'transactions' && (
                <div className="space-y-4">
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void loadTransactions();
                    }}
                    className="grid gap-2 sm:grid-cols-2 lg:grid-cols-6"
                  >
                    <Input
                      label="Search"
                      placeholder="UID or account..."
                      value={txSearch}
                      onChange={(e) => setTxSearch(e.target.value)}
                    />
                    <Select
                      label="Type"
                      value={txType}
                      options={[
                        { value: '', label: 'All Types' },
                        { value: 'deposit', label: 'Cash Deposit' },
                        { value: 'withdrawal', label: 'Cash Withdrawal' },
                        { value: 'atm_deposit', label: 'ATM Deposit' },
                        { value: 'atm_withdrawal', label: 'ATM Withdrawal' },
                        { value: 'transfer_sent', label: 'Transfer Sent' },
                        { value: 'transfer_received', label: 'Transfer Received' },
                        { value: 'adjustment', label: 'Adjustment' },
                        { value: 'reversal', label: 'Reversal' },
                      ]}
                      onChange={(e) => setTxType(e.target.value)}
                    />
                    <Select
                      label="Status"
                      value={txStatus}
                      options={[
                        { value: '', label: 'All' },
                        { value: 'completed', label: 'Completed' },
                        { value: 'reversed', label: 'Reversed' },
                      ]}
                      onChange={(e) => setTxStatus(e.target.value)}
                    />
                    <Input
                      label="From Date"
                      type="date"
                      value={txDateFrom}
                      onChange={(e) => setTxDateFrom(e.target.value)}
                    />
                    <Input
                      label="To Date"
                      type="date"
                      value={txDateTo}
                      onChange={(e) => setTxDateTo(e.target.value)}
                    />
                    <div className="flex items-end gap-2">
                      <Button type="submit" variant="gradient" size="sm" loading={loadingModule}>
                        Filter
                      </Button>
                      <Button
                        type="button"
                        variant="outlined"
                        size="sm"
                        loading={exporting}
                        leftIcon={<Download size={14} />}
                        onClick={() =>
                          void handleExport('transactions', {
                            search: txSearch || undefined,
                            txType: txType || undefined,
                            status: txStatus || undefined,
                            dateFrom: txDateFrom || undefined,
                            dateTo: txDateTo || undefined,
                          })
                        }
                      >
                        CSV
                      </Button>
                    </div>
                  </form>

                  {loadingModule ? (
                    <TableSkeleton rows={4} cols={6} />
                  ) : (
                  <div className="overflow-x-auto rounded-xl border border-mockstra-border bg-white">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-mockstra-bg-alt/70 text-[11px] uppercase text-mockstra-muted">
                        <tr>
                          <th className="p-3">UID</th>
                          <th className="p-3">Type</th>
                          <th className="p-3">Account</th>
                          <th className="p-3">Amount</th>
                          <th className="p-3">Status</th>
                          <th className="p-3">Timestamp</th>
                        </tr>
                      </thead>
                      <tbody>
                        {transactions.map((item) => (
                          <tr key={item.transaction_uid} className="border-t border-mockstra-border">
                            <td className="p-3 font-mono">{item.transaction_uid}</td>
                            <td className="p-3">{item.tx_type}</td>
                            <td className="p-3 font-mono">
                              <div>{item.account_number || '—'}</div>
                              {item.counterparty_account_number && (
                                <div className="text-[11px] text-mockstra-muted">
                                  Counterparty: {item.counterparty_account_number}
                                  {item.counterparty_name ? ` (${item.counterparty_name})` : ''}
                                </div>
                              )}
                            </td>
                            <td className="p-3 font-semibold">{formatInrFromPaise(item.amount_paise)}</td>
                            <td className="p-3">{item.status}</td>
                            <td className="p-3">{formatTimestampDisplay(item.created_at)}</td>
                          </tr>
                        ))}
                        {transactions.length === 0 && (
                          <tr>
                            <td colSpan={6} className="p-5 text-center text-mockstra-muted">
                              No transactions match the selected filters.
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                  )}
                </div>
              )}

              {workspace === 'analytics' && (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap gap-2">
                      {(['daily', 'monthly', 'yearly'] as const).map((period) => (
                        <Button
                          key={period}
                          variant={analyticsPeriod === period ? 'gradient' : 'secondary'}
                          size="sm"
                          loading={loadingModule && analyticsPeriod === period}
                          onClick={() => void loadAnalytics(period)}
                        >
                          {period[0].toUpperCase() + period.slice(1)}
                        </Button>
                      ))}
                    </div>
                    <Button
                      variant="outlined"
                      size="sm"
                      loading={exporting}
                      leftIcon={<Download size={14} />}
                      onClick={() => void handleExport('analytics', { period: analyticsPeriod })}
                    >
                      Export {analyticsPeriod} Analytics CSV
                    </Button>
                  </div>

                  {loadingModule ? (
                    <TableSkeleton rows={3} cols={3} />
                  ) : (
                    <>
                      {chartData.length > 0 && (
                        <div className="h-64 w-full rounded-xl border border-mockstra-border bg-white p-3">
                          <ResponsiveContainer width="100%" height="100%">
                            <BarChart data={chartData}>
                              <CartesianGrid strokeDasharray="3 3" />
                              <XAxis dataKey="period" />
                              <YAxis />
                              <Tooltip />
                              <Legend />
                              <Bar dataKey="Credits" fill="#26966B" />
                              <Bar dataKey="Debits" fill="#9D72DE" />
                            </BarChart>
                          </ResponsiveContainer>
                        </div>
                      )}

                      <div className="grid gap-3 sm:grid-cols-2">
                        <div className="min-w-0 rounded-xl border border-mockstra-border bg-white p-4">
                          <p className="text-xs font-bold text-mockstra-muted">
                            Transaction Periods ({analytics?.period ?? analyticsPeriod})
                          </p>
                          <div className="mt-2 space-y-1.5 text-xs">
                            {analytics?.transactions.length ? (
                              analytics.transactions.map((row) => (
                                <div key={row.period} className="flex flex-wrap justify-between gap-x-3 gap-y-0.5">
                                  <span className="font-mono">{row.period}</span>
                                  <span>
                                    {row.transaction_count} txns (Credit {formatInrFromPaise(row.credit_paise)} / Debit{' '}
                                    {formatInrFromPaise(row.debit_paise)})
                                  </span>
                                </div>
                              ))
                            ) : (
                              <p className="text-mockstra-muted">
                                {dashboard
                                  ? 'No analytics transactions recorded for this period.'
                                  : 'Verify Owner authorization to load SQLite period analytics.'}
                              </p>
                            )}
                          </div>
                        </div>
                        <div className="min-w-0 rounded-xl border border-mockstra-border bg-white p-4">
                          <p className="text-xs font-bold text-mockstra-muted">
                            Customer Registrations ({analytics?.period ?? analyticsPeriod})
                          </p>
                          <div className="mt-2 space-y-1.5 text-xs">
                            {analytics?.registrations.length ? (
                              analytics.registrations.map((row) => (
                                <div key={row.period} className="flex flex-wrap justify-between gap-x-3 gap-y-0.5">
                                  <span className="font-mono">{row.period}</span>
                                  <span>{row.customer_count} customer(s)</span>
                                </div>
                              ))
                            ) : (
                              <p className="text-mockstra-muted">
                                {dashboard
                                  ? 'No registrations recorded for this period.'
                                  : 'Verify Owner authorization to load SQLite registration analytics.'}
                              </p>
                            )}
                          </div>
                        </div>
                      </div>
                    </>
                  )}
                </div>
              )}

              {workspace === 'support' && (
                <div className="space-y-4">
                  <div className="flex flex-wrap justify-end gap-2">
                    <Button
                      variant="secondary"
                      size="sm"
                      loading={loadingModule}
                      leftIcon={<RefreshCw size={14} />}
                      onClick={() => void verifyBackendModuleAccess('support')}
                    >
                      Refresh Support Tickets
                    </Button>
                    <Button
                      variant="outlined"
                      size="sm"
                      loading={exporting}
                      leftIcon={<Download size={14} />}
                      onClick={() => void handleExport('support_requests')}
                    >
                      Export Support Tickets CSV
                    </Button>
                  </div>
                  {loadingModule ? (
                    <TableSkeleton rows={4} cols={5} />
                  ) : (
                  <div className="overflow-x-auto rounded-xl border border-mockstra-border bg-white">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-mockstra-bg-alt/70 text-[11px] uppercase text-mockstra-muted">
                        <tr>
                          <th className="p-3">UID</th>
                          <th className="p-3">Customer</th>
                          <th className="p-3">Category</th>
                          <th className="p-3">Subject</th>
                          <th className="p-3">Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {supportTickets.map((t) => (
                          <tr key={t.request_uid} className="border-t border-mockstra-border">
                            <td className="p-3 font-mono">{t.request_uid}</td>
                            <td className="p-3 font-mono">{t.customer_code}</td>
                            <td className="p-3">{t.category}</td>
                            <td className="p-3 font-semibold">{t.subject}</td>
                            <td className="p-3">{t.status}</td>
                          </tr>
                        ))}
                        {supportTickets.length === 0 && (
                          <tr>
                            <td colSpan={5} className="p-5 text-center text-mockstra-muted">
                              No customer support requests recorded.
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                  )}
                </div>
              )}

              {workspace === 'security' && (
                <div className="space-y-4">
                  <div className="flex flex-wrap justify-end gap-2">
                    <Button
                      variant="secondary"
                      size="sm"
                      loading={loadingModule}
                      leftIcon={<RefreshCw size={14} />}
                      onClick={() => void verifyBackendModuleAccess('security')}
                    >
                      Refresh Security Logs
                    </Button>
                    <Button
                      variant="outlined"
                      size="sm"
                      loading={exporting}
                      leftIcon={<Download size={14} />}
                      onClick={() => void handleExport('platform_audit')}
                    >
                      Export Security Logs CSV
                    </Button>
                  </div>
                  {loadingModule ? (
                    <TableSkeleton rows={4} cols={5} />
                  ) : (
                  <div className="overflow-x-auto rounded-xl border border-mockstra-border bg-white">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-mockstra-bg-alt/70 text-[11px] uppercase text-mockstra-muted">
                        <tr>
                          <th className="p-3">Actor</th>
                          <th className="p-3">Action</th>
                          <th className="p-3">Entity</th>
                          <th className="p-3">IP</th>
                          <th className="p-3">Timestamp</th>
                        </tr>
                      </thead>
                      <tbody>
                        {platformAuditLogs.map((log) => (
                          <tr key={log.id} className="border-t border-mockstra-border">
                            <td className="p-3">{log.actor_type || 'customer'}</td>
                            <td className="p-3 font-semibold">{log.action}</td>
                            <td className="p-3 font-mono">
                              {log.entity_type} {log.entity_id ? `(${log.entity_id})` : ''}
                            </td>
                            <td className="p-3 font-mono">{log.ip_address || '—'}</td>
                            <td className="p-3">{formatTimestampDisplay(log.created_at)}</td>
                          </tr>
                        ))}
                        {platformAuditLogs.length === 0 && (
                          <tr>
                            <td colSpan={5} className="p-5 text-center text-mockstra-muted">
                              No security events logged yet.
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                  )}
                </div>
              )}

              {workspace === 'audit' && (
                <div className="space-y-4">
                  <div className="flex flex-wrap justify-end gap-2">
                    <Button
                      variant="secondary"
                      size="sm"
                      loading={loadingModule}
                      leftIcon={<RefreshCw size={14} />}
                      onClick={() => void verifyBackendModuleAccess('audit')}
                    >
                      Refresh Owner Audit Log
                    </Button>
                    <Button
                      variant="outlined"
                      size="sm"
                      loading={exporting}
                      leftIcon={<Download size={14} />}
                      onClick={() => void handleExport('audit')}
                    >
                      Export Audit Log CSV
                    </Button>
                  </div>
                  {loadingModule ? (
                    <TableSkeleton rows={4} cols={4} />
                  ) : (
                  <div className="overflow-x-auto rounded-xl border border-mockstra-border bg-white">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-mockstra-bg-alt/70 text-[11px] uppercase text-mockstra-muted">
                        <tr>
                          <th className="p-3">Action</th>
                          <th className="p-3">Entity</th>
                          <th className="p-3">IP Address</th>
                          <th className="p-3">Timestamp</th>
                        </tr>
                      </thead>
                      <tbody>
                        {auditLogs.map((log) => (
                          <tr key={log.id} className="border-t border-mockstra-border">
                            <td className="p-3 font-semibold">{log.action}</td>
                            <td className="p-3 font-mono">
                              {log.entity_type} {log.entity_id ? `(${log.entity_id})` : ''}
                            </td>
                            <td className="p-3 font-mono">{log.ip_address || '—'}</td>
                            <td className="p-3">{formatTimestampDisplay(log.created_at)}</td>
                          </tr>
                        ))}
                        {auditLogs.length === 0 && (
                          <tr>
                            <td colSpan={4} className="p-5 text-center text-mockstra-muted">
                              No audit log entries recorded yet.
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                  )}
                </div>
              )}
              {workspace === 'activation' && (
                <div className="min-w-0 max-w-full space-y-4">
                  {identity.setupRequired && (
                    <AlertBanner
                      tone="info"
                      title="Owner Setup — Unprovisioned Database"
                      message="Your identity matches this environment's Database 2 Owner Principal. Single remaining Owner action: complete Brevo Email OTP verification, enter your private Bootstrap Secret, and confirm provisioning below."
                    />
                  )}

                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    <div className="rounded-xl border border-mockstra-border bg-white/90 p-3">
                      <p className="text-[11px] font-bold uppercase text-mockstra-muted">DB1 ↔ DB2 Identity</p>
                      <p className="mt-0.5 text-xs font-bold text-mockstra-success">3-HMAC Verified</p>
                    </div>
                    <div className="rounded-xl border border-mockstra-border bg-white/90 p-3">
                      <p className="text-[11px] font-bold uppercase text-mockstra-muted">Recovery Questions</p>
                      <p className="mt-0.5 text-xs font-bold text-mockstra-ink">
                        {identity.recoveryQuestionsConfigured ? '3/3 Configured (DB2)' : 'Not Configured'}
                      </p>
                    </div>
                    <div className="rounded-xl border border-mockstra-border bg-white/90 p-3">
                      <p className="text-[11px] font-bold uppercase text-mockstra-muted">Bootstrap Secret</p>
                      <p className="mt-0.5 text-xs font-bold text-mockstra-ink">
                        {identity.bootstrapRequired ? 'Argon2id Required' : 'Standard Approval'}
                      </p>
                    </div>
                    <div className="rounded-xl border border-mockstra-border bg-white/90 p-3">
                      <p className="text-[11px] font-bold uppercase text-mockstra-muted">Provisioning Status</p>
                      <p className="mt-0.5 text-xs font-bold text-mockstra-ink">
                        {identity.setupRequired
                          ? 'Awaiting Owner Action'
                          : dashboard
                            ? 'ACTIVE & Verified'
                            : 'ACTIVE (Verify OTP)'}
                      </p>
                    </div>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    <Input label="Full Name" value={identity.fullName} readOnly />
                    <Input
                      label="Age"
                      value={identity.age != null ? `${identity.age} years` : '—'}
                      readOnly
                    />
                    <Input label="Date of Birth" value={identity.dateOfBirth} readOnly />
                    <Input label="Registered Email" value={identity.email} readOnly />
                    <Input
                      label="Account Number"
                      value={identity.accountNumber || '—'}
                      helperText="Displayed from active SQLite database (not used for owner matching)."
                      readOnly
                    />
                    <Input
                      label="IFSC Code"
                      value={identity.mockIfscCode || '—'}
                      helperText="Displayed from active SQLite database."
                      readOnly
                    />
                  </div>

                  <div className="flex flex-wrap items-center gap-3">
                    <Button
                      type="button"
                      variant="gradient"
                      onClick={sendOtp}
                      loading={sending}
                      leftIcon={<ShieldCheck size={15} />}
                    >
                      {cooldownSec > 0 ? `Resend (${cooldownSec}s)` : 'Send OTP'}
                    </Button>
                    {message && (
                      <p role="status" className="text-xs font-bold text-mockstra-success">
                        {message}
                      </p>
                    )}
                  </div>

                  <form onSubmit={confirmOtpForm} className="space-y-4" noValidate>
                    <PinBoxes
                      length={6}
                      masked={false}
                      label="Owner Email OTP"
                      value={otp}
                      onChange={setOtp}
                      disabled={verifying}
                      ariaPrefix="Owner OTP digit"
                    />

                    <Button variant="secondary" type="submit" loading={verifying}>
                      Confirm
                    </Button>
                  </form>

                  {recoveryUnlocked && recoveryQuestions.length === 3 && (
                    <div className="min-w-0 max-w-full overflow-hidden space-y-3 rounded-xl border border-amber-200 bg-amber-50/50 p-4">
                      <p className="text-xs font-bold text-amber-900">
                        Owner Daily OTP Quota Reached — Step-Up Recovery Questions Unlocked (Database 2)
                      </p>
                      {!recoveryStepToken ? (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            void handleRecoveryVerifyStep1();
                          }}
                          className="space-y-3"
                          noValidate
                        >
                          {recoveryQuestions.map((qItem) => (
                            <Input
                              key={qItem.questionNumber}
                              label={`Q${qItem.questionNumber}. ${qItem.questionText}`}
                              value={recoveryAnswers[qItem.questionNumber] ?? ''}
                              onChange={(e) =>
                                setRecoveryAnswers((prev) => ({
                                  ...prev,
                                  [qItem.questionNumber]: e.target.value,
                                }))
                              }
                            />
                          ))}
                          <Button variant="secondary" type="submit" loading={recovering}>
                            Verify Owner Recovery Questions
                          </Button>
                        </form>
                      ) : (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            void handleRecoveryCompleteStep2();
                          }}
                          className="space-y-3"
                          noValidate
                        >
                          <PasswordInput
                            label="Owner Bootstrap Authorization Secret"
                            placeholder="Enter Bootstrap Secret to complete recovery"
                            value={recoveryBootstrapSecret}
                            onChange={(e) => setRecoveryBootstrapSecret(e.target.value)}
                          />
                          <Button
                            variant="gradient"
                            type="submit"
                            loading={recovering}
                            className="w-full sm:w-auto max-w-full !h-auto min-h-11 py-2.5 px-5 !whitespace-normal text-center leading-snug"
                          >
                            {identity.setupRequired
                              ? 'Complete Owner Recovery Verification'
                              : 'Complete Owner Recovery & Open Admin Dashboard'}
                          </Button>
                        </form>
                      )}
                    </div>
                  )}

                  {otpVerified && (
                    <div className="min-w-0 max-w-full overflow-hidden space-y-3 rounded-xl border border-emerald-200 bg-emerald-50/60 p-4">
                      <p className="text-sm font-bold text-mockstra-success">
                        Owner Verification Successful.
                      </p>
                      {identity.setupRequired ? (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            void handleProvisionAndContinue();
                          }}
                          className="min-w-0 max-w-full space-y-3"
                          noValidate
                        >
                          <p className="text-xs text-mockstra-secondary">
                            Step 2 of 2: Enter your private Owner Bootstrap Authorization Secret and approve one-time provisioning to activate Admin access.
                          </p>
                          {identity.bootstrapRequired && (
                            <PasswordInput
                              label="Owner Bootstrap Authorization Secret"
                              placeholder="Enter terminal bootstrap secret"
                              value={bootstrapSecret}
                              onChange={(e) => setBootstrapSecret(e.target.value)}
                            />
                          )}
                          <div className="min-w-0 max-w-full pt-1">
                            <Checkbox
                              label="I approve controlled one-time Owner provisioning for this active SQLite database."
                              checked={approveProvision}
                              onChange={setApproveProvision}
                            />
                          </div>
                          <div className="pt-1">
                            <Button
                              variant="gradient"
                              type="submit"
                              loading={provisioning}
                              className="w-full sm:w-auto max-w-full !h-auto min-h-11 py-2.5 px-5 !whitespace-normal text-center leading-snug"
                            >
                              Approve Provisioning &amp; Continue to Admin Dashboard
                            </Button>
                          </div>
                        </form>
                      ) : (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            void continueToDashboard();
                          }}
                          className="min-w-0 max-w-full space-y-3"
                          noValidate
                        >
                          <Button
                            variant="gradient"
                            type="submit"
                            loading={openingDashboard}
                            className="w-full sm:w-auto max-w-full !h-auto min-h-11 py-2.5 px-5 !whitespace-normal text-center leading-snug"
                          >
                            Continue to Admin Dashboard
                          </Button>
                        </form>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </WatermarkCard>
      </div>
    </BankingLayout>
  );
}
