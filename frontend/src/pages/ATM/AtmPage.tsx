import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowDownToLine,
  ArrowUpFromLine,
  CheckCircle2,
  CreditCard,
  Eye,
  Printer,
  ShieldCheck,
  Wand2,
} from 'lucide-react';
import {
  AlertBanner,
  Button,
  DenominationTable,
  Input,
  ModuleIconBadge,
  PinBoxes,
  ReceiptModal,
  Select,
  WatermarkCard,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useNotifications } from '@/context/NotificationContext';
import { useToast } from '@/context/ToastContext';
import { useIdempotencyKey } from '@/hooks/useIdempotencyKey';
import { BankingLayout } from '@/layouts/BankingLayout';
import { ApiRequestError } from '@/services/apiClient';
import { atmService, type AtmEligibleCard } from '@/services/atmService';
import { transactionService } from '@/services/transactionService';
import type { DenominationCounts, LedgerTransaction } from '@/types';
import {
  calculateDenominationTotalPaise,
  createEmptyDenominationCounts,
  formatInrFromPaise,
} from '@/utils/currency';
import { formatTimestampDisplay } from '@/utils/dates';

type AtmTxKind = 'deposit' | 'withdrawal' | 'balance_enquiry';

/** Screen 12: ATM Interface with Card PIN session auth, shared denominations, & receipt generation. */
export function AtmPage() {
  const navigate = useNavigate();
  const { profile, account, refreshAccountData } = useAuth();
  const { refreshNotifications } = useNotifications();
  const { pushToast } = useToast();
  const { idempotencyKey, rotateKey } = useIdempotencyKey();

  const [cards, setCards] = useState<AtmEligibleCard[]>([]);
  const [activeCount, setActiveCount] = useState(0);
  const [deactivatedCount, setDeactivatedCount] = useState(0);
  const [loadingCards, setLoadingCards] = useState(true);

  const [selectedCardId, setSelectedCardId] = useState<string>('');
  const [pin, setPin] = useState('');
  const [verifyingPin, setVerifyingPin] = useState(false);
  const [verifiedSession, setVerifiedSession] = useState<{
    cardId: number;
    token: string;
    maskedCardNumber: string;
  } | null>(null);

  const [txType, setTxType] = useState<AtmTxKind>('deposit');
  const [counts, setCounts] = useState<DenominationCounts>(createEmptyDenominationCounts);
  const [executing, setExecuting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [committedTx, setCommittedTx] = useState<LedgerTransaction | null>(null);
  const [balanceResult, setBalanceResult] = useState<{
    balanceFormatted: string;
    accountNumber: string;
    maskedCardNumber: string;
    miniStatement: LedgerTransaction[];
  } | null>(null);
  const [receiptOpen, setReceiptOpen] = useState(false);

  const loadCards = useCallback(async () => {
    setLoadingCards(true);
    try {
      const data = await atmService.getEligibleCards();
      setCards(data.eligibleCards);
      setActiveCount(data.activeCardsCount);
      setDeactivatedCount(data.deactivatedCardsCount);
      setSelectedCardId((prev) => {
        if (prev && data.eligibleCards.some((c) => String(c.id) === prev)) {
          return prev;
        }
        return data.eligibleCards[0] ? String(data.eligibleCards[0].id) : '';
      });
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Unable to load ATM cards.');
    } finally {
      setLoadingCards(false);
    }
  }, []);

  useEffect(() => {
    void loadCards();
  }, [loadCards]);

  const totalPaise = calculateDenominationTotalPaise(counts, true);
  const isAccountDeactivated = account?.status === 'deactivated';
  const currentCardIdNum = Number(selectedCardId || 0);
  const isCurrentCardVerified = Boolean(
    verifiedSession && currentCardIdNum > 0 && verifiedSession.cardId === currentCardIdNum
  );

  const handleCardSelectChange = (newCardId: string) => {
    setSelectedCardId(newCardId);
    setPin('');
    setVerifiedSession(null);
    setCommittedTx(null);
    setBalanceResult(null);
    setErrorMsg(null);
  };

  const handleVerifyPin = async () => {
    setErrorMsg(null);
    if (!currentCardIdNum) {
      setErrorMsg('Please select an active card first.');
      return;
    }
    if (!/^\d{4}$/.test(pin)) {
      setErrorMsg('Enter your 4-digit ATM Card PIN.');
      return;
    }

    setVerifyingPin(true);
    try {
      const res = await atmService.verifyPin({ cardId: currentCardIdNum, pin });
      const selectedCard = cards.find((c) => c.id === currentCardIdNum);
      if (!res.atmSessionToken) {
        setErrorMsg('Card PIN was rejected by ATM verification service.');
        return;
      }
      setVerifiedSession({
        cardId: res.cardId,
        token: res.atmSessionToken,
        maskedCardNumber: selectedCard?.maskedNumber || '••••',
      });
      setPin(''); // Never retain entered PIN after session verification.
      pushToast('success', res.message || 'Card PIN verified. Choose your ATM transaction.');
    } catch (err) {
      setVerifiedSession(null);
      if (err instanceof ApiRequestError) {
        if (err.code === 'CARD_PIN_BLOCKED' || err.code === 'CARD_BLOCKED_PIN') {
          setPin('');
          setErrorMsg(
            err.code === 'CARD_BLOCKED_PIN'
              ? err.message
              : 'PIN is incorrect. This card is now blocked after 3 failed attempts.'
          );
          void Promise.all([loadCards(), refreshAccountData(), refreshNotifications()]);
        } else if (err.code === 'INVALID_ATM_PIN') {
          setPin('');
          setErrorMsg(err.message || 'PIN is incorrect. Please try again.');
        } else {
          setErrorMsg(err.message);
        }
      } else {
        setErrorMsg('PIN verification failed.');
      }
    } finally {
      setVerifyingPin(false);
    }
  };

  const handleCancelAtmSession = () => {
    setPin('');
    setVerifiedSession(null);
    setCounts(createEmptyDenominationCounts());
    setCommittedTx(null);
    setBalanceResult(null);
    setErrorMsg(null);
  };

  const handleCompleteTransaction = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);

    if (!isCurrentCardVerified || !verifiedSession) {
      setErrorMsg('Enter your 4-digit Card PIN and click Continue before executing a transaction.');
      return;
    }

    if (txType !== 'balance_enquiry' && totalPaise <= 0) {
      setErrorMsg('Enter currency note counts for your ATM transaction.');
      return;
    }

    setExecuting(true);
    try {
      const res = await atmService.executeTransaction(
        {
          cardId: verifiedSession.cardId,
          atmSessionToken: verifiedSession.token,
          transactionType: txType,
          denominations: txType === 'balance_enquiry' ? undefined : counts,
          amountPaise: txType === 'balance_enquiry' ? undefined : totalPaise,
        },
        idempotencyKey
      );
      rotateKey();

      if (txType === 'balance_enquiry') {
        const [bal, mini] = await Promise.all([
          atmService.getBalance(verifiedSession.cardId, verifiedSession.token),
          atmService.getMiniStatement(verifiedSession.cardId, verifiedSession.token, 5),
        ]);
        setBalanceResult({
          balanceFormatted: bal.balanceFormatted,
          accountNumber: bal.accountNumber,
          maskedCardNumber: bal.maskedCardNumber,
          miniStatement: mini,
        });
        setCommittedTx(null);
        pushToast('info', `Available Balance: ${bal.balanceFormatted}`);
      } else {
        setCommittedTx(res.transaction ?? null);
        setBalanceResult(null);
        setCounts(createEmptyDenominationCounts());
        await Promise.all([refreshAccountData(), refreshNotifications()]);
        pushToast('success', res.message || 'ATM transaction processed.');
      }
    } catch (err) {
      setCommittedTx(null);
      if (
        err instanceof ApiRequestError &&
        ['ATM_SESSION_EXPIRED', 'ATM_SESSION_INVALID'].includes(err.code)
      ) {
        setVerifiedSession(null);
      }
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'ATM transaction failed.');
    } finally {
      setExecuting(false);
    }
  };

  return (
    <BankingLayout>
      <form onSubmit={handleCompleteTransaction} noValidate className="space-y-5">
        <div className="flex justify-center">
          <ModuleIconBadge module="atm" label="ATM" />
        </div>

        {isAccountDeactivated && (
          <AlertBanner
            tone="warning"
            title="Account Deactivated"
            message="ATM services are paused while your bank account is deactivated."
          />
        )}

        {errorMsg && <AlertBanner tone="error" title="ATM Error" message={errorMsg} />}

        <WatermarkCard className="p-5 sm:p-7">
          {/* Card Header matching Reference #12 */}
          <div className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-mockstra-border/70 pb-4">
            <h2 className="text-xl font-extrabold text-mockstra-ink">ATM Interface</h2>

            <div className="flex flex-wrap items-center gap-2.5">
              <div className="inline-flex items-center gap-2 rounded-full border border-mockstra-border bg-mockstra-bg-alt px-3.5 py-1.5 text-xs font-bold text-mockstra-ink">
                <CreditCard size={14} />
                <span>Cards</span>
                <span className="rounded-full bg-white px-2 py-0.5 text-mockstra-success">
                  Active {activeCount}
                </span>
                <span className="rounded-full bg-white px-2 py-0.5 text-mockstra-muted">
                  Deactive {deactivatedCount}
                </span>
              </div>

              <span className="inline-flex items-center gap-1.5 rounded-full bg-mockstra-gradient px-3.5 py-1.5 text-xs font-bold text-mockstra-ink shadow-soft">
                <Wand2 size={13} />
                Auto
              </span>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-12">
            {/* Left Column: Card Verification & Authentication */}
            <section className="space-y-4 lg:col-span-5">
              <h3 className="text-base font-extrabold text-mockstra-ink">
                Card Verification &amp; Authentication
              </h3>

              {!loadingCards && cards.length === 0 ? (
                <div className="space-y-2.5">
                  <AlertBanner
                    tone="info"
                    title="No Active Cards Available"
                    message="Apply for a Debit Card or reactivate an existing card to use ATM services."
                  />
                  <Button variant="gradient" size="sm" onClick={() => navigate('/cards')}>
                    Go to Cards
                  </Button>
                </div>
              ) : (
                <Select
                  label="Card Select"
                  value={selectedCardId}
                  disabled={loadingCards}
                  placeholder={loadingCards ? 'Loading cards...' : 'Select Card (Debit / Credit / Savings)'}
                  options={cards.map((card) => ({
                    value: String(card.id),
                    label: `${card.cardCategory.toUpperCase()} Card • ${card.maskedNumber} (${formatInrFromPaise(card.dailyLimitPaise)}/day)`,
                  }))}
                  onChange={(e) => handleCardSelectChange(e.target.value)}
                />
              )}

              <div>
                <p className="mb-2 text-xs font-bold uppercase tracking-wide text-mockstra-muted">
                  Cardholder Details
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Input label="Name" value={profile?.fullName ?? ''} readOnly />
                  <Input label="Email" value={profile?.email ?? ''} readOnly />
                </div>
              </div>

              <div className="space-y-3 rounded-2xl border border-mockstra-border/80 bg-mockstra-bg-alt/40 p-4">
                <PinBoxes
                  length={4}
                  masked
                  label="Enter PIN"
                  value={pin}
                  onChange={setPin}
                  disabled={cards.length === 0 || isAccountDeactivated}
                  ariaPrefix="ATM PIN digit"
                />

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setPin('')}
                    disabled={!pin}
                  >
                    Clear
                  </Button>
                  <Button variant="outlined" size="sm" onClick={handleCancelAtmSession}>
                    Cancel
                  </Button>
                  <Button
                    variant="gradient"
                    size="sm"
                    loading={verifyingPin}
                    disabled={cards.length === 0 || pin.length !== 4 || isAccountDeactivated}
                    onClick={handleVerifyPin}
                  >
                    Continue
                  </Button>
                </div>

                {isCurrentCardVerified && verifiedSession && (
                  <p className="inline-flex items-center gap-1.5 text-xs font-bold text-mockstra-success">
                    <ShieldCheck size={14} />
                    PIN Verified for {verifiedSession.maskedCardNumber}
                  </p>
                )}
              </div>
            </section>

            {/* Right Column: Transaction & Amount */}
            <section className="space-y-4 lg:col-span-7">
              <h3 className="text-base font-extrabold text-mockstra-ink">
                Transaction &amp; Amount
              </h3>

              <div>
                <p className="mb-2 text-xs font-semibold text-mockstra-ink">Select Transaction</p>
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                  <AtmTxSelectorButton
                    active={txType === 'deposit'}
                    icon={<ArrowDownToLine size={15} />}
                    label="Deposit"
                    onClick={() => {
                      setTxType('deposit');
                      setBalanceResult(null);
                    }}
                  />
                  <AtmTxSelectorButton
                    active={txType === 'withdrawal'}
                    icon={<ArrowUpFromLine size={15} />}
                    label="Withdraw"
                    onClick={() => {
                      setTxType('withdrawal');
                      setBalanceResult(null);
                    }}
                  />
                  <AtmTxSelectorButton
                    active={txType === 'balance_enquiry'}
                    icon={<Eye size={15} />}
                    label="Balance Enquiry"
                    onClick={() => {
                      setTxType('balance_enquiry');
                      setCommittedTx(null);
                    }}
                  />
                </div>
              </div>

              {/* Enter Amount Box */}
              <div className="overflow-hidden rounded-2xl border border-mockstra-border bg-white/90">
                <div className="flex items-center justify-between px-4 py-3.5">
                  <span className="text-sm font-extrabold text-mockstra-ink">
                    {txType === 'balance_enquiry' ? 'Balance Enquiry Mode' : 'Enter Amount'}
                  </span>
                  <span className="font-mono text-xl font-extrabold text-mockstra-ink">
                    {txType === 'balance_enquiry'
                      ? balanceResult?.balanceFormatted ?? 'Verified on Submit'
                      : formatInrFromPaise(totalPaise)}
                  </span>
                </div>
                <div className="flex items-center justify-between border-t border-mockstra-border/70 bg-mockstra-bg-alt/70 px-4 py-2 text-xs font-semibold">
                  <span
                    className={
                      isCurrentCardVerified ? 'text-mockstra-success' : 'text-mockstra-muted'
                    }
                  >
                    {isCurrentCardVerified
                      ? 'Account Verified • ATM Session Active'
                      : 'Enter Card PIN and click Continue to verify ATM session'}
                  </span>
                </div>
              </div>

              {txType !== 'balance_enquiry' ? (
                <>
                  <DenominationTable
                    counts={counts}
                    onChange={(next) => {
                      setCommittedTx(null);
                      setCounts(next);
                    }}
                    includeOneRupee
                    showTotalRow
                    showAmountInWords
                  />

                  <Input
                    label="Amount Display"
                    readOnly
                    placeholder="Display Amount (calculated from currency notes)"
                    value={totalPaise > 0 ? formatInrFromPaise(totalPaise) : ''}
                  />
                </>
              ) : (
                balanceResult && (
                  <div className="space-y-3 rounded-2xl border border-mockstra-border bg-white p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="text-xs font-semibold text-mockstra-muted">
                          Available Balance ({balanceResult.accountNumber})
                        </p>
                        <p className="text-2xl font-extrabold text-mockstra-ink">
                          {balanceResult.balanceFormatted}
                        </p>
                      </div>
                      <span className="rounded-full bg-mockstra-success/10 px-3 py-1 text-xs font-bold text-mockstra-success">
                        Card {balanceResult.maskedCardNumber}
                      </span>
                    </div>

                    <div>
                      <p className="mb-1.5 text-xs font-bold text-mockstra-ink">
                        Recent Mini-Statement
                      </p>
                      {balanceResult.miniStatement.length === 0 ? (
                        <p className="text-xs text-mockstra-muted">No recent transactions.</p>
                      ) : (
                        <ul className="divide-y divide-mockstra-border/60 text-xs">
                          {balanceResult.miniStatement.map((item) => (
                            <li
                              key={item.transactionUid}
                              className="flex items-center justify-between py-1.5"
                            >
                              <span className="font-medium text-mockstra-ink">
                                {item.description} • {formatTimestampDisplay(item.createdAt)}
                              </span>
                              <span className="font-mono font-bold text-mockstra-ink">
                                {formatInrFromPaise(item.amountPaise)}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>
                )
              )}

              {committedTx && (
                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-mockstra-success/30 bg-mockstra-success/10 px-3.5 py-1.5 text-xs font-bold text-mockstra-success">
                    <CheckCircle2 size={14} />
                    {txType === 'deposit' ? 'Successfully Deposited' : 'Successfully Withdrawn'}
                  </span>
                  <Button
                    variant="secondary"
                    size="sm"
                    leftIcon={<Printer size={14} />}
                    onClick={() => setReceiptOpen(true)}
                  >
                    View / Download Receipt
                  </Button>
                </div>
              )}
            </section>
          </div>
        </WatermarkCard>

        <div className="flex flex-col items-center gap-3">
          <Button
            type="submit"
            variant="gradient"
            size="lg"
            loading={executing}
            disabled={!isCurrentCardVerified || isAccountDeactivated}
          >
            Complete Transaction
          </Button>

          {committedTx && (
            <span className="inline-flex items-center gap-2 rounded-full border border-mockstra-border bg-white px-4 py-1.5 text-xs font-bold text-mockstra-success shadow-soft">
              <CheckCircle2 size={14} />
              Successfully Processed • Receipt Ready
            </span>
          )}
        </div>
      </form>

      <ReceiptModal
        open={receiptOpen}
        onClose={() => setReceiptOpen(false)}
        transaction={committedTx}
        accountNumberMasked={account?.accountNumber}
        onDownloadPdf={
          committedTx
            ? () =>
                void transactionService
                  .downloadReceiptPdf(committedTx.transactionUid)
                  .catch((err) =>
                    pushToast(
                      'error',
                      err instanceof ApiRequestError ? err.message : 'Could not download PDF receipt.'
                    )
                  )
            : undefined
        }
      />
    </BankingLayout>
  );
}

function AtmTxSelectorButton({
  active,
  icon,
  label,
  onClick,
}: {
  active: boolean;
  icon: React.ReactNode;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex items-center justify-center gap-2 rounded-xl border px-3 py-2.5 text-xs font-bold transition ${
        active
          ? 'border-transparent bg-mockstra-gradient text-mockstra-ink shadow-soft'
          : 'border-mockstra-border bg-white text-mockstra-ink hover:border-mockstra-purple/50'
      }`}
    >
      {icon}
      <span>{label}</span>
    </button>
  );
}
