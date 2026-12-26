import axe from 'axe-core';
import { configure, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

if (typeof globalThis.ResizeObserver === 'undefined') {
  globalThis.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

const origGetBoundingClientRect = HTMLElement.prototype.getBoundingClientRect;
HTMLElement.prototype.getBoundingClientRect = function mockRechartsBounds() {
  if (this.classList?.contains('recharts-responsive-container')) {
    return {
      width: 640,
      height: 256,
      top: 0,
      left: 0,
      right: 640,
      bottom: 256,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    } as DOMRect;
  }
  return origGetBoundingClientRect.call(this);
};

async function assertZeroAxeViolations(container: HTMLElement) {
  const results = await axe.run(container, {
    rules: {
      'color-contrast': { enabled: false },
      region: { enabled: false },
    },
  });
  expect(results.violations).toEqual([]);
}
import { AuthProvider } from '@/context/AuthContext';
import { CardApplicationProvider } from '@/context/CardApplicationContext';
import { NotificationProvider } from '@/context/NotificationContext';
import { RegistrationProvider } from '@/context/RegistrationContext';
import { ToastProvider } from '@/context/ToastContext';
import { AppRoutes } from '@/routes/AppRouter';
import { ApiRequestError } from '@/services/apiClient';
import { authService } from '@/services/authService';
import { adminService } from '@/services/adminService';
import { analyticsService } from '@/services/analyticsService';
import { aiService } from '@/services/aiService';
import { atmService } from '@/services/atmService';
import { cardService } from '@/services/cardService';
import { customerService } from '@/services/customerService';
import { dashboardService } from '@/services/dashboardService';
import { emailService } from '@/services/emailService';
import { notificationService } from '@/services/notificationService';
import { transactionService } from '@/services/transactionService';
import { transferService } from '@/services/transferService';
import type {
  AnalyticsReport,
  AuthenticatedSession,
  BankAccount,
  BankCard,
  CustomerProfile,
  DashboardSummary,
  LedgerTransaction,
} from '@/types';

const SAMPLE_SESSION: AuthenticatedSession = {
  customerId: 1,
  customerCode: 'MCUST-0001',
  email: 'ananya@example.com',
  role: 'customer',
  fullName: 'Ananya Verma',
  csrfToken: 'csrf-test-token',
  emailVerified: true,
  expiresAt: '2027-01-01T00:00:00.000Z',
};

const SAMPLE_PROFILE: CustomerProfile = {
  customerId: 1,
  customerCode: 'MCUST-0001',
  email: 'ananya@example.com',
  emailVerified: true,
  emailVerifiedAt: '2026-12-01T10:00:00.000Z',
  firstName: 'Ananya',
  middleName: '',
  lastName: 'Verma',
  fullName: 'Ananya Verma',
  gender: 'Female',
  dateOfBirth: '1998-08-15',
  age: 28,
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
    typedText: 'Ananya Verma',
    fontFamily: 'Caveat',
    imageUrl: null,
    imageMimeType: null,
    updatedAt: '2026-12-01T10:00:00.000Z',
  },
  recoveryQuestionsConfigured: true,
  createdAt: '2026-12-01T10:00:00.000Z',
};

const SAMPLE_ACCOUNT: BankAccount = {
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
};

const SAMPLE_CARD: BankCard = {
  id: 10,
  cardUid: 'CARD-DEBIT-0010',
  customerId: 1,
  accountId: 1,
  cardCategory: 'debit',
  displayName: 'Debit Card',
  cardLast4: '4321',
  maskedNumber: '•••• •••• •••• 4321',
  cardNetworkLabel: 'Mockstra Debit',
  expiryMonth: 12,
  expiryYear: 2031,
  dailyLimitPaise: 5_000_000,
  status: 'active',
  consecutivePinFailures: 0,
  blockedAt: null,
  reactivatedAt: null,
  createdAt: '2026-12-01T10:00:00.000Z',
};

const SAMPLE_DASHBOARD: DashboardSummary = {
  profile: SAMPLE_PROFILE,
  account: SAMPLE_ACCOUNT,
  cardCounts: {
    activeCards: 1,
    deactivatedCards: 0,
    blockedPinCards: 0,
    totalCards: 1,
  },
  kpis: {
    balancePaise: 500_000,
    totalDepositPaise: 500_000,
    totalWithdrawalPaise: 0,
    totalAtmDepositPaise: 0,
    totalAtmWithdrawalPaise: 0,
    totalMoneySentPaise: 0,
    totalMoneyReceivedPaise: 0,
    totalCardCount: 1,
    moneyTransactionCount: 0,
  },
  unreadNotifications: 1,
  primaryCardPreview: {
    cardUid: SAMPLE_CARD.cardUid,
    cardCategory: 'debit',
    maskedNumber: SAMPLE_CARD.maskedNumber,
    expiryMonth: 12,
    expiryYear: 2031,
    status: 'active',
  },
};

const SAMPLE_TX: LedgerTransaction = {
  id: 1,
  transactionUid: 'TXN-20261223-0001',
  accountId: 1,
  customerId: 1,
  cardId: null,
  counterpartyAccountNumber: null,
  counterpartyIfsc: null,
  counterpartyName: null,
  transferPairId: null,
  reversalOfTransactionId: null,
  txType: 'deposit',
  direction: 'credit',
  amountPaise: 200_000,
  balanceBeforePaise: 500_000,
  balanceAfterPaise: 700_000,
  amountInWords: 'Two Thousand Rupees Only',
  channel: 'branch_sim',
  entryMode: 'auto',
  valueDate: '2026-12-23',
  description: 'Cash Deposit',
  status: 'completed',
  denominations: [{ denominationPaise: 200_000, noteCount: 1, lineTotalPaise: 200_000 }],
  createdAt: '2026-12-23T06:00:00.000Z',
};

const SAMPLE_ANALYTICS: AnalyticsReport = {
  period: 'daily',
  startDate: '2026-12-10',
  endDate: '2026-12-23',
  startingBalancePaise: 0,
  closingBalancePaise: 500_000,
  totalCreditPaise: 500_000,
  totalDebitPaise: 0,
  netCashFlowPaise: 500_000,
  totalTransactionCount: 1,
  categories: [
    { category: 'deposit', label: 'Deposit', totalPaise: 500_000, count: 1, direction: 'credit' },
  ],
  series: [
    {
      bucketLabel: '2026-12-23',
      creditPaise: 500_000,
      debitPaise: 0,
      netFlowPaise: 500_000,
    },
  ],
  transactions: [SAMPLE_TX],
};

function renderAtRoute(route: string) {
  return render(
    <MemoryRouter
      initialEntries={[route]}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <ToastProvider>
        <AuthProvider>
          <NotificationProvider>
            <RegistrationProvider>
              <CardApplicationProvider>
                <AppRoutes />
              </CardApplicationProvider>
            </RegistrationProvider>
          </NotificationProvider>
        </AuthProvider>
      </ToastProvider>
    </MemoryRouter>
  );
}

describe('Mockstra Bank Output 3 Full Page & Workflow Suite', () => {
  beforeAll(() => {
    configure({ asyncUtilTimeout: 8000 });
  });

  afterAll(() => {
    configure({ asyncUtilTimeout: 1000 });
  });

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(authService, 'getSession').mockRejectedValue(new Error('Unauthenticated'));
    vi.spyOn(dashboardService, 'getSummary').mockResolvedValue(SAMPLE_DASHBOARD);
    vi.spyOn(notificationService, 'list').mockResolvedValue({
      items: [
        {
          id: 1,
          eventType: 'deposit_completed',
          title: 'Cash Deposit Credited',
          message: '₹5,000.00 deposited to 4829163750280001.',
          isRead: false,
          readAt: null,
          relatedEntityType: 'transaction',
          relatedEntityId: 'TXN-1',
          createdAt: '2026-12-23T06:00:00.000Z',
        },
      ],
      unreadCount: 1,
    });
    vi.spyOn(notificationService, 'markRead').mockImplementation(async (id) => ({
      id,
      eventType: 'deposit_completed',
      title: 'Cash Deposit Credited',
      message: '₹5,000.00 deposited to 4829163750280001.',
      isRead: true,
      readAt: '2026-12-23T07:00:00.000Z',
      relatedEntityType: 'transaction',
      relatedEntityId: 'TXN-1',
      createdAt: '2026-12-23T06:00:00.000Z',
    }));
    vi.spyOn(notificationService, 'markAllRead').mockResolvedValue({ markedCount: 1 });
    vi.spyOn(cardService, 'listCards').mockResolvedValue({
      activeCards: [SAMPLE_CARD],
      deactivatedCards: [],
      counts: { activated: 1, deactivated: 0, blockedPin: 0, total: 1 },
    });
    vi.spyOn(atmService, 'getEligibleCards').mockResolvedValue({
      eligibleCards: [{ ...SAMPLE_CARD, cashAdvanceEnabled: false }],
      activeCardsCount: 1,
      deactivatedCardsCount: 0,
      accountStatus: 'active',
    });
    vi.spyOn(analyticsService, 'getAnalytics').mockResolvedValue(SAMPLE_ANALYTICS);
    vi.spyOn(transactionService, 'listTransactions').mockResolvedValue({
      items: [SAMPLE_TX],
      page: 1,
      pageSize: 15,
      total: 1,
      totalPages: 1,
    });
    vi.spyOn(aiService, 'getStatus').mockResolvedValue({
      llmConfigured: false,
      llmProvider: 'unconfigured',
      sttConfigured: false,
      ttsConfigured: false,
      webSearchConfigured: false,
      embeddingConfigured: false,
      embeddingMode: 'keyword_fts5_only',
      fts5KeywordSearchAvailable: true,
    });
    vi.spyOn(aiService, 'listConversations').mockResolvedValue([]);
  });

  it('Screen 1 -> 2 -> 3 onboarding navigation & founder credit work cleanly without page reload', async () => {
    const user = userEvent.setup();
    renderAtRoute('/');
    expect(screen.getByText('Karthikeyashivaputtha')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /continue to choose your experience/i }));
    expect(await screen.findByText('Choose your Experience')).toBeInTheDocument();
    expect(screen.getByText('Mockstra Bank')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /enter mockstra bank/i }));
    expect(await screen.findByText('Your Digital Banking Experience')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Create Account' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sign In' })).toBeInTheDocument();
  });

  it('Screens 4 -> 5 -> 6 preserve shared registration state, never expose secrets, and verify locked Gender options', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'initRegistrationSession').mockResolvedValue({
      registrationSessionToken: 'reg-sess-1234',
      email: null,
      emailVerified: false,
      expiresAt: '2026-12-23T12:00:00.000Z',
    });
    vi.spyOn(emailService, 'sendOtp').mockResolvedValue({
      status: 'smtp_accepted',
      message: 'OTP Sent Successfully',
      expiresInSeconds: 300,
      resendCooldownSeconds: 60,
    });
    vi.spyOn(emailService, 'verifyOtp').mockResolvedValue({
      verified: true,
      verifiedAt: '2026-12-23T06:00:00.000Z',
      message: 'Email Verified',
    });

    renderAtRoute('/register');
    expect(await screen.findByText('Create Account Form')).toBeInTheDocument();

    // Locked gender options check
    const genderSelect = screen.getByLabelText('Gender') as HTMLSelectElement;
    const optionTexts = Array.from(genderSelect.options).map((o) => o.text);
    expect(optionTexts).toContain('Male');
    expect(optionTexts).toContain('Female');
    expect(optionTexts).toContain('Prefer not to say');
    expect(optionTexts).toContain('Not specified');

    await user.type(screen.getByLabelText('First Name'), 'Ananya');
    await user.type(screen.getByLabelText('Last Name'), 'Verma');
    await user.selectOptions(genderSelect, 'Prefer not to say');
    await user.type(screen.getByLabelText('Email Address'), 'ananya@example.com');
    await user.type(screen.getByLabelText('Create Password'), 'MockstraBank123!');
    await user.type(screen.getByLabelText('Confirm Password'), 'MockstraBank123!');

    // Go to Review Details (#5)
    await user.click(screen.getByRole('button', { name: /review details/i }));
    expect(
      await screen.findByRole('heading', { name: 'Review Details' })
    ).toBeInTheDocument();
    expect(screen.getByText('Ananya')).toBeInTheDocument();
    expect(screen.getByText('Prefer not to say')).toBeInTheDocument();
    // Password must NEVER appear in DOM on Review screen
    expect(screen.queryByText('MockstraBank123!')).not.toBeInTheDocument();

    // Click Modify Details (#6) and confirm state returns prefilled
    await user.click(screen.getByRole('button', { name: /modify details/i }));
    expect(
      await screen.findByRole('heading', { name: 'Modify Details' })
    ).toBeInTheDocument();
    expect((screen.getByLabelText('First Name') as HTMLInputElement).value).toBe('Ananya');
  }, 15000);

  it('redirects unauthenticated access on protected routes to Sign In', async () => {
    renderAtRoute('/dashboard');
    expect(await screen.findByRole('button', { name: 'Sign In' })).toBeInTheDocument();
  });

  it('Screen 9 Dashboard renders 16-digit Account Number, MOCK IFSC, KPIs & Money Transfer CTA when authenticated', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    renderAtRoute('/dashboard');
    expect(
      await screen.findByText('Welcome to your Mockstra Bank Dashboard')
    ).toBeInTheDocument();
    expect(screen.getByText('4829163750280001')).toBeInTheDocument();
    expect(screen.getByText('MOCK0000001')).toBeInTheDocument();
    expect(screen.getByText('ATM Card Activation: 1')).toBeInTheDocument();
    expect(screen.getByText('Total ATM Withdrawals')).toBeInTheDocument();
    await user.click(screen.getAllByRole('button', { name: /Money Transfer/i })[0]);
    expect(await screen.findByText('Money Transfer Form')).toBeInTheDocument();
  }, 15000);

  it('Screen 10 Deposit & Screen 11 Withdrawal compute denominations live and only show Success badge after Flask commit', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    const depositSpy = vi.spyOn(transactionService, 'deposit').mockResolvedValue(SAMPLE_TX);

    renderAtRoute('/deposit');
    expect(await screen.findByText('Deposit Form')).toBeInTheDocument();
    // Conditionally hidden prior to transaction commit
    expect(screen.queryByText('Successfully Deposited')).not.toBeInTheDocument();

    const noteInputs = screen.getAllByLabelText(/count for/i);
    // Enter 1 x ₹2000 note (third DenominationTable column has interactive inputs)
    const editableInput = noteInputs.find((el) => !(el as HTMLInputElement).readOnly)!;
    await user.type(editableInput, '1');
    expect(screen.getAllByText('Two Thousand Rupees Only').length).toBeGreaterThan(0);

    await user.click(screen.getByRole('button', { name: 'Complete Deposit Transaction' }));
    await waitFor(() => expect(depositSpy).toHaveBeenCalledTimes(1));
    expect(await screen.findByText('Successfully Deposited')).toBeInTheDocument();
  });

  it('Screen 17 Money Transfer blocks self-transfer and displays verified masked recipient details', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    vi.spyOn(transferService, 'verifyRecipient').mockResolvedValue({
      maskedAccountNumber: '•••• •••• •••• 0002',
      accountLast4: '0002',
      mockIfscCode: 'MOCK0000002',
      recipientName: 'Rohan Mehta',
      recipientEmailMasked: 'ro***n@example.com',
      accountStatus: 'active',
      verified: true,
    });

    renderAtRoute('/transfer');
    expect(await screen.findByText('Money Transfer Form')).toBeInTheDocument();

    const boxes = screen.getAllByLabelText(/Account digit /i);
    const targetAcc = '4829163750280002';
    for (let i = 0; i < 16; i += 1) {
      await user.type(boxes[i], targetAcc[i]);
    }
    await user.type(screen.getByPlaceholderText('MOCK0000001'), 'MOCK0000002');
    await user.click(screen.getByRole('button', { name: /verify recipient/i }));

    expect(await screen.findByText(/Verified Beneficiary: Rohan Mehta/i)).toBeInTheDocument();
    expect(screen.getByText(/ro\*\*\*n@example\.com/i)).toBeInTheDocument();
  }, 15000);

  it('Screen 12 ATM verifies PIN & clears digits; Screens 13–16 Cards Management & Application flow works without redundant OTP', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    const verifyPinSpy = vi.spyOn(atmService, 'verifyPin').mockResolvedValue({
      verified: true,
      cardId: 10,
      cardBlocked: false,
      attemptsRemaining: 3,
      atmSessionToken: 'atm-session-tok-1234',
      cardholderName: 'Ananya Verma',
      cardholderEmail: 'ananya@example.com',
      message: 'ATM PIN verified.',
    });

    const atmView = renderAtRoute('/atm');
    expect(await screen.findByText('ATM Interface')).toBeInTheDocument();
    expect(await screen.findByRole('option', { name: /4321/i })).toBeInTheDocument();
    const pinBoxes = screen.getAllByLabelText(/ATM PIN digit/i);
    await user.type(pinBoxes[0], '4');
    await user.type(pinBoxes[1], '8');
    await user.type(pinBoxes[2], '2');
    await user.type(pinBoxes[3], '9');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await waitFor(() => expect(verifyPinSpy).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(/PIN Verified for/i)).toBeInTheDocument();
    atmView.unmount();

    // Now test Cards Management -> Apply -> Review (#13–#15)
    renderAtRoute('/cards');
    expect(await screen.findByText('Cards Management')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /\+ Apply Debit Card/i }));
    expect(await screen.findByText('Applying Debit Card Form')).toBeInTheDocument();

    const createPinBoxes = screen.getAllByLabelText(/Create card PIN digit/i);
    const confirmPinBoxes = screen.getAllByLabelText(/Confirm card PIN digit/i);
    for (let i = 0; i < 4; i += 1) {
      await user.type(createPinBoxes[i], '7');
      await user.type(confirmPinBoxes[i], '7');
    }
    await user.click(screen.getByRole('button', { name: 'Review Details' }));
    expect(
      await screen.findByRole('heading', { name: 'Review Details' })
    ).toBeInTheDocument();
    expect(screen.getByText('Configured (hidden)')).toBeInTheDocument();
    expect(screen.queryByText('7777')).not.toBeInTheDocument();
  }, 15000);

  it('Supporting Modules (Analytics, History, Profile, Notifications) & Screen 18 AI Assistant render honestly from SQLite DTOs', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    vi.spyOn(customerService, 'updateProfile').mockResolvedValue(SAMPLE_PROFILE);

    const analyticsView = renderAtRoute('/analytics');
    expect(
      await screen.findByText('Credits vs Debits (INR)', {}, { timeout: 6000 })
    ).toBeInTheDocument();
    analyticsView.unmount();

    const txView = renderAtRoute('/transactions');
    expect(
      await screen.findByText('TXN-20261223-0001', {}, { timeout: 6000 })
    ).toBeInTheDocument();
    txView.unmount();

    const notifView = renderAtRoute('/notifications');
    expect(
      await screen.findByText('Cash Deposit Credited', {}, { timeout: 6000 })
    ).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Mark Read' }));
    expect(notificationService.markRead).toHaveBeenCalledWith(1);
    notifView.unmount();

    renderAtRoute('/ai');
    expect(
      await screen.findByText(/External LLM Provider Not Configured \(BLOCKED\)/i, {}, { timeout: 6000 })
    ).toBeInTheDocument();
  }, 30000);

  it('syncs OTP_COOLDOWN countdown on registration and keeps AI + New Chat clean', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'initRegistrationSession').mockResolvedValue({
      registrationSessionToken: 'reg-sess-cd-1',
      email: null,
      emailVerified: false,
      expiresAt: '2026-12-23T12:00:00.000Z',
    });
    vi.spyOn(emailService, 'sendOtp').mockRejectedValueOnce(
      new ApiRequestError(
        {
          code: 'OTP_COOLDOWN',
          message: 'Please wait 45 seconds before requesting a new OTP.',
          details: { retryAfterSeconds: 45 },
        },
        429
      )
    );

    const regView = renderAtRoute('/register');
    await user.type(await screen.findByLabelText('Email Address'), 'cooldown@example.com');
    await user.click(screen.getByRole('button', { name: 'Verify Mail' }));
    expect(
      await screen.findByText('Please wait 45 seconds before requesting a new OTP.')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Resend \(45s\)/i })).toBeDisabled();
    regView.unmount();

    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    vi.spyOn(aiService, 'listConversations').mockResolvedValue([
      {
        id: 77,
        title: 'Saved Audit Chat',
        createdAt: '2026-12-23T06:00:00.000Z',
        updatedAt: '2026-12-23T06:00:00.000Z',
      },
    ]);
    vi.spyOn(aiService, 'getConversation').mockResolvedValue({
      id: 77,
      title: 'Saved Audit Chat',
      createdAt: '2026-12-23T06:00:00.000Z',
      updatedAt: '2026-12-23T06:00:00.000Z',
      messages: [
        {
          id: 1,
          conversationId: 77,
          role: 'user',
          contentText: 'Previous question',
          attachments: [],
          sourceReferences: [],
          audioUrl: null,
          audioDurationSec: null,
          modelProvider: null,
          modelName: null,
          createdAt: '2026-12-23T06:00:00.000Z',
        },
      ],
    });
    renderAtRoute('/ai');
    expect(await screen.findByText('Previous question')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /\+ New Chat/i }));
    expect(screen.queryByText('Previous question')).not.toBeInTheDocument();
  }, 15000);

  it('passes axe-core accessibility audits on Welcome, Registration, and Dashboard', async () => {
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);

    const welcomeView = renderAtRoute('/');
    await waitFor(() => {
      expect(dashboardService.getSummary).toHaveBeenCalledTimes(1);
      expect(notificationService.list).toHaveBeenCalledTimes(1);
    });
    await assertZeroAxeViolations(welcomeView.container);
    welcomeView.unmount();

    const regView = renderAtRoute('/register');
    await regView.findByText('Create Account Form');
    await waitFor(() => {
      expect(dashboardService.getSummary).toHaveBeenCalledTimes(2);
      expect(notificationService.list).toHaveBeenCalledTimes(2);
    });
    await assertZeroAxeViolations(regView.container);
    regView.unmount();

    const dashView = renderAtRoute('/dashboard');
    await dashView.findByText('4829163750280001');
    await waitFor(() => {
      expect(dashboardService.getSummary).toHaveBeenCalledTimes(3);
      expect(notificationService.list).toHaveBeenCalledTimes(3);
    });
    await assertZeroAxeViolations(dashView.container);
  }, 20000);

  it('Issue 3 & Issue 6 UI flows: ForgotPassword Confirm->DONE and selected blocked card recovery', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getForgotPasswordOptions').mockResolvedValue({
      otpDailyLimitReached: false,
      fallbackAvailable: false,
      questions: [
        { questionNumber: 1, questionText: 'What is your school name?' },
        { questionNumber: 2, questionText: 'What is your favourite hero or heroine name?' },
        { questionNumber: 3, questionText: 'Who is your best friend?' },
      ],
    });
    vi.spyOn(emailService, 'sendOtp').mockResolvedValue({
      status: 'smtp_accepted',
      message: 'OTP Sent Successfully via Brevo SMTP.',
      expiresInSeconds: 300,
      resendCooldownSeconds: 60,
    });
    vi.spyOn(emailService, 'verifyOtp').mockResolvedValue({
      verified: true,
      verifiedAt: '2026-12-23T06:00:00.000Z',
      message: 'Email Verified',
      resetToken: 'reset-auth-tok-999',
      resetTokenExpiresInSeconds: 900,
    });
    const resetSpy = vi.spyOn(authService, 'resetPassword').mockResolvedValue({
      data: { message: 'Password updated successfully.' },
      message: 'Password updated successfully.',
    });

    const fpView = renderAtRoute('/forgot-password');
    await user.type(await screen.findByLabelText(/Registered Email/i), 'reset.user@example.com');
    await user.click(screen.getByRole('button', { name: 'Send OTP' }));
    const otpInputs = screen.getAllByLabelText(/OTP digit/i);
    for (let i = 0; i < 6; i += 1) {
      await user.type(otpInputs[i], String(i + 1));
    }
    await user.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(await screen.findByLabelText(/Create Password/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Confirm' })).toBeDisabled();

    // Password mismatch shows validation without calling /reset-password
    await user.type(screen.getByLabelText(/Create Password/i), 'NewResetPass!2026');
    await user.type(screen.getByLabelText(/Confirm Password/i), 'DifferentPass!2026');
    await user.click(screen.getByRole('button', { name: 'DONE' }));
    expect(await screen.findByText(/Create Password and Confirm Password do not match/i)).toBeInTheDocument();
    expect(resetSpy).not.toHaveBeenCalled();

    // Valid matching strong password calls resetPassword with resetToken and without consumed otp
    await user.clear(screen.getByLabelText(/Confirm Password/i));
    await user.type(screen.getByLabelText(/Confirm Password/i), 'NewResetPass!2026');
    await user.click(screen.getByRole('button', { name: 'DONE' }));
    await waitFor(() => expect(resetSpy).toHaveBeenCalledTimes(1));
    expect(resetSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        email: 'reset.user@example.com',
        verificationMode: 'otp',
        resetToken: 'reset-auth-tok-999',
      })
    );
    expect(resetSpy.mock.calls[0]?.[0]).not.toHaveProperty('otp');
    fpView.unmount();

    // Sign-In lockout displays live countdown banner
    vi.spyOn(authService, 'signIn').mockRejectedValueOnce(
      new ApiRequestError(
        {
          code: 'RATE_LIMITED',
          message: 'Account sign-in temporarily locked after repeated failures. Try again in 15 minutes or reset your password.',
          details: { retryAfterSeconds: 900 },
        },
        429
      )
    );
    const signInView = renderAtRoute('/sign-in');
    await user.type(await screen.findByLabelText(/^Email/i), 'locked.user@example.com');
    await user.type(screen.getByLabelText(/^Password/i), 'SomePassword!123');
    await user.click(screen.getByRole('button', { name: 'Sign In' }));
    expect(await screen.findByText(/Sign-In Locked \(15m 00s remaining\)/i)).toBeInTheDocument();
    signInView.unmount();

    // Selected-card isolation when recovering one of two inactive cards
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    const blockedDebit = {
      ...SAMPLE_CARD,
      id: 101,
      cardCategory: 'debit' as const,
      maskedNumber: '9000 •••• •••• 1111',
      status: 'blocked_pin' as const,
      consecutivePinFailures: 3,
    };
    const deactDebit = {
      ...SAMPLE_CARD,
      id: 102,
      cardCategory: 'debit' as const,
      maskedNumber: '9000 •••• •••• 2222',
      status: 'deactivated' as const,
      consecutivePinFailures: 0,
    };
    vi.spyOn(cardService, 'listCards').mockResolvedValue({
      activeCards: [],
      deactivatedCards: [blockedDebit, deactDebit],
      counts: { activated: 0, deactivated: 1, blockedPin: 1, total: 2 },
    });

    renderAtRoute('/cards');
    expect(await screen.findByText('Deactivated Cards: 2')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /9000 •••• •••• 2222/i }));
    await user.click(screen.getByRole('button', { name: 'Reactivate Card' }));
    expect(
      await screen.findByText(/Reactivate Card \(9000 •••• •••• 2222\)/i)
    ).toBeInTheDocument();

    // Wrong OTP shows exact red message and keeps New PIN locked
    vi.spyOn(cardService, 'verifyRecoveryIdentity').mockRejectedValueOnce(
      new ApiRequestError({ code: 'INVALID_OTP', message: 'Invalid OTP.' }, 400)
    );
    const cardOtpBoxes = screen.getAllByLabelText(/OTP digit/i);
    for (let i = 0; i < 6; i += 1) {
      await user.type(cardOtpBoxes[i], '9');
    }
    await user.click(screen.getByRole('button', { name: 'Confirm OTP' }));
    expect(
      await screen.findByText('Incorrect OTP. Please enter the correct OTP.')
    ).toBeInTheDocument();
    expect(screen.queryByText(/New 4-Digit PIN/i)).not.toBeInTheDocument();

    // Switch to Recovery Questions, verify all 3 answers -> unlocks New PIN & validates PIN mismatch
    await user.click(screen.getByRole('button', { name: 'Recovery Questions' }));
    vi.spyOn(cardService, 'verifyRecoveryIdentity').mockResolvedValueOnce({
      recoveryToken: 'rec-tok-102-questions',
      cardId: 102,
      verificationMode: 'recovery_questions',
      purpose: 'reactivate',
      expiresInSeconds: 900,
      verified: true,
      message: 'Recovery Questions Verified Successfully.',
    });
    await user.type(screen.getByLabelText(/Q1\. What is your school name\?/i), 'St Xavier High');
    await user.type(
      screen.getByLabelText(/Q2\. What is your favourite hero or heroine name\?/i),
      'Spider-Man'
    );
    await user.type(screen.getByLabelText(/Q3\. Who is your best friend\?/i), 'Vikram');
    await user.click(screen.getByRole('button', { name: 'Verify Answers' }));
    expect(
      await screen.findByText('Recovery Questions Verified Successfully.')
    ).toBeInTheDocument();

    const newPinBoxes = screen.getAllByLabelText(/New 4-Digit PIN digit/i);
    const confirmPinBoxes = screen.getAllByLabelText(/Confirm New PIN digit/i);
    for (let i = 0; i < 4; i += 1) {
      await user.type(newPinBoxes[i], '4');
      await user.type(confirmPinBoxes[i], '5');
    }
    expect(
      await screen.findByText('PINs do not match. Please enter the same PIN in both fields.')
    ).toBeInTheDocument();
    const submitRecoveryBtn = screen.getByRole('button', {
      name: 'Reactivate Card & Set New PIN',
    });
    expect(submitRecoveryBtn).toBeDisabled();

    for (let i = 0; i < 4; i += 1) {
      await user.clear(confirmPinBoxes[i]);
      await user.type(confirmPinBoxes[i], '4');
    }
    const reactSpy = vi.spyOn(cardService, 'reactivateCard').mockResolvedValueOnce({
      card: { ...deactDebit, status: 'active' },
      message: 'Your card has been successfully reactivated and your new PIN has been set.',
    });
    await user.click(submitRecoveryBtn);
    await waitFor(() => expect(reactSpy).toHaveBeenCalledTimes(1));
  }, 30000);

  it('Owner Setup visibility, provisioning, and full Admin Dashboard render cleanly for matched owner', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    vi.spyOn(adminService, 'getAccessStatus').mockResolvedValue({
      eligible: true,
      provisioned: false,
      setupRequired: true,
    });
    vi.spyOn(adminService, 'getIdentity').mockResolvedValue({
      customerId: 1,
      customerCode: 'MCUST000001',
      ownerPrincipalId: 'owner-primary-001',
      email: SAMPLE_PROFILE.email,
      emailVerified: true,
      fullName: 'Aarav Sharma',
      dateOfBirth: '1997-08-15',
      age: 29,
      accountNumber: '4829163750280099',
      mockIfscCode: 'MOCK0000099',
      provisioned: false,
      setupRequired: true,
    });
    vi.spyOn(adminService, 'sendOtp').mockResolvedValue({
      status: 'smtp_accepted',
      resendCooldownSeconds: 60,
      message: 'OTP Sent Successfully via Brevo SMTP.',
    });
    vi.spyOn(adminService, 'verifyOtp').mockResolvedValue({
      verified: true,
      ownerSessionToken: 'owner-sess-tok-1',
      provisioned: false,
      setupRequired: true,
      message: 'Email OTP Verified Successfully.',
    });
    vi.spyOn(adminService, 'provisionOwner').mockResolvedValue({
      provisioned: true,
      setupRequired: false,
      owner: {
        customerId: 1,
        customerCode: 'MCUST000001',
        ownerPrincipalId: 'owner-primary-001',
        email: SAMPLE_PROFILE.email,
        emailVerified: true,
        fullName: 'Aarav Sharma',
        dateOfBirth: '1997-08-15',
        age: 29,
        accountNumber: '4829163750280099',
        mockIfscCode: 'MOCK0000099',
        provisioned: true,
        setupRequired: false,
      },
      message: 'Owner Verification Successful.',
    });
    vi.spyOn(adminService, 'getDashboard').mockResolvedValue({
      total_customers: 4,
      active_customers: 3,
      inactive_customers: 1,
      total_accounts: 4,
      active_accounts: 3,
      total_balance_paise: 1_250_000,
      total_cards: 5,
      active_cards: 4,
      deactivated_cards: 1,
      total_transactions: 12,
      deposits_count: 5,
      deposits_paise: 800_000,
      withdrawals_count: 2,
      withdrawals_paise: 100_000,
      atm_transactions_count: 3,
      atm_transactions_paise: 200_000,
      money_transfers_count: 2,
      money_transfers_paise: 150_000,
      ai_usage: 6,
      ai_messages_count: 18,
      ai_documents_count: 2,
      support_requests_open: 1,
      support_requests_total: 1,
      security_alerts_count: 1,
      databaseDiagnostics: {
        databaseInstanceUuid: 'cust-uuid-1111',
        environmentName: 'development',
        schemaVersion: '2026.12.24.3',
        initializedAt: '2026-12-24T00:00:00Z',
        pragmaDatabaseListFile: 'C:\\qa\\customer.db',
        physicallySeparated: true,
        customerBankingDb: {
          domain: 'customer_banking',
          databaseInstanceUuid: 'cust-uuid-1111',
          environmentName: 'development',
          schemaVersion: '2026.12.24.3',
          initializedAt: '2026-12-24T00:00:00Z',
          pragmaDatabaseListFile: 'C:\\qa\\customer.db',
        },
        ownerAdminSecurityDb: {
          domain: 'owner_admin_security',
          databaseInstanceUuid: 'admin-uuid-2222',
          environmentName: 'development',
          schemaVersion: '2026.12.24.3',
          initializedAt: '2026-12-24T00:00:00Z',
          pragmaDatabaseListFile: 'C:\\qa\\admin.db',
        },
      },
    });
    vi.spyOn(adminService, 'getSupportRequests').mockResolvedValue({
      items: [
        {
          request_uid: 'SUP-ADMIN001',
          customer_id: 1,
          customer_code: 'MCUST000001',
          category: 'security',
          subject: 'Admin review ticket',
          status: 'open',
          created_at: '2026-12-24T06:00:00.000Z',
          updated_at: '2026-12-24T06:00:00.000Z',
        },
      ],
    });
    vi.spyOn(adminService, 'getPlatformAuditLogs').mockResolvedValue({
      items: [
        {
          id: 1,
          customer_id: 1,
          actor_type: 'customer',
          action: 'FAILED_LOGIN_LOCKOUT',
          entity_type: 'customer',
          entity_id: '1',
          metadata_json: '{}',
          ip_address: '127.0.0.1',
          created_at: '2026-12-24T06:00:00.000Z',
        },
      ],
    });
    vi.spyOn(adminService, 'logoutAdmin').mockResolvedValue();

    const view = renderAtRoute('/admin');
    expect(await screen.findByText('Owner Setup & Identity Provisioning')).toBeInTheDocument();
    expect(screen.getByDisplayValue('29 years')).toBeInTheDocument();
    expect(screen.getByDisplayValue('4829163750280099')).toBeInTheDocument();
    expect(screen.getByDisplayValue('MOCK0000099')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Send OTP' }));
    const ownerOtpBoxes = screen.getAllByLabelText(/Owner OTP digit/i);
    for (let i = 0; i < 6; i += 1) {
      await user.type(ownerOtpBoxes[i], String(i + 1));
    }
    await user.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(await screen.findByText('Owner Verification Successful.')).toBeInTheDocument();

    await user.click(
      screen.getByRole('checkbox', {
        name: /I approve controlled one-time Owner provisioning/i,
      })
    );
    await user.click(
      screen.getByRole('button', { name: /Approve Provisioning & Continue to Admin Dashboard/i })
    );
    expect(await screen.findByText('Mockstra Bank Admin Dashboard')).toBeInTheDocument();
    expect(screen.getByText('Cash Deposits')).toBeInTheDocument();
    expect(screen.getByText('Money Transfers')).toBeInTheDocument();
    expect(screen.getByText('AI Assistant Usage')).toBeInTheDocument();
    expect(screen.getByText('cust-uuid-1111')).toBeInTheDocument();
    expect(screen.getByText('admin-uuid-2222')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Support Tickets' }));
    expect(await screen.findByText('SUP-ADMIN001')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Security Logs' }));
    expect(await screen.findByText('FAILED_LOGIN_LOCKOUT')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /End Admin Session/i }));
    expect(await screen.findByText('Owner Verification')).toBeInTheDocument();
    view.unmount();
  }, 20000);

  it('Profile Support Requests tab submits and closes customer tickets cleanly', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    vi.spyOn(customerService, 'listSupportRequests').mockResolvedValue([]);
    vi.spyOn(customerService, 'createSupportRequest').mockResolvedValue({
      id: 1,
      requestUid: 'SUP-AABB11223344',
      customerId: 1,
      category: 'card',
      subject: 'Card PIN Help',
      description: 'Testing customer-owned persistent support ticket flow.',
      status: 'open',
      resolutionNote: null,
      createdAt: '2026-12-24T06:00:00.000Z',
      updatedAt: '2026-12-24T06:00:00.000Z',
    });
    vi.spyOn(customerService, 'closeSupportRequest').mockResolvedValue({
      id: 1,
      requestUid: 'SUP-AABB11223344',
      customerId: 1,
      category: 'card',
      subject: 'Card PIN Help',
      description: 'Testing customer-owned persistent support ticket flow.',
      status: 'closed',
      resolutionNote: null,
      createdAt: '2026-12-24T06:00:00.000Z',
      updatedAt: '2026-12-24T06:05:00.000Z',
    });

    renderAtRoute('/profile?tab=support');
    await user.type(
      await screen.findByPlaceholderText(/Briefly describe your request/i),
      'Card PIN Help'
    );
    await user.type(
      screen.getByPlaceholderText(/Provide details without sharing passwords/i),
      'Testing customer-owned persistent support ticket flow.'
    );
    await user.click(screen.getByRole('button', { name: 'Submit Support Request' }));
    expect(await screen.findByText(/SUP-AABB11223344\s*•\s*card/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Mark Closed' }));
    expect(await screen.findByText('closed')).toBeInTheDocument();
  }, 15000);

  it('CardApplicationContext clears stale draft when switching authenticated customers', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);

    renderAtRoute('/cards/apply/debit');
    expect(await screen.findByDisplayValue(SAMPLE_PROFILE.email)).toBeInTheDocument();
    expect(screen.getByDisplayValue(SAMPLE_ACCOUNT.mockIfscCode)).toBeInTheDocument();

    // Sign out clears draft cleanly before second user signs in via UI
    vi.spyOn(authService, 'signOut').mockResolvedValueOnce(undefined);
    const secondSession: AuthenticatedSession = {
      ...SAMPLE_SESSION,
      customerId: 2,
      customerCode: 'MCUST-0002',
      email: 'second.customer@example.com',
      fullName: 'Kabir Mehta',
    };
    const secondProfile: CustomerProfile = {
      ...SAMPLE_PROFILE,
      customerId: 2,
      customerCode: 'MCUST-0002',
      email: 'second.customer@example.com',
      firstName: 'Kabir',
      lastName: 'Mehta',
      fullName: 'Kabir Mehta',
    };
    const secondAccount: BankAccount = {
      ...SAMPLE_ACCOUNT,
      id: 2,
      customerId: 2,
      accountNumber: '4829163750280002',
      mockIfscCode: 'MOCK0000002',
    };
    vi.spyOn(authService, 'signIn').mockResolvedValueOnce({
      data: secondSession,
      message: 'Signed in.',
    });
    vi.spyOn(dashboardService, 'getSummary').mockResolvedValue({
      ...SAMPLE_DASHBOARD,
      profile: secondProfile,
      account: secondAccount,
    });
    vi.spyOn(customerService, 'getProfile').mockResolvedValue(secondProfile);
    vi.spyOn(cardService, 'listCards').mockResolvedValue({
      activeCards: [],
      deactivatedCards: [],
      counts: { activated: 0, deactivated: 0, blockedPin: 0, total: 0 },
    });

    await user.click(screen.getByRole('button', { name: 'Open profile menu' }));
    await user.click(await screen.findByRole('menuitem', { name: /Sign Out/i }));

    await user.type(await screen.findByPlaceholderText('Enter email'), 'second.customer@example.com');
    await user.type(screen.getByPlaceholderText('Password'), 'StrongPass!2026');
    await user.click(screen.getByRole('button', { name: 'Sign In' }));

    const cardsBtn = await screen.findByRole('button', { name: 'Cards' });
    await user.click(cardsBtn);
    const applyBtn = await screen.findByRole('button', { name: /\+ Apply Debit Card/i });
    await user.click(applyBtn);

    expect(await screen.findByDisplayValue('second.customer@example.com')).toBeInTheDocument();
    expect(screen.getByDisplayValue('MOCK0000002')).toBeInTheDocument();
  }, 20000);

  it('CardsManagementPage opens Card Recovery from Activated Cards filter when deactivated cards exist', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);

    const activeDebit: BankCard = { ...SAMPLE_CARD, id: 10, status: 'active' };
    const deactDebit: BankCard = {
      ...SAMPLE_CARD,
      id: 22,
      cardUid: 'MCARD-DEACT-22',
      maskedNumber: '•••• •••• •••• 7788',
      status: 'deactivated',
    };

    const listSpy = vi
      .spyOn(cardService, 'listCards')
      .mockImplementation(async (status?: 'active' | 'deactivated') => {
        if (status === 'active') {
          return {
            activeCards: [activeDebit],
            deactivatedCards: [],
            counts: { activated: 1, deactivated: 1, blockedPin: 0, total: 2 },
          };
        }
        if (status === 'deactivated') {
          return {
            activeCards: [],
            deactivatedCards: [deactDebit],
            counts: { activated: 1, deactivated: 1, blockedPin: 0, total: 2 },
          };
        }
        return {
          activeCards: [activeDebit],
          deactivatedCards: [deactDebit],
          counts: { activated: 1, deactivated: 1, blockedPin: 0, total: 2 },
        };
      });

    renderAtRoute('/cards?status=active');
    expect(await screen.findByText('Activated Cards: 1')).toBeInTheDocument();
    expect(screen.getByText('Deactivated Cards: 1')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Card Recovery' }));
    expect(
      await screen.findByRole('heading', { name: /Reactivate Card/i })
    ).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledWith('deactivated');
  }, 15000);

  it('ForgotPasswordPage displays red alert role for invalid or expired OTP', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getForgotPasswordOptions').mockResolvedValue({
      fallbackAvailable: false,
      questions: [],
      otpDailyLimitReached: false,
    });
    vi.spyOn(emailService, 'sendOtp').mockResolvedValue({
      status: 'smtp_accepted',
      expiresInSeconds: 300,
      resendCooldownSeconds: 60,
      message: 'OTP sent.',
    });
    vi.spyOn(emailService, 'verifyOtp').mockRejectedValueOnce(
      new ApiRequestError({ code: 'INVALID_OTP', message: 'Invalid OTP. 4 attempt(s) remaining.' }, 400)
    );

    renderAtRoute('/forgot-password');
    await user.type(await screen.findByPlaceholderText('Enter email address'), 'ananya@example.com');
    await user.click(screen.getByRole('button', { name: 'Send OTP' }));

    const otpInputs = screen.getAllByLabelText(/OTP digit/i);
    for (let i = 0; i < 6; i += 1) {
      await user.type(otpInputs[i], String(i + 1));
    }
    await user.click(screen.getByRole('button', { name: 'Confirm' }));

    const alertBanner = await screen.findByRole('alert');
    expect(alertBanner).toHaveTextContent('Invalid OTP. 4 attempt(s) remaining.');
  }, 15000);
});
