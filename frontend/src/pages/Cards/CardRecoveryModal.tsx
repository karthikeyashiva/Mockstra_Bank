import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, useInRouterContext } from 'react-router-dom';
import { CheckCircle2, KeyRound, Mail, ShieldCheck } from 'lucide-react';
import { AlertBanner, Button, Input, Modal, PinBoxes } from '@/components';
import { useToast } from '@/context/ToastContext';
import { ApiRequestError } from '@/services/apiClient';
import { cardService } from '@/services/cardService';
import { customerService, type CustomerRecoveryQuestionItem } from '@/services/customerService';
import { emailService } from '@/services/emailService';
import { RECOVERY_QUESTIONS, type BankCard, type RecoveryQuestionNumber } from '@/types';
import { otpSchema } from '@/utils/validation';

export interface CardRecoveryModalProps {
  open: boolean;
  mode: 'reactivate' | 'reset_pin';
  card: BankCard | null;
  customerEmail: string;
  onClose: () => void;
  onSuccess: (updatedCard: BankCard, message?: string) => void;
  onBlocked?: () => void;
}

const DEFAULT_RECOVERY_QUESTIONS: CustomerRecoveryQuestionItem[] = (
  [1, 2, 3] as RecoveryQuestionNumber[]
).map((qNum) => ({
  questionNumber: qNum,
  questionText: RECOVERY_QUESTIONS[qNum],
}));

/** Secured Card Reactivation & PIN Reset modal enforcing 2-step backend verification before New PIN unlocks. */
export function CardRecoveryModal({
  open,
  mode,
  card,
  customerEmail,
  onClose,
  onSuccess,
  onBlocked,
}: CardRecoveryModalProps) {
  const { pushToast } = useToast();
  const inRouter = useInRouterContext();

  const [verificationMode, setVerificationMode] = useState<
    'current_pin' | 'otp' | 'recovery_questions'
  >(mode === 'reset_pin' ? 'current_pin' : 'otp');
  const [currentPin, setCurrentPin] = useState('');

  // OTP state
  const [otp, setOtp] = useState('');
  const [otpSent, setOtpSent] = useState(false);
  const [otpSending, setOtpSending] = useState(false);
  const [otpVerifying, setOtpVerifying] = useState(false);
  const [otpFeedback, setOtpFeedback] = useState<{
    tone: 'info' | 'success' | 'error';
    message: string;
  } | null>(null);
  const [cooldownSec, setCooldownSec] = useState(0);

  // Recovery Questions state
  const [recoveryQuestions, setRecoveryQuestions] = useState<CustomerRecoveryQuestionItem[]>(
    DEFAULT_RECOVERY_QUESTIONS
  );
  const [answers, setAnswers] = useState<Record<RecoveryQuestionNumber, string>>({
    1: '',
    2: '',
    3: '',
  });
  const [answersVerifying, setAnswersVerifying] = useState(false);
  const [recoveryFeedback, setRecoveryFeedback] = useState<{
    tone: 'info' | 'success' | 'error';
    message: string;
  } | null>(null);

  // Bound backend recovery authorization token
  const [recoveryAuth, setRecoveryAuth] = useState<{
    token: string;
    cardId: number;
    method: 'otp' | 'recovery_questions';
  } | null>(null);

  // New PIN state
  const [newPin, setNewPin] = useState('');
  const [confirmNewPin, setConfirmNewPin] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const activeTokenRef = useRef<string | null>(null);
  activeTokenRef.current = recoveryAuth?.token ?? null;

  const revokeActiveTokenQuietly = (targetCardId?: number, tokenToRevoke?: string) => {
    const token = tokenToRevoke ?? activeTokenRef.current;
    if (!token) return;
    activeTokenRef.current = null;
    void cardService
      .invalidateRecoveryToken({
        cardId: targetCardId,
        recoveryToken: token,
      })
      .catch(() => undefined);
  };

  useEffect(() => {
    const priorToken = activeTokenRef.current;
    if (priorToken) {
      revokeActiveTokenQuietly(undefined, priorToken);
    }
    setVerificationMode(mode === 'reset_pin' ? 'current_pin' : 'otp');
    setCurrentPin('');
    setOtp('');
    setOtpSent(false);
    setOtpFeedback(null);
    setAnswers({ 1: '', 2: '', 3: '' });
    setRecoveryFeedback(null);
    setRecoveryAuth(null);
    setNewPin('');
    setConfirmNewPin('');
    setErrorMsg(null);
  }, [open, mode, card?.id]);

  useEffect(() => {
    if (!open) return;
    let active = true;
    void customerService
      .getRecoveryQuestions()
      .then((res) => {
        if (active && res.questions.length === 3) {
          setRecoveryQuestions(res.questions);
        }
      })
      .catch(() => {
        // Keep canonical default RECOVERY_QUESTIONS fallback
      });
    return () => {
      active = false;
    };
  }, [open]);

  useEffect(() => {
    if (cooldownSec <= 0) return;
    const t = window.setInterval(() => setCooldownSec((s) => Math.max(0, s - 1)), 1000);
    return () => window.clearInterval(t);
  }, [cooldownSec]);

  if (!card) return null;

  const isIdentityVerified =
    verificationMode === 'current_pin'
      ? /^\d{4}$/.test(currentPin)
      : recoveryAuth !== null &&
        recoveryAuth.cardId === card.id &&
        recoveryAuth.method === verificationMode;

  const pinsEntered = /^\d{4}$/.test(newPin) && /^\d{4}$/.test(confirmNewPin);
  const pinsMismatch = pinsEntered && newPin !== confirmNewPin;

  const handleSwitchMethod = (nextMode: 'current_pin' | 'otp' | 'recovery_questions') => {
    if (nextMode === verificationMode) return;
    if (recoveryAuth?.token) {
      revokeActiveTokenQuietly(card.id, recoveryAuth.token);
    }
    setVerificationMode(nextMode);
    setRecoveryAuth(null);
    setOtp('');
    setOtpFeedback(null);
    setRecoveryFeedback(null);
    setCurrentPin('');
    setNewPin('');
    setConfirmNewPin('');
    setErrorMsg(null);
  };

  const handleSendOtp = async () => {
    setErrorMsg(null);
    if (recoveryAuth?.token) {
      revokeActiveTokenQuietly(card.id, recoveryAuth.token);
      setRecoveryAuth(null);
    }
    setOtpFeedback(null);
    setOtpSending(true);
    try {
      const res = await emailService.sendOtp({
        email: customerEmail,
        purpose: 'card_reactivation',
      });
      setOtpSent(true);
      setOtp('');
      setOtpFeedback({
        tone: 'info',
        message: res.message || 'OTP sent to your registered email address.',
      });
      setCooldownSec(res.resendCooldownSeconds || 60);
    } catch (err) {
      if (err instanceof ApiRequestError && err.code === 'OTP_DAILY_LIMIT_REACHED') {
        setVerificationMode('recovery_questions');
        setRecoveryFeedback({
          tone: 'info',
          message: 'Daily OTP limit reached. Please complete all 3 Recovery Questions.',
        });
      } else if (err instanceof ApiRequestError && err.code === 'OTP_COOLDOWN') {
        const retrySec = Number(err.details?.retryAfterSeconds ?? 0);
        if (retrySec > 0) setCooldownSec(retrySec);
        setOtpFeedback({ tone: 'info', message: err.message });
      } else {
        setOtpFeedback({
          tone: 'error',
          message: err instanceof ApiRequestError ? err.message : 'Email Delivery Failed.',
        });
      }
    } finally {
      setOtpSending(false);
    }
  };

  const handleConfirmOtp = async () => {
    setErrorMsg(null);
    setOtpFeedback(null);
    if (!otpSchema.safeParse(otp).success) {
      setOtpFeedback({
        tone: 'error',
        message: 'Please enter the exact 6-digit numeric OTP.',
      });
      return;
    }

    setOtpVerifying(true);
    try {
      const res = await cardService.verifyRecoveryIdentity({
        cardId: card.id,
        verificationMode: 'otp',
        purpose: mode,
        otp: otp.trim(),
      });
      setRecoveryAuth({
        token: res.recoveryToken,
        cardId: res.cardId,
        method: 'otp',
      });
      setOtpFeedback({
        tone: 'success',
        message: 'Email OTP Verified Successfully.',
      });
    } catch (err) {
      setRecoveryAuth(null);
      if (err instanceof ApiRequestError) {
        if (err.code === 'INVALID_OTP') {
          setOtpFeedback({
            tone: 'error',
            message: 'Incorrect OTP. Please enter the correct OTP.',
          });
        } else if (err.code === 'OTP_EXPIRED') {
          setOtpFeedback({
            tone: 'error',
            message: 'OTP Expired. Please request a new OTP.',
          });
        } else if (err.code === 'OTP_REUSED' || err.code === 'OTP_INVALIDATED') {
          setOtpFeedback({
            tone: 'error',
            message: 'This OTP has already been used or superseded. Please request a new OTP.',
          });
        } else {
          setOtpFeedback({ tone: 'error', message: err.message });
        }
      } else {
        setOtpFeedback({ tone: 'error', message: 'OTP verification failed.' });
      }
    } finally {
      setOtpVerifying(false);
    }
  };

  const handleVerifyAnswers = async () => {
    setErrorMsg(null);
    setRecoveryFeedback(null);
    if (!answers[1].trim() || !answers[2].trim() || !answers[3].trim()) {
      setRecoveryFeedback({
        tone: 'error',
        message: 'All three recovery question answers are required.',
      });
      return;
    }

    setAnswersVerifying(true);
    try {
      const res = await cardService.verifyRecoveryIdentity({
        cardId: card.id,
        verificationMode: 'recovery_questions',
        purpose: mode,
        recoveryAnswers: [
          { questionNumber: 1, answer: answers[1].trim() },
          { questionNumber: 2, answer: answers[2].trim() },
          { questionNumber: 3, answer: answers[3].trim() },
        ],
      });
      setRecoveryAuth({
        token: res.recoveryToken,
        cardId: res.cardId,
        method: 'recovery_questions',
      });
      setRecoveryFeedback({
        tone: 'success',
        message: 'Recovery Questions Verified Successfully.',
      });
    } catch (err) {
      setRecoveryAuth(null);
      setRecoveryFeedback({
        tone: 'error',
        message:
          err instanceof ApiRequestError
            ? err.message
            : 'Recovery answers did not match our records.',
      });
    } finally {
      setAnswersVerifying(false);
    }
  };

  const handleClose = () => {
    if (recoveryAuth?.token) {
      revokeActiveTokenQuietly(card.id, recoveryAuth.token);
      setRecoveryAuth(null);
    }
    onClose();
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);

    if (!isIdentityVerified) {
      setErrorMsg('Please complete identity verification before setting a new PIN.');
      return;
    }
    if (!/^\d{4}$/.test(newPin) || !/^\d{4}$/.test(confirmNewPin)) {
      setErrorMsg('New 4-Digit PIN and Confirm New PIN must each be 4 numeric digits.');
      return;
    }
    if (newPin !== confirmNewPin) {
      setErrorMsg('PINs do not match. Please enter the same PIN in both fields.');
      return;
    }

    setSubmitting(true);
    try {
      if (mode === 'reactivate') {
        if (!recoveryAuth) {
          setErrorMsg('Please complete identity verification first.');
          return;
        }
        const { card: updatedCard } = await cardService.reactivateCard({
          cardId: card.id,
          verificationMode: verificationMode === 'otp' ? 'otp' : 'recovery_questions',
          recoveryToken: recoveryAuth.token,
          newPin,
          confirmNewPin,
        });
        const successText = 'Your card has been successfully reactivated and your new PIN has been set.';
        setRecoveryAuth(null);
        pushToast('success', successText);
        onSuccess(updatedCard, successText);
        onClose();
      } else {
        const updatedCard = await cardService.resetPin({
          cardId: card.id,
          verificationMode,
          currentPin: verificationMode === 'current_pin' ? currentPin : undefined,
          recoveryToken: verificationMode === 'current_pin' ? undefined : recoveryAuth?.token,
          newPin,
          confirmNewPin,
        });
        const successText = `PIN updated for ${updatedCard.maskedNumber}.`;
        setRecoveryAuth(null);
        pushToast('success', successText);
        onSuccess(updatedCard, successText);
        onClose();
      }
    } catch (err) {
      if (
        err instanceof ApiRequestError &&
        [
          'RECOVERY_AUTH_MISSING',
          'RECOVERY_AUTH_INVALID',
          'RECOVERY_AUTH_EXPIRED',
          'RECOVERY_AUTH_REUSED',
          'RECOVERY_AUTH_REVOKED',
          'RECOVERY_AUTH_CARD_MISMATCH',
          'RECOVERY_AUTH_MODE_MISMATCH',
        ].includes(err.code)
      ) {
        setRecoveryAuth(null);
      }
      if (
        err instanceof ApiRequestError &&
        (err.code === 'CARD_PIN_BLOCKED' || err.code === 'CARD_BLOCKED_PIN')
      ) {
        onBlocked?.();
      }
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Card security operation failed.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title={
        mode === 'reactivate'
          ? `Reactivate Card (${card.maskedNumber})`
          : `Reset PIN (${card.maskedNumber})`
      }
      size="lg"
    >
      <form onSubmit={handleSubmit} noValidate className="space-y-4">
        {errorMsg && <AlertBanner tone="error" message={errorMsg} />}

        <div className="flex flex-wrap gap-2">
          {mode === 'reset_pin' && (
            <Button
              type="button"
              variant={verificationMode === 'current_pin' ? 'gradient' : 'secondary'}
              size="sm"
              leftIcon={<KeyRound size={14} />}
              onClick={() => handleSwitchMethod('current_pin')}
            >
              Current PIN
            </Button>
          )}
          <Button
            type="button"
            variant={verificationMode === 'otp' ? 'gradient' : 'secondary'}
            size="sm"
            leftIcon={<Mail size={14} />}
            onClick={() => handleSwitchMethod('otp')}
          >
            Email OTP
          </Button>
          <Button
            type="button"
            variant={verificationMode === 'recovery_questions' ? 'gradient' : 'secondary'}
            size="sm"
            leftIcon={<ShieldCheck size={14} />}
            onClick={() => handleSwitchMethod('recovery_questions')}
          >
            Recovery Questions
          </Button>
        </div>

        {verificationMode === 'current_pin' && (
          <PinBoxes
            length={4}
            masked
            label="Current 4-Digit Card PIN"
            value={currentPin}
            onChange={setCurrentPin}
            ariaPrefix="Current Card PIN digit"
          />
        )}

        {verificationMode === 'otp' && (
          <div className="space-y-3 rounded-xl border border-mockstra-border/80 bg-mockstra-bg-alt/40 p-3.5">
            <Input
              label="Registered Email Address"
              value={customerEmail}
              readOnly
              className="bg-slate-50 font-medium text-mockstra-ink"
            />
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div className="min-w-0 flex-1">
                <PinBoxes
                  length={6}
                  masked={false}
                  label="6-Digit Email OTP"
                  value={otp}
                  ariaPrefix="Card OTP digit"
                  onChange={(val) => {
                    setOtp(val);
                    if (otpFeedback?.tone === 'error') setOtpFeedback(null);
                  }}
                />
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="outlined"
                  size="sm"
                  loading={otpSending}
                  disabled={cooldownSec > 0 || (recoveryAuth !== null && recoveryAuth.method === 'otp')}
                  onClick={handleSendOtp}
                >
                  {cooldownSec > 0
                    ? `Resend (${cooldownSec}s)`
                    : otpSent
                      ? 'Resend OTP'
                      : 'Send OTP'}
                </Button>
                <Button
                  type="button"
                  variant="gradient"
                  size="sm"
                  loading={otpVerifying}
                  disabled={otp.length !== 6 || (recoveryAuth !== null && recoveryAuth.method === 'otp')}
                  onClick={handleConfirmOtp}
                >
                  Confirm OTP
                </Button>
              </div>
            </div>
            {otpFeedback && <AlertBanner tone={otpFeedback.tone} message={otpFeedback.message} />}
          </div>
        )}

        {verificationMode === 'recovery_questions' && (
          <div className="space-y-3 rounded-xl border border-mockstra-border/80 bg-mockstra-bg-alt/40 p-3.5">
            {recoveryQuestions.map((qItem) => (
              <Input
                key={qItem.questionNumber}
                label={`Q${qItem.questionNumber}. ${qItem.questionText}`}
                placeholder="Enter your saved recovery answer"
                value={answers[qItem.questionNumber]}
                disabled={recoveryAuth !== null && recoveryAuth.method === 'recovery_questions'}
                onChange={(e) => {
                  setAnswers((prev) => ({ ...prev, [qItem.questionNumber]: e.target.value }));
                  if (recoveryFeedback?.tone === 'error') setRecoveryFeedback(null);
                }}
              />
            ))}
            <div className="flex items-center justify-end pt-1">
              <Button
                type="button"
                variant="gradient"
                size="sm"
                loading={answersVerifying}
                disabled={
                  !answers[1].trim() ||
                  !answers[2].trim() ||
                  !answers[3].trim() ||
                  (recoveryAuth !== null && recoveryAuth.method === 'recovery_questions')
                }
                onClick={handleVerifyAnswers}
              >
                Verify Answers
              </Button>
            </div>
            {recoveryFeedback && (
              <div className="space-y-2">
                <AlertBanner tone={recoveryFeedback.tone} message={recoveryFeedback.message} />
                {recoveryFeedback.tone === 'error' && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200/90 bg-amber-50/70 px-3 py-2 text-[11px] text-amber-950">
                    <span>
                      Unsure of your original registration answers? Verify with Brevo Email OTP above or re-enroll your 3 security questions in Profile Security.
                    </span>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={() => handleSwitchMethod('otp')}
                      >
                        Use Email OTP
                      </Button>
                      {inRouter ? (
                        <Link
                          to="/profile?tab=security"
                          onClick={handleClose}
                          className="inline-flex h-8 items-center rounded-full border border-mockstra-border bg-white px-3 text-xs font-bold text-mockstra-ink shadow-soft transition hover:bg-mockstra-bg-alt"
                        >
                          Re-enroll in Profile Security
                        </Link>
                      ) : (
                        <a
                          href="/profile?tab=security"
                          onClick={handleClose}
                          className="inline-flex h-8 items-center rounded-full border border-mockstra-border bg-white px-3 text-xs font-bold text-mockstra-ink shadow-soft transition hover:bg-mockstra-bg-alt"
                        >
                          Re-enroll in Profile Security
                        </a>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {isIdentityVerified ? (
          <div className="space-y-3 rounded-xl border border-emerald-200/80 bg-emerald-50/40 p-3.5">
            <div className="flex items-center gap-2 text-xs font-semibold text-mockstra-success">
              <CheckCircle2 size={15} />
              Identity verified for {card.maskedNumber}. Set your new 4-digit card PIN below.
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <PinBoxes
                length={4}
                masked
                label="New 4-Digit PIN"
                value={newPin}
                ariaPrefix="New 4-Digit PIN digit"
                onChange={(val) => {
                  setNewPin(val);
                  if (errorMsg) setErrorMsg(null);
                }}
              />
              <PinBoxes
                length={4}
                masked
                label="Confirm New PIN"
                value={confirmNewPin}
                ariaPrefix="Confirm New PIN digit"
                onChange={(val) => {
                  setConfirmNewPin(val);
                  if (errorMsg) setErrorMsg(null);
                }}
              />
            </div>
            {pinsMismatch && (
              <AlertBanner
                tone="error"
                message="PINs do not match. Please enter the same PIN in both fields."
              />
            )}
          </div>
        ) : (
          verificationMode !== 'current_pin' && (
            <div className="rounded-xl border border-dashed border-mockstra-border px-3.5 py-2.5 text-xs text-mockstra-muted">
              Complete {verificationMode === 'otp' ? 'Email OTP verification' : 'Recovery Questions verification'} above to unlock card PIN setup.
            </div>
          )
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={handleClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            variant="gradient"
            loading={submitting}
            disabled={!isIdentityVerified || !pinsEntered || pinsMismatch}
          >
            {mode === 'reactivate' ? 'Reactivate Card & Set New PIN' : 'Save New PIN'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
