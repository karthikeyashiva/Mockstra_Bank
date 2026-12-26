import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowDownToLine,
  ArrowLeftRight,
  ArrowUpFromLine,
  CreditCard,
  ShieldAlert,
  Wallet,
  WalletCards,
} from 'lucide-react';
import {
  AlertBanner,
  Button,
  CardPreview,
  ConfirmModal,
  CustomerAvatar,
  Skeleton,
  VerifiedEmailBadge,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useToast } from '@/context/ToastContext';
import { BankingLayout } from '@/layouts/BankingLayout';
import { ApiRequestError } from '@/services/apiClient';
import { resolveApiUrl } from '@/services/apiClient';
import { customerService } from '@/services/customerService';
import { formatInrFromPaise } from '@/utils/currency';
import { formatIsoDateDisplay } from '@/utils/dates';

/** Screen 9: Authenticated Customer Dashboard. */
export function DashboardPage() {
  const navigate = useNavigate();
  const { pushToast } = useToast();
  const { profile, account, dashboardSummary, isLoading, refreshAccountData } = useAuth();

  const [cardStatusFilter, setCardStatusFilter] = useState<'active' | 'deactivated'>('active');
  const [confirmDeactivateOpen, setConfirmDeactivateOpen] = useState(false);
  const [statusBusy, setStatusBusy] = useState(false);

  const summary = dashboardSummary;
  const activeAccount = summary?.account ?? account;
  const activeProfile = summary?.profile ?? profile;
  const isAccountActive = activeAccount?.status === 'active';
  const activeCardCount = summary?.cardCounts.activeCards ?? 0;
  const blockedPinCount = summary?.cardCounts.blockedPinCards ?? 0;
  const deactivatedCardCount = Math.max(
    summary?.cardCounts.deactivatedCards ?? 0,
    blockedPinCount
  );

  const primaryCard =
    cardStatusFilter === 'active'
      ? summary?.primaryCardPreview?.status === 'active'
        ? summary.primaryCardPreview
        : null
      : summary?.deactivatedCardPreview ??
        (summary?.primaryCardPreview && summary.primaryCardPreview.status !== 'active'
          ? summary.primaryCardPreview
          : null);

  const photoUrl = activeProfile?.profilePhotoUrl
    ? resolveApiUrl(activeProfile.profilePhotoUrl)
    : null;
  const signatureImgUrl = activeProfile?.signature?.imageUrl
    ? resolveApiUrl(activeProfile.signature.imageUrl)
    : null;

  const handleDeactivateAccount = async () => {
    setStatusBusy(true);
    try {
      const { message } = await customerService.changeAccountStatus({
        action: 'deactivate',
        reason: 'Customer requested account deactivation from dashboard.',
      });
      await refreshAccountData();
      pushToast('warning', message || 'Bank account deactivated.');
      setConfirmDeactivateOpen(false);
    } catch (err) {
      pushToast(
        'error',
        err instanceof ApiRequestError ? err.message : 'Failed to update account status.'
      );
    } finally {
      setStatusBusy(false);
    }
  };

  return (
    <BankingLayout>
      <div className="space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <h1 className="text-2xl font-extrabold tracking-tight text-mockstra-ink sm:text-3xl">
              Welcome to your Mockstra Bank Dashboard
            </h1>
            <p className="text-sm font-medium text-mockstra-muted">
              Dashboard Overview at a Glance
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="gradient"
              size="sm"
              leftIcon={<ArrowLeftRight size={14} />}
              onClick={() => navigate('/transfer')}
            >
              Money Transfer
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => navigate('/transactions')}
            >
              Transaction History
            </Button>
          </div>
        </header>

        {activeAccount && !isAccountActive && (
          <div className="space-y-2">
            <AlertBanner
              tone="warning"
              title="Bank Account Deactivated"
              message="Your bank account is currently Deactivated. Financial transactions and new card applications are blocked until reactivated."
            />
            <div>
              <Button
                variant="secondary"
                size="sm"
                leftIcon={<ShieldAlert size={14} />}
                onClick={() => navigate('/profile?tab=security')}
              >
                Reactivate Account
              </Button>
            </div>
          </div>
        )}

        {isLoading && !activeProfile ? (
          <div className="grid gap-6 lg:grid-cols-12">
            <Skeleton className="h-72 w-full rounded-2xl lg:col-span-7" />
            <Skeleton className="h-72 w-full rounded-2xl lg:col-span-5" />
          </div>
        ) : (
          <>
            {/* Top 2-Card Grid matching Reference #9 */}
            <div className="grid gap-6 lg:grid-cols-12">
              {/* Left: Bank Account Card */}
              <section className="mockstra-surface-card p-6 lg:col-span-7">
                <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
                  <h2 className="text-lg font-extrabold text-mockstra-ink">Bank Account</h2>

                  {/* Active / Deactive Pill Toggle */}
                  <div
                    role="group"
                    aria-label="Account status switch"
                    className="inline-flex rounded-full border border-mockstra-border bg-mockstra-bg-alt p-1"
                  >
                    <button
                      type="button"
                      onClick={() => {
                        if (!isAccountActive) {
                          navigate('/profile?tab=security');
                        }
                      }}
                      className={`rounded-full px-3.5 py-1 text-xs font-bold transition ${
                        isAccountActive
                          ? 'bg-mockstra-gradient text-mockstra-ink shadow-soft'
                          : 'text-mockstra-muted hover:text-mockstra-ink'
                      }`}
                    >
                      Active
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        if (isAccountActive) {
                          setConfirmDeactivateOpen(true);
                        }
                      }}
                      className={`rounded-full px-3.5 py-1 text-xs font-bold transition ${
                        !isAccountActive
                          ? 'bg-mockstra-danger/15 text-mockstra-danger'
                          : 'text-mockstra-muted hover:text-mockstra-ink'
                      }`}
                    >
                      Deactive
                    </button>
                  </div>
                </div>

                <div className="grid gap-5 sm:grid-cols-[132px_1fr]">
                  {/* Customer Profile Portrait */}
                  <div className="flex flex-col items-center justify-start gap-2">
                    <CustomerAvatar
                      photoUrl={photoUrl}
                      gender={activeProfile?.gender}
                      name={activeProfile?.fullName || 'Customer'}
                      sizeClass="h-28 w-28"
                    />
                    <span className="text-xs font-semibold text-mockstra-muted">
                      {photoUrl ? 'Profile Picture' : 'Default Avatar'}
                    </span>
                  </div>

                  {/* Account Identity Fields */}
                  <div className="grid min-w-0 gap-x-4 gap-y-3 sm:grid-cols-2">
                    <div className="min-w-0">
                      <p className="text-[11px] font-semibold text-mockstra-muted">Full Name</p>
                      <div className="mt-1 truncate rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-1.5 text-xs font-bold text-mockstra-ink">
                        {activeProfile?.fullName || '—'}
                      </div>
                    </div>

                    <div className="grid min-w-0 grid-cols-2 gap-2">
                      <div className="min-w-0">
                        <p className="text-[11px] font-semibold text-mockstra-muted">Age</p>
                        <div className="mt-1 rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-1.5 text-xs font-bold text-mockstra-ink">
                          {activeProfile?.age ?? '—'}
                        </div>
                      </div>
                      <div className="min-w-0">
                        <p className="text-[11px] font-semibold text-mockstra-muted">District</p>
                        <div className="mt-1 truncate rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-1.5 text-xs font-bold text-mockstra-ink">
                          {activeProfile?.currentAddress?.district || '—'}
                        </div>
                      </div>
                    </div>

                    <div className="min-w-0">
                      <p className="text-[11px] font-semibold text-mockstra-muted">
                        Account Number
                      </p>
                      <div className="mt-1 truncate rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-1.5 font-mono text-xs font-bold text-mockstra-ink">
                        {activeAccount?.accountNumber || '—'}
                      </div>
                    </div>

                    <div className="min-w-0">
                      <p className="text-[11px] font-semibold text-mockstra-muted">
                        Date of Birth
                      </p>
                      <div className="mt-1 rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-1.5 text-xs font-bold text-mockstra-ink">
                        {activeProfile?.dateOfBirth
                          ? formatIsoDateDisplay(activeProfile.dateOfBirth)
                          : '—'}
                      </div>
                    </div>

                    <div className="min-w-0">
                      <p className="text-[11px] font-semibold text-mockstra-muted">
                        IFSC Code <span className="text-[10px]">(Mockstra Simulation)</span>
                      </p>
                      <div className="mt-1 truncate rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-1.5 font-mono text-xs font-bold text-mockstra-ink">
                        {activeAccount?.mockIfscCode || '—'}
                      </div>
                    </div>

                    <div className="min-w-0">
                      <p className="text-[11px] font-semibold text-mockstra-muted">City</p>
                      <div className="mt-1 truncate rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-1.5 text-xs font-bold text-mockstra-ink">
                        {activeProfile?.currentAddress?.city || '—'}
                      </div>
                    </div>

                    <div className="min-w-0">
                      <p className="text-[11px] font-semibold text-mockstra-muted">Email</p>
                      <div className="mt-1 flex min-w-0 flex-wrap items-center gap-1.5">
                        <span className="max-w-full truncate rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-1.5 text-xs font-semibold text-mockstra-ink">
                          {activeProfile?.email || '—'}
                        </span>
                        <VerifiedEmailBadge verified={Boolean(activeProfile?.emailVerified)} />
                      </div>
                    </div>

                    <div className="min-w-0">
                      <p className="text-[11px] font-semibold text-mockstra-muted">Signature</p>
                      <div className="mt-1 flex min-h-[34px] items-center rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-1">
                        {signatureImgUrl ? (
                          <img
                            src={signatureImgUrl}
                            alt="Customer signature"
                            className="max-h-7 w-auto object-contain"
                          />
                        ) : (
                          <span className="font-signature text-lg font-bold text-mockstra-ink">
                            {activeProfile?.signature?.typedText || activeProfile?.fullName || '—'}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              </section>

              {/* Right: ATM Cards Card */}
              <section className="mockstra-surface-card flex flex-col justify-between p-6 lg:col-span-5">
                <div>
                  <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-lg font-extrabold text-mockstra-ink">ATM Cards</h2>
                    <div className="inline-flex rounded-full border border-mockstra-border bg-mockstra-bg-alt p-1">
                      <button
                        type="button"
                        onClick={() => setCardStatusFilter('active')}
                        className={`rounded-full px-3 py-1 text-xs font-bold transition ${
                          cardStatusFilter === 'active'
                            ? 'bg-mockstra-gradient text-mockstra-ink shadow-soft'
                            : 'text-mockstra-muted hover:text-mockstra-ink'
                        }`}
                      >
                        Active
                      </button>
                      <button
                        type="button"
                        onClick={() => setCardStatusFilter('deactivated')}
                        className={`rounded-full px-3 py-1 text-xs font-bold transition ${
                          cardStatusFilter === 'deactivated'
                            ? 'bg-mockstra-gradient text-mockstra-ink shadow-soft'
                            : 'text-mockstra-muted hover:text-mockstra-ink'
                        }`}
                      >
                        Deactive
                      </button>
                    </div>
                  </div>

                  <div className="space-y-2.5">
                    <button
                      type="button"
                      onClick={() => navigate('/cards?status=active')}
                      className="flex w-full items-center justify-between rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-4 py-2.5 text-left text-sm font-bold text-mockstra-ink transition hover:border-mockstra-purple/50"
                    >
                      <span>ATM Card Activation: {activeCardCount}</span>
                      <CreditCard size={17} className="text-mockstra-muted" />
                    </button>

                    <button
                      type="button"
                      onClick={() => navigate('/cards?status=deactivated')}
                      className="flex w-full items-center justify-between rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-4 py-2.5 text-left text-sm font-bold text-mockstra-ink transition hover:border-mockstra-purple/50"
                    >
                      <span className="flex flex-wrap items-center gap-2">
                        <span>ATM Card Deactivation / Blocked: {deactivatedCardCount}</span>
                        {blockedPinCount > 0 && (
                          <span className="rounded-full bg-mockstra-danger/15 px-2 py-0.5 text-[11px] font-bold text-mockstra-danger">
                            {blockedPinCount} Blocked (PIN)
                          </span>
                        )}
                      </span>
                      <CreditCard size={17} className="text-mockstra-muted" />
                    </button>
                  </div>
                </div>

                <div className="mt-5 flex flex-col items-center">
                  {primaryCard ? (
                    <div className="w-full max-w-[280px] space-y-2">
                      <CardPreview
                        compact
                        cardCategory={primaryCard.cardCategory}
                        cardholderName={activeProfile?.fullName || 'CARDHOLDER NAME'}
                        maskedNumber={primaryCard.maskedNumber}
                        expiryMonth={primaryCard.expiryMonth}
                        expiryYear={primaryCard.expiryYear}
                        status={primaryCard.status}
                      />
                      <div className="flex items-center justify-center">
                        <span
                          className={`rounded-full px-3 py-0.5 text-[11px] font-bold ${
                            primaryCard.status === 'active'
                              ? 'bg-mockstra-success/10 text-mockstra-success'
                              : 'bg-mockstra-danger/15 text-mockstra-danger'
                          }`}
                        >
                          {primaryCard.status === 'active'
                            ? 'Active'
                            : primaryCard.status === 'blocked_pin'
                              ? 'Blocked (PIN)'
                              : 'Deactivated'}
                        </span>
                      </div>
                    </div>
                  ) : (
                    <div className="w-full max-w-[280px] space-y-2 text-center">
                      <CardPreview
                        compact
                        cardCategory="debit"
                        cardholderName={activeProfile?.fullName || 'CARDHOLDER NAME'}
                        maskedNumber="•••• •••• •••• 0000"
                        status={cardStatusFilter}
                      />
                      <p className="text-[11px] font-medium text-mockstra-muted">
                        {cardStatusFilter === 'active'
                          ? blockedPinCount > 0
                            ? `No active cards. ${blockedPinCount} card(s) Blocked (PIN) — select Deactive or open Cards Management to reactivate.`
                            : 'No active cards yet. Apply in Cards Management.'
                          : `Deactivated / Blocked cards: ${deactivatedCardCount}`}
                      </p>
                    </div>
                  )}
                </div>
              </section>
            </div>

            {/* Primary 5 Financial KPI Cards */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
              <KpiMetricCard
                icon={<Wallet size={18} />}
                label="Balance"
                value={formatInrFromPaise(summary?.kpis.balancePaise ?? 0)}
              />
              <KpiMetricCard
                icon={<ArrowUpFromLine size={18} />}
                label="Withdraw Amount"
                value={formatInrFromPaise(summary?.kpis.totalWithdrawalPaise ?? 0)}
              />
              <KpiMetricCard
                icon={<WalletCards size={18} />}
                label="Cards"
                value={String(summary?.kpis.totalCardCount ?? 0)}
              />
              <KpiMetricCard
                icon={<ArrowLeftRight size={18} />}
                label="Money Transaction"
                value={String(summary?.kpis.moneyTransactionCount ?? 0)}
              />
              <KpiMetricCard
                icon={<ArrowDownToLine size={18} />}
                label="Deposit"
                value={formatInrFromPaise(summary?.kpis.totalDepositPaise ?? 0)}
              />
            </div>

            {/* Detailed Ledger Breakdown KPIs */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <KpiBreakdownCard
                label="Total ATM Withdrawals"
                value={formatInrFromPaise(summary?.kpis.totalAtmWithdrawalPaise ?? 0)}
              />
              <KpiBreakdownCard
                label="Total ATM Deposits"
                value={formatInrFromPaise(summary?.kpis.totalAtmDepositPaise ?? 0)}
              />
              <KpiBreakdownCard
                label="Total Money Sent"
                value={formatInrFromPaise(summary?.kpis.totalMoneySentPaise ?? 0)}
              />
              <KpiBreakdownCard
                label="Total Money Received"
                value={formatInrFromPaise(summary?.kpis.totalMoneyReceivedPaise ?? 0)}
              />
            </div>
          </>
        )}

        <ConfirmModal
          open={confirmDeactivateOpen}
          title="Deactivate Bank Account?"
          description="While deactivated, you cannot perform deposits, withdrawals, ATM transactions, money transfers, or apply for new cards. Your existing cards and balance remain preserved and can be reactivated anytime using OTP or your 3 recovery questions."
          confirmLabel="Deactivate Account"
          destructive
          loading={statusBusy}
          onConfirm={handleDeactivateAccount}
          onClose={() => setConfirmDeactivateOpen(false)}
        />
      </div>
    </BankingLayout>
  );
}

function KpiMetricCard({
  icon,
  label,
  value,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
}) {
  return (
    <div className="mockstra-surface-card flex flex-col justify-between p-5">
      <div className="flex items-center gap-3">
        <span className="inline-flex h-9 w-9 items-center justify-center rounded-xl bg-mockstra-gradient text-mockstra-ink shadow-soft">
          {icon}
        </span>
        <span className="text-sm font-bold text-mockstra-ink">{label}</span>
      </div>
      <p className="mt-4 text-2xl font-extrabold tracking-tight text-mockstra-ink">{value}</p>
    </div>
  );
}

function KpiBreakdownCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="mockstra-surface-card px-5 py-4">
      <p className="text-xs font-semibold uppercase tracking-wide text-mockstra-muted">{label}</p>
      <p className="mt-1.5 text-lg font-extrabold text-mockstra-ink">{value}</p>
    </div>
  );
}
