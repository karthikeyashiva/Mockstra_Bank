import { ApiRequestError, apiRequest, resolveApiUrl } from './apiClient';

export interface OwnerIdentity {
  customerId: number;
  customerCode: string;
  ownerPrincipalId: string;
  role?: string;
  email: string;
  emailVerified: boolean;
  fullName: string;
  dateOfBirth: string;
  age: number | null;
  accountNumber: string;
  mockIfscCode: string;
  provisioned: boolean;
  setupRequired: boolean;
  bootstrapRequired?: boolean;
  recoveryQuestionsConfigured?: boolean;
}

export interface DbRuntimeDiagnostic {
  domain?: string;
  databaseInstanceUuid: string;
  environmentName: string;
  schemaVersion: string;
  initializedAt: string;
  pragmaDatabaseListFile: string;
}

export interface AdminSummary {
  total_customers: number;
  active_customers: number;
  inactive_customers: number;
  total_accounts: number;
  active_accounts: number;
  total_balance_paise: number;
  total_cards: number;
  active_cards: number;
  deactivated_cards: number;
  blocked_pin_cards?: number;
  total_transactions: number;
  total_transaction_volume_paise?: number;
  deposits_count: number;
  deposits_paise: number;
  withdrawals_count: number;
  withdrawals_paise: number;
  atm_transactions_count: number;
  atm_transactions_paise: number;
  money_transfers_count: number;
  money_transfers_paise: number;
  ai_usage: number;
  ai_messages_count: number;
  ai_documents_count: number;
  support_requests_total?: number;
  support_requests_open?: number;
  security_alerts_count?: number;
  databaseDiagnostics?: DbRuntimeDiagnostic & {
    customerBankingDb?: DbRuntimeDiagnostic;
    ownerAdminSecurityDb?: DbRuntimeDiagnostic;
    physicallySeparated?: boolean;
  };
}

export interface AdminCustomerItem {
  id: number;
  customer_code: string;
  email: string;
  is_active: number;
  created_at: string;
  first_name: string;
  middle_name: string;
  last_name: string;
  date_of_birth: string;
  mobile_number: string | null;
  account_number: string | null;
  mock_ifsc_code: string | null;
  balance_paise: number | null;
  status: string | null;
}

export interface AdminCustomerDetail {
  customer: {
    id: number;
    customer_code: string;
    email: string;
    email_verified: number;
    is_active: number;
    created_at: string;
    first_name: string;
    middle_name: string;
    last_name: string;
    gender: string;
    date_of_birth: string;
    age: number | null;
    mobile_number: string | null;
    account_id: number | null;
    account_number: string | null;
    mock_ifsc_code: string | null;
    balance_paise: number | null;
    account_status: string | null;
  };
  transactions: Array<{
    transaction_uid: string;
    tx_type: string;
    direction: string;
    amount_paise: number;
    status: string;
    channel: string;
    value_date: string;
    created_at: string;
  }>;
  cards: Array<{
    card_uid: string;
    card_category: string;
    masked_number: string;
    status: string;
    consecutive_pin_failures: number;
    daily_limit_paise: number;
    created_at: string;
  }>;
  aiConversationCount: number;
}

export interface AdminTransactionItem {
  transaction_uid: string;
  tx_type: string;
  direction: string;
  amount_paise: number;
  status: string;
  channel: string | null;
  value_date: string;
  created_at: string;
  customer_id: number | null;
  account_number: string | null;
  counterparty_account_number: string | null;
  counterparty_name: string | null;
}

export interface AdminAuditItem {
  id: number;
  owner_principal_id?: string;
  customer_id: number | null;
  actor_type?: string;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  metadata_json: string | null;
  ip_address: string | null;
  created_at: string;
}

export interface AdminSupportRequestItem {
  request_uid: string;
  customer_id: number;
  customer_code: string;
  category: string;
  subject: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface AdminTransactionFilters {
  search?: string;
  txType?: string;
  status?: string;
  dateFrom?: string;
  dateTo?: string;
}

const OWNER_SESSION_STORAGE_PREFIX = 'mockstra.ownerSession.v1.';

interface StoredOwnerSession {
  token: string;
  authExpiresAt?: string;
}

export function clearStoredOwnerSessions(exceptCustomerId?: number): void {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) return;
    const keepKey =
      exceptCustomerId != null ? `${OWNER_SESSION_STORAGE_PREFIX}${exceptCustomerId}` : null;
    const toRemove: string[] = [];
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const key = window.sessionStorage.key(i);
      if (key && key.startsWith(OWNER_SESSION_STORAGE_PREFIX) && key !== keepKey) {
        toRemove.push(key);
      }
    }
    for (const key of toRemove) {
      window.sessionStorage.removeItem(key);
    }
  } catch {
    // Ignore storage access errors in restricted environments
  }
}

export function saveStoredOwnerSessionToken(
  customerId: number,
  token: string,
  authExpiresAt?: string
): void {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage || !token) return;
    clearStoredOwnerSessions(customerId);
    const payload: StoredOwnerSession = { token, authExpiresAt };
    window.sessionStorage.setItem(
      `${OWNER_SESSION_STORAGE_PREFIX}${customerId}`,
      JSON.stringify(payload)
    );
  } catch {
    // Ignore storage access errors
  }
}

export function loadStoredOwnerSessionToken(
  customerId: number,
  currentAuthExpiresAt?: string
): string | null {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) return null;
    const key = `${OWNER_SESSION_STORAGE_PREFIX}${customerId}`;
    const raw = window.sessionStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StoredOwnerSession> | null;
    if (!parsed || typeof parsed.token !== 'string' || !parsed.token.trim()) {
      window.sessionStorage.removeItem(key);
      return null;
    }
    if (
      currentAuthExpiresAt &&
      parsed.authExpiresAt &&
      parsed.authExpiresAt !== currentAuthExpiresAt
    ) {
      window.sessionStorage.removeItem(key);
      return null;
    }
    return parsed.token.trim();
  } catch {
    return null;
  }
}

export function removeStoredOwnerSessionToken(customerId?: number): void {
  try {
    if (typeof window === 'undefined' || !window.sessionStorage) return;
    if (customerId != null) {
      window.sessionStorage.removeItem(`${OWNER_SESSION_STORAGE_PREFIX}${customerId}`);
    } else {
      clearStoredOwnerSessions();
    }
  } catch {
    // Ignore storage access errors
  }
}

export const adminService = {
  async getAccessStatus(): Promise<{
    eligible: boolean;
    provisioned: boolean;
    setupRequired: boolean;
  }> {
    const { data } = await apiRequest<{
      eligible: boolean;
      provisioned: boolean;
      setupRequired: boolean;
    }>('/api/admin/access-status');
    return data;
  },

  async getIdentity(): Promise<OwnerIdentity> {
    const { data } = await apiRequest<OwnerIdentity>('/api/admin/identity');
    return data;
  },

  async getSessionStatus(ownerSessionToken: string): Promise<{
    active: boolean;
    provisioned: boolean;
    setupRequired: boolean;
    ownerPrincipalId: string;
  }> {
    const { data } = await apiRequest<{
      active: boolean;
      provisioned: boolean;
      setupRequired: boolean;
      ownerPrincipalId: string;
    }>('/api/admin/session-status', {
      headers: { 'X-Owner-Session-Token': ownerSessionToken },
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async sendOtp(): Promise<{ status: string; resendCooldownSeconds: number; message?: string }> {
    const { data, message } = await apiRequest<{
      status: string;
      resendCooldownSeconds: number;
    }>('/api/admin/send-otp', {
      method: 'POST',
      body: { email: '', purpose: 'owner_verification' },
    });
    return { ...data, message: message ?? 'Owner Verification Successful.' };
  },

  async verifyOtp(
    email: string,
    otp: string
  ): Promise<{
    verified: boolean;
    ownerSessionToken: string;
    provisioned?: boolean;
    setupRequired?: boolean;
    message: string;
  }> {
    const { data } = await apiRequest<{
      verified: boolean;
      ownerSessionToken: string;
      provisioned?: boolean;
      setupRequired?: boolean;
      message: string;
    }>('/api/admin/verify-otp', {
      method: 'POST',
      body: { email, otp, purpose: 'owner_verification' },
    });
    return data;
  },

  async provisionOwner(
    ownerSessionToken: string,
    bootstrapSecret?: string
  ): Promise<{
    provisioned: boolean;
    setupRequired: boolean;
    owner: OwnerIdentity;
    message: string;
  }> {
    const { data, message } = await apiRequest<{
      provisioned: boolean;
      setupRequired: boolean;
      owner: OwnerIdentity;
    }>('/api/admin/provision', {
      method: 'POST',
      headers: { 'X-Owner-Session-Token': ownerSessionToken },
      skipUnauthorizedRedirect: true,
      body: {
        approveProvisioning: true,
        ...(bootstrapSecret ? { bootstrapSecret } : {}),
      },
    });
    return { ...data, message: message ?? 'Owner Verification Successful.' };
  },

  async getRecoveryOptions(): Promise<{
    otpDailyLimitReached: boolean;
    recoveryConfigured: boolean;
    fallbackAvailable: boolean;
    questions: Array<{ questionNumber: number; questionText: string }>;
  }> {
    const { data } = await apiRequest<{
      otpDailyLimitReached: boolean;
      recoveryConfigured: boolean;
      fallbackAvailable: boolean;
      questions: Array<{ questionNumber: number; questionText: string }>;
    }>('/api/admin/recovery-options');
    return data;
  },

  async verifyRecoveryQuestions(answers: Array<{ questionNumber: number; answer: string }>): Promise<{
    recoveryStep1Verified: boolean;
    recoveryStepToken: string;
    message: string;
  }> {
    const { data } = await apiRequest<{
      recoveryStep1Verified: boolean;
      recoveryStepToken: string;
      message: string;
    }>('/api/admin/recovery-verify', {
      method: 'POST',
      body: { recoveryAnswers: answers },
    });
    return data;
  },

  async completeRecoveryWithBootstrap(
    recoveryStepToken: string,
    bootstrapSecret: string
  ): Promise<{
    verified: boolean;
    ownerSessionToken: string;
    message: string;
  }> {
    const { data } = await apiRequest<{
      verified: boolean;
      ownerSessionToken: string;
      message: string;
    }>('/api/admin/recovery-complete', {
      method: 'POST',
      skipUnauthorizedRedirect: true,
      body: { recoveryStepToken, bootstrapSecret },
    });
    return data;
  },

  async logoutAdmin(): Promise<void> {
    try {
      await apiRequest('/api/admin/logout', { method: 'POST', body: {} });
    } finally {
      clearStoredOwnerSessions();
    }
  },

  async getDashboard(ownerSessionToken: string): Promise<AdminSummary> {
    const { data } = await apiRequest<AdminSummary>('/api/admin/dashboard', {
      headers: { 'X-Owner-Session-Token': ownerSessionToken },
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async getCustomers(
    ownerSessionToken: string,
    params?: { search?: string; status?: string }
  ): Promise<{ items: AdminCustomerItem[] }> {
    const qs = new URLSearchParams();
    if (params?.search) qs.set('search', params.search);
    if (params?.status) qs.set('status', params.status);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    const { data } = await apiRequest<{ items: AdminCustomerItem[] }>(
      `/api/admin/customers${suffix}`,
      {
        headers: { 'X-Owner-Session-Token': ownerSessionToken },
        skipUnauthorizedRedirect: true,
      }
    );
    return data;
  },

  async getCustomerDetail(
    ownerSessionToken: string,
    customerId: number
  ): Promise<AdminCustomerDetail> {
    const { data } = await apiRequest<AdminCustomerDetail>(
      `/api/admin/customers/${customerId}`,
      {
        headers: { 'X-Owner-Session-Token': ownerSessionToken },
        skipUnauthorizedRedirect: true,
      }
    );
    return data;
  },

  async getTransactions(
    ownerSessionToken: string,
    filters?: AdminTransactionFilters
  ): Promise<{ items: AdminTransactionItem[]; total?: number }> {
    const qs = new URLSearchParams();
    if (filters?.search) qs.set('search', filters.search);
    if (filters?.txType) qs.set('txType', filters.txType);
    if (filters?.status) qs.set('status', filters.status);
    if (filters?.dateFrom) qs.set('dateFrom', filters.dateFrom);
    if (filters?.dateTo) qs.set('dateTo', filters.dateTo);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    const { data } = await apiRequest<{ items: AdminTransactionItem[]; total?: number }>(
      `/api/admin/transactions${suffix}`,
      {
        headers: { 'X-Owner-Session-Token': ownerSessionToken },
        skipUnauthorizedRedirect: true,
      }
    );
    return data;
  },

  async getAnalytics(
    ownerSessionToken: string,
    period: 'daily' | 'monthly' | 'yearly'
  ): Promise<{
    period: string;
    transactions: Array<{
      period: string;
      transaction_count: number;
      credit_paise: number;
      debit_paise: number;
    }>;
    registrations: Array<{ period: string; customer_count: number }>;
  }> {
    const { data } = await apiRequest<{
      period: string;
      transactions: Array<{
        period: string;
        transaction_count: number;
        credit_paise: number;
        debit_paise: number;
      }>;
      registrations: Array<{ period: string; customer_count: number }>;
    }>(`/api/admin/analytics/${period}`, {
      headers: { 'X-Owner-Session-Token': ownerSessionToken },
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async getSupportRequests(ownerSessionToken: string): Promise<{ items: AdminSupportRequestItem[] }> {
    const { data } = await apiRequest<{ items: AdminSupportRequestItem[] }>(
      '/api/admin/support-requests',
      {
        headers: { 'X-Owner-Session-Token': ownerSessionToken },
        skipUnauthorizedRedirect: true,
      }
    );
    return data;
  },

  async getPlatformAuditLogs(ownerSessionToken: string): Promise<{ items: AdminAuditItem[] }> {
    const { data } = await apiRequest<{ items: AdminAuditItem[] }>(
      '/api/admin/platform-audit',
      {
        headers: { 'X-Owner-Session-Token': ownerSessionToken },
        skipUnauthorizedRedirect: true,
      }
    );
    return data;
  },

  async getAuditLogs(ownerSessionToken: string): Promise<{ items: AdminAuditItem[] }> {
    const { data } = await apiRequest<{ items: AdminAuditItem[] }>('/api/admin/audit', {
      headers: { 'X-Owner-Session-Token': ownerSessionToken },
      skipUnauthorizedRedirect: true,
    });
    return data;
  },

  async exportCsv(
    ownerSessionToken: string,
    type: 'customers' | 'transactions' | 'analytics' | 'audit' | 'platform_audit' | 'support_requests',
    params?: Record<string, string | undefined>
  ): Promise<{ blob: Blob; filename: string }> {
    const qs = new URLSearchParams({ type });
    if (params) {
      for (const [k, v] of Object.entries(params)) {
        if (v) qs.set(k, v);
      }
    }
    const res = await fetch(resolveApiUrl(`/api/admin/export?${qs.toString()}`), {
      method: 'GET',
      credentials: 'include',
      headers: {
        'X-Owner-Session-Token': ownerSessionToken,
      },
    });
    if (!res.ok) {
      let msg = `Export failed (${res.status})`;
      let code = 'EXPORT_FAILED';
      try {
        const body = await res.json();
        if (body?.error?.message) msg = String(body.error.message);
        if (body?.error?.code) code = String(body.error.code);
      } catch {
        // Fallback to HTTP status message
      }
      throw new ApiRequestError({ code, message: msg }, res.status);
    }
    const disp = res.headers.get('Content-Disposition') || '';
    const match = /filename="?([^";]+)"?/.exec(disp);
    return {
      blob: await res.blob(),
      filename: match?.[1] || `mockstra_${type}.csv`,
    };
  },
};
