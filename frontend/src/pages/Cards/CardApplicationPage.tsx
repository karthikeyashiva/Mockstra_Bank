import { useEffect, useState, type FormEvent } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { CreditCard, FileCheck2, FilePenLine, Landmark, Mail, User, Wand2 } from 'lucide-react';
import {
  AccountNumberBoxes,
  AlertBanner,
  Button,
  Input,
  MaskedSecretBadge,
  ModuleIconBadge,
  PinBoxes,
  Select,
  VerifiedEmailBadge,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useCardApplication } from '@/context/CardApplicationContext';
import { useNotifications } from '@/context/NotificationContext';
import { useToast } from '@/context/ToastContext';
import { BankingLayout } from '@/layouts/BankingLayout';
import { ApiRequestError } from '@/services/apiClient';
import { cardService } from '@/services/cardService';
import type { CardCategory } from '@/types';
import { formatInrFromPaise } from '@/utils/currency';

export interface CardApplicationPageProps {
  step: 'apply' | 'review' | 'modify';
}

const VALID_CATEGORIES = new Set<CardCategory>(['debit', 'credit', 'shopping', 'prepaid']);

function formatCategoryTitle(cat: CardCategory): string {
  return `${cat.charAt(0).toUpperCase()}${cat.slice(1)} Card`;
}

/** Screens 14, 15, & 16: Apply Card -> Review Details -> Modify Details (authenticated customer; no redundant OTP). */
export function CardApplicationPage({ step }: CardApplicationPageProps) {
  const navigate = useNavigate();
  const { category: urlCategory } = useParams<{ category?: string }>();
  const { profile, account, refreshAccountData } = useAuth();
  const { draft, initApplication, updateDraft, clearDraft } = useCardApplication();
  const { refreshNotifications } = useNotifications();
  const { pushToast } = useToast();

  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Initialize shared CardApplicationContext draft automatically from authenticated profile + account
  useEffect(() => {
    if (!profile || !account) return;
    const requestedCat: CardCategory =
      urlCategory && VALID_CATEGORIES.has(urlCategory as CardCategory)
        ? (urlCategory as CardCategory)
        : 'debit';

    if (
      !draft ||
      draft.accountNumber !== account.accountNumber ||
      draft.email !== profile.email ||
      (step === 'apply' && urlCategory && draft.cardCategory !== requestedCat)
    ) {
      initApplication(requestedCat, profile, account);
    }
  }, [profile, account, draft, step, urlCategory, initApplication]);

  const cardLabel = formatCategoryTitle(draft?.cardCategory ?? 'debit');
  const isReview = step === 'review';

  const headerTitle =
    step === 'review'
      ? 'Review Details'
      : step === 'modify'
        ? 'Modify Details'
        : `Applying ${cardLabel} Form`;

  const validateDraft = (): string | null => {
    if (!draft) return 'Card application details are loading.';
    if (!account || account.status !== 'active') {
      return 'Only Active bank accounts can apply for a new card.';
    }
    if (!/^\d{4}$/.test(draft.pin)) {
      return `Create ${cardLabel} PIN must be exactly 4 numeric digits.`;
    }
    if (draft.pin !== draft.confirmPin) {
      return `Create ${cardLabel} PIN and Confirm PIN must match.`;
    }
    return null;
  };

  const handleGoReview = () => {
    setErrorMsg(null);
    const err = validateDraft();
    if (err) {
      setErrorMsg(err);
      return;
    }
    navigate('/cards/review');
  };

  const handleCompleteApplication = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    const err = validateDraft();
    if (err || !draft) {
      setErrorMsg(err);
      return;
    }

    setSubmitting(true);
    try {
      const res = await cardService.applyCard({
        cardCategory: draft.cardCategory,
        pin: draft.pin,
        confirmPin: draft.confirmPin,
        dailyLimitPaise: draft.dailyLimitPaise,
      });
      clearDraft();
      await Promise.all([refreshAccountData(), refreshNotifications()]);
      pushToast(
        'success',
        `${cardLabel} ${res.card.maskedNumber} issued (${res.applicationUid}).`,
        'Card Application Complete'
      );
      navigate('/cards', { replace: true });
    } catch (apiErr) {
      setErrorMsg(
        apiErr instanceof ApiRequestError
          ? apiErr.message
          : 'Could not complete card application.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  if (!draft) {
    return (
      <BankingLayout>
        <div className="flex justify-center">
          <ModuleIconBadge module="cards" label="Cards" />
        </div>
        <div className="mockstra-surface-card p-8 text-center text-sm text-mockstra-muted">
          Loading authenticated card application details...
        </div>
      </BankingLayout>
    );
  }

  return (
    <BankingLayout>
      <form onSubmit={handleCompleteApplication} noValidate className="space-y-5">
        <div className="flex justify-center">
          <ModuleIconBadge module="cards" label="Cards" />
        </div>

        {errorMsg && <AlertBanner tone="error" title="Card Application" message={errorMsg} />}

        <section className="mockstra-surface-card space-y-6 p-5 sm:p-8">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-mockstra-border/70 pb-4">
            <h2 className="inline-flex items-center gap-2 text-xl font-extrabold text-mockstra-ink">
              {step === 'review' ? (
                <FileCheck2 size={20} />
              ) : step === 'modify' ? (
                <FilePenLine size={20} />
              ) : (
                <CreditCard size={20} />
              )}
              <span>{headerTitle}</span>
            </h2>

            <span className="inline-flex items-center gap-1.5 rounded-full bg-mockstra-gradient px-4 py-1.5 text-xs font-bold text-mockstra-ink shadow-soft">
              <Wand2 size={13} />
              Auto
            </span>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            {/* Left Column: Customer & Account Verification */}
            <div className="space-y-4">
              <Input
                label="Full Name"
                leftIcon={<User size={15} />}
                value={draft.fullName}
                readOnly
              />

              <AccountNumberBoxes
                label="Account Number (16 digits)"
                value={draft.accountNumber}
                onChange={() => {}}
                readOnly
              />

              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-bold text-mockstra-ink">Email Address</span>
                  <VerifiedEmailBadge verified={draft.emailVerified} />
                </div>
                <Input
                  aria-label="Email Address"
                  leftIcon={<Mail size={15} />}
                  value={draft.email}
                  readOnly
                />
                <p className="text-[11px] font-medium text-mockstra-muted">
                  Already verified during registration for your authenticated session.
                </p>
              </div>
            </div>

            {/* Right Column: IFSC, PIN Setup / Review Mask, Daily Limit & Selected Card Type */}
            <div className="space-y-4">
              <Input
                label="IFSC Code (Mockstra Simulation)"
                leftIcon={<Landmark size={15} />}
                value={draft.mockIfscCode}
                readOnly
                className="font-mono uppercase"
              />

              {isReview ? (
                <div className="grid gap-3 rounded-2xl border border-mockstra-border bg-mockstra-bg-alt/60 p-4 sm:grid-cols-2">
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-mockstra-muted">
                      {cardLabel} PIN
                    </p>
                    <div className="mt-1">
                      <MaskedSecretBadge
                        label="4-Digit Card PIN"
                        configured={draft.pinConfigured}
                      />
                    </div>
                  </div>
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-mockstra-muted">
                      Daily Limit
                    </p>
                    <p className="mt-1 font-mono text-sm font-extrabold text-mockstra-ink">
                      {formatInrFromPaise(draft.dailyLimitPaise)} / day
                    </p>
                  </div>
                </div>
              ) : (
                <>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <PinBoxes
                      length={4}
                      masked
                      label={`Create ${cardLabel} PIN`}
                      value={draft.pin}
                      onChange={(pin) => updateDraft({ pin })}
                      ariaPrefix="Create card PIN digit"
                    />
                    <PinBoxes
                      length={4}
                      masked
                      label={`Confirm ${cardLabel} PIN`}
                      value={draft.confirmPin}
                      onChange={(confirmPin) => updateDraft({ confirmPin })}
                      ariaPrefix="Confirm card PIN digit"
                      error={
                        draft.confirmPin.length === 4 && draft.pin !== draft.confirmPin
                          ? 'PINs do not match.'
                          : undefined
                      }
                    />
                  </div>

                  <Select
                    label="Daily Transaction Limit"
                    value={String(draft.dailyLimitPaise)}
                    options={[
                      { value: '1000000', label: '₹10,000.00 / daily' },
                      { value: '2500000', label: '₹25,000.00 / daily' },
                      { value: '5000000', label: '₹50,000.00 / daily' },
                      { value: '10000000', label: '₹1,00,000.00 / daily' },
                      { value: '25000000', label: '₹2,50,000.00 / daily' },
                    ]}
                    onChange={(e) =>
                      updateDraft({ dailyLimitPaise: Number(e.target.value) })
                    }
                  />
                </>
              )}

              {/* Selected Card Type Pill matching Reference #14 */}
              <div className="flex items-center justify-between rounded-2xl border border-mockstra-border bg-white px-4 py-3 shadow-soft">
                <span className="text-sm font-bold text-mockstra-ink">
                  Selected Card Type: {cardLabel}
                </span>
                <span className="inline-flex items-center gap-2 rounded-xl border border-mockstra-border bg-mockstra-gradient-subtle px-3 py-1.5 text-xs font-extrabold text-mockstra-ink">
                  <CreditCard size={14} />
                  {cardLabel}
                </span>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-center gap-3 border-t border-mockstra-border/70 pt-5">
            {isReview ? (
              <Button
                variant="secondary"
                size="lg"
                leftIcon={<FilePenLine size={16} />}
                onClick={() => navigate('/cards/modify')}
              >
                Modify Details
              </Button>
            ) : (
              <Button variant="secondary" size="lg" onClick={handleGoReview}>
                Review Details
              </Button>
            )}

            <Button type="submit" variant="gradient" size="lg" loading={submitting}>
              {`Complete ${cardLabel} Application`}
            </Button>
          </div>
        </section>
      </form>
    </BankingLayout>
  );
}
