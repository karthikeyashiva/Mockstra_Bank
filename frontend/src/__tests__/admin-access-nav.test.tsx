import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

if (typeof globalThis.ResizeObserver === 'undefined') {
  globalThis.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}
import { AuthProvider, useAuth } from '@/context/AuthContext';
import { NotificationProvider } from '@/context/NotificationContext';
import { BankingLayout } from '@/layouts/BankingLayout';
import { AdminPage } from '@/pages/Admin/AdminPage';
import { ApiRequestError, setUnauthorizedHandler } from '@/services/apiClient';
import { adminService } from '@/services/adminService';
import { authService } from '@/services/authService';
import { dashboardService } from '@/services/dashboardService';
import { notificationService } from '@/services/notificationService';
import type { AuthenticatedSession, DashboardSummary } from '@/types';

const SAMPLE_SESSION: AuthenticatedSession = {
  customerId: 1,
  customerCode: 'MCUST-0001',
  email: 'owner.nav@example.com',
  role: 'customer',
  fullName: 'Aarav Owner',
  csrfToken: 'csrf-nav-test-token',
  emailVerified: true,
  expiresAt: '2027-01-01T00:00:00.000Z',
};

const SAMPLE_SUMMARY: DashboardSummary = {
  profile: {
    customerId: 1,
    customerCode: 'MCUST-0001',
    email: 'owner.nav@example.com',
    emailVerified: true,
    emailVerifiedAt: '2026-12-01T10:00:00.000Z',
    firstName: 'Aarav',
    middleName: '',
    lastName: 'Owner',
    fullName: 'Aarav Owner',
    gender: 'Male',
    dateOfBirth: '1997-08-15',
    age: 29,
    mobileNumber: '+91 9876543210',
    currentAddress: {
      id: 1,
      addressType: 'current',
      houseNumber: '42B',
      streetArea: 'MG Road',
      city: 'Bengaluru',
      district: 'Bengaluru Urban',
      state: 'Karnataka',
      sameAsCurrent: true,
      updatedAt: '2026-12-01T10:00:00.000Z',
    },
    permanentAddress: {
      id: 2,
      addressType: 'permanent',
      houseNumber: '42B',
      streetArea: 'MG Road',
      city: 'Bengaluru',
      district: 'Bengaluru Urban',
      state: 'Karnataka',
      sameAsCurrent: true,
      updatedAt: '2026-12-01T10:00:00.000Z',
    },
    profilePhotoUrl: null,
    pdfAttachment: null,
    signature: {
      signatureType: 'type',
      typedText: 'Aarav Owner',
      fontFamily: 'Caveat',
      imageUrl: null,
      imageMimeType: null,
      updatedAt: '2026-12-01T10:00:00.000Z',
    },
    recoveryQuestionsConfigured: true,
    createdAt: '2026-12-01T10:00:00.000Z',
  },
  account: {
    id: 1,
    customerId: 1,
    accountNumber: '4829163750280001',
    mockIfscCode: 'MOCK0000001',
    accountType: 'savings',
    currency: 'INR',
    balancePaise: 500_000,
    status: 'active',
    deactivatedAt: null,
    deactivationReason: null,
    dailyWithdrawalLimitPaise: 10_000_000,
    dailyTransferLimitPaise: 25_000_000,
    createdAt: '2026-12-01T10:00:00.000Z',
    updatedAt: '2026-12-01T10:00:00.000Z',
  },
  cardCounts: {
    activeCards: 0,
    deactivatedCards: 0,
    blockedPinCards: 0,
    totalCards: 0,
  },
  kpis: {
    balancePaise: 500_000,
    totalDepositPaise: 500_000,
    totalWithdrawalPaise: 0,
    totalAtmDepositPaise: 0,
    totalAtmWithdrawalPaise: 0,
    totalMoneySentPaise: 0,
    totalMoneyReceivedPaise: 0,
    totalCardCount: 0,
    moneyTransactionCount: 0,
  },
  unreadNotifications: 0,
  primaryCardPreview: null,
};

function renderBankingShell(initialRoute = '/dashboard') {
  return render(
    <MemoryRouter
      initialEntries={[initialRoute]}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <AuthProvider>
        <NotificationProvider>
          <Routes>
            <Route
              path="/dashboard"
              element={
                <BankingLayout>
                  <div data-testid="dashboard-page">Dashboard Content</div>
                </BankingLayout>
              }
            />
            <Route
              path="/admin"
              element={
                <BankingLayout>
                  <div data-testid="admin-page">Admin Portal Route</div>
                </BankingLayout>
              }
            />
          </Routes>
        </NotificationProvider>
      </AuthProvider>
    </MemoryRouter>
  );
}

describe('MB-14 Admin navigation visibility and ShieldCheck icon isolation', () => {
  beforeEach(() => {
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    vi.spyOn(dashboardService, 'getSummary').mockResolvedValue(SAMPLE_SUMMARY);
    vi.spyOn(notificationService, 'list').mockResolvedValue({ items: [], unreadCount: 0 });
  });

  afterEach(() => {
    window.sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('renders exactly one Admin nav button with an SVG icon navigating to /admin when eligible is true', async () => {
    const user = userEvent.setup();
    vi.spyOn(adminService, 'getAccessStatus').mockResolvedValue({
      eligible: true,
      provisioned: false,
      setupRequired: true,
    });

    renderBankingShell('/dashboard');

    const adminButtons = await screen.findAllByRole('button', { name: 'Admin' }, { timeout: 6000 });
    expect(adminButtons).toHaveLength(1);

    const adminBtn = adminButtons[0];
    expect(adminBtn.closest('nav')).not.toBeNull();
    expect(adminBtn.closest('header')).toBeNull();
    expect(adminBtn.querySelector('svg')).toBeInTheDocument();

    await user.click(adminBtn);
    expect(await screen.findByTestId('admin-page', {}, { timeout: 6000 })).toBeInTheDocument();
    expect(adminBtn).toHaveAttribute('aria-current', 'page');
  });

  it('renders zero Admin nav buttons when eligible is false', async () => {
    const accessSpy = vi.spyOn(adminService, 'getAccessStatus').mockResolvedValue({
      eligible: false,
      provisioned: false,
      setupRequired: false,
    });

    renderBankingShell('/dashboard');

    await waitFor(() => expect(accessSpy).toHaveBeenCalledTimes(1), { timeout: 6000 });
    expect(await screen.findByRole('button', { name: 'Dashboard' }, { timeout: 6000 })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Admin' })).not.toBeInTheDocument();
  });

  it('clears the Admin nav button when owner visibility updates from eligible true to false', async () => {
    const accessSpy = vi
      .spyOn(adminService, 'getAccessStatus')
      .mockResolvedValueOnce({
        eligible: true,
        provisioned: true,
        setupRequired: false,
      })
      .mockResolvedValueOnce({
        eligible: false,
        provisioned: false,
        setupRequired: false,
      });

    renderBankingShell('/dashboard');

    expect(await screen.findByRole('button', { name: 'Admin' }, { timeout: 6000 })).toBeInTheDocument();

    act(() => {
      window.dispatchEvent(new Event('mockstra-owner-updated'));
    });

    await waitFor(() => expect(accessSpy).toHaveBeenCalledTimes(2), { timeout: 6000 });
    await waitFor(
      () => expect(screen.queryByRole('button', { name: 'Admin' })).not.toBeInTheDocument(),
      { timeout: 6000 }
    );
  });

  it('removes Admin nav button when signing out of Owner session and signing into a non-owner session', async () => {
    const user = userEvent.setup();
    const secondSession: AuthenticatedSession = {
      ...SAMPLE_SESSION,
      customerId: 2,
      customerCode: 'MCUST-0002',
      email: 'nonowner@example.com',
      fullName: 'Meera Customer',
    };

    const accessSpy = vi
      .spyOn(adminService, 'getAccessStatus')
      .mockResolvedValueOnce({
        eligible: true,
        provisioned: true,
        setupRequired: false,
      })
      .mockRejectedValueOnce(
        new ApiRequestError({ code: 'ADMIN_FORBIDDEN', message: 'Not owner' }, 403)
      );
    vi.spyOn(authService, 'signOut').mockResolvedValueOnce(undefined);

    function SessionSwitcherProbe() {
      const { signOut, applyAuthenticatedSession } = useAuth();
      return (
        <div>
          <button type="button" onClick={() => void signOut()}>
            Switch Sign Out
          </button>
          <button type="button" onClick={() => void applyAuthenticatedSession(secondSession)}>
            Switch Sign In NonOwner
          </button>
        </div>
      );
    }

    render(
      <MemoryRouter
        initialEntries={['/dashboard']}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <AuthProvider>
          <NotificationProvider>
            <BankingLayout>
              <SessionSwitcherProbe />
            </BankingLayout>
          </NotificationProvider>
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByRole('button', { name: 'Admin' }, { timeout: 6000 })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Switch Sign Out' }));
    await waitFor(
      () => expect(screen.queryByRole('button', { name: 'Admin' })).not.toBeInTheDocument(),
      { timeout: 6000 }
    );

    await user.click(screen.getByRole('button', { name: 'Switch Sign In NonOwner' }));
    await waitFor(() => expect(accessSpy).toHaveBeenCalledTimes(2), { timeout: 6000 });
    expect(screen.queryByRole('button', { name: 'Admin' })).not.toBeInTheDocument();
  });
});

describe('AdminPage account/card monitoring and fail-closed gating', () => {
  beforeEach(() => {
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    vi.spyOn(dashboardService, 'getSummary').mockResolvedValue(SAMPLE_SUMMARY);
    vi.spyOn(notificationService, 'list').mockResolvedValue({ items: [], unreadCount: 0 });
    vi.spyOn(adminService, 'getAccessStatus').mockResolvedValue({
      eligible: true,
      provisioned: true,
      setupRequired: false,
    });
  });

  afterEach(() => {
    window.sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it('displays account IFSC/status, customer cards (including blocked_pin), transactions, and clears dashboard on 403 fail-closed error', async () => {
    const user = userEvent.setup();
    vi.spyOn(adminService, 'getIdentity').mockResolvedValue({
      customerId: 1,
      customerCode: 'MCUST-0001',
      ownerPrincipalId: 'MOWN-TEST-01',
      email: SAMPLE_SESSION.email,
      emailVerified: true,
      fullName: 'Aarav Owner',
      dateOfBirth: '1997-08-15',
      age: 29,
      accountNumber: '4829163750280001',
      mockIfscCode: 'MOCK0000001',
      provisioned: true,
      setupRequired: false,
      bootstrapRequired: true,
      recoveryQuestionsConfigured: true,
    });
    vi.spyOn(adminService, 'sendOtp').mockResolvedValue({
      status: 'smtp_accepted',
      resendCooldownSeconds: 60,
      message: 'OTP Sent Successfully.',
    });
    vi.spyOn(adminService, 'verifyOtp').mockResolvedValue({
      verified: true,
      ownerSessionToken: 'owner-tok-monitor',
      provisioned: true,
      setupRequired: false,
      message: 'Email OTP Verified Successfully.',
    });
    vi.spyOn(adminService, 'getDashboard').mockResolvedValue({
      total_customers: 2,
      active_customers: 2,
      inactive_customers: 0,
      total_accounts: 2,
      active_accounts: 1,
      total_balance_paise: 750_000,
      total_cards: 1,
      active_cards: 0,
      deactivated_cards: 1,
      blocked_pin_cards: 1,
      total_transactions: 1,
      deposits_count: 1,
      deposits_paise: 250_000,
      withdrawals_count: 0,
      withdrawals_paise: 0,
      atm_transactions_count: 0,
      atm_transactions_paise: 0,
      money_transfers_count: 0,
      money_transfers_paise: 0,
      ai_usage: 0,
      ai_messages_count: 0,
      ai_documents_count: 0,
      support_requests_total: 0,
      support_requests_open: 0,
      security_alerts_count: 1,
    });
    vi.spyOn(adminService, 'getCustomers').mockResolvedValue({
      items: [
        {
          id: 2,
          customer_code: 'MCUST-0002',
          email: 'meera.card@example.com',
          is_active: 1,
          created_at: '2026-12-24T08:00:00.000Z',
          first_name: 'Meera',
          middle_name: '',
          last_name: 'Rao',
          date_of_birth: '1998-05-12',
          mobile_number: '+91 9876543211',
          account_number: '4829163750280002',
          mock_ifsc_code: 'MOCK0000002',
          balance_paise: 250_000,
          status: 'deactivated',
        },
      ],
    });
    vi.spyOn(adminService, 'getCustomerDetail').mockResolvedValue({
      customer: {
        id: 2,
        customer_code: 'MCUST-0002',
        email: 'meera.card@example.com',
        email_verified: 1,
        is_active: 1,
        created_at: '2026-12-24T08:00:00.000Z',
        first_name: 'Meera',
        middle_name: '',
        last_name: 'Rao',
        gender: 'Female',
        date_of_birth: '1998-05-12',
        age: 28,
        mobile_number: '+91 9876543211',
        account_id: 2,
        account_number: '4829163750280002',
        mock_ifsc_code: 'MOCK0000002',
        balance_paise: 250_000,
        account_status: 'deactivated',
      },
      cards: [
        {
          card_uid: 'CARD-DEBIT-2001',
          card_category: 'debit',
          masked_number: '9000 •••• •••• 7788',
          status: 'blocked_pin',
          consecutive_pin_failures: 3,
          daily_limit_paise: 5_000_000,
          created_at: '2026-12-24T08:05:00.000Z',
        },
      ],
      transactions: [
        {
          transaction_uid: 'TXN-MEERA-001',
          tx_type: 'deposit',
          direction: 'credit',
          amount_paise: 250_000,
          status: 'completed',
          channel: 'branch_sim',
          value_date: '2026-12-24',
          created_at: '2026-12-24T08:10:00.000Z',
        },
      ],
      aiConversationCount: 1,
    });
    vi.spyOn(adminService, 'getTransactions').mockRejectedValueOnce(
      new ApiRequestError(
        { code: 'ADMIN_FORBIDDEN', message: 'This customer is not the authorized owner.' },
        403
      )
    );

    render(
      <MemoryRouter
        initialEntries={['/admin']}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <AuthProvider>
          <NotificationProvider>
            <AdminPage />
          </NotificationProvider>
        </AuthProvider>
      </MemoryRouter>
    );

    await user.click(await screen.findByRole('button', { name: 'Send OTP' }));
    const otpBoxes = screen.getAllByLabelText(/Owner OTP digit/i);
    for (let i = 0; i < 6; i += 1) {
      await user.type(otpBoxes[i], String(i + 1));
    }
    await user.click(screen.getByRole('button', { name: 'Confirm' }));
    await user.click(await screen.findByRole('button', { name: 'Continue to Admin Dashboard' }));

    expect(await screen.findByText('Mockstra Bank Admin Dashboard')).toBeInTheDocument();
    expect(screen.getByText(/1 Active • Balance/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Customer Directory' }));
    expect(await screen.findByText('4829163750280002')).toBeInTheDocument();
    expect(screen.getByText(/MOCK0000002 • deactivated/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Inspect' }));
    expect(await screen.findByText('CARD-DEBIT-2001')).toBeInTheDocument();
    expect(screen.getByText('9000 •••• •••• 7788')).toBeInTheDocument();
    expect(screen.getByText('blocked_pin')).toBeInTheDocument();
    expect(screen.getByText('TXN-MEERA-001')).toBeInTheDocument();

    // Switching tab when session changed to non-owner (403 ADMIN_FORBIDDEN) fails closed and locks dashboard
    await user.click(screen.getByRole('button', { name: 'Transactions' }));
    expect(await screen.findByText('This customer is not the authorized owner.')).toBeInTheDocument();
    expect(screen.queryByText('Mockstra Bank Admin Dashboard')).not.toBeInTheDocument();
  }, 20000);

  it('completeRecoveryWithBootstrap sets skipUnauthorizedRedirect so expired step1 401 does not trigger forced logout', async () => {
    const unauthorizedSpy = vi.fn();
    setUnauthorizedHandler(unauthorizedSpy);
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          success: false,
          error: { code: 'OWNER_RECOVERY_STEP1_INVALID', message: 'Expired recovery token' },
        }),
        { status: 401, headers: { 'Content-Type': 'application/json' } }
      )
    );

    await expect(
      adminService.completeRecoveryWithBootstrap('expired-step1-token', 'BootstrapSecret!99')
    ).rejects.toThrow('Expired recovery token');

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(unauthorizedSpy).not.toHaveBeenCalled();
    setUnauthorizedHandler(null);
  });

  it('keeps all 8 Admin modules visible and navigable while pending provisioning without lock icons or disabled primary actions, while enforcing backend 403 authorization', async () => {
    const user = userEvent.setup();
    vi.spyOn(adminService, 'getAccessStatus').mockResolvedValue({
      eligible: true,
      provisioned: false,
      setupRequired: true,
    });
    vi.spyOn(adminService, 'getIdentity').mockResolvedValue({
      customerId: 1,
      customerCode: 'MCUST000001',
      ownerPrincipalId: 'MOWN-PENDING-01',
      email: SAMPLE_SESSION.email,
      emailVerified: true,
      fullName: 'Aarav Owner',
      dateOfBirth: '1997-08-15',
      age: 29,
      accountNumber: '4829163750280001',
      mockIfscCode: 'MOCK0000001',
      provisioned: false,
      setupRequired: true,
      bootstrapRequired: true,
      recoveryQuestionsConfigured: true,
    });
    vi.spyOn(adminService, 'getCustomers').mockRejectedValue(
      new ApiRequestError(
        {
          code: 'OWNER_NOT_PROVISIONED',
          message: 'Admin access is unavailable until initial Owner provisioning is completed.',
        },
        403
      )
    );

    render(
      <MemoryRouter
        initialEntries={['/admin']}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <AuthProvider>
          <NotificationProvider>
            <AdminPage />
          </NotificationProvider>
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText('Owner Setup & Identity Provisioning')).toBeInTheDocument();

    // All 8 Admin modules visible & navigable while setupRequired === true
    for (const label of [
      'Owner Activation',
      'Summary',
      'Customer Directory',
      'Transactions',
      'Analytics',
      'Support Tickets',
      'Security Logs',
      'Owner Audit Log',
    ]) {
      const btn = screen.getByRole('button', { name: label });
      expect(btn).toBeEnabled();
      expect(btn.querySelector('svg')).toBeInTheDocument();
    }

    // Primary Confirm & Send OTP buttons are NOT disabled
    expect(screen.getByRole('button', { name: 'Send OTP' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Confirm' })).toBeEnabled();
    expect(screen.queryByRole('button', { name: /Lock Session/i })).not.toBeInTheDocument();

    // Clicking Confirm without 6 digits yields clear validation error
    await user.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(await screen.findByText('Enter the 6-digit owner verification OTP.')).toBeInTheDocument();

    // Navigate across modules cleanly while pending provisioning
    await user.click(screen.getByRole('button', { name: 'Summary' }));
    expect(await screen.findByText('Total Customers')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Analytics' }));
    expect(await screen.findByRole('button', { name: 'Daily' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Customer Directory' }));
    expect(await screen.findByRole('button', { name: 'Verify Backend Authorization' })).toBeInTheDocument();

    // Triggering protected backend endpoint enforces 403 OWNER_NOT_PROVISIONED without hiding Admin modules
    await user.click(screen.getByRole('button', { name: 'Verify Backend Authorization' }));
    expect(
      await screen.findByText('Admin access is unavailable until initial Owner provisioning is completed.')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Owner Activation' })).toBeInTheDocument();
  }, 20000);

  it('renders 8 Admin module sidebar links with icons ONLY for eligible owners and exercises all 8 modules on AdminPage', async () => {
    const user = userEvent.setup();
    vi.spyOn(adminService, 'getAccessStatus').mockResolvedValue({
      eligible: false,
      provisioned: false,
      setupRequired: false,
    });
    const nonOwnerView = renderBankingShell('/dashboard');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Dashboard' })).toBeInTheDocument());
    expect(screen.queryByRole('link', { name: 'Customer Directory' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Owner Audit Log' })).not.toBeInTheDocument();
    nonOwnerView.unmount();

    vi.spyOn(adminService, 'getAccessStatus').mockResolvedValue({
      eligible: true,
      provisioned: true,
      setupRequired: false,
    });
    vi.spyOn(adminService, 'getIdentity').mockResolvedValue({
      customerId: 1,
      customerCode: 'MCUST000001',
      ownerPrincipalId: 'MOWN-8MOD-01',
      email: SAMPLE_SESSION.email,
      emailVerified: true,
      fullName: 'Aarav Owner',
      dateOfBirth: '1997-08-15',
      age: 29,
      accountNumber: '4829163750280001',
      mockIfscCode: 'MOCK0000001',
      provisioned: true,
      setupRequired: false,
      bootstrapRequired: true,
      recoveryQuestionsConfigured: true,
    });
    vi.spyOn(adminService, 'sendOtp').mockResolvedValue({
      status: 'smtp_accepted',
      resendCooldownSeconds: 60,
      message: 'OTP Sent Successfully.',
    });
    vi.spyOn(adminService, 'verifyOtp').mockResolvedValue({
      verified: true,
      ownerSessionToken: 'owner-tok-8mod',
      provisioned: true,
      setupRequired: false,
      message: 'Email OTP Verified Successfully.',
    });
    vi.spyOn(adminService, 'getDashboard').mockResolvedValue({
      total_customers: 2,
      active_customers: 2,
      inactive_customers: 0,
      total_accounts: 2,
      active_accounts: 2,
      total_balance_paise: 1_000_000,
      total_cards: 1,
      active_cards: 1,
      deactivated_cards: 0,
      blocked_pin_cards: 0,
      total_transactions: 3,
      deposits_count: 2,
      deposits_paise: 700_000,
      withdrawals_count: 1,
      withdrawals_paise: 100_000,
      atm_transactions_count: 0,
      atm_transactions_paise: 0,
      money_transfers_count: 0,
      money_transfers_paise: 0,
      ai_usage: 1,
      ai_messages_count: 4,
      ai_documents_count: 2,
      support_requests_total: 1,
      support_requests_open: 1,
      security_alerts_count: 0,
    });
    vi.spyOn(adminService, 'getCustomers').mockResolvedValue({ items: [] });
    vi.spyOn(adminService, 'getTransactions').mockResolvedValue({
      items: [
        {
          transaction_uid: 'TXN-8MOD-01',
          tx_type: 'deposit',
          direction: 'credit',
          amount_paise: 500_000,
          status: 'completed',
          channel: 'branch_sim',
          value_date: '2026-12-25',
          created_at: '2026-12-25T10:00:00.000Z',
          customer_id: 1,
          account_number: '4829163750280001',
          counterparty_account_number: null,
          counterparty_name: null,
        },
      ],
      total: 1,
    });
    vi.spyOn(adminService, 'getAnalytics').mockResolvedValue({
      period: 'daily',
      transactions: [{ period: '2026-12-25', transaction_count: 1, credit_paise: 500_000, debit_paise: 0 }],
      registrations: [{ period: '2026-12-25', customer_count: 2 }],
    });
    vi.spyOn(adminService, 'getSupportRequests').mockResolvedValue({ items: [] });
    const securitySpy = vi.spyOn(adminService, 'getPlatformAuditLogs').mockResolvedValue({ items: [] });
    const auditSpy = vi.spyOn(adminService, 'getAuditLogs').mockResolvedValue({
      items: [
        {
          id: 9,
          owner_principal_id: 'MOWN-8MOD-01',
          customer_id: 1,
          action: 'owner_verification_succeeded',
          entity_type: 'admin_otp_records',
          entity_id: '1',
          metadata_json: '{}',
          ip_address: '127.0.0.1',
          created_at: '2026-12-25T10:00:00.000Z',
        },
      ],
    });
    const exportSpy = vi.spyOn(adminService, 'exportCsv').mockResolvedValue({
      blob: new Blob(['id\n1\n'], { type: 'text/csv' }),
      filename: 'mockstra_audit.csv',
    });

    const anchorClickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    const origCreateUrl = URL.createObjectURL;
    const origRevokeUrl = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:mockstra-csv');
    URL.revokeObjectURL = vi.fn();

    try {
      render(
        <MemoryRouter
          initialEntries={['/admin']}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          <AuthProvider>
            <NotificationProvider>
              <AdminPage />
            </NotificationProvider>
          </AuthProvider>
        </MemoryRouter>
      );

      // Sidebar keeps exactly 1 Admin <button> and displays all 8 Admin sub-module <Link> items with SVG icons
      expect(await screen.findAllByRole('button', { name: 'Admin' })).toHaveLength(1);
      for (const linkLabel of [
        'Owner Activation',
        'Summary',
        'Customer Directory',
        'Transactions',
        'Analytics',
        'Support Tickets',
        'Security Logs',
        'Owner Audit Log',
      ]) {
        const link = screen.getByRole('link', { name: linkLabel });
        expect(link.querySelector('svg')).toBeInTheDocument();
      }

      // Authenticate Owner OTP once, then inspect all 8 workspaces
      await user.click(screen.getByRole('button', { name: 'Send OTP' }));
      const otpBoxes = screen.getAllByLabelText(/Owner OTP digit/i);
      for (let i = 0; i < 6; i += 1) {
        await user.type(otpBoxes[i], String(i + 1));
      }
      await user.click(screen.getByRole('button', { name: 'Confirm' }));
      await user.click(await screen.findByRole('button', { name: 'Continue to Admin Dashboard' }));
      expect(await screen.findByText('Mockstra Bank Admin Dashboard')).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Customer Directory' }));
      expect(await screen.findByText('No matching customers found.')).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Transactions' }));
      expect(await screen.findByText('TXN-8MOD-01')).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Analytics' }));
      await user.click(await screen.findByRole('button', { name: 'Daily' }));
      expect(await screen.findByText(/1 txns/i)).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Support Tickets' }));
      expect(await screen.findByText('No customer support requests recorded.')).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Security Logs' }));
      expect(await screen.findByText('No security events logged yet.')).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Owner Audit Log' }));
      expect(await screen.findByText('owner_verification_succeeded')).toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: 'Refresh Owner Audit Log' }));
      expect(auditSpy).toHaveBeenCalledTimes(2);

      await user.click(screen.getByRole('button', { name: 'Export Audit Log CSV' }));
      expect(exportSpy).toHaveBeenCalledWith('owner-tok-8mod', 'audit', undefined);
      expect(anchorClickSpy).toHaveBeenCalled();

      // Sidebar <Link> navigation while Admin session is active must auto-fetch that module's live data
      await user.click(screen.getByRole('link', { name: 'Security Logs' }));
      await waitFor(() => expect(securitySpy).toHaveBeenCalledTimes(2), { timeout: 6000 });
      expect(await screen.findByText('No security events logged yet.')).toBeInTheDocument();
    } finally {
      anchorClickSpy.mockRestore();
      URL.createObjectURL = origCreateUrl;
      URL.revokeObjectURL = origRevokeUrl;
    }
  }, 25000);

  it('submits provisioning (never re-submits OTP) on Enter in Bootstrap Secret, validates checkbox/secret, wraps approval button, and opens Dashboard + 8 modules', async () => {
    const user = userEvent.setup();
    vi.spyOn(adminService, 'getAccessStatus')
      .mockResolvedValueOnce({
        eligible: true,
        provisioned: false,
        setupRequired: true,
      })
      .mockResolvedValue({
        eligible: true,
        provisioned: true,
        setupRequired: false,
      });

    const pendingIdentity = {
      customerId: 1,
      customerCode: 'MCUST000001',
      ownerPrincipalId: 'MOWN-ENTER-01',
      email: SAMPLE_SESSION.email,
      emailVerified: true,
      fullName: 'Aarav Owner',
      dateOfBirth: '1997-08-15',
      age: 29,
      accountNumber: '4829163750280001',
      mockIfscCode: 'MOCK0000001',
      provisioned: false,
      setupRequired: true,
      bootstrapRequired: true,
      recoveryQuestionsConfigured: true,
    };
    const activeIdentity = {
      ...pendingIdentity,
      provisioned: true,
      setupRequired: false,
    };

    vi.spyOn(adminService, 'getIdentity').mockResolvedValue(pendingIdentity);
    vi.spyOn(adminService, 'sendOtp').mockResolvedValue({
      status: 'smtp_accepted',
      resendCooldownSeconds: 60,
      message: 'OTP Sent Successfully.',
    });
    const verifyOtpSpy = vi.spyOn(adminService, 'verifyOtp').mockResolvedValue({
      verified: true,
      ownerSessionToken: 'owner-tok-enter-prov',
      provisioned: false,
      setupRequired: true,
      message: 'Email OTP Verified Successfully.',
    });
    const provisionSpy = vi.spyOn(adminService, 'provisionOwner').mockResolvedValue({
      provisioned: true,
      setupRequired: false,
      owner: activeIdentity,
      message: 'Owner Verification Successful.',
    });
    const dashboardSpy = vi.spyOn(adminService, 'getDashboard').mockResolvedValue({
      total_customers: 1,
      active_customers: 1,
      inactive_customers: 0,
      total_accounts: 1,
      active_accounts: 1,
      total_balance_paise: 500_000,
      total_cards: 0,
      active_cards: 0,
      deactivated_cards: 0,
      blocked_pin_cards: 0,
      total_transactions: 0,
      deposits_count: 0,
      deposits_paise: 0,
      withdrawals_count: 0,
      withdrawals_paise: 0,
      atm_transactions_count: 0,
      atm_transactions_paise: 0,
      money_transfers_count: 0,
      money_transfers_paise: 0,
      ai_usage: 0,
      ai_messages_count: 0,
      ai_documents_count: 0,
      support_requests_total: 0,
      support_requests_open: 0,
      security_alerts_count: 0,
    });

    const ownerUpdatedSpy = vi.fn();
    window.addEventListener('mockstra-owner-updated', ownerUpdatedSpy);

    try {
      render(
        <MemoryRouter
          initialEntries={['/admin/activation']}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          <AuthProvider>
            <NotificationProvider>
              <AdminPage />
            </NotificationProvider>
          </AuthProvider>
        </MemoryRouter>
      );

      await user.click(await screen.findByRole('button', { name: 'Send OTP' }));
      const otpBoxes = screen.getAllByLabelText(/Owner OTP digit/i);
      for (let i = 0; i < 6; i += 1) {
        await user.type(otpBoxes[i], String(i + 1));
      }
      await user.click(screen.getByRole('button', { name: 'Confirm' }));

      expect(await screen.findByText('Owner Verification Successful.')).toBeInTheDocument();
      expect(verifyOtpSpy).toHaveBeenCalledTimes(1);

      // Approval box + button use responsive wrapping classes so narrow screens never clip
      const approveBtn = screen.getByRole('button', {
        name: 'Approve Provisioning & Continue to Admin Dashboard',
      });
      expect(approveBtn.className).toContain('!whitespace-normal');
      expect(approveBtn.className).toContain('w-full');
      expect(approveBtn.className).toContain('!h-auto');
      const box = approveBtn.closest('.rounded-xl');
      expect(box?.className).toContain('min-w-0');
      expect(box?.className).toContain('max-w-full');
      expect(box?.className).toContain('overflow-hidden');

      // Clicking another workspace tab after OTP while still unprovisioned shows clear amber banner and avoids unsolicited 403
      await user.click(screen.getByRole('button', { name: 'Summary' }));
      expect(
        await screen.findByText('OTP Verified — Complete Initial Owner Provisioning')
      ).toBeInTheDocument();
      expect(dashboardSpy).not.toHaveBeenCalled();

      await user.click(screen.getByRole('button', { name: 'Open Owner Activation' }));
      const secretInput = await screen.findByLabelText('Owner Bootstrap Authorization Secret');

      // Pressing Enter with empty secret validates provisioning form WITHOUT re-submitting OTP
      await user.click(secretInput);
      await user.keyboard('{Enter}');
      expect(
        await screen.findByText(
          'Enter the Owner Bootstrap Authorization Secret created in terminal setup.'
        )
      ).toBeInTheDocument();
      expect(verifyOtpSpy).toHaveBeenCalledTimes(1);
      expect(provisionSpy).not.toHaveBeenCalled();
      expect(screen.getByText('Owner Verification Successful.')).toBeInTheDocument();

      // Pressing Enter with secret but unchecked approval validates checkbox WITHOUT re-submitting OTP
      await user.type(secretInput, 'StrongBootstrap#2026!');
      await user.keyboard('{Enter}');
      expect(
        await screen.findByText(
          'Please check the one-time Owner provisioning approval box to continue.'
        )
      ).toBeInTheDocument();
      expect(verifyOtpSpy).toHaveBeenCalledTimes(1);
      expect(provisionSpy).not.toHaveBeenCalled();

      // Check approval box and press Enter in Bootstrap Secret -> provisions and opens Dashboard immediately
      await user.click(
        screen.getByRole('checkbox', {
          name: 'I approve controlled one-time Owner provisioning for this active SQLite database.',
        })
      );
      await user.click(secretInput);
      await user.keyboard('{Enter}');

      await waitFor(() =>
        expect(provisionSpy).toHaveBeenCalledWith(
          'owner-tok-enter-prov',
          'StrongBootstrap#2026!'
        )
      );
      expect(verifyOtpSpy).toHaveBeenCalledTimes(1);
      expect(dashboardSpy).toHaveBeenCalledWith('owner-tok-enter-prov');
      expect(ownerUpdatedSpy).toHaveBeenCalled();
      expect(await screen.findByText('Mockstra Bank Admin Dashboard')).toBeInTheDocument();
    } finally {
      window.removeEventListener('mockstra-owner-updated', ownerUpdatedSpy);
    }
  }, 25000);

  it('restores active Owner session across F5 remount on any module, clears on End Admin Session, and clears expired tokens cleanly', async () => {
    const user = userEvent.setup();
    vi.spyOn(adminService, 'getIdentity').mockResolvedValue({
      customerId: 1,
      customerCode: 'MCUST000001',
      ownerPrincipalId: 'MOWN-F5-01',
      email: SAMPLE_SESSION.email,
      emailVerified: true,
      fullName: 'Aarav Owner',
      dateOfBirth: '1997-08-15',
      age: 29,
      accountNumber: '4829163750280001',
      mockIfscCode: 'MOCK0000001',
      provisioned: true,
      setupRequired: false,
      bootstrapRequired: true,
      recoveryQuestionsConfigured: true,
    });
    vi.spyOn(adminService, 'sendOtp').mockResolvedValue({
      status: 'smtp_accepted',
      resendCooldownSeconds: 60,
      message: 'OTP Sent Successfully.',
    });
    vi.spyOn(adminService, 'verifyOtp').mockResolvedValue({
      verified: true,
      ownerSessionToken: 'owner-tok-f5-persist',
      provisioned: true,
      setupRequired: false,
      message: 'Email OTP Verified Successfully.',
    });
    const sessionStatusSpy = vi.spyOn(adminService, 'getSessionStatus').mockResolvedValue({
      active: true,
      provisioned: true,
      setupRequired: false,
      ownerPrincipalId: 'MOWN-F5-01',
    });
    const dashboardSpy = vi.spyOn(adminService, 'getDashboard').mockResolvedValue({
      total_customers: 2,
      active_customers: 2,
      inactive_customers: 0,
      total_accounts: 2,
      active_accounts: 2,
      total_balance_paise: 900_000,
      total_cards: 0,
      active_cards: 0,
      deactivated_cards: 0,
      blocked_pin_cards: 0,
      total_transactions: 1,
      deposits_count: 1,
      deposits_paise: 900_000,
      withdrawals_count: 0,
      withdrawals_paise: 0,
      atm_transactions_count: 0,
      atm_transactions_paise: 0,
      money_transfers_count: 0,
      money_transfers_paise: 0,
      ai_usage: 0,
      ai_messages_count: 0,
      ai_documents_count: 0,
      support_requests_total: 0,
      support_requests_open: 0,
      security_alerts_count: 0,
    });
    const customersSpy = vi.spyOn(adminService, 'getCustomers').mockResolvedValue({
      items: [
        {
          id: 1,
          customer_code: 'MCUST000001',
          email: SAMPLE_SESSION.email,
          is_active: 1,
          created_at: '2026-12-25T08:00:00.000Z',
          first_name: 'Aarav',
          middle_name: '',
          last_name: 'Owner',
          date_of_birth: '1997-08-15',
          mobile_number: '+91 9876543210',
          account_number: '4829163750280001',
          mock_ifsc_code: 'MOCK0000001',
          balance_paise: 900_000,
          status: 'active',
        },
      ],
    });
    const logoutSpy = vi.spyOn(adminService, 'logoutAdmin').mockResolvedValue(undefined);

    const firstMount = render(
      <MemoryRouter
        initialEntries={['/admin/activation']}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <AuthProvider>
          <NotificationProvider>
            <AdminPage />
          </NotificationProvider>
        </AuthProvider>
      </MemoryRouter>
    );

    await user.click(await screen.findByRole('button', { name: 'Send OTP' }));
    const otpBoxes = screen.getAllByLabelText(/Owner OTP digit/i);
    for (let i = 0; i < 6; i += 1) {
      await user.type(otpBoxes[i], String(i + 1));
    }
    await user.click(screen.getByRole('button', { name: 'Confirm' }));
    await user.click(await screen.findByRole('button', { name: 'Continue to Admin Dashboard' }));
    expect(await screen.findByText('Mockstra Bank Admin Dashboard')).toBeInTheDocument();

    // Unmount and remount directly on /admin/customers (simulating browser F5 reload)
    firstMount.unmount();
    const reloadMount = render(
      <MemoryRouter
        initialEntries={['/admin/customers']}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <AuthProvider>
          <NotificationProvider>
            <AdminPage />
          </NotificationProvider>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(sessionStatusSpy).toHaveBeenCalledWith('owner-tok-f5-persist')
    );
    expect(dashboardSpy).toHaveBeenCalledWith('owner-tok-f5-persist');
    expect(customersSpy).toHaveBeenCalledWith('owner-tok-f5-persist', {
      search: undefined,
      status: undefined,
    });
    expect(await screen.findByText('MCUST000001')).toBeInTheDocument();

    // End Admin Session revokes backend session and clears sessionStorage
    await user.click(screen.getByRole('button', { name: 'End Admin Session' }));
    await waitFor(() => expect(logoutSpy).toHaveBeenCalledTimes(1));
    expect(window.sessionStorage.getItem('mockstra.ownerSession.v1.1')).toBeNull();
    expect(
      await screen.findByText('Admin session ended. Verify via Email OTP in Owner Activation to reopen.')
    ).toBeInTheDocument();

    // Expired/revoked stored session token fails closed on F5 reload and clears storage cleanly
    reloadMount.unmount();
    window.sessionStorage.setItem(
      'mockstra.ownerSession.v1.1',
      JSON.stringify({ token: 'stale-expired-tok', authExpiresAt: SAMPLE_SESSION.expiresAt })
    );
    sessionStatusSpy.mockRejectedValueOnce(
      new ApiRequestError(
        { code: 'OWNER_SESSION_EXPIRED', message: 'Owner verification expired.' },
        401
      )
    );

    render(
      <MemoryRouter
        initialEntries={['/admin/customers']}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <AuthProvider>
          <NotificationProvider>
            <AdminPage />
          </NotificationProvider>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(sessionStatusSpy).toHaveBeenCalledWith('stale-expired-tok')
    );
    await waitFor(() =>
      expect(window.sessionStorage.getItem('mockstra.ownerSession.v1.1')).toBeNull()
    );
    expect(
      await screen.findByText('Owner Verification Required for Live SQLite Records')
    ).toBeInTheDocument();
  }, 25000);
});
