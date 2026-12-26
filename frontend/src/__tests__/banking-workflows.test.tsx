import { configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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

import { AuthProvider } from '@/context/AuthContext';
import { CardApplicationProvider } from '@/context/CardApplicationContext';
import { NotificationProvider } from '@/context/NotificationContext';
import { RegistrationProvider } from '@/context/RegistrationContext';
import { ToastProvider } from '@/context/ToastContext';
import { AppRoutes } from '@/routes/AppRouter';
import { ApiRequestError } from '@/services/apiClient';
import { aiService } from '@/services/aiService';
import { analyticsService } from '@/services/analyticsService';
import { atmService } from '@/services/atmService';
import { authService } from '@/services/authService';
import { cardService } from '@/services/cardService';
import { customerService } from '@/services/customerService';
import { dashboardService } from '@/services/dashboardService';
import { emailService } from '@/services/emailService';
import { notificationService } from '@/services/notificationService';
import { transactionService } from '@/services/transactionService';
import { transferService } from '@/services/transferService';
import type {
  AuthenticatedSession,
  BankAccount,
  BankCard,
  CustomerProfile,
  DashboardSummary,
  LedgerTransaction,
} from '@/types';

const SESSION: AuthenticatedSession = {
  customerId: 10,
  customerCode: 'MCUST-0010',
  email: 'ria.kapoor@example.com',
  role: 'customer',
  fullName: 'Ria Kapoor',
  csrfToken: 'csrf-mb-token',
  emailVerified: true,
  expiresAt: '2027-01-01T00:00:00.000Z',
};

const PROFILE: CustomerProfile = {
  customerId: 10,
  customerCode: 'MCUST-0010',
  email: 'ria.kapoor@example.com',
  emailVerified: true,
  emailVerifiedAt: '2026-12-01T10:00:00.000Z',
  firstName: 'Ria',
  middleName: '',
  lastName: 'Kapoor',
  fullName: 'Ria Kapoor',
  gender: 'Female',
  dateOfBirth: '1996-04-20',
  age: 30,
  mobileNumber: '+91 9811122233',
  currentAddress: {
    id: 1,
    addressType: 'current',
    houseNumber: '18C',
    streetArea: 'Indiranagar',
    city: 'Bengaluru',
    district: 'Bengaluru Urban',
    state: 'Karnataka',
    sameAsCurrent: true,
    updatedAt: '2026-12-01T10:00:00.000Z',
  },
  permanentAddress: {
    id: 2,
    addressType: 'permanent',
    houseNumber: '18C',
    streetArea: 'Indiranagar',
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
    typedText: 'Ria Kapoor',
    fontFamily: 'Caveat',
    imageUrl: null,
    imageMimeType: null,
    updatedAt: '2026-12-01T10:00:00.000Z',
  },
  recoveryQuestionsConfigured: true,
  createdAt: '2026-12-01T10:00:00.000Z',
};

const ACTIVE_ACCOUNT: BankAccount = {
  id: 10,
  customerId: 10,
  accountNumber: '4829163750280010',
  mockIfscCode: 'MOCK0000010',
  accountType: 'savings',
  currency: 'INR',
  balancePaise: 400_000,
  status: 'active',
  deactivatedAt: null,
  deactivationReason: null,
  dailyWithdrawalLimitPaise: 10_000_000,
  dailyTransferLimitPaise: 25_000_000,
  createdAt: '2026-12-01T10:00:00.000Z',
  updatedAt: '2026-12-01T10:00:00.000Z',
};

const CREDIT_CARD: BankCard = {
  id: 201,
  cardUid: 'MCARD-CREDIT-201',
  customerId: 10,
  accountId: 10,
  cardCategory: 'credit',
  displayName: 'Ria Kapoor',
  cardLast4: '5511',
  maskedNumber: '9000 •••• •••• 5511',
  cardNetworkLabel: 'Mockstra Sim',
  expiryMonth: 12,
  expiryYear: 2031,
  dailyLimitPaise: 2_000_000,
  status: 'active',
  consecutivePinFailures: 0,
  blockedAt: null,
  reactivatedAt: null,
  createdAt: '2026-12-10T10:00:00.000Z',
};

const SHOPPING_CARD: BankCard = {
  ...CREDIT_CARD,
  id: 202,
  cardUid: 'MCARD-SHOP-202',
  cardCategory: 'shopping',
  cardLast4: '6622',
  maskedNumber: '9000 •••• •••• 6622',
  dailyLimitPaise: 1_000_000,
};

const PREPAID_CARD: BankCard = {
  ...CREDIT_CARD,
  id: 203,
  cardUid: 'MCARD-PREP-203',
  cardCategory: 'prepaid',
  cardLast4: '7733',
  maskedNumber: '9000 •••• •••• 7733',
  dailyLimitPaise: 500_000,
};

const DASHBOARD: DashboardSummary = {
  profile: PROFILE,
  account: ACTIVE_ACCOUNT,
  cardCounts: { activeCards: 3, deactivatedCards: 0, blockedPinCards: 0, totalCards: 3 },
  kpis: {
    balancePaise: 400_000,
    totalDepositPaise: 400_000,
    totalWithdrawalPaise: 0,
    totalAtmDepositPaise: 0,
    totalAtmWithdrawalPaise: 0,
    totalMoneySentPaise: 0,
    totalMoneyReceivedPaise: 0,
    totalCardCount: 3,
    moneyTransactionCount: 0,
  },
  unreadNotifications: 0,
  primaryCardPreview: {
    cardUid: CREDIT_CARD.cardUid,
    cardCategory: 'credit',
    maskedNumber: CREDIT_CARD.maskedNumber,
    expiryMonth: 12,
    expiryYear: 2031,
    status: 'active',
  },
};

function renderAt(route: string) {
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

describe('Banking Workflows UI Suite (MB-05 through MB-11)', () => {
  beforeAll(() => {
    configure({ asyncUtilTimeout: 8000 });
  });

  afterAll(() => {
    configure({ asyncUtilTimeout: 1000 });
  });

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SESSION);
    vi.spyOn(dashboardService, 'getSummary').mockResolvedValue(DASHBOARD);
    vi.spyOn(notificationService, 'list').mockResolvedValue({ items: [], unreadCount: 0 });
    vi.spyOn(customerService, 'getRecoveryQuestions').mockResolvedValue({
      configured: true,
      questions: [
        { questionNumber: 1, questionText: 'What is your school name?' },
        { questionNumber: 2, questionText: 'What is your favourite hero or heroine name?' },
        { questionNumber: 3, questionText: 'Who is your best friend?' },
      ],
    });
    vi.spyOn(cardService, 'listCards').mockResolvedValue({
      activeCards: [CREDIT_CARD, SHOPPING_CARD, PREPAID_CARD],
      deactivatedCards: [],
      counts: { activated: 3, deactivated: 0, blockedPin: 0, total: 3 },
    });
    vi.spyOn(atmService, 'getEligibleCards').mockResolvedValue({
      eligibleCards: [{ ...CREDIT_CARD, cashAdvanceEnabled: true }],
      activeCardsCount: 3,
      deactivatedCardsCount: 0,
      accountStatus: 'active',
    });
    vi.spyOn(transactionService, 'listTransactions').mockResolvedValue({
      items: [],
      page: 1,
      pageSize: 15,
      total: 0,
      totalPages: 1,
    });
    vi.spyOn(analyticsService, 'getAnalytics').mockResolvedValue({
      period: 'daily',
      startDate: '2026-12-10',
      endDate: '2026-12-24',
      startingBalancePaise: 0,
      closingBalancePaise: 400_000,
      totalCreditPaise: 400_000,
      totalDebitPaise: 0,
      netCashFlowPaise: 400_000,
      totalTransactionCount: 0,
      categories: [],
      series: [],
      transactions: [],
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

  it('MB-05 MoneyTransferPage validates inputs, blocks deactivated recipients & insufficient funds, and opens receipt on success', async () => {
    const user = userEvent.setup();
    renderAt('/transfer');
    expect(
      await screen.findByText('Money Transfer Form', {}, { timeout: 8000 })
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('Count for ₹2000 notes')).not.toBeInTheDocument();

    // Invalid 16-digit account shows error banner
    await user.click(screen.getByRole('button', { name: /verify recipient/i }));
    expect(
      await screen.findByText('Enter a valid 16-digit recipient Account Number.')
    ).toBeInTheDocument();

    // Self-transfer rejected on client before API lookup
    const firstDigit = screen.getByLabelText('Account digit 1');
    fireEvent.paste(firstDigit, {
      clipboardData: { getData: () => ACTIVE_ACCOUNT.accountNumber },
    });
    await user.type(screen.getByPlaceholderText('MOCK0000001'), ACTIVE_ACCOUNT.mockIfscCode);
    await user.click(screen.getByRole('button', { name: /verify recipient/i }));
    expect(
      await screen.findByText(
        'Self-transfer is not allowed. Choose a different Mockstra recipient account.'
      )
    ).toBeInTheDocument();

    // Deactivated recipient warning disables Complete Money Transfer CTA
    vi.spyOn(transferService, 'verifyRecipient').mockResolvedValueOnce({
      maskedAccountNumber: '•••• •••• •••• 0099',
      accountLast4: '0099',
      mockIfscCode: 'MOCK0000099',
      recipientName: 'Frozen Recipient',
      recipientEmailMasked: 'fr***n@example.com',
      accountStatus: 'deactivated',
      verified: false,
    });
    fireEvent.paste(firstDigit, {
      clipboardData: { getData: () => '4829163750280099' },
    });
    await user.clear(screen.getByPlaceholderText('MOCK0000001'));
    await user.type(screen.getByPlaceholderText('MOCK0000001'), 'MOCK0000099');
    await user.click(screen.getByRole('button', { name: /verify recipient/i }));
    expect(
      await screen.findByText(/Recipient Account Deactivated \(Frozen Recipient\)/i)
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Complete Money Transfer' })).toBeDisabled();

    // Active recipient verified -> insufficient balance rejected cleanly -> valid transfer opens receipt
    vi.spyOn(transferService, 'verifyRecipient').mockResolvedValueOnce({
      maskedAccountNumber: '•••• •••• •••• 0022',
      accountLast4: '0022',
      mockIfscCode: 'MOCK0000022',
      recipientName: 'Nikhil Rao',
      recipientEmailMasked: 'ni***l@example.com',
      accountStatus: 'active',
      verified: true,
    });
    fireEvent.paste(firstDigit, {
      clipboardData: { getData: () => '4829163750280022' },
    });
    await user.clear(screen.getByPlaceholderText('MOCK0000001'));
    await user.type(screen.getByPlaceholderText('MOCK0000001'), 'MOCK0000022');
    await user.click(screen.getByRole('button', { name: /verify recipient/i }));
    expect(await screen.findByText(/Verified Beneficiary: Nikhil Rao/i)).toBeInTheDocument();

    const amountInput = screen.getByLabelText(/Transfer Amount \(₹\)/i);
    await user.type(amountInput, '6000'); // ₹6,000 > ₹4,000 balance
    await user.click(screen.getByRole('button', { name: 'Complete Money Transfer' }));
    expect(await screen.findByText(/Insufficient balance/i)).toBeInTheDocument();

    const transferTx: LedgerTransaction = {
      id: 90,
      transactionUid: 'MTX-MB05-0090',
      accountId: 10,
      customerId: 10,
      cardId: null,
      counterpartyAccountNumber: '•••• •••• •••• 0022',
      counterpartyIfsc: 'MOCK0000022',
      counterpartyName: 'Nikhil Rao',
      transferPairId: 'MTP-0090',
      reversalOfTransactionId: null,
      txType: 'transfer_sent',
      direction: 'debit',
      amountPaise: 200_000,
      balanceBeforePaise: 400_000,
      balanceAfterPaise: 200_000,
      amountInWords: 'Two Thousand Rupees Only',
      channel: 'online_transfer',
      entryMode: 'manual',
      valueDate: '2026-12-24',
      description: '',
      status: 'completed',
      denominations: [],
      createdAt: '2026-12-24T12:00:00.000Z',
    };
    const transferSpy = vi.spyOn(transferService, 'transfer').mockResolvedValueOnce(transferTx);
    await user.clear(amountInput);
    await user.type(amountInput, '2000');
    await user.click(screen.getByRole('button', { name: 'Complete Money Transfer' }));

    await waitFor(() => expect(transferSpy).toHaveBeenCalledTimes(1));
    expect(await screen.findByText('Successfully Transferred')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /View \/ Download Receipt/i }));
    expect(await screen.findByText('Transaction Receipt')).toBeInTheDocument();
    expect(screen.getAllByText('MTX-MB05-0090').length).toBeGreaterThanOrEqual(2);
  }, 30000);

  it('MB-06 & MB-07 AtmPage handles wrong PIN / 3rd-strike card lock, Balance Enquiry mini-statement, & limit errors', async () => {
    const user = userEvent.setup();
    renderAt('/atm');
    expect(
      await screen.findByText('ATM Interface', {}, { timeout: 8000 })
    ).toBeInTheDocument();
    expect(
      await screen.findByRole('option', { name: /Credit Card/i })
    ).toBeInTheDocument();

    // Wrong ATM PIN displays error banner and clears PIN boxes
    vi.spyOn(atmService, 'verifyPin').mockRejectedValueOnce(
      new ApiRequestError(
        {
          code: 'INVALID_ATM_PIN',
          message: 'Incorrect ATM PIN. 2 attempt(s) remaining before this card is blocked.',
          details: { attemptsRemaining: 2 },
        },
        401
      )
    );
    const pinBoxes = screen.getAllByLabelText(/ATM PIN digit/i);
    await user.type(pinBoxes[0], '0');
    await user.type(pinBoxes[1], '0');
    await user.type(pinBoxes[2], '0');
    await user.type(pinBoxes[3], '0');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByText(/2 attempt\(s\) remaining/i)).toBeInTheDocument();
    expect((pinBoxes[0] as HTMLInputElement).value).toBe('');

    // Valid PIN -> Balance Enquiry renders available balance + mini-statement -> Withdrawal limit error shows alert
    vi.spyOn(atmService, 'verifyPin').mockResolvedValueOnce({
      verified: true,
      cardId: CREDIT_CARD.id,
      cardBlocked: false,
      attemptsRemaining: 3,
      atmSessionToken: 'atm-tok-credit-201',
      cardholderName: PROFILE.fullName,
      cardholderEmail: PROFILE.email,
      message: 'ATM PIN verified.',
    });
    await user.type(pinBoxes[0], '5');
    await user.type(pinBoxes[1], '5');
    await user.type(pinBoxes[2], '1');
    await user.type(pinBoxes[3], '1');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByText(/PIN Verified for 9000 •••• •••• 5511/i)).toBeInTheDocument();

    vi.spyOn(atmService, 'executeTransaction').mockResolvedValueOnce({
      transactionType: 'balance_enquiry',
      balancePaise: 400_000,
      transaction: null,
      enquiryUid: 'MENQ-001',
      receiptAvailable: false,
      receiptUrl: null,
      message: 'Balance enquiry completed.',
    });
    vi.spyOn(atmService, 'getBalance').mockResolvedValueOnce({
      balancePaise: 400_000,
      balanceFormatted: '₹4,000.00',
      accountNumber: ACTIVE_ACCOUNT.accountNumber,
      maskedCardNumber: CREDIT_CARD.maskedNumber,
    });
    vi.spyOn(atmService, 'getMiniStatement').mockResolvedValueOnce([
      {
        id: 1,
        transactionUid: 'MTX-ATM-1',
        accountId: 10,
        customerId: 10,
        cardId: CREDIT_CARD.id,
        counterpartyAccountNumber: null,
        counterpartyIfsc: null,
        counterpartyName: null,
        transferPairId: null,
        reversalOfTransactionId: null,
        txType: 'atm_deposit',
        direction: 'credit',
        amountPaise: 400_000,
        balanceBeforePaise: 0,
        balanceAfterPaise: 400_000,
        amountInWords: 'Four Thousand Rupees Only',
        channel: 'atm',
        entryMode: 'atm',
        valueDate: '2026-12-24',
        description: 'ATM Cash Deposit',
        status: 'completed',
        denominations: [],
        createdAt: '2026-12-24T09:00:00.000Z',
      },
    ]);

    await user.click(screen.getByRole('button', { name: /Balance Enquiry/i }));
    await user.click(screen.getByRole('button', { name: 'Complete Transaction' }));
    expect(await screen.findByText(/Recent Mini-Statement/i)).toBeInTheDocument();
    expect(screen.getByText(/Available Balance \(4829163750280010\)/i)).toBeInTheDocument();
    expect(screen.getAllByText('₹4,000.00').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/ATM Cash Deposit/i)).toBeInTheDocument();

    // Withdrawal exceeding card limit shows ATM Error banner
    await user.click(
      within(screen.getByRole('main')).getByRole('button', { name: /^Withdraw$/i })
    );
    await user.type(screen.getByLabelText('Count for ₹2000 notes'), '1');
    vi.spyOn(atmService, 'executeTransaction').mockRejectedValueOnce(
      new ApiRequestError(
        {
          code: 'CARD_DAILY_LIMIT_EXCEEDED',
          message: "Withdrawal exceeds this card's daily limit.",
        },
        400
      )
    );
    await user.click(screen.getByRole('button', { name: 'Complete Transaction' }));
    expect(
      await screen.findByText("Withdrawal exceeds this card's daily limit.")
    ).toBeInTheDocument();

    // 3rd wrong PIN blocks card and refreshes eligible list + Dashboard summary & notifications
    const summarySpy = vi.spyOn(dashboardService, 'getSummary');
    const summaryCallsBeforeLock = summarySpy.mock.calls.length;
    vi.spyOn(atmService, 'verifyPin').mockRejectedValueOnce(
      new ApiRequestError({ code: 'CARD_PIN_BLOCKED', message: 'Blocked.' }, 403)
    );
    vi.spyOn(atmService, 'getEligibleCards').mockResolvedValueOnce({
      eligibleCards: [],
      activeCardsCount: 2,
      deactivatedCardsCount: 1,
      accountStatus: 'active',
    });
    await user.type(pinBoxes[0], '9');
    await user.type(pinBoxes[1], '9');
    await user.type(pinBoxes[2], '9');
    await user.type(pinBoxes[3], '9');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByText('No Active Cards Available')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Go to Cards' })).toBeInTheDocument();
    await waitFor(() =>
      expect(summarySpy.mock.calls.length).toBeGreaterThan(summaryCallsBeforeLock)
    );
  }, 20000);

  it('MB-08 & MB-07 CardsManagementPage & CardApplicationPage handle shopping/prepaid issuance, limits, deactivation & PIN reset', async () => {
    const user = userEvent.setup();
    renderAt('/cards');
    expect(
      await screen.findByText('Cards Management', {}, { timeout: 8000 })
    ).toBeInTheDocument();

    // Switch to Shopping Card category -> validate PIN mismatch -> Review -> Modify -> Complete Shopping Card Application
    await user.click(screen.getByRole('button', { name: /Shopping Card/i }));
    await user.click(screen.getByRole('button', { name: /\+ Apply Shopping Card/i }));
    expect(
      await screen.findByText('Applying Shopping Card Form', {}, { timeout: 8000 })
    ).toBeInTheDocument();
    expect(screen.getByText('Selected Card Type: Shopping Card')).toBeInTheDocument();

    const createPin = screen.getAllByLabelText(/Create card PIN digit/i);
    const confirmPin = screen.getAllByLabelText(/Confirm card PIN digit/i);
    for (let i = 0; i < 4; i += 1) {
      await user.type(createPin[i], '3');
      await user.type(confirmPin[i], '4');
    }
    expect(await screen.findByText('PINs do not match.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Review Details' }));
    expect(
      await screen.findByText('Create Shopping Card PIN and Confirm PIN must match.')
    ).toBeInTheDocument();

    for (let i = 0; i < 4; i += 1) {
      await user.clear(confirmPin[i]);
      await user.type(confirmPin[i], '3');
    }
    await user.click(screen.getByRole('button', { name: 'Review Details' }));
    expect(await screen.findByText('Review Details')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Modify Details/i }));
    expect(await screen.findByText('Modify Details')).toBeInTheDocument();

    const applySpy = vi.spyOn(cardService, 'applyCard').mockResolvedValueOnce({
      card: SHOPPING_CARD,
      applicationUid: 'MAPP-SHOP-202',
      message: 'Card issued.',
    });
    await user.click(screen.getByRole('button', { name: 'Complete Shopping Card Application' }));
    await waitFor(() => expect(applySpy).toHaveBeenCalledWith(expect.objectContaining({ cardCategory: 'shopping', pin: '3333' })));
    expect(await screen.findByText('Cards Management')).toBeInTheDocument();

    // Update daily limit & deactivate Prepaid Card via ConfirmModal
    await user.click(screen.getByRole('button', { name: /Prepaid Card/i }));
    const slider = screen.getByLabelText('Daily card limit in paise');
    fireEvent.change(slider, { target: { value: '1200000' } });
    const limitSpy = vi
      .spyOn(cardService, 'updateLimit')
      .mockResolvedValueOnce({ ...PREPAID_CARD, dailyLimitPaise: 1_200_000 });
    await user.click(screen.getByRole('button', { name: 'Save Limit' }));
    await waitFor(() => expect(limitSpy).toHaveBeenCalledWith(PREPAID_CARD.id, 1_200_000));

    await user.click(screen.getByRole('button', { name: 'Deactive' }));
    expect(await screen.findByText('Deactivate Card?')).toBeInTheDocument();
    const deactSpy = vi
      .spyOn(cardService, 'deactivateCard')
      .mockResolvedValueOnce({ ...PREPAID_CARD, status: 'deactivated' });
    await user.click(screen.getByRole('button', { name: 'Deactivate Card' }));
    await waitFor(() => expect(deactSpy).toHaveBeenCalledTimes(1));

    // Reset Card PIN modal: Current PIN error banner + OTP daily limit fallback to Recovery Questions
    await user.click(screen.getByRole('button', { name: /Credit Card/i }));
    await user.click(screen.getByRole('button', { name: 'Reset Card PIN' }));
    expect(await screen.findByText(/Reset PIN \(9000 •••• •••• 5511\)/i)).toBeInTheDocument();

    vi.spyOn(cardService, 'resetPin').mockRejectedValueOnce(
      new ApiRequestError({ code: 'INVALID_PIN', message: 'Current card PIN is incorrect.' }, 400)
    );
    const curBoxes = screen.getAllByLabelText(/Current Card PIN digit/i);
    for (let i = 0; i < 4; i += 1) {
      await user.type(curBoxes[i], '0');
    }
    const newBoxes = await screen.findAllByLabelText(/New 4-Digit PIN digit/i);
    const confBoxes = screen.getAllByLabelText(/Confirm New PIN digit/i);
    for (let i = 0; i < 4; i += 1) {
      await user.type(newBoxes[i], '8');
      await user.type(confBoxes[i], '8');
    }
    await user.click(screen.getByRole('button', { name: 'Save New PIN' }));
    expect(await screen.findByText('Current card PIN is incorrect.')).toBeInTheDocument();

    // Switching to Email OTP and hitting daily limit auto-switches to Recovery Questions
    await user.click(screen.getByRole('button', { name: 'Email OTP' }));
    vi.spyOn(emailService, 'sendOtp').mockRejectedValueOnce(
      new ApiRequestError({ code: 'OTP_DAILY_LIMIT_REACHED', message: 'Daily limit reached.' }, 429)
    );
    await user.click(screen.getByRole('button', { name: 'Send OTP' }));
    expect(
      await screen.findByText('Daily OTP limit reached. Please complete all 3 Recovery Questions.')
    ).toBeInTheDocument();
  }, 45000);

  it('MB-09 & MB-10 ProfilePage handles deactivated-account OTP/recovery reactivation and support validation/error states', async () => {
    const user = userEvent.setup();
    const deactivatedAccount: BankAccount = {
      ...ACTIVE_ACCOUNT,
      status: 'deactivated',
      deactivatedAt: '2026-12-24T05:00:00.000Z',
    };
    vi.spyOn(dashboardService, 'getSummary').mockResolvedValue({
      ...DASHBOARD,
      account: deactivatedAccount,
    });
    vi.spyOn(customerService, 'getReactivationOptions').mockResolvedValue({
      otpDailyLimitReached: false,
      fallbackAvailable: false,
    });

    const secView = renderAt('/profile?tab=security');
    expect(
      await screen.findByText('Deactivated', {}, { timeout: 8000 })
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Recovery Questions \(Unlocks on Daily Limit\)/i })).toBeDisabled();

    // Invalid OTP length shows client error banner
    await user.click(screen.getByRole('button', { name: /Confirm & Reactivate Account/i }));
    expect(
      await screen.findByText('Enter the 6-digit email OTP sent to your registered email address.')
    ).toBeInTheDocument();

    // Daily OTP limit reached unlocks Recovery Questions mode cleanly
    vi.spyOn(emailService, 'sendOtp').mockRejectedValueOnce(
      new ApiRequestError({ code: 'OTP_DAILY_LIMIT_REACHED', message: 'Limit reached.' }, 429)
    );
    await user.click(screen.getByRole('button', { name: 'Send Reactivation OTP' }));
    expect(await screen.findByLabelText(/Q1\./i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Q2\./i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Q3\./i)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Recovery Questions' })
    ).toBeEnabled();
    expect(
      await screen.findByText('Daily OTP limit reached. Use your 3 Recovery Questions below.')
    ).toBeInTheDocument();

    // Incomplete answers show validation banner; complete answers call changeAccountStatus
    await user.click(screen.getByRole('button', { name: /Confirm & Reactivate Account/i }));
    expect(
      await screen.findByText('All three recovery question answers are required.')
    ).toBeInTheDocument();

    const reactSpy = vi.spyOn(customerService, 'changeAccountStatus').mockResolvedValueOnce({
      data: { status: 'active', accountNumber: ACTIVE_ACCOUNT.accountNumber, deactivatedAt: null },
      message: 'Account reactivated successfully.',
    });
    await user.type(screen.getByLabelText(/Q1\./i), 'St Xavier High');
    await user.type(screen.getByLabelText(/Q2\./i), 'Spider-Man');
    await user.type(screen.getByLabelText(/Q3\./i), 'Vikram');
    await user.click(screen.getByRole('button', { name: /Confirm & Reactivate Account/i }));
    await waitFor(() =>
      expect(reactSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          action: 'reactivate',
          verificationMode: 'recovery_questions',
        })
      )
    );
    secView.unmount();

    // Support tab validation + already-closed error banner + open vs closed states
    vi.spyOn(customerService, 'listSupportRequests').mockResolvedValueOnce([
      {
        id: 1,
        requestUid: 'SUP-OPEN0001',
        customerId: 10,
        category: 'account',
        subject: 'Open ticket',
        description: 'Open ticket description text.',
        status: 'open',
        resolutionNote: null,
        createdAt: '2026-12-24T06:00:00.000Z',
        updatedAt: '2026-12-24T06:00:00.000Z',
      },
      {
        id: 2,
        requestUid: 'SUP-CLOSED02',
        customerId: 10,
        category: 'card',
        subject: 'Closed ticket',
        description: 'Already resolved and closed.',
        status: 'closed',
        resolutionNote: 'Done',
        createdAt: '2026-12-24T05:00:00.000Z',
        updatedAt: '2026-12-24T05:30:00.000Z',
      },
    ]);
    renderAt('/profile?tab=support');
    expect(await screen.findByText(/SUP-OPEN0001/i)).toBeInTheDocument();
    expect(screen.getByText(/SUP-CLOSED02/i)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Mark Closed' })).toHaveLength(1);

    // Short subject/description blocked without API call
    const createSupSpy = vi.spyOn(customerService, 'createSupportRequest');
    await user.type(screen.getByPlaceholderText(/Briefly describe your request/i), 'Hi');
    await user.click(screen.getByRole('button', { name: 'Submit Support Request' }));
    expect(
      await screen.findByText('Enter a clear subject (3+ chars) and description (10+ chars).')
    ).toBeInTheDocument();
    expect(createSupSpy).not.toHaveBeenCalled();

    // Server error on close displays Profile Notice alert banner
    vi.spyOn(customerService, 'closeSupportRequest').mockRejectedValueOnce(
      new ApiRequestError(
        {
          code: 'SUPPORT_REQUEST_ALREADY_CLOSED',
          message: 'Support request is already closed and cannot be reopened or modified.',
        },
        400
      )
    );
    await user.click(screen.getByRole('button', { name: 'Mark Closed' }));
    expect(
      await screen.findByText('Support request is already closed and cannot be reopened or modified.')
    ).toBeInTheDocument();
  }, 20000);

  it('MB-11 ForgotPasswordPage unlocks 3 Recovery Questions when daily OTP limit is reached and enforces password & answer rules', async () => {
    const user = userEvent.setup();
    vi.spyOn(authService, 'getSession').mockRejectedValue(new Error('Unauthenticated'));

    renderAt('/forgot-password');
    const sendOtpBtn = await screen.findByRole(
      'button',
      { name: 'Send OTP' },
      { timeout: 8000 }
    );
    await user.click(sendOtpBtn);
    expect(await screen.findByText(/Enter a valid email address/i)).toBeInTheDocument();

    vi.spyOn(authService, 'getForgotPasswordOptions').mockResolvedValue({
      otpDailyLimitReached: true,
      fallbackAvailable: true,
      questions: [
        { questionNumber: 1, questionText: 'What is your school name?' },
        { questionNumber: 2, questionText: 'What is your favourite hero or heroine name?' },
        { questionNumber: 3, questionText: 'Who is your best friend?' },
      ],
    });

    await user.type(screen.getByLabelText(/Registered Email/i), 'quota.user@example.com');
    await user.click(screen.getByRole('button', { name: 'Send OTP' }));

    expect(
      await screen.findByText(/Daily OTP limit reached for this email/i)
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(/OTP digit/i)).not.toBeInTheDocument();
    expect(screen.getByText('Enrolled Fallback Unlocked')).toBeInTheDocument();

    // Weak <12 char password rejected without calling resetPassword
    const resetSpy = vi.spyOn(authService, 'resetPassword');
    await user.type(screen.getByLabelText(/Create Password/i), 'Weak!12');
    await user.type(screen.getByLabelText(/Confirm Password/i), 'Weak!12');
    await user.click(screen.getByRole('button', { name: 'DONE' }));
    expect(await screen.findByText(/at least 12 characters/i)).toBeInTheDocument();
    expect(resetSpy).not.toHaveBeenCalled();

    // Strong password with missing recovery answers rejected client-side
    await user.clear(screen.getByLabelText(/Create Password/i));
    await user.clear(screen.getByLabelText(/Confirm Password/i));
    await user.type(screen.getByLabelText(/Create Password/i), 'StrongFallback!2026');
    await user.type(screen.getByLabelText(/Confirm Password/i), 'StrongFallback!2026');
    await user.click(screen.getByRole('button', { name: 'DONE' }));
    expect(
      await screen.findByText('All three recovery question answers are required.')
    ).toBeInTheDocument();
    expect(resetSpy).not.toHaveBeenCalled();

    // Backend wrong-answers error displays Recovery Error banner
    resetSpy.mockRejectedValueOnce(
      new ApiRequestError(
        {
          code: 'RECOVERY_ANSWERS_INVALID',
          message: 'Verification failed: recovery details could not be verified.',
        },
        400
      )
    );
    await user.type(screen.getByLabelText(/Answer for recovery question 1/i), 'Wrong');
    await user.type(screen.getByLabelText(/Answer for recovery question 2/i), 'Spider-Man');
    await user.type(screen.getByLabelText(/Answer for recovery question 3/i), 'Vikram');
    await user.click(screen.getByRole('button', { name: 'DONE' }));
    expect(
      await screen.findByText('Verification failed: recovery details could not be verified.')
    ).toBeInTheDocument();

    // Valid answers submit recovery_questions reset cleanly
    resetSpy.mockResolvedValueOnce({
      data: { message: 'Password updated successfully.' },
      message: 'Password updated successfully.',
    });
    await user.clear(screen.getByLabelText(/Answer for recovery question 1/i));
    await user.type(screen.getByLabelText(/Answer for recovery question 1/i), 'St Xavier High');
    await user.click(screen.getByRole('button', { name: 'DONE' }));

    await waitFor(() =>
      expect(resetSpy).toHaveBeenLastCalledWith({
        email: 'quota.user@example.com',
        verificationMode: 'recovery_questions',
        resetToken: undefined,
        recoveryAnswers: [
          { questionNumber: 1, answer: 'St Xavier High' },
          { questionNumber: 2, answer: 'Spider-Man' },
          { questionNumber: 3, answer: 'Vikram' },
        ],
        newPassword: 'StrongFallback!2026',
        confirmPassword: 'StrongFallback!2026',
      })
    );
    expect(await screen.findByRole('button', { name: 'Sign In' })).toBeInTheDocument();
  }, 20000);

  it('MB-12 DashboardPage and CardsManagementPage display consistent Blocked (PIN) counts and CardRecoveryModal refreshes Dashboard after reactivation', async () => {
    const user = userEvent.setup();
    const blockedDebitCard: BankCard = {
      ...CREDIT_CARD,
      id: 210,
      cardUid: 'MCARD-DEBIT-210',
      cardCategory: 'debit',
      cardLast4: '9901',
      maskedNumber: '9000 •••• •••• 9901',
      status: 'blocked_pin',
      consecutivePinFailures: 3,
      blockedAt: '2026-12-25T10:00:00.000Z',
    };

    const blockedDashboard: DashboardSummary = {
      ...DASHBOARD,
      cardCounts: {
        activeCards: 0,
        deactivatedCards: 1,
        blockedPinCards: 1,
        totalCards: 1,
      },
      kpis: { ...DASHBOARD.kpis, totalCardCount: 1 },
      primaryCardPreview: {
        cardUid: blockedDebitCard.cardUid,
        cardCategory: 'debit',
        maskedNumber: blockedDebitCard.maskedNumber,
        expiryMonth: 12,
        expiryYear: 2031,
        status: 'blocked_pin',
      },
      deactivatedCardPreview: {
        cardUid: blockedDebitCard.cardUid,
        cardCategory: 'debit',
        maskedNumber: blockedDebitCard.maskedNumber,
        expiryMonth: 12,
        expiryYear: 2031,
        status: 'blocked_pin',
      },
    };

    const summarySpy = vi
      .spyOn(dashboardService, 'getSummary')
      .mockResolvedValue(blockedDashboard);
    vi.spyOn(cardService, 'listCards').mockResolvedValue({
      activeCards: [],
      deactivatedCards: [blockedDebitCard],
      counts: { activated: 0, deactivated: 0, blockedPin: 1, total: 1 },
    });

    const dashView = renderAt('/dashboard');
    expect(
      await screen.findByText('ATM Card Activation: 0', {}, { timeout: 8000 })
    ).toBeInTheDocument();
    expect(screen.getByText('ATM Card Deactivation / Blocked: 1')).toBeInTheDocument();
    expect(screen.getByText('1 Blocked (PIN)')).toBeInTheDocument();

    const deactiveButtons = screen.getAllByRole('button', { name: 'Deactive' });
    await user.click(deactiveButtons[deactiveButtons.length - 1]);
    expect(await screen.findByText('Blocked (PIN)')).toBeInTheDocument();
    dashView.unmount();

    renderAt('/cards?status=deactivated');
    expect(
      await screen.findByText('Deactivated Cards: 1', {}, { timeout: 8000 })
    ).toBeInTheDocument();
    expect(screen.getByText('Blocked (PIN): 1')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Card Recovery/i }));
    expect(
      await screen.findByText(/Reactivate Card \(9000 •••• •••• 9901\)/i)
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Recovery Questions' }));
    const q1Input = await screen.findByLabelText(/Q1\. What is your school name\?/i);
    const q2Input = screen.getByLabelText(/Q2\. What is your favourite hero or heroine name\?/i);
    const q3Input = screen.getByLabelText(/Q3\. Who is your best friend\?/i);

    const verifyRecSpy = vi
      .spyOn(cardService, 'verifyRecoveryIdentity')
      .mockResolvedValueOnce({
        recoveryToken: 'rec-tok-210',
        cardId: blockedDebitCard.id,
        verificationMode: 'recovery_questions',
        purpose: 'reactivate',
        expiresInSeconds: 900,
        verified: true,
        message: 'Recovery Questions Verified Successfully.',
      });

    await user.type(q1Input, 'St Xavier High');
    await user.type(q2Input, 'Spider-Man');
    await user.type(q3Input, 'Vikram');
    await user.click(screen.getByRole('button', { name: 'Verify Answers' }));

    await waitFor(() => expect(verifyRecSpy).toHaveBeenCalledTimes(1));
    expect(
      await screen.findByText('Recovery Questions Verified Successfully.')
    ).toBeInTheDocument();

    const reactCardSpy = vi.spyOn(cardService, 'reactivateCard').mockResolvedValueOnce({
      card: { ...blockedDebitCard, status: 'active', consecutivePinFailures: 0 },
      message: 'Your card has been successfully reactivated and your new PIN has been set.',
    });
    vi.spyOn(cardService, 'listCards').mockResolvedValueOnce({
      activeCards: [{ ...blockedDebitCard, status: 'active', consecutivePinFailures: 0 }],
      deactivatedCards: [],
      counts: { activated: 1, deactivated: 0, blockedPin: 0, total: 1 },
    });
    summarySpy.mockResolvedValueOnce({
      ...DASHBOARD,
      cardCounts: { activeCards: 1, deactivatedCards: 0, blockedPinCards: 0, totalCards: 1 },
    });

    const newPinBoxes = await screen.findAllByLabelText(/New 4-Digit PIN digit/i);
    const confPinBoxes = screen.getAllByLabelText(/Confirm New PIN digit/i);
    for (let i = 0; i < 4; i += 1) {
      await user.type(newPinBoxes[i], '6');
      await user.type(confPinBoxes[i], '6');
    }

    const summaryCallsBefore = summarySpy.mock.calls.length;
    await user.click(screen.getByRole('button', { name: /Reactivate Card & Set New PIN/i }));

    await waitFor(() =>
      expect(reactCardSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          cardId: blockedDebitCard.id,
          verificationMode: 'recovery_questions',
          recoveryToken: 'rec-tok-210',
          newPin: '6666',
        })
      )
    );
    await waitFor(() => expect(summarySpy.mock.calls.length).toBeGreaterThan(summaryCallsBefore));
  }, 30000);

  it('MB-13 ProfilePage allows Recovery Questions re-enrollment with current password and Email OTP', async () => {
    const user = userEvent.setup();
    renderAt('/profile?tab=security');
    expect(
      await screen.findByText('Credentials & Privacy', {}, { timeout: 8000 })
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole('button', { name: /Update \/ Re-enroll Recovery Questions/i })
    );
    expect(
      await screen.findByText('Re-enroll Your 3 Security Recovery Questions')
    ).toBeInTheDocument();

    // Missing password shows client validation error without calling API
    const updateSpy = vi.spyOn(customerService, 'updateRecoveryQuestions');
    await user.click(screen.getByRole('button', { name: 'Save New Recovery Questions' }));
    expect(await screen.findByText('Current account password is required.')).toBeInTheDocument();
    expect(updateSpy).not.toHaveBeenCalled();

    // Send verification OTP
    const sendOtpSpy = vi.spyOn(emailService, 'sendOtp').mockResolvedValueOnce({
      status: 'smtp_accepted',
      message: 'OTP Sent Successfully via Brevo SMTP (check inbox/spam).',
      expiresInSeconds: 300,
      resendCooldownSeconds: 60,
    });
    await user.click(screen.getByRole('button', { name: 'Send Verification OTP' }));
    await waitFor(() =>
      expect(sendOtpSpy).toHaveBeenCalledWith({
        email: PROFILE.email,
        purpose: 'account_reactivation',
      })
    );

    await user.type(screen.getByLabelText(/Current Account Password/i), 'StrongPass!2026');
    const otpBoxes = screen.getAllByLabelText(/Recovery update OTP digit/i);
    for (let i = 0; i < 6; i += 1) {
      await user.type(otpBoxes[i], String(i + 1));
    }
    await user.type(
      screen.getByLabelText(/New Answer — Q1\. What is your school name\?/i),
      'National Public School'
    );
    await user.type(
      screen.getByLabelText(/New Answer — Q2\. What is your favourite hero or heroine name\?/i),
      'Captain Marvel'
    );
    await user.type(
      screen.getByLabelText(/New Answer — Q3\. Who is your best friend\?/i),
      'Rohan'
    );

    updateSpy.mockResolvedValueOnce({
      data: {
        configured: true,
        questions: [
          { questionNumber: 1, questionText: 'What is your school name?' },
          { questionNumber: 2, questionText: 'What is your favourite hero or heroine name?' },
          { questionNumber: 3, questionText: 'Who is your best friend?' },
        ],
      },
      message: 'Recovery questions updated successfully.',
    });

    await user.click(screen.getByRole('button', { name: 'Save New Recovery Questions' }));
    await waitFor(() =>
      expect(updateSpy).toHaveBeenCalledWith({
        currentPassword: 'StrongPass!2026',
        otp: '123456',
        recoveryAnswers: [
          { questionNumber: 1, answer: 'National Public School' },
          { questionNumber: 2, answer: 'Captain Marvel' },
          { questionNumber: 3, answer: 'Rohan' },
        ],
      })
    );
    expect(await screen.findByText('Recovery questions updated successfully.')).toBeInTheDocument();
  }, 30000);

  it('CardRecoveryModal displays Email OTP switch and Profile Security re-enrollment link when recovery answers fail', async () => {
    const user = userEvent.setup();
    const blockedDebitCard: BankCard = {
      id: 77,
      cardUid: 'CARD-BLOCKED-77',
      customerId: 1,
      accountId: 1,
      cardCategory: 'debit',
      displayName: 'Aarav Sharma',
      cardLast4: '7777',
      maskedNumber: '9000 •••• •••• 7777',
      cardNetworkLabel: 'Mockstra Sim',
      expiryMonth: 12,
      expiryYear: 2031,
      dailyLimitPaise: 5_000_000,
      status: 'blocked_pin',
      consecutivePinFailures: 3,
      blockedAt: '2026-12-01T10:00:00Z',
      reactivatedAt: null,
      createdAt: '2026-12-01T10:00:00Z',
    };

    vi.spyOn(cardService, 'listCards').mockResolvedValue({
      activeCards: [],
      deactivatedCards: [blockedDebitCard],
      counts: { activated: 0, deactivated: 0, blockedPin: 1, total: 1 },
    });

    renderAt('/cards?status=deactivated');
    await user.click(await screen.findByRole('button', { name: /Card Recovery/i }));
    await user.click(await screen.findByRole('button', { name: 'Recovery Questions' }));

    const q1Input = await screen.findByLabelText(/Q1\. What is your school name\?/i);
    const q2Input = screen.getByLabelText(/Q2\. What is your favourite hero or heroine name\?/i);
    const q3Input = screen.getByLabelText(/Q3\. Who is your best friend\?/i);

    vi.spyOn(cardService, 'verifyRecoveryIdentity').mockRejectedValueOnce(
      new ApiRequestError(
        {
          code: 'RECOVERY_ANSWERS_INVALID',
          message: 'Verification failed: recovery details could not be verified.',
        },
        400
      )
    );

    await user.type(q1Input, 'Wrong School');
    await user.type(q2Input, 'Wrong Hero');
    await user.type(q3Input, 'Wrong Friend');
    await user.click(screen.getByRole('button', { name: 'Verify Answers' }));

    expect(
      await screen.findByText('Verification failed: recovery details could not be verified.')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Use Email OTP' })).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'Re-enroll in Profile Security' })
    ).toHaveAttribute('href', '/profile?tab=security');
  }, 20000);
});
