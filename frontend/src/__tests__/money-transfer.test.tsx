import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

if (typeof globalThis.ResizeObserver === 'undefined') {
  globalThis.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

import { DEFAULT_SIDEBAR_ITEMS, Sidebar } from '@/components/navigation/Sidebar';
import { AuthProvider } from '@/context/AuthContext';
import { CardApplicationProvider } from '@/context/CardApplicationContext';
import { NotificationProvider } from '@/context/NotificationContext';
import { RegistrationProvider } from '@/context/RegistrationContext';
import { ToastProvider } from '@/context/ToastContext';
import { AppRoutes } from '@/routes/AppRouter';
import { adminService } from '@/services/adminService';
import { aiService } from '@/services/aiService';
import { authService } from '@/services/authService';
import { dashboardService } from '@/services/dashboardService';
import { notificationService } from '@/services/notificationService';
import { transferService } from '@/services/transferService';
import type {
  AuthenticatedSession,
  BankAccount,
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
  csrfToken: 'csrf-mt-token',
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
  balancePaise: 500_000, // ₹5,000.00
  status: 'active',
  deactivatedAt: null,
  deactivationReason: null,
  dailyWithdrawalLimitPaise: 10_000_000,
  dailyTransferLimitPaise: 25_000_000,
  createdAt: '2026-12-01T10:00:00.000Z',
  updatedAt: '2026-12-01T10:00:00.000Z',
};

const SUMMARY: DashboardSummary = {
  profile: PROFILE,
  account: ACTIVE_ACCOUNT,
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
    moneyTransactionCount: 1,
  },
  unreadNotifications: 0,
  primaryCardPreview: null,
};

function renderTransferRoute() {
  return render(
    <MemoryRouter
      initialEntries={['/transfer']}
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

describe('Money Transfer Sidebar Navigation & Complete Manual Transfer Workflow', () => {
  beforeEach(() => {
    vi.spyOn(authService, 'getSession').mockResolvedValue(SESSION);
    vi.spyOn(dashboardService, 'getSummary').mockResolvedValue(SUMMARY);
    vi.spyOn(notificationService, 'list').mockResolvedValue({ items: [], unreadCount: 0 });
    vi.spyOn(adminService, 'getAccessStatus').mockResolvedValue({
      eligible: false,
      provisioned: false,
      setupRequired: false,
    });
    vi.spyOn(aiService, 'listConversations').mockResolvedValue([]);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('Sidebar places Money Transfer with ArrowLeftRight icon directly below Transaction Analytics while keeping Admin & AI links intact', async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();

    const analyticsIdx = DEFAULT_SIDEBAR_ITEMS.findIndex((i) => i.id === 'analytics');
    const transferIdx = DEFAULT_SIDEBAR_ITEMS.findIndex((i) => i.id === 'transfer');
    expect(analyticsIdx).toBeGreaterThanOrEqual(0);
    expect(transferIdx).toBe(analyticsIdx + 1);
    expect(DEFAULT_SIDEBAR_ITEMS[transferIdx]).toEqual({
      id: 'transfer',
      label: 'Money Transfer',
      path: '/transfer',
      icon: 'transfer',
    });

    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Sidebar activeId="transfer" onNavigate={onNavigate} showAdminModules activeAdminModule="summary" />
      </MemoryRouter>
    );

    const nav = screen.getByRole('navigation', { name: 'Banking modules' });
    const navButtons = Array.from(nav.querySelectorAll('button')).map((b) => b.textContent?.trim());
    const uiAnalyticsIdx = navButtons.indexOf('Transaction Analytics');
    const uiTransferIdx = navButtons.indexOf('Money Transfer');
    expect(uiTransferIdx).toBe(uiAnalyticsIdx + 1);

    const transferBtn = screen.getByRole('button', { name: 'Money Transfer' });
    expect(transferBtn).toHaveAttribute('aria-current', 'page');
    expect(transferBtn.querySelector('svg')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'AI Assistant' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Summary' })).toBeInTheDocument();

    await user.click(transferBtn);
    expect(onNavigate).toHaveBeenCalledWith(
      '/transfer',
      expect.objectContaining({ id: 'transfer', path: '/transfer', icon: 'transfer' })
    );
  });

  it('renders manual INR amount flow without denomination table, enforces privacy-safe lookup, prevents duplicate submit, and opens receipt', async () => {
    const user = userEvent.setup();
    renderTransferRoute();

    expect(
      await screen.findByText('Money Transfer Form', {}, { timeout: 8000 })
    ).toBeInTheDocument();

    // Cash denomination table must NOT appear on digital Money Transfer page
    expect(screen.queryByText(/Denomination Table/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Count for ₹2000 notes/i)).not.toBeInTheDocument();

    // Sender account number is masked on transfer form
    expect(screen.getByDisplayValue('•••• •••• •••• 0010')).toBeInTheDocument();

    // Self-transfer validation
    const firstDigit = screen.getByLabelText('Account digit 1');
    fireEvent.paste(firstDigit, {
      clipboardData: { getData: () => ACTIVE_ACCOUNT.accountNumber },
    });
    const ifscInput = screen.getByPlaceholderText('MOCK0000001');
    await user.type(ifscInput, ACTIVE_ACCOUNT.mockIfscCode);
    await user.click(screen.getByRole('button', { name: /verify recipient/i }));
    expect(
      await screen.findByText(
        'Self-transfer is not allowed. Choose a different Mockstra recipient account.'
      )
    ).toBeInTheDocument();

    // Deactivated beneficiary disables submit
    vi.spyOn(transferService, 'verifyRecipient').mockResolvedValueOnce({
      maskedAccountNumber: '•••• •••• •••• 0099',
      accountLast4: '0099',
      mockIfscCode: 'MOCK0000099',
      recipientName: 'Frozen Beneficiary',
      recipientEmailMasked: 'fr***y@example.com',
      accountStatus: 'deactivated',
      verified: false,
    });
    fireEvent.paste(firstDigit, {
      clipboardData: { getData: () => '4829163750280099' },
    });
    await user.clear(ifscInput);
    await user.type(ifscInput, 'MOCK0000099');
    await user.click(screen.getByRole('button', { name: /verify recipient/i }));
    expect(
      await screen.findByText(/Recipient Account Deactivated \(Frozen Beneficiary\)/i)
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Complete Money Transfer' })).toBeDisabled();

    // Active beneficiary lookup returns privacy-safe card (no gender, no photo, no signature, masked acct)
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
    await user.clear(ifscInput);
    await user.type(ifscInput, 'MOCK0000022');
    await user.click(screen.getByRole('button', { name: /verify recipient/i }));

    const verifiedCard = await screen.findByRole('status', { name: 'Verified Beneficiary Details' });
    expect(verifiedCard).toHaveTextContent('Nikhil Rao');
    expect(verifiedCard).toHaveTextContent('•••• •••• •••• 0022');
    expect(verifiedCard).toHaveTextContent('ni***l@example.com');
    expect(verifiedCard).toHaveTextContent('Active');
    expect(verifiedCard).not.toHaveTextContent('4829163750280022');
    expect(verifiedCard).not.toHaveTextContent(/gender|male|female|signature/i);
    expect(verifiedCard.querySelector('img')).toBeNull();

    // Manual numeric transfer amount updates Amount in Words in real time
    const amountField = screen.getByLabelText('Transfer Amount (₹)');
    await user.type(amountField, '6000'); // Exceeds ₹5,000 balance
    expect(screen.getByTestId('transfer-amount-words')).toHaveTextContent(
      'Six Thousand Rupees Only'
    );
    await user.click(screen.getByRole('button', { name: 'Complete Money Transfer' }));
    expect(await screen.findByText(/Insufficient balance/i)).toBeInTheDocument();

    // Optional description can be typed and cleared cleanly via the Clear (X) button back to ""
    const descField = screen.getByLabelText('Transaction Description (Optional)');
    await user.type(descField, 'Temporary note');
    const clearDescBtn = await screen.findByRole('button', {
      name: 'Clear transaction description',
    });
    await user.click(clearDescBtn);
    expect(descField).toHaveValue('');

    await user.clear(amountField);
    await user.type(amountField, '2500.50');
    expect(screen.getByTestId('transfer-amount-words')).toHaveTextContent(
      'Two Thousand Five Hundred Rupees and Fifty Paise Only'
    );

    const transferTx: LedgerTransaction = {
      id: 120,
      transactionUid: 'MTX-MANUAL-0120',
      accountId: 10,
      customerId: 10,
      cardId: null,
      counterpartyAccountNumber: '•••• •••• •••• 0022',
      counterpartyIfsc: 'MOCK0000022',
      counterpartyName: 'Nikhil Rao',
      maskedSenderAccount: '•••• •••• •••• 0010',
      maskedBeneficiaryAccount: '•••• •••• •••• 0022',
      senderName: 'Ria Kapoor',
      beneficiaryName: 'Nikhil Rao',
      transferPairId: 'MTP-MANUAL-0120',
      reversalOfTransactionId: null,
      txType: 'transfer_sent',
      direction: 'debit',
      amountPaise: 250_050,
      balanceBeforePaise: 500_000,
      balanceAfterPaise: 249_950,
      amountInWords: 'Two Thousand Five Hundred Rupees and Fifty Paise Only',
      channel: 'online_transfer',
      entryMode: 'manual',
      valueDate: '2026-12-25',
      description: '',
      status: 'completed',
      denominations: [],
      createdAt: '2026-12-25T12:00:00.000Z',
    };

    let resolveTransfer!: (tx: LedgerTransaction) => void;
    const transferPromise = new Promise<LedgerTransaction>((resolve) => {
      resolveTransfer = resolve;
    });
    const transferSpy = vi
      .spyOn(transferService, 'transfer')
      .mockReturnValueOnce(transferPromise);
    const pdfSpy = vi
      .spyOn(transferService, 'downloadReceiptPdf')
      .mockResolvedValue(undefined);
    const printSpy = vi.spyOn(window, 'print').mockImplementation(() => {});

    const submitBtn = screen.getByRole('button', { name: 'Complete Money Transfer' });
    await user.click(submitBtn);
    // Double-click while in-flight must NOT fire a second API call
    await user.click(submitBtn);

    expect(transferSpy).toHaveBeenCalledTimes(1);
    expect(transferSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        recipientAccountNumber: '4829163750280022',
        recipientIfscCode: 'MOCK0000022',
        amountPaise: 250_050,
        description: '',
      }),
      expect.any(String)
    );

    resolveTransfer(transferTx);

    expect(await screen.findByText('Successfully Transferred')).toBeInTheDocument();
    expect(screen.getByText(/Transfer Receipt Preview/i)).toBeInTheDocument();
    expect(screen.getByText('MTX-MANUAL-0120')).toBeInTheDocument();
    expect(screen.getByText('MTP-MANUAL-0120')).toBeInTheDocument();

    // Download PDF & Print buttons work cleanly
    await user.click(screen.getByRole('button', { name: 'Download PDF' }));
    expect(pdfSpy).toHaveBeenCalledWith('MTX-MANUAL-0120');

    await user.click(screen.getByRole('button', { name: 'Print Receipt' }));
    expect(printSpy).toHaveBeenCalledTimes(1);

    // Open full ReceiptModal and confirm actual senderName appears cleanly
    await user.click(screen.getByRole('button', { name: /View \/ Download Receipt/i }));
    expect(await screen.findByText('Transaction Receipt')).toBeInTheDocument();
    expect(screen.getAllByText('Ria Kapoor').length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText('Verified Account Holder')).not.toBeInTheDocument();

    await waitFor(() => expect(amountField).toHaveValue(''));
  }, 30000);
});
