import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  CheckCircle2,
  ChevronRight,
  CreditCard,
  KeyRound,
  Plus,
  ShoppingBag,
  SlidersHorizontal,
  Wallet,
  WalletCards,
} from 'lucide-react';
import {
  AlertBanner,
  Button,
  CardPreview,
  ConfirmModal,
  ModuleIconBadge,
  Select,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useCardApplication } from '@/context/CardApplicationContext';
import { useNotifications } from '@/context/NotificationContext';
import { useToast } from '@/context/ToastContext';
import { BankingLayout } from '@/layouts/BankingLayout';
import { ApiRequestError } from '@/services/apiClient';
import { cardService } from '@/services/cardService';
import type { BankCard, CardCategory } from '@/types';
import { formatInrFromPaise } from '@/utils/currency';
import { CardRecoveryModal } from './CardRecoveryModal';

const CATEGORY_META: Array<{
  id: 'all' | CardCategory;
  label: string;
  applyLabel: string;
  icon: React.ReactNode;
}> = [
  {
    id: 'debit',
    label: 'Debit Card',
    applyLabel: '+ Apply Debit Card',
    icon: <CreditCard size={16} />,
  },
  {
    id: 'credit',
    label: 'Credit Card',
    applyLabel: '+ Apply Credit Card',
    icon: <WalletCards size={16} />,
  },
  {
    id: 'shopping',
    label: 'Shopping Card',
    applyLabel: '+ Apply Shopping Card',
    icon: <ShoppingBag size={16} />,
  },
  {
    id: 'prepaid',
    label: 'Prepaid Card',
    applyLabel: '+ Apply Prepaid Card',
    icon: <Wallet size={16} />,
  },
];

/** Screen 13: Cards Management with category filtering, limit management, deactivation, & recovery. */
export function CardsManagementPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { profile, account, refreshAccountData } = useAuth();
  const { initApplication } = useCardApplication();
  const { refreshNotifications } = useNotifications();
  const { pushToast } = useToast();

  const initialStatus = searchParams.get('status');
  const [statusFilter, setStatusFilter] = useState<'all' | 'active' | 'deactivated'>(
    initialStatus === 'active' || initialStatus === 'deactivated' ? initialStatus : 'all'
  );
  const [categoryFilter, setCategoryFilter] = useState<'all' | CardCategory>(
    initialStatus === 'active' || initialStatus === 'deactivated' ? 'all' : 'debit'
  );

  const [cards, setCards] = useState<BankCard[]>([]);
  const [activatedCount, setActivatedCount] = useState(0);
  const [deactivatedCount, setDeactivatedCount] = useState(0);
  const [blockedPinCount, setBlockedPinCount] = useState(0);
  const [loading, setLoading] = useState(true);

  const [selectedCardId, setSelectedCardId] = useState<number | null>(null);
  const [recoveryCardOverride, setRecoveryCardOverride] = useState<BankCard | null>(null);
  const [limitSliderPaise, setLimitSliderPaise] = useState<number>(5_000_000);
  const [savingLimit, setSavingLimit] = useState(false);

  const [deactivateTarget, setDeactivateTarget] = useState<BankCard | null>(null);
  const [deactivating, setDeactivating] = useState(false);
  const [recoveryState, setRecoveryState] = useState<{
    open: boolean;
    mode: 'reactivate' | 'reset_pin';
    cardId: number | null;
  }>({ open: false, mode: 'reactivate', cardId: null });
  const [recoveryNotice, setRecoveryNotice] = useState<string | null>(null);

  const loadCards = useCallback(async () => {
    setLoading(true);
    try {
      const res = await cardService.listCards(
        statusFilter === 'all' ? undefined : statusFilter
      );
      setCards([...res.activeCards, ...res.deactivatedCards]);
      setActivatedCount(res.counts.activated);
      setDeactivatedCount(res.counts.deactivated + (res.counts.blockedPin ?? 0));
      setBlockedPinCount(res.counts.blockedPin ?? 0);
    } catch (err) {
      pushToast(
        'error',
        err instanceof ApiRequestError ? err.message : 'Unable to fetch cards.'
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter, pushToast]);

  useEffect(() => {
    void loadCards();
  }, [loadCards]);

  const filteredCards = useMemo(() => {
    if (categoryFilter === 'all') return cards;
    return cards.filter((c) => c.cardCategory === categoryFilter);
  }, [cards, categoryFilter]);

  const selectedCard = useMemo(() => {
    if (filteredCards.length === 0) return null;
    return filteredCards.find((c) => c.id === selectedCardId) ?? filteredCards[0];
  }, [filteredCards, selectedCardId]);

  const recoveryCard = useMemo(() => {
    if (recoveryState.cardId !== null) {
      return (
        cards.find((c) => c.id === recoveryState.cardId) ??
        (recoveryCardOverride && recoveryCardOverride.id === recoveryState.cardId
          ? recoveryCardOverride
          : selectedCard)
      );
    }
    return selectedCard;
  }, [cards, recoveryState.cardId, recoveryCardOverride, selectedCard]);

  useEffect(() => {
    if (selectedCard) {
      setSelectedCardId(selectedCard.id);
      setLimitSliderPaise(selectedCard.dailyLimitPaise);
    } else {
      setLimitSliderPaise(5_000_000);
    }
  }, [selectedCard]);

  const isAccountDeactivated = account?.status === 'deactivated';
  const applyCategory: CardCategory = categoryFilter === 'all' ? 'debit' : categoryFilter;
  const activeMeta = CATEGORY_META.find((m) => m.id === applyCategory) ?? CATEGORY_META[0];

  const handleApplyCard = () => {
    if (!profile || !account || isAccountDeactivated) return;
    initApplication(applyCategory, profile, account);
    navigate(`/cards/apply/${applyCategory}`);
  };

  const handleSaveLimit = async () => {
    if (!selectedCard) return;
    setSavingLimit(true);
    try {
      const updated = await cardService.updateLimit(selectedCard.id, limitSliderPaise);
      setCards((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      await refreshNotifications();
      pushToast(
        'success',
        `Daily transaction limit updated to ${formatInrFromPaise(updated.dailyLimitPaise)}.`
      );
    } catch (err) {
      pushToast(
        'error',
        err instanceof ApiRequestError ? err.message : 'Unable to update card limit.'
      );
    } finally {
      setSavingLimit(false);
    }
  };

  const handleConfirmDeactivate = async () => {
    if (!deactivateTarget) return;
    setDeactivating(true);
    try {
      await cardService.deactivateCard(
        deactivateTarget.id,
        'Deactivated by customer from Cards Management.'
      );
      setDeactivateTarget(null);
      await Promise.all([loadCards(), refreshAccountData(), refreshNotifications()]);
      pushToast('warning', 'Card moved to Deactivated Cards.');
    } catch (err) {
      pushToast(
        'error',
        err instanceof ApiRequestError ? err.message : 'Card deactivation failed.'
      );
    } finally {
      setDeactivating(false);
    }
  };

  const handleOpenCardRecovery = async () => {
    let target =
      selectedCard && selectedCard.status !== 'active'
        ? selectedCard
        : cards.find(
            (card) => card.status === 'deactivated' || card.status === 'blocked_pin'
          );
    if (!target && deactivatedCount > 0) {
      try {
        const res = await cardService.listCards('deactivated');
        target = res.deactivatedCards[0];
        if (target) {
          setRecoveryCardOverride(target);
          setStatusFilter('all');
          if (searchParams.has('status')) {
            searchParams.delete('status');
            setSearchParams(searchParams, { replace: true });
          }
        }
      } catch {
        target = undefined;
      }
    }
    if (!target) {
      pushToast('info', 'No deactivated or blocked PIN card requires recovery.');
      return;
    }
    if (categoryFilter !== 'all' && categoryFilter !== target.cardCategory) {
      setCategoryFilter(target.cardCategory);
    }
    setSelectedCardId(target.id);
    setRecoveryNotice(null);
    setRecoveryState({ open: true, mode: 'reactivate', cardId: target.id });
  };

  const handleStatusPillClick = (next: 'active' | 'deactivated') => {
    const toggled = statusFilter === next ? 'all' : next;
    setStatusFilter(toggled);
    if (toggled === 'all') {
      searchParams.delete('status');
    } else {
      searchParams.set('status', toggled);
    }
    setSearchParams(searchParams, { replace: true });
  };

  return (
    <BankingLayout>
      <div className="space-y-5">
        <div className="flex justify-center">
          <ModuleIconBadge module="cards" label="Cards" />
        </div>

        {isAccountDeactivated && (
          <AlertBanner
            tone="warning"
            title="Bank Account Deactivated"
            message="New card applications are disabled while your bank account is deactivated. Existing cards remain securely preserved."
          />
        )}

        {recoveryNotice && <AlertBanner tone="success" message={recoveryNotice} />}

        <section className="mockstra-surface-card p-5 sm:p-7">
          {/* Card Header matching Reference #13 */}
          <div className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-mockstra-border/70 pb-4">
            <h2 className="text-xl font-extrabold text-mockstra-ink">Cards Management</h2>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => handleStatusPillClick('active')}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-bold transition ${
                  statusFilter === 'active'
                    ? 'border-transparent bg-mockstra-gradient text-mockstra-ink shadow-soft'
                    : 'border-mockstra-border bg-white text-mockstra-ink hover:bg-mockstra-bg-alt'
                }`}
              >
                <CreditCard size={13} />
                <span>Activated Cards: {activatedCount}</span>
              </button>

              <button
                type="button"
                onClick={() => handleStatusPillClick('deactivated')}
                className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-bold transition ${
                  statusFilter === 'deactivated'
                    ? 'border-transparent bg-mockstra-gradient text-mockstra-ink shadow-soft'
                    : 'border-mockstra-border bg-white text-mockstra-ink hover:bg-mockstra-bg-alt'
                }`}
              >
                <CreditCard size={13} />
                <span>Deactivated Cards: {deactivatedCount}</span>
              </button>
              {blockedPinCount > 0 && (
                <span className="inline-flex items-center rounded-full border border-mockstra-danger/30 bg-mockstra-danger/10 px-3 py-1.5 text-xs font-bold text-mockstra-danger">
                  Blocked (PIN): {blockedPinCount}
                </span>
              )}
              <button
                type="button"
                onClick={handleOpenCardRecovery}
                disabled={deactivatedCount === 0}
                className="inline-flex items-center gap-1.5 rounded-full border border-mockstra-border bg-white px-3.5 py-1.5 text-xs font-bold text-mockstra-ink transition hover:bg-mockstra-bg-alt disabled:cursor-not-allowed disabled:opacity-60"
              >
                <KeyRound size={13} />
                <span>Card Recovery</span>
              </button>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-12">
            {/* Left Column: All Cards & Category Selection */}
            <div className="space-y-4 lg:col-span-5">
              <h3 className="text-base font-extrabold text-mockstra-ink">
                All Cards &amp; Category Selection
              </h3>

              <Select
                aria-label="Filter card category"
                value={categoryFilter}
                options={[
                  { value: 'all', label: 'All Cards' },
                  { value: 'debit', label: 'Debit Card' },
                  { value: 'credit', label: 'Credit Card' },
                  { value: 'shopping', label: 'Shopping Card' },
                  { value: 'prepaid', label: 'Prepaid Card' },
                ]}
                onChange={(e) => setCategoryFilter(e.target.value as 'all' | CardCategory)}
              />

              <div className="space-y-2">
                {CATEGORY_META.map((cat) => {
                  const selected = categoryFilter === cat.id;
                  const countInCat = cards.filter((c) => c.cardCategory === cat.id).length;
                  return (
                    <button
                      key={cat.id}
                      type="button"
                      onClick={() => setCategoryFilter(cat.id as CardCategory)}
                      className={`flex w-full items-center justify-between rounded-xl border px-3.5 py-2.5 text-sm font-semibold transition ${
                        selected
                          ? 'border-mockstra-purple/60 bg-mockstra-gradient-subtle text-mockstra-ink shadow-soft'
                          : 'border-mockstra-border bg-white text-mockstra-ink hover:bg-mockstra-bg-alt/60'
                      }`}
                    >
                      <span className="inline-flex items-center gap-2.5">
                        {cat.icon}
                        <span>{cat.label}</span>
                      </span>
                      <span className="inline-flex items-center gap-1.5 text-xs text-mockstra-muted">
                        <span>{countInCat}</span>
                        <ChevronRight size={15} />
                      </span>
                    </button>
                  );
                })}
              </div>

              {/* Issued Cards Selector within chosen category */}
              <div className="space-y-2 pt-1">
                <p className="text-xs font-bold uppercase tracking-wide text-mockstra-muted">
                  Your Issued Cards ({filteredCards.length})
                </p>
                {loading ? (
                  <p className="text-xs text-mockstra-muted">Loading issued cards...</p>
                ) : filteredCards.length === 0 ? (
                  <p className="rounded-xl border border-dashed border-mockstra-border p-3 text-xs text-mockstra-muted">
                    No {categoryFilter === 'all' ? '' : `${categoryFilter} `}cards found for the
                    current filter.
                  </p>
                ) : (
                  <div className="space-y-1.5">
                    {filteredCards.map((card) => (
                      <button
                        key={card.id}
                        type="button"
                        onClick={() => setSelectedCardId(card.id)}
                        className={`flex w-full items-center justify-between gap-2 rounded-xl border px-3 py-2 text-left text-xs font-bold transition ${
                          selectedCard?.id === card.id
                            ? 'border-mockstra-purple bg-mockstra-purple/10 text-mockstra-ink'
                            : 'border-mockstra-border bg-white text-mockstra-ink hover:bg-mockstra-bg-alt'
                        }`}
                      >
                        <span className="min-w-0 truncate font-mono">
                          {card.cardCategory.toUpperCase()} • {card.maskedNumber}
                        </span>
                        <span
                          className={`shrink-0 ${
                            card.status === 'active'
                              ? 'text-mockstra-success'
                              : 'text-mockstra-danger'
                          }`}
                        >
                          {card.status === 'active'
                            ? 'Active'
                            : card.status === 'blocked_pin'
                              ? 'Blocked (PIN)'
                              : 'Deactivated'}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <Button
                variant="gradient"
                fullWidth
                size="lg"
                leftIcon={<Plus size={16} />}
                disabled={isAccountDeactivated}
                onClick={handleApplyCard}
              >
                {activeMeta.applyLabel}
              </Button>
            </div>

            {/* Right Column: Card Details & Preview */}
            <div className="space-y-4 lg:col-span-7">
              <h3 className="text-base font-extrabold text-mockstra-ink">
                Card Details &amp; Preview
              </h3>

              <div className="mx-auto max-w-md space-y-2">
                <CardPreview
                  cardCategory={selectedCard?.cardCategory ?? applyCategory}
                  cardholderName={profile?.fullName ?? 'CARDHOLDER NAME'}
                  maskedNumber={selectedCard?.maskedNumber ?? '•••• •••• •••• 0000'}
                  expiryMonth={selectedCard?.expiryMonth ?? null}
                  expiryYear={selectedCard?.expiryYear ?? null}
                  status={selectedCard?.status ?? 'active'}
                />
                {selectedCard && (
                  <div className="flex justify-center">
                    <span
                      className={`rounded-full px-3 py-0.5 text-[11px] font-bold ${
                        selectedCard.status === 'active'
                          ? 'bg-mockstra-success/10 text-mockstra-success'
                          : 'bg-mockstra-danger/15 text-mockstra-danger'
                      }`}
                    >
                      {selectedCard.status === 'active'
                        ? 'Active'
                        : selectedCard.status === 'blocked_pin'
                          ? 'Blocked (PIN)'
                          : 'Deactivated'}
                    </span>
                  </div>
                )}
              </div>

              {selectedCard ? (
                <div className="space-y-3">
                  {/* Active Status Switch */}
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-mockstra-border bg-mockstra-bg-alt/50 px-4 py-3">
                    <span className="inline-flex items-center gap-2 text-sm font-bold text-mockstra-ink">
                      <CreditCard size={16} />
                      Active Status
                    </span>

                    <div className="flex items-center gap-2">
                      <Button
                        variant={selectedCard.status === 'active' ? 'gradient' : 'secondary'}
                        size="sm"
                        onClick={() => {
                          if (selectedCard.status !== 'active') {
                            setRecoveryState({
                              open: true,
                              mode: 'reactivate',
                              cardId: selectedCard.id,
                            });
                          }
                        }}
                      >
                        {selectedCard.status === 'active' ? 'Active' : 'Reactivate Card'}
                      </Button>
                      <Button
                        variant={selectedCard.status !== 'active' ? 'danger' : 'outlined'}
                        size="sm"
                        disabled={selectedCard.status !== 'active'}
                        onClick={() => setDeactivateTarget(selectedCard)}
                      >
                        Deactive
                      </Button>
                    </div>
                  </div>

                  {/* Manage Transaction Limits */}
                  <div className="space-y-2.5 rounded-xl border border-mockstra-border bg-mockstra-bg-alt/50 px-4 py-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-2 text-sm font-bold text-mockstra-ink">
                        <SlidersHorizontal size={16} />
                        Manage Transaction Limits
                      </span>
                      <span className="font-mono text-sm font-extrabold text-mockstra-ink">
                        {formatInrFromPaise(limitSliderPaise)} / daily
                      </span>
                    </div>

                    <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
                      <input
                        type="range"
                        aria-label="Daily card limit in paise"
                        min={100_000}
                        max={50_000_000}
                        step={100_000}
                        disabled={selectedCard.status !== 'active'}
                        value={limitSliderPaise}
                        onChange={(e) => setLimitSliderPaise(Number(e.target.value))}
                        className="w-full accent-[#C78BEF]"
                      />
                      <Button
                        variant="secondary"
                        size="sm"
                        loading={savingLimit}
                        disabled={
                          selectedCard.status !== 'active' ||
                          limitSliderPaise === selectedCard.dailyLimitPaise
                        }
                        onClick={handleSaveLimit}
                        className="shrink-0"
                      >
                        Save Limit
                      </Button>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                    <p className="inline-flex items-center gap-1.5 text-xs font-semibold text-mockstra-success">
                      <CheckCircle2 size={14} />
                      {profile?.emailVerified ? 'Account Verified' : 'Account Registered'} •{' '}
                      {selectedCard.status === 'active'
                        ? `Active ${selectedCard.cardCategory} card ready for ATM`
                        : selectedCard.status === 'blocked_pin'
                          ? 'Card blocked after 3 wrong PIN attempts (requires Email OTP or Recovery Questions to reactivate)'
                          : 'Card deactivated (requires OTP or Recovery Questions to reactivate)'}
                    </p>

                    {selectedCard.status === 'active' && (
                      <Button
                        variant="outlined"
                        size="sm"
                        leftIcon={<KeyRound size={14} />}
                        onClick={() =>
                          setRecoveryState({
                            open: true,
                            mode: 'reset_pin',
                            cardId: selectedCard.id,
                          })
                        }
                      >
                        Reset Card PIN
                      </Button>
                    )}
                  </div>
                </div>
              ) : (
                <p className="text-center text-xs font-medium text-mockstra-muted">
                  Account Verified • Click &ldquo;{activeMeta.applyLabel}&rdquo; to issue a real
                  SQLite-backed virtual card with a 4-digit PIN.
                </p>
              )}
            </div>
          </div>
        </section>
      </div>

      <ConfirmModal
        open={Boolean(deactivateTarget)}
        title="Deactivate Card?"
        description={`Card ${deactivateTarget?.maskedNumber ?? ''} will stop working at the ATM immediately. Reactivating later requires Email OTP or all 3 Recovery Questions plus a new PIN. Deactivating this card does NOT deactivate your bank account.`}
        confirmLabel="Deactivate Card"
        destructive
        loading={deactivating}
        onConfirm={handleConfirmDeactivate}
        onClose={() => setDeactivateTarget(null)}
      />

      <CardRecoveryModal
        open={recoveryState.open}
        mode={recoveryState.mode}
        card={recoveryCard}
        customerEmail={profile?.email ?? ''}
        onClose={() => {
          setRecoveryCardOverride(null);
          setRecoveryState((prev) => ({ ...prev, open: false, cardId: null }));
        }}
        onSuccess={(updatedCard, msg) => {
          setRecoveryCardOverride(null);
          setSelectedCardId(updatedCard.id);
          if (msg) setRecoveryNotice(msg);
          if (updatedCard.status === 'active' && statusFilter === 'deactivated') {
            setStatusFilter('all');
            if (searchParams.has('status')) {
              searchParams.delete('status');
              setSearchParams(searchParams, { replace: true });
            }
          }
          void Promise.all([loadCards(), refreshAccountData(), refreshNotifications()]);
        }}
        onBlocked={() => {
          void Promise.all([loadCards(), refreshAccountData(), refreshNotifications()]);
        }}
      />
    </BankingLayout>
  );
}
