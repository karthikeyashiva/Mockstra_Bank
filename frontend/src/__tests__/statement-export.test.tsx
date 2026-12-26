import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '@/context/AuthContext';
import { NotificationProvider } from '@/context/NotificationContext';
import { ToastProvider } from '@/context/ToastContext';
import { TransactionHistoryPage } from '@/pages/History/TransactionHistoryPage';
import { ApiRequestError } from '@/services/apiClient';
import { authService } from '@/services/authService';
import { dashboardService } from '@/services/dashboardService';
import { notificationService } from '@/services/notificationService';
import { transactionService } from '@/services/transactionService';
import type { AuthenticatedSession, DashboardSummary, LedgerTransaction } from '@/types';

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

const SAMPLE_DASHBOARD: DashboardSummary = {
  profile: {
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
    signature: null,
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
  unreadNotifications: 0,
  primaryCardPreview: null,
};

const SAMPLE_TX: LedgerTransaction = {
  id: 1,
  transactionUid: 'TXN-20261224-0001',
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
  balanceBeforePaise: 300_000,
  balanceAfterPaise: 500_000,
  amountInWords: 'Two Thousand Rupees Only',
  channel: 'branch_sim',
  entryMode: 'auto',
  valueDate: '2026-12-24',
  description: 'Salary Deposit',
  status: 'completed',
  denominations: [],
  createdAt: '2026-12-24T06:00:00.000Z',
};

function renderHistoryPage() {
  return render(
    <MemoryRouter
      initialEntries={['/transactions']}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <ToastProvider>
        <AuthProvider>
          <NotificationProvider>
            <TransactionHistoryPage />
          </NotificationProvider>
        </AuthProvider>
      </ToastProvider>
    </MemoryRouter>
  );
}

describe('Customer Date-Range Statement Export (MB-25)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    vi.spyOn(dashboardService, 'getSummary').mockResolvedValue(SAMPLE_DASHBOARD);
    vi.spyOn(notificationService, 'list').mockResolvedValue({ items: [], unreadCount: 0 });
    vi.spyOn(transactionService, 'listTransactions').mockResolvedValue({
      items: [SAMPLE_TX],
      page: 1,
      pageSize: 15,
      total: 1,
      totalPages: 1,
    });
  });

  it('triggers PDF and CSV statement downloads honoring dateFrom, dateTo, and txType filters', async () => {
    const user = userEvent.setup();
    const downloadSpy = vi
      .spyOn(transactionService, 'downloadStatement')
      .mockResolvedValue(undefined);

    renderHistoryPage();
    expect(await screen.findByText('TXN-20261224-0001')).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('Type'), 'deposit');
    await user.type(screen.getByLabelText('From'), '2026-12-01');
    await user.type(screen.getByLabelText('To'), '2026-12-24');

    await user.click(screen.getByRole('button', { name: /Download Statement PDF/i }));
    await waitFor(() => expect(downloadSpy).toHaveBeenCalledTimes(1));
    expect(downloadSpy).toHaveBeenLastCalledWith('pdf', {
      txType: 'deposit',
      dateFrom: '2026-12-01',
      dateTo: '2026-12-24',
    });
    expect(await screen.findByText('Downloaded account statement PDF.')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Export Statement CSV/i }));
    await waitFor(() => expect(downloadSpy).toHaveBeenCalledTimes(2));
    expect(downloadSpy).toHaveBeenLastCalledWith('csv', {
      txType: 'deposit',
      dateFrom: '2026-12-01',
      dateTo: '2026-12-24',
    });
    expect(await screen.findByText('Exported account statement CSV.')).toBeInTheDocument();
  }, 15000);

  it('blocks reversed date range client-side and surfaces server download errors cleanly', async () => {
    const user = userEvent.setup();
    const downloadSpy = vi
      .spyOn(transactionService, 'downloadStatement')
      .mockRejectedValueOnce(
        new ApiRequestError(
          { code: 'INVALID_DATE_RANGE', message: 'Server rejected statement date range.' },
          400
        )
      );

    renderHistoryPage();
    expect(await screen.findByText('TXN-20261224-0001')).toBeInTheDocument();

    await user.type(screen.getByLabelText('From'), '2026-12-25');
    await user.type(screen.getByLabelText('To'), '2026-12-10');
    await user.click(screen.getByRole('button', { name: /Download Statement PDF/i }));

    expect(downloadSpy).not.toHaveBeenCalled();
    expect(
      (await screen.findAllByText('Start date (From) must not be after end date (To).')).length
    ).toBeGreaterThan(0);

    // Fix dates and verify API error is surfaced properly
    await user.clear(screen.getByLabelText('From'));
    await user.type(screen.getByLabelText('From'), '2026-12-01');
    await user.click(screen.getByRole('button', { name: /Export Statement CSV/i }));
    await waitFor(() => expect(downloadSpy).toHaveBeenCalledTimes(1));
    expect(
      (await screen.findAllByText('Server rejected statement date range.')).length
    ).toBeGreaterThan(0);
  }, 15000);

  it('builds the exact /api/transactions/statement download URL in transactionService.downloadStatement', async () => {
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:mock-statement-url');
    URL.revokeObjectURL = vi.fn();
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response('transaction_uid,amount_paise\nTXN-1,1000\n', {
        status: 200,
        headers: {
          'Content-Type': 'text/csv',
          'Content-Disposition': 'attachment; filename="Mockstra_Statement_0001.csv"',
        },
      })
    );

    try {
      await transactionService.downloadStatement('csv', {
        txType: 'transfer_sent',
        dateFrom: '2026-12-01',
        dateTo: '2026-12-24',
      });
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/transactions/statement?format=csv&txType=transfer_sent&dateFrom=2026-12-01&dateTo=2026-12-24',
        expect.objectContaining({ method: 'GET', credentials: 'include' })
      );
      expect(clickSpy).toHaveBeenCalledTimes(1);
    } finally {
      URL.createObjectURL = origCreateObjectURL;
      URL.revokeObjectURL = origRevokeObjectURL;
    }
  });
});
