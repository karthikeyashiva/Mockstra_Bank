import { useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { KeyRound, Lock, Mail, ShieldCheck } from 'lucide-react';
import {
  AlertBanner,
  Button,
  Input,
  PasswordInput,
  PasswordStrengthBar,
  PinBoxes,
  StepNumberBadge,
} from '@/components';
import { useToast } from '@/context/ToastContext';
import { EntryLayout } from '@/layouts/EntryLayout';
import { type OtpDeliveryState, type RecoveryQuestionNumber } from '@/types';
import { ApiRequestError } from '@/services/apiClient';
import { authService } from '@/services/authService';
import { emailService } from '@/services/emailService';
import { emailSchema, otpSchema, strongPasswordSchema } from '@/utils/validation';

/** Screen 8: Forgot Password with Brevo SMTP OTP primary + 3 recovery questions fallback. */
export function ForgotPasswordPage() {
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const [email, setEmail] = useState('');
  const [otp, setOtp] = useState('');
  const [otpState, setOtpState] = useState<OtpDeliveryState>('idle');
  const [otpMessage, setOtpMessage] = useState<string | null>(null);
  const [otpVerified, setOtpVerified] = useState(false);
  const [resetToken, setResetToken] = useState<string | null>(null);
  const [verifyingOtp, setVerifyingOtp] = useState(false);
  const [cooldownSec, setCooldownSec] = useState(0);

  const [recoveryUnlocked, setRecoveryUnlocked] = useState(false);
  const [fallbackQuestions, setFallbackQuestions] = useState<
    Array<{ questionNumber: RecoveryQuestionNumber; questionText: string }>
  >([]);
  const [selectedMode, setSelectedMode] = useState<'otp' | 'recovery_questions'>('otp');
  const [answers, setAnswers] = useState<Record<RecoveryQuestionNumber, string>>({
    1: '',
    2: '',
    3: '',
  });

  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (cooldownSec <= 0) return;
    const t = window.setInterval(() => setCooldownSec((s) => Math.max(0, s - 1)), 1000);
    return () => window.clearInterval(t);
  }, [cooldownSec]);

  const handleSendOtp = async () => {
    setErrorMsg(null);
    setOtpVerified(false);
    setResetToken(null);
    setOtp('');
    const parsedEmail = emailSchema.safeParse(email);
    if (!parsedEmail.success) {
      setErrorMsg(parsedEmail.error.issues[0]?.message ?? 'Enter a valid email address.');
      return;
    }

    setOtpState('sending');
    setOtpMessage('OTP Sending...');
    try {
      const opts = await authService.getForgotPasswordOptions(parsedEmail.data);
      if (opts.fallbackAvailable && opts.questions.length === 3) {
        setRecoveryUnlocked(true);
        setFallbackQuestions(opts.questions);
        setSelectedMode('recovery_questions');
        setOtpState('rate_limited');
        setOtpMessage(
          'Daily OTP limit reached for this email. Complete all three Recovery Questions below to reset your password.'
        );
        return;
      }

      const res = await emailService.sendOtp({
        email: parsedEmail.data,
        purpose: 'forgot_password',
      });
      setOtpState('smtp_accepted');
      setOtpMessage(res.message || 'If an account exists for this email, a verification OTP has been sent.');
      setCooldownSec(res.resendCooldownSeconds || 60);
    } catch (err) {
      if (err instanceof ApiRequestError && err.code === 'OTP_DAILY_LIMIT_REACHED') {
        const retrySec = Number(err.details?.retryAfterSeconds ?? 0);
        if (retrySec > 0) setCooldownSec(retrySec);
        try {
          const postOpts = await authService.getForgotPasswordOptions(parsedEmail.data);
          if (postOpts.fallbackAvailable && postOpts.questions.length === 3) {
            setRecoveryUnlocked(true);
            setFallbackQuestions(postOpts.questions);
            setSelectedMode('recovery_questions');
          }
        } catch {
          // keep neutral
        }
        setOtpState('rate_limited');
        setOtpMessage(err.message);
      } else if (err instanceof ApiRequestError && (err.code === 'OTP_COOLDOWN' || err.code === 'OTP_HOURLY_LIMIT_REACHED')) {
        setOtpState('rate_limited');
        const retrySec = Number(err.details?.retryAfterSeconds ?? 0);
        if (retrySec > 0) setCooldownSec(retrySec);
        setOtpMessage(err.message);
      } else {
        setOtpState('delivery_failed');
        setOtpMessage(err instanceof ApiRequestError ? err.message : 'Email Delivery Failed.');
      }
    }
  };

  const handleConfirmOtp = async () => {
    setErrorMsg(null);
    const parsedEmail = emailSchema.safeParse(email);
    const parsedOtp = otpSchema.safeParse(otp);
    if (!parsedEmail.success) {
      setErrorMsg('Enter your registered email address.');
      return;
    }
    if (!parsedOtp.success) {
      setOtpState('invalid');
      setOtpMessage('Enter the 6-digit OTP sent to your registered email.');
      return;
    }

    setVerifyingOtp(true);
    try {
      const res = await emailService.verifyOtp({
        email: parsedEmail.data,
        otp: parsedOtp.data,
        purpose: 'forgot_password',
      });
      if (!res.verified || !res.resetToken) {
        setOtpVerified(false);
        setResetToken(null);
        setOtpState('invalid');
        setOtpMessage('Password reset authorization could not be issued. Please request a new OTP.');
        return;
      }
      setResetToken(res.resetToken);
      setOtpVerified(true);
      setOtpState('verified');
      setOtpMessage('Email OTP Verified Successfully.');
    } catch (err) {
      setOtpVerified(false);
      setResetToken(null);
      if (err instanceof ApiRequestError) {
        if (err.code === 'OTP_EXPIRED') {
          setOtpState('expired');
          setOtpMessage('OTP expired. Request a new OTP.');
        } else if (err.code === 'OTP_REUSED') {
          setOtpState('invalid');
          setOtpMessage('This OTP has already been used. Request a new OTP.');
        } else if (err.code === 'OTP_INVALIDATED') {
          setOtpState('invalid');
          setOtpMessage('This OTP was superseded or invalidated. Request a new OTP.');
        } else if (err.code === 'EMAIL_NOT_REGISTERED') {
          setOtpState('delivery_failed');
          setOtpMessage(err.message);
        } else {
          setOtpState('invalid');
          setOtpMessage(err.message || 'Incorrect OTP. Please enter the correct OTP.');
        }
      } else {
        setOtpState('invalid');
        setOtpMessage('OTP verification failed.');
      }
    } finally {
      setVerifyingOtp(false);
    }
  };

  const handleResetSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);

    const parsedEmail = emailSchema.safeParse(email);
    if (!parsedEmail.success) {
      setErrorMsg(parsedEmail.error.issues[0]?.message ?? 'Enter a valid email address.');
      return;
    }

    const parsedPw = strongPasswordSchema.safeParse(newPassword);
    if (!parsedPw.success) {
      setErrorMsg(parsedPw.error.issues[0]?.message ?? 'Password does not meet security rules.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setErrorMsg('Create Password and Confirm Password do not match.');
      return;
    }

    if (selectedMode === 'otp') {
      if (!otpVerified || !resetToken) {
        setErrorMsg('Verify and Confirm the 6-digit Email OTP before resetting your password.');
        return;
      }
    } else if (!answers[1].trim() || !answers[2].trim() || !answers[3].trim()) {
      setErrorMsg('All three recovery question answers are required.');
      return;
    }

    setSubmitting(true);
    try {
      const { message } = await authService.resetPassword({
        email: parsedEmail.data,
        verificationMode: selectedMode,
        resetToken: selectedMode === 'otp' ? resetToken ?? undefined : undefined,
        recoveryAnswers:
          selectedMode === 'recovery_questions'
            ? [
                { questionNumber: 1, answer: answers[1].trim() },
                { questionNumber: 2, answer: answers[2].trim() },
                { questionNumber: 3, answer: answers[3].trim() },
              ]
            : undefined,
        newPassword,
        confirmPassword,
      });
      pushToast('success', message || 'Password updated. Please sign in.');
      navigate('/sign-in', { replace: true });
    } catch (err) {
      if (
        err instanceof ApiRequestError &&
        [
          'RESET_AUTH_MISSING',
          'RESET_AUTH_INVALID',
          'RESET_AUTH_EXPIRED',
          'RESET_AUTH_REUSED',
          'RESET_AUTH_REVOKED',
          'RESET_AUTH_CUSTOMER_MISMATCH',
        ].includes(err.code)
      ) {
        setOtpVerified(false);
        setResetToken(null);
        setOtp('');
        setOtpState(err.code === 'RESET_AUTH_EXPIRED' ? 'expired' : 'invalid');
        setOtpMessage('Please request and confirm a new Email OTP to continue.');
      }
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Password recovery failed.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <EntryLayout
      showBankHeader
      pillLabel="Forgot Password"
      pillIcon={<KeyRound size={15} />}
      maxWidthClass="max-w-2xl"
    >
      <form
        onSubmit={handleResetSubmit}
        noValidate
        className="mockstra-surface-card w-full space-y-6 p-5 sm:p-8"
      >
        {errorMsg && <AlertBanner tone="error" title="Recovery Error" message={errorMsg} />}

        {/* Step 1: Email Verification */}
        <section className="space-y-3">
          <div className="flex items-center gap-2.5">
            <StepNumberBadge step={1} />
            <h2 className="text-sm font-bold text-mockstra-ink">Email Verification</h2>
          </div>

          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex-1">
              <Input
                label="Registered Email"
                type="email"
                placeholder="Enter email address"
                leftIcon={<Mail size={16} />}
                value={email}
                onChange={(e) => {
                  const next = e.target.value;
                  setEmail(next);
                  if (
                    next !== email &&
                    (otpVerified ||
                      resetToken ||
                      otpState !== 'idle' ||
                      recoveryUnlocked ||
                      cooldownSec > 0)
                  ) {
                    setOtpVerified(false);
                    setResetToken(null);
                    setOtp('');
                    setOtpState('idle');
                    setOtpMessage(null);
                    setCooldownSec(0);
                    setRecoveryUnlocked(false);
                    setFallbackQuestions([]);
                    setAnswers({ 1: '', 2: '', 3: '' });
                    setSelectedMode('otp');
                  }
                }}
                required
              />
            </div>
            <Button
              variant="gradient"
              size="md"
              onClick={handleSendOtp}
              loading={otpState === 'sending'}
              disabled={cooldownSec > 0}
            >
              {cooldownSec > 0 ? `Resend (${cooldownSec}s)` : 'Send OTP'}
            </Button>
          </div>

          {otpMessage &&
            otpState !== 'verified' &&
            otpState !== 'invalid' &&
            otpState !== 'expired' && (
              <AlertBanner
                tone={
                  otpState === 'smtp_accepted'
                    ? 'info'
                    : otpState === 'rate_limited'
                      ? 'warning'
                      : otpState === 'delivery_failed'
                        ? 'error'
                        : 'info'
                }
                message={otpMessage}
              />
            )}

          {selectedMode === 'otp' && (
            <div className="pt-1">
              <PinBoxes
                length={6}
                masked={false}
                label="PIN (6-digit Email Verification OTP)"
                value={otp}
                onChange={setOtp}
                disabled={otpVerified}
                ariaPrefix="OTP digit"
              />
              <div className="mt-3 flex items-center gap-2">
                <Button
                  variant="gradient"
                  size="sm"
                  onClick={handleConfirmOtp}
                  loading={verifyingOtp}
                  disabled={otpVerified || otp.length !== 6}
                >
                  Confirm
                </Button>
              </div>
              {(otpState === 'invalid' || otpState === 'expired') && otpMessage && (
                <p role="alert" className="mt-2 text-xs font-bold text-mockstra-danger">
                  {otpMessage}
                </p>
              )}
              {otpState === 'verified' && (
                <p role="status" className="mt-2 text-xs font-bold text-mockstra-success">
                  Email OTP Verified Successfully.
                </p>
              )}
            </div>
          )}
        </section>

        {/* Step 2: New Password */}
        {(otpVerified || selectedMode === 'recovery_questions') && (
        <section className="space-y-3">
          <div className="flex items-center gap-2.5">
            <StepNumberBadge step={2} />
            <h2 className="text-sm font-bold text-mockstra-ink">Password</h2>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <PasswordInput
                label="Create Password"
                placeholder="Create Password"
                leftIcon={<Lock size={16} />}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                required
              />
              <PasswordStrengthBar password={newPassword} />
            </div>
            <div>
              <PasswordInput
                label="Confirm Password"
                placeholder="Confirm Password"
                leftIcon={<Lock size={16} />}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                error={
                  confirmPassword && newPassword !== confirmPassword
                    ? 'Passwords do not match.'
                    : undefined
                }
                required
              />
            </div>
          </div>
        </section>
        )}

        {/* Step 3: Enrolled Recovery Questions (shown ONLY when unlocked via verified quota fallback) */}
        {recoveryUnlocked && fallbackQuestions.length === 3 && (
          <section className="space-y-3">
            <div className="flex items-center gap-2.5">
              <StepNumberBadge step={3} />
              <div className="flex flex-1 items-center justify-between rounded-full bg-mockstra-gradient-h px-4 py-1.5 text-mockstra-ink shadow-soft">
                <span className="text-xs font-extrabold uppercase tracking-wide">
                  Recovery Questions
                </span>
                <span className="inline-flex items-center gap-1 text-[11px] font-semibold">
                  <ShieldCheck size={13} />
                  Enrolled Fallback Unlocked
                </span>
              </div>
            </div>

            <div className="space-y-2.5">
              {fallbackQuestions.map((qItem) => (
                <div
                  key={qItem.questionNumber}
                  className="grid grid-cols-1 items-center gap-2 sm:grid-cols-[44px_1fr_1fr]"
                >
                  <span className="inline-flex h-9 items-center justify-center rounded-xl bg-mockstra-gradient text-xs font-extrabold text-mockstra-ink shadow-soft">
                    Q{qItem.questionNumber}
                  </span>
                  <div className="rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-2 text-xs font-semibold text-mockstra-ink">
                    Q{qItem.questionNumber}. {qItem.questionText}
                  </div>
                  <Input
                    placeholder="Answer"
                    aria-label={`Answer for recovery question ${qItem.questionNumber}`}
                    value={answers[qItem.questionNumber]}
                    onChange={(e) =>
                      setAnswers((prev) => ({
                        ...prev,
                        [qItem.questionNumber]: e.target.value,
                      }))
                    }
                  />
                </div>
              ))}
            </div>
          </section>
        )}

        <div className="flex flex-col items-center gap-3 pt-2">
          <Button type="submit" variant="gradient" size="lg" loading={submitting} className="min-w-[180px]">
            DONE
          </Button>
          <Link to="/sign-in" className="text-xs font-semibold text-mockstra-secondary hover:text-mockstra-ink">
            Return to Sign In
          </Link>
        </div>
      </form>
    </EntryLayout>
  );
}
