import { configure, render, screen, waitFor, within } from '@testing-library/react';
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

import { Button, ReceiptModal } from '@/components';
import { AuthProvider } from '@/context/AuthContext';
import { CardApplicationProvider } from '@/context/CardApplicationContext';
import { NotificationProvider } from '@/context/NotificationContext';
import { RegistrationProvider } from '@/context/RegistrationContext';
import { ToastProvider } from '@/context/ToastContext';
import { BankingLayout, resolveActiveSidebarId } from '@/layouts/BankingLayout';
import { AppRoutes } from '@/routes/AppRouter';
import { adminService } from '@/services/adminService';
import { authService } from '@/services/authService';
import { dashboardService } from '@/services/dashboardService';
import { notificationService } from '@/services/notificationService';
import { transactionService } from '@/services/transactionService';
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
  csrfToken: 'csrf-dw-token',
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
  balancePaise: 500_000,
  status: 'active',
  deactivatedAt: null,
  deactivationReason: null,
  dailyWithdrawalLimitPaise: 10_000_000,
  dailyTransferLimitPaise: 25_000_000,
  createdAt: '2026-12-01T10:00:00.000Z',
  updatedAt: '2026-12-01T10:00:00.000Z',
};

const DASHBOARD: DashboardSummary = {
  profile: PROFILE,
  account: ACTIVE_ACCOUNT,
  cardCounts: { activeCards: 1, deactivatedCards: 0, blockedPinCards: 0, totalCards: 1 },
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

describe('Agent 4: Deposit, Withdraw, Transaction Description, Receipts & UI Audit', () => {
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
    vi.spyOn(adminService, 'getAccessStatus').mockResolvedValue({
      eligible: false,
      provisioned: false,
      setupRequired: false,
    });
  });

  it('Deposit initializes description blank, clears ONLY description input without deleting denominations, prevents duplicate submit, and submits empty description cleanly', async () => {
    const user = userEvent.setup();
    renderAt('/deposit');
    expect(await screen.findByText('Deposit Form')).toBeInTheDocument();
    expect(screen.getByText(/Available Balance: ₹5,000\.00/)).toBeInTheDocument();

    const descInput = screen.getByLabelText('Transaction Description') as HTMLInputElement;
    expect(descInput.value).toBe('');
    expect(descInput.placeholder).toBe('Optional description / remark');

    const noteInputs = screen.getAllByLabelText('Count for ₹500 notes');
    const editable500 = noteInputs.find((el) => !(el as HTMLInputElement).readOnly)!;
    await user.type(editable500, '2');
    expect(screen.getAllByText('One Thousand Rupees Only').length).toBeGreaterThan(0);

    // Type and clear description via clear button — denomination count & words must remain intact
    await user.type(descInput, 'Temporary remark');
    expect(descInput.value).toBe('Temporary remark');
    await user.click(screen.getByRole('button', { name: 'Clear transaction description' }));
    expect(descInput.value).toBe('');
    expect((editable500 as HTMLInputElement).value).toBe('2');
    expect(screen.getAllByText('One Thousand Rupees Only').length).toBeGreaterThan(0);

    // Pending promise verifies double-click cannot submit twice
    let resolveDeposit!: (tx: LedgerTransaction) => void;
    const depositSpy = vi.spyOn(transactionService, 'deposit').mockImplementation(
      () =>
        new Promise<LedgerTransaction>((resolve) => {
          resolveDeposit = resolve;
        })
    );

    const submitBtn = screen.getByRole('button', { name: 'Complete Deposit Transaction' });
    await user.click(submitBtn);
    await waitFor(() => expect(submitBtn).toBeDisabled());
    await user.click(submitBtn);
    expect(depositSpy).toHaveBeenCalledTimes(1);
    expect(depositSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        description: '',
      }),
      expect.any(String)
    );

    resolveDeposit({
      id: 101,
      transactionUid: 'MTX-DEP-BLANK-1',
      accountId: 10,
      customerId: 10,
      cardId: null,
      counterpartyAccountNumber: null,
      counterpartyIfsc: null,
      counterpartyName: null,
      transferPairId: null,
      reversalOfTransactionId: null,
      txType: 'deposit',
      direction: 'credit',
      amountPaise: 100_000,
      balanceBeforePaise: 500_000,
      balanceAfterPaise: 600_000,
      amountInWords: 'One Thousand Rupees Only',
      channel: 'branch_sim',
      entryMode: 'auto',
      valueDate: '2026-12-24',
      description: '',
      status: 'completed',
      denominations: [{ denominationPaise: 50_000, noteCount: 2, lineTotalPaise: 100_000 }],
      createdAt: '2026-12-24T10:00:00.000Z',
    });

    expect(await screen.findByText('Successfully Deposited')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /View \/ Download Receipt/i }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('MTX-DEP-BLANK-1')).toBeInTheDocument();
    expect(within(dialog).getByText('•••• •••• •••• 0010')).toBeInTheDocument();
    expect(within(dialog).queryByText(ACTIVE_ACCOUNT.accountNumber)).not.toBeInTheDocument();
    expect(within(dialog).queryByText('Description')).not.toBeInTheDocument();
  }, 20000);

  it('Withdrawal initializes description blank, sends custom trimmed description, blocks over-balance, and renders description on ReceiptModal', async () => {
    const user = userEvent.setup();
    renderAt('/withdraw');
    expect(await screen.findByText('Withdrawal Form')).toBeInTheDocument();

    const descInput = screen.getByLabelText('Transaction Description') as HTMLInputElement;
    expect(descInput.value).toBe('');

    const n2000 = screen
      .getAllByLabelText('Count for ₹2000 notes')
      .find((el) => !(el as HTMLInputElement).readOnly)!;
    const withdrawSpy = vi.spyOn(transactionService, 'withdraw').mockResolvedValueOnce({
      id: 102,
      transactionUid: 'MTX-WD-CUSTOM-1',
      accountId: 10,
      customerId: 10,
      cardId: null,
      counterpartyAccountNumber: null,
      counterpartyIfsc: null,
      counterpartyName: null,
      transferPairId: null,
      reversalOfTransactionId: null,
      txType: 'withdrawal',
      direction: 'debit',
      amountPaise: 200_000,
      balanceBeforePaise: 500_000,
      balanceAfterPaise: 300_000,
      amountInWords: 'Two Thousand Rupees Only',
      channel: 'branch_sim',
      entryMode: 'auto',
      valueDate: '2026-12-24',
      description: 'Petty Cash Expense',
      status: 'completed',
      denominations: [{ denominationPaise: 200_000, noteCount: 1, lineTotalPaise: 200_000 }],
      createdAt: '2026-12-24T11:00:00.000Z',
    });

    // Over-balance attempt fails cleanly
    await user.type(n2000, '3');
    await user.click(screen.getByRole('button', { name: 'Complete Withdrawal Transaction' }));
    expect(await screen.findByText(/Insufficient balance/i)).toBeInTheDocument();
    expect(withdrawSpy).not.toHaveBeenCalled();

    // Valid withdrawal with custom description (and clearing once does not break denomination)
    await user.clear(n2000);
    await user.type(n2000, '1');
    await user.type(descInput, 'Temp');
    await user.clear(descInput);
    expect((n2000 as HTMLInputElement).value).toBe('1');
    await user.type(descInput, '  Petty Cash Expense  ');

    await user.click(screen.getByRole('button', { name: 'Complete Withdrawal Transaction' }));
    await waitFor(() => expect(withdrawSpy).toHaveBeenCalledTimes(1));
    expect(withdrawSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        description: 'Petty Cash Expense',
      }),
      expect.any(String)
    );
    expect(await screen.findByText('Successfully Withdrawn')).toBeInTheDocument();
    expect(descInput.value).toBe('');

    await user.click(screen.getByRole('button', { name: /View \/ Download Receipt/i }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Petty Cash Expense')).toBeInTheDocument();
    expect(
      within(dialog).getByText('DEBIT CONFIRMED — Amount Debited from Account')
    ).toBeInTheDocument();
    expect(within(dialog).getByText('•••• •••• •••• 0010')).toBeInTheDocument();
  }, 20000);

  it('ReceiptModal renders complete Money Transfer receipt with masked sender/beneficiary accounts, debit/credit clarity, description, Print & Download', async () => {
    const user = userEvent.setup();
    const onDownloadPdf = vi.fn();
    const printSpy = vi.spyOn(window, 'print').mockImplementation(() => {});

    const { rerender } = render(
      <ReceiptModal
        open
        onClose={() => {}}
        accountHolderName="Ria Kapoor"
        accountNumberMasked="4829163750280010"
        onDownloadPdf={onDownloadPdf}
        transaction={{
          id: 201,
          transactionUid: 'MTX-TRF-SENT-1',
          accountId: 10,
          customerId: 10,
          cardId: null,
          counterpartyAccountNumber: '4829163750280099',
          counterpartyIfsc: 'MOCK0000099',
          counterpartyName: 'Arjun Mehta',
          transferPairId: 'MTP-1',
          reversalOfTransactionId: null,
          txType: 'transfer_sent',
          direction: 'debit',
          amountPaise: 250_000,
          balanceBeforePaise: 500_000,
          balanceAfterPaise: 250_000,
          amountInWords: 'Two Thousand Five Hundred Rupees Only',
          channel: 'online_transfer',
          entryMode: 'manual',
          valueDate: '2026-12-24',
          description: 'Monthly Rent Transfer',
          status: 'completed',
          denominations: [],
          createdAt: '2026-12-24T12:15:00.000Z',
        }}
      />
    );

    expect(screen.getByText('Mockstra Bank')).toBeInTheDocument();
    expect(screen.getByText('MTX-TRF-SENT-1')).toBeInTheDocument();
    expect(screen.getByText('Ria Kapoor')).toBeInTheDocument();
    expect(screen.getByText('•••• •••• •••• 0010')).toBeInTheDocument();
    expect(screen.getByText('Arjun Mehta')).toBeInTheDocument();
    expect(screen.getByText('•••• •••• •••• 0099')).toBeInTheDocument();
    expect(screen.queryByText('4829163750280010')).not.toBeInTheDocument();
    expect(screen.queryByText('4829163750280099')).not.toBeInTheDocument();
    expect(screen.getByText('DEBIT CONFIRMED — Amount Debited from Sender')).toBeInTheDocument();
    expect(screen.getByText('Two Thousand Five Hundred Rupees Only')).toBeInTheDocument();
    expect(screen.getByText('Monthly Rent Transfer')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Print/i }));
    await user.click(screen.getByRole('button', { name: /Download PDF/i }));
    expect(printSpy).toHaveBeenCalledTimes(1);
    expect(onDownloadPdf).toHaveBeenCalledTimes(1);

    // Received transfer flips Sender / Beneficiary roles cleanly
    rerender(
      <ReceiptModal
        open
        onClose={() => {}}
        accountHolderName="Arjun Mehta"
        accountNumberMasked="4829163750280099"
        transaction={{
          id: 202,
          transactionUid: 'MTX-TRF-RECV-2',
          accountId: 99,
          customerId: 99,
          cardId: null,
          counterpartyAccountNumber: '4829163750280010',
          counterpartyIfsc: 'MOCK0000010',
          counterpartyName: 'Ria Kapoor',
          transferPairId: 'MTP-1',
          reversalOfTransactionId: null,
          txType: 'transfer_received',
          direction: 'credit',
          amountPaise: 250_000,
          balanceBeforePaise: 100_000,
          balanceAfterPaise: 350_000,
          amountInWords: 'Two Thousand Five Hundred Rupees Only',
          channel: 'online_transfer',
          entryMode: 'manual',
          valueDate: '2026-12-24',
          description: '',
          status: 'completed',
          denominations: [],
          createdAt: '2026-12-24T12:15:00.000Z',
        }}
      />
    );
    expect(screen.getByText('CREDIT CONFIRMED — Amount Credited to Beneficiary')).toBeInTheDocument();
    expect(screen.queryByText('Description')).not.toBeInTheDocument();
    printSpy.mockRestore();
  });

  it('TransactionHistoryPage renders blank descriptions as em-dash, custom descriptions, and masked counterparty accounts', async () => {
    vi.spyOn(transactionService, 'listTransactions').mockResolvedValueOnce({
      items: [
        {
          id: 1,
          transactionUid: 'MTX-HIST-BLANK',
          accountId: 10,
          customerId: 10,
          cardId: null,
          counterpartyAccountNumber: null,
          counterpartyIfsc: null,
          counterpartyName: null,
          transferPairId: null,
          reversalOfTransactionId: null,
          txType: 'deposit',
          direction: 'credit',
          amountPaise: 100_000,
          balanceBeforePaise: 0,
          balanceAfterPaise: 100_000,
          amountInWords: 'One Thousand Rupees Only',
          channel: 'branch_sim',
          entryMode: 'auto',
          valueDate: '2026-12-24',
          description: '',
          status: 'completed',
          denominations: [],
          createdAt: '2026-12-24T09:00:00.000Z',
        },
        {
          id: 2,
          transactionUid: 'MTX-HIST-TRF',
          accountId: 10,
          customerId: 10,
          cardId: null,
          counterpartyAccountNumber: '4829163750280099',
          counterpartyIfsc: 'MOCK0000099',
          counterpartyName: 'Arjun Mehta',
          transferPairId: 'MTP-9',
          reversalOfTransactionId: null,
          txType: 'transfer_sent',
          direction: 'debit',
          amountPaise: 50_000,
          balanceBeforePaise: 100_000,
          balanceAfterPaise: 50_000,
          amountInWords: 'Five Hundred Rupees Only',
          channel: 'online_transfer',
          entryMode: 'manual',
          valueDate: '2026-12-24',
          description: 'Invoice Settlement',
          status: 'completed',
          denominations: [],
          createdAt: '2026-12-24T09:30:00.000Z',
        },
      ],
      page: 1,
      pageSize: 15,
      total: 2,
      totalPages: 1,
    });

    renderAt('/transactions');
    expect(await screen.findByText('MTX-HIST-BLANK')).toBeInTheDocument();
    const blankRow = screen.getByText('MTX-HIST-BLANK').closest('tr')!;
    expect(within(blankRow).getByText('—')).toBeInTheDocument();
    expect(screen.getByText('Invoice Settlement')).toBeInTheDocument();
    expect(screen.getByText(/Counterparty: Arjun Mehta \(•••• •••• •••• 0099\)/)).toBeInTheDocument();
    expect(screen.queryByText(/4829163750280099/)).not.toBeInTheDocument();
  });

  it('Button wraps long labels cleanly without whitespace-nowrap or height clipping', () => {
    render(
      <Button variant="gradient" size="md">
        Approve Provisioning &amp; Continue to Admin Dashboard
      </Button>
    );
    const longBtn = screen.getByRole('button', {
      name: /Approve Provisioning & Continue to Admin Dashboard/i,
    });
    expect(longBtn.className).toContain('whitespace-normal');
    expect(longBtn.className).toContain('max-w-full');
    expect(longBtn.className).toContain('min-h-11');
    expect(longBtn.className).toContain('h-auto');
    expect(longBtn.className).not.toContain('whitespace-nowrap');
  });

  it('BankingLayout maps /transfer, /analytics, /transactions active states and toggles responsive mobile drawer', async () => {
    const user = userEvent.setup();
    expect(resolveActiveSidebarId('/transfer')).toBe('transfer');
    expect(resolveActiveSidebarId('/analytics')).toBe('analytics');
    expect(resolveActiveSidebarId('/transactions', ['dashboard', 'analytics'])).toBe('analytics');
    expect(resolveActiveSidebarId('/transactions', ['dashboard', 'transactions'])).toBe(
      'transactions'
    );

    render(
      <MemoryRouter
        initialEntries={['/analytics']}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <ToastProvider>
          <AuthProvider>
            <NotificationProvider>
              <BankingLayout>
                <div>Analytics Content</div>
              </BankingLayout>
            </NotificationProvider>
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText('Analytics Content')).toBeInTheDocument();
    const analyticsBtns = screen.getAllByRole('button', { name: 'Transaction Analytics' });
    expect(analyticsBtns[0]).toHaveAttribute('aria-current', 'page');

    // Mobile drawer opens and closes cleanly
    await user.click(screen.getByRole('button', { name: 'Open navigation menu' }));
    expect(screen.getByRole('dialog', { name: 'Mobile navigation' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Close navigation drawer' }));
    expect(screen.queryByRole('dialog', { name: 'Mobile navigation' })).not.toBeInTheDocument();
  });
});
