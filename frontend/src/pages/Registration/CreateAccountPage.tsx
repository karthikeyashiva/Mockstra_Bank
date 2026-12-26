import { useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  CheckCircle2,
  FilePenLine,
  FileText,
  Lock,
  Mail,
  Phone,
  ShieldCheck,
  User,
} from 'lucide-react';
import {
  AlertBanner,
  Button,
  Checkbox,
  Input,
  PasswordInput,
  PasswordStrengthBar,
  PhotoPdfUploader,
  PinBoxes,
  Select,
  SignaturePad,
  StepNumberBadge,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useRegistration } from '@/context/RegistrationContext';
import { useToast } from '@/context/ToastContext';
import { EntryLayout } from '@/layouts/EntryLayout';
import { ApiRequestError } from '@/services/apiClient';
import { authService } from '@/services/authService';
import { emailService } from '@/services/emailService';
import {
  GENDER_OPTIONS,
  RECOVERY_QUESTIONS,
  type AddressFields,
  type Gender,
  type OtpDeliveryState,
  type RecoveryQuestionNumber,
} from '@/types';
import { emailSchema, otpSchema } from '@/utils/validation';
import {
  dataUrlToBlob,
  syncAndSubmitRegistration,
} from './registrationHelpers';

export interface CreateAccountPageProps {
  mode?: 'create' | 'modify';
}

const ADDRESS_FIELD_META: Array<{ key: keyof AddressFields; placeholder: string }> = [
  { key: 'houseNumber', placeholder: 'House Number' },
  { key: 'streetArea', placeholder: 'Street / Area' },
  { key: 'city', placeholder: 'City' },
  { key: 'district', placeholder: 'District' },
  { key: 'state', placeholder: 'State' },
];

/** Screens 4 & 6: Customer Registration Form & Modify Registration Details. */
export function CreateAccountPage({ mode = 'create' }: CreateAccountPageProps) {
  const navigate = useNavigate();
  const { applyAuthenticatedSession } = useAuth();
  const { pushToast } = useToast();
  const {
    form,
    updateField,
    updateCurrentAddressField,
    updatePermanentAddressField,
    setSameAsCurrentAddress,
    updateRecoveryAnswer,
    setSignatureMode,
    ensureSessionToken,
    resetRegistration,
  } = useRegistration();

  const [otpState, setOtpState] = useState<OtpDeliveryState>(
    form.emailVerified ? 'verified' : 'idle'
  );
  const [otpMessage, setOtpMessage] = useState<string | null>(
    form.emailVerified ? 'Email Verified via Brevo OTP.' : null
  );
  const [cooldownSec, setCooldownSec] = useState(0);
  const [verifyingOtp, setVerifyingOtp] = useState(false);
  const [mediaBusy, setMediaBusy] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // If returning in Modify mode with a configured password, allow leaving inputs blank to keep it,
  // or typing a new password + confirmation cleanly without displaying the existing password value.
  const [modifyPasswordDraft, setModifyPasswordDraft] = useState('');
  const [modifyConfirmDraft, setModifyConfirmDraft] = useState('');

  useEffect(() => {
    if (form.emailVerified) {
      setOtpState('verified');
      setOtpMessage('Email Verified');
    } else if (otpState === 'verified') {
      setOtpState('idle');
      setOtpMessage('Email changed — please verify the new email with a fresh OTP.');
    }
  }, [form.emailVerified, otpState]);

  useEffect(() => {
    if (cooldownSec <= 0) return;
    const timer = window.setInterval(() => {
      setCooldownSec((s) => Math.max(0, s - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSec]);

  const handleImageSelected = async (file: File, previewUrl: string) => {
    setErrorMsg(null);
    updateField('profilePhotoPreviewUrl', previewUrl);
    updateField('profilePhotoName', file.name);
    updateField('profilePhotoMime', file.type);

    setMediaBusy(true);
    try {
      const token = await ensureSessionToken();
      await authService.uploadRegistrationMedia({
        registrationSessionToken: token,
        mediaKind: 'photo',
        file,
        filename: file.name,
      });
    } catch (err) {
      updateField('profilePhotoPreviewUrl', null);
      updateField('profilePhotoName', null);
      updateField('profilePhotoMime', null);
      setErrorMsg(
        err instanceof ApiRequestError
          ? err.message
          : 'Failed to store profile photo in registration draft.'
      );
    } finally {
      setMediaBusy(false);
    }
  };

  const handleImageRemoved = async () => {
    updateField('profilePhotoPreviewUrl', null);
    updateField('profilePhotoName', null);
    updateField('profilePhotoMime', null);
    if (!form.registrationSessionToken) return;
    try {
      await authService.uploadRegistrationMedia({
        registrationSessionToken: form.registrationSessionToken,
        mediaKind: 'photo',
        remove: true,
      });
    } catch {
      // Removal in draft state still clears local selection cleanly.
    }
  };

  const handlePdfSelected = async (file: File) => {
    setErrorMsg(null);
    updateField('pdfAttachmentName', file.name);
    updateField('pdfAttachmentSize', file.size);

    setMediaBusy(true);
    try {
      const token = await ensureSessionToken();
      await authService.uploadRegistrationMedia({
        registrationSessionToken: token,
        mediaKind: 'pdf',
        file,
        filename: file.name,
      });
    } catch (err) {
      updateField('pdfAttachmentName', null);
      updateField('pdfAttachmentSize', null);
      setErrorMsg(
        err instanceof ApiRequestError
          ? err.message
          : 'Failed to store PDF document in registration draft.'
      );
    } finally {
      setMediaBusy(false);
    }
  };

  const handlePdfRemoved = async () => {
    updateField('pdfAttachmentName', null);
    updateField('pdfAttachmentSize', null);
    if (!form.registrationSessionToken) return;
    try {
      await authService.uploadRegistrationMedia({
        registrationSessionToken: form.registrationSessionToken,
        mediaKind: 'pdf',
        remove: true,
      });
    } catch {
      // Local removal stays clean.
    }
  };

  const handleSendOtp = async () => {
    setErrorMsg(null);
    const parsedEmail = emailSchema.safeParse(form.email);
    if (!parsedEmail.success) {
      setErrorMsg(parsedEmail.error.issues[0]?.message ?? 'Enter a valid email address.');
      return;
    }

    setOtpState('sending');
    setOtpMessage('OTP Sending...');
    try {
      const token = await ensureSessionToken();
      const res = await emailService.sendOtp({
        email: parsedEmail.data,
        purpose: 'registration',
        registrationSessionToken: token,
      });
      setOtpState('smtp_accepted');
      setOtpMessage(res.message || 'OTP Sent Successfully');
      setCooldownSec(res.resendCooldownSeconds || 60);
    } catch (err) {
      const msg = err instanceof ApiRequestError ? err.message : 'Email Delivery Failed';
      if (err instanceof ApiRequestError && err.code === 'OTP_COOLDOWN') {
        setOtpState('rate_limited');
        const retrySec = Number(err.details?.retryAfterSeconds ?? 0);
        if (retrySec > 0) setCooldownSec(retrySec);
      } else {
        setOtpState('delivery_failed');
      }
      setOtpMessage(msg);
    }
  };

  const handleVerifyOtp = async () => {
    setErrorMsg(null);
    const parsedEmail = emailSchema.safeParse(form.email);
    if (!parsedEmail.success) {
      setErrorMsg('Enter a valid email address before verifying OTP.');
      return;
    }
    const parsedOtp = otpSchema.safeParse(form.otpCode);
    if (!parsedOtp.success) {
      setOtpState('invalid');
      setOtpMessage('Invalid OTP — enter the 6-digit numeric PIN from your email.');
      return;
    }

    setVerifyingOtp(true);
    try {
      const token = await ensureSessionToken();
      const res = await emailService.verifyOtp({
        email: parsedEmail.data,
        otp: parsedOtp.data,
        purpose: 'registration',
        registrationSessionToken: token,
      });
      updateField('emailVerified', Boolean(res.verified));
      updateField('emailVerifiedAt', res.verifiedAt);
      setOtpState('verified');
      setOtpMessage(res.message || 'Email Verified');
    } catch (err) {
      const code = err instanceof ApiRequestError ? err.code : '';
      if (code === 'OTP_EXPIRED') {
        setOtpState('expired');
        setOtpMessage('OTP Expired — click Verify Mail to request a fresh code.');
      } else {
        setOtpState('invalid');
        setOtpMessage(err instanceof ApiRequestError ? err.message : 'Invalid OTP');
      }
    } finally {
      setVerifyingOtp(false);
    }
  };

  const handleSignatureSave = async (dataUrl: string, filename?: string) => {
    setErrorMsg(null);
    const sigName = filename || `${form.signatureType}-signature.png`;
    updateField('signatureImagePreviewUrl', dataUrl);
    updateField('signatureImageName', sigName);

    try {
      const token = await ensureSessionToken();
      const blob = dataUrlToBlob(dataUrl);
      await authService.uploadRegistrationMedia({
        registrationSessionToken: token,
        mediaKind: 'signature',
        signatureType: form.signatureType === 'upload' ? 'upload' : 'draw',
        file: blob,
        filename: sigName,
      });
    } catch (err) {
      setErrorMsg(
        err instanceof ApiRequestError
          ? err.message
          : 'Failed to store signature image.'
      );
    }
  };

  const handleSignatureClear = async () => {
    updateField('signatureTypedText', '');
    updateField('signatureImagePreviewUrl', null);
    updateField('signatureImageName', null);
    if (!form.registrationSessionToken) return;
    try {
      await authService.uploadRegistrationMedia({
        registrationSessionToken: form.registrationSessionToken,
        mediaKind: 'signature',
        remove: true,
      });
    } catch {
      // Ignore cleanup error when draft signature wasn't saved yet.
    }
  };

  const applyModifyPasswordIfEntered = () => {
    if (mode !== 'modify') return form;
    if (!modifyPasswordDraft && !modifyConfirmDraft && form.passwordConfigured) {
      return form;
    }
    updateField('password', modifyPasswordDraft);
    updateField('confirmPassword', modifyConfirmDraft);
    return {
      ...form,
      password: modifyPasswordDraft,
      confirmPassword: modifyConfirmDraft,
      passwordConfigured: Boolean(
        modifyPasswordDraft && modifyPasswordDraft === modifyConfirmDraft
      ),
    };
  };

  const handleReviewDetails = () => {
    setErrorMsg(null);
    applyModifyPasswordIfEntered();
    navigate('/register/review');
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    const effectiveForm = applyModifyPasswordIfEntered();

    setSubmitting(true);
    try {
      const { data, message } = await syncAndSubmitRegistration(effectiveForm, ensureSessionToken);
      await applyAuthenticatedSession(data);
      resetRegistration();
      pushToast(
        'success',
        `${message || 'Account created.'} Account ${data.accountNumber} (${data.mockIfscCode}) is Active.`,
        'Registration Complete'
      );
      navigate('/dashboard', { replace: true });
    } catch (err) {
      const msg =
        err instanceof ApiRequestError || err instanceof Error
          ? err.message
          : 'Could not complete registration.';
      setErrorMsg(msg);
    } finally {
      setSubmitting(false);
    }
  };

  const isModify = mode === 'modify';
  const activePasswordValue = isModify ? modifyPasswordDraft : form.password;
  const activeConfirmValue = isModify ? modifyConfirmDraft : form.confirmPassword;

  return (
    <EntryLayout
      showBankHeader
      pillLabel={isModify ? 'Modify Details' : 'Create Account Form'}
      pillIcon={isModify ? <FilePenLine size={15} /> : <FileText size={15} />}
      maxWidthClass="max-w-3xl"
    >
      <form
        onSubmit={handleSubmit}
        noValidate
        className="w-full space-y-5"
      >
        <div className="mockstra-surface-card space-y-5 p-5 sm:p-8">
          {errorMsg && <AlertBanner tone="error" title="Registration Check" message={errorMsg} />}

          {/* Section A: Upload Photo / PDF */}
          <div className="flex flex-col items-center">
            <PhotoPdfUploader
              profilePhotoPreviewUrl={form.profilePhotoPreviewUrl}
              profilePhotoName={form.profilePhotoName}
              gender={form.gender}
              pdfAttachmentName={form.pdfAttachmentName}
              pdfAttachmentSize={form.pdfAttachmentSize}
              onImageSelected={handleImageSelected}
              onImageRemoved={handleImageRemoved}
              onPdfSelected={handlePdfSelected}
              onPdfRemoved={handlePdfRemoved}
            />
            {mediaBusy && (
              <p className="mt-1.5 text-xs font-medium text-mockstra-muted">
                Uploading attachment securely...
              </p>
            )}
          </div>

          {/* Step 1: Personal Name */}
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
            <div className="mt-1.5 shrink-0">
              <StepNumberBadge step={1} />
            </div>
            <div className="grid flex-1 gap-3 sm:grid-cols-3">
              <Input
                placeholder="First Name"
                aria-label="First Name"
                value={form.firstName}
                onChange={(e) => updateField('firstName', e.target.value)}
                required
              />
              <Input
                placeholder="Middle Name"
                aria-label="Middle Name"
                value={form.middleName}
                onChange={(e) => updateField('middleName', e.target.value)}
              />
              <Input
                placeholder="Last Name"
                aria-label="Last Name"
                value={form.lastName}
                onChange={(e) => updateField('lastName', e.target.value)}
                required
              />
            </div>
          </div>

          {/* Step 2 & 3: Gender + Date of Birth + Optional Mobile */}
          <div className="grid gap-4 sm:grid-cols-12 sm:items-start">
            <div className="flex items-start gap-3 sm:col-span-5">
              <div className="mt-1.5 shrink-0">
                <StepNumberBadge step={2} />
              </div>
              <div className="flex-1">
                <Select
                  aria-label="Gender"
                  placeholder="Gender"
                  value={form.gender}
                  onChange={(e) => updateField('gender', e.target.value as Gender | '')}
                  options={GENDER_OPTIONS.map((opt) => ({
                    value: opt.value,
                    label: opt.label,
                  }))}
                  required
                />
              </div>
            </div>

            <div className="flex items-start gap-3 sm:col-span-7">
              <div className="mt-1.5 shrink-0">
                <StepNumberBadge step={3} />
              </div>
              <div className="flex flex-1 items-start gap-1.5">
                <div className="flex-1 text-center">
                  <Input
                    placeholder="DD"
                    aria-label="Birth Day"
                    inputMode="numeric"
                    maxLength={2}
                    value={form.dobDay}
                    onChange={(e) =>
                      updateField('dobDay', e.target.value.replace(/\D/g, '').slice(0, 2))
                    }
                  />
                  <span className="mt-1 block text-[11px] font-medium text-mockstra-muted">Day</span>
                </div>
                <span className="pt-2.5 text-sm font-bold text-mockstra-muted">/</span>
                <div className="flex-1 text-center">
                  <Input
                    placeholder="MM"
                    aria-label="Birth Month"
                    inputMode="numeric"
                    maxLength={2}
                    value={form.dobMonth}
                    onChange={(e) =>
                      updateField('dobMonth', e.target.value.replace(/\D/g, '').slice(0, 2))
                    }
                  />
                  <span className="mt-1 block text-[11px] font-medium text-mockstra-muted">Mon</span>
                </div>
                <span className="pt-2.5 text-sm font-bold text-mockstra-muted">/</span>
                <div className="flex-[1.35] text-center">
                  <Input
                    placeholder="YYYY"
                    aria-label="Birth Year"
                    inputMode="numeric"
                    maxLength={4}
                    value={form.dobYear}
                    onChange={(e) =>
                      updateField('dobYear', e.target.value.replace(/\D/g, '').slice(0, 4))
                    }
                  />
                  <span className="mt-1 block text-[11px] font-medium text-mockstra-muted">Year</span>
                </div>
              </div>
            </div>
          </div>

          <div className="sm:pl-10">
            <Input
              label="Mobile Number (Optional)"
              placeholder="Enter phone number (optional)"
              leftIcon={<Phone size={15} />}
              value={form.mobileNumber}
              onChange={(e) => updateField('mobileNumber', e.target.value)}
            />
          </div>

          {/* Step 4: Real Brevo Email Verification */}
          <div className="space-y-2.5">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
              <div className="sm:pt-2">
                <StepNumberBadge step={4} />
              </div>
              <div className="flex min-w-0 flex-1 flex-col gap-2.5 sm:flex-row sm:flex-wrap sm:items-center">
                <div className="relative min-w-0 flex-1 sm:min-w-[220px]">
                  <Input
                    type="email"
                    placeholder="Email Address"
                    aria-label="Email Address"
                    leftIcon={<Mail size={15} />}
                    value={form.email}
                    onChange={(e) => updateField('email', e.target.value)}
                    required
                  />
                  {form.emailVerified && (
                    <span
                      title="Email verified"
                      className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-mockstra-success"
                    >
                      <CheckCircle2 size={16} />
                    </span>
                  )}
                </div>
                <Button
                  variant="gradient"
                  size="md"
                  onClick={handleSendOtp}
                  loading={otpState === 'sending'}
                  disabled={cooldownSec > 0}
                  className="shrink-0"
                >
                  {cooldownSec > 0 ? `Resend (${cooldownSec}s)` : 'Verify Mail'}
                </Button>
                <div className="flex flex-wrap items-center gap-2">
                  <PinBoxes
                    length={6}
                    masked={false}
                    value={form.otpCode}
                    onChange={(v) => updateField('otpCode', v)}
                    ariaPrefix="Registration OTP digit"
                  />
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={handleVerifyOtp}
                    loading={verifyingOtp}
                    disabled={form.otpCode.length !== 6}
                  >
                    Confirm
                  </Button>
                </div>
              </div>
            </div>

            {otpMessage && (
              <div className="sm:pl-10">
                <AlertBanner
                  tone={
                    otpState === 'verified'
                      ? 'success'
                      : otpState === 'smtp_accepted'
                        ? 'info'
                        : otpState === 'rate_limited'
                          ? 'warning'
                          : otpState === 'idle'
                            ? 'info'
                            : 'error'
                  }
                  message={otpMessage}
                />
              </div>
            )}
          </div>

          {/* Step 5: Address Details */}
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <StepNumberBadge step={5} />
              <div className="flex-1 rounded-full bg-mockstra-gradient-h px-4 py-1.5 text-center text-xs font-extrabold uppercase tracking-wide text-mockstra-ink shadow-soft">
                Address Details
              </div>
            </div>

            <div className="space-y-3 sm:pl-10">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-bold text-mockstra-ink">Current Details</span>
                <Checkbox
                  label="Same as Current Address"
                  checked={form.sameAsCurrentAddress}
                  onChange={(checked) => setSameAsCurrentAddress(checked)}
                />
              </div>

              <div className="grid gap-2 sm:grid-cols-5">
                {ADDRESS_FIELD_META.map((field) => (
                  <Input
                    key={`cur-${field.key}`}
                    placeholder={field.placeholder}
                    aria-label={`Current ${field.placeholder}`}
                    value={form.currentAddress[field.key]}
                    onChange={(e) => updateCurrentAddressField(field.key, e.target.value)}
                  />
                ))}
              </div>

              <div>
                <span className="mb-1.5 block text-xs font-bold text-mockstra-ink">
                  Permanent Details
                </span>
                <div className="grid gap-2 sm:grid-cols-5">
                  {ADDRESS_FIELD_META.map((field) => (
                    <Input
                      key={`perm-${field.key}`}
                      placeholder={field.placeholder}
                      aria-label={`Permanent ${field.placeholder}`}
                      disabled={form.sameAsCurrentAddress}
                      value={form.permanentAddress[field.key]}
                      onChange={(e) => updatePermanentAddressField(field.key, e.target.value)}
                    />
                  ))}
                </div>
              </div>
            </div>
          </div>

          {/* Step 6: Signature */}
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
            <div className="mt-1.5 shrink-0">
              <StepNumberBadge step={6} />
            </div>
            <div className="flex-1">
              <SignaturePad
                signatureType={form.signatureType}
                typedText={form.signatureTypedText}
                imagePreviewUrl={form.signatureImagePreviewUrl}
                onTypeChange={(m) => setSignatureMode(m)}
                onTypedTextChange={(txt) => updateField('signatureTypedText', txt)}
                onImageSave={handleSignatureSave}
                onClear={handleSignatureClear}
              />
            </div>
          </div>

          {/* Step 7: Password & Security Recovery Questions */}
          <div className="space-y-4 border-t border-mockstra-border/70 pt-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <PasswordInput
                  label="Create Password"
                  placeholder={
                    isModify && form.passwordConfigured
                      ? 'Password saved (leave blank to keep)'
                      : 'Password'
                  }
                  leftIcon={<Lock size={15} />}
                  value={activePasswordValue}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (isModify) {
                      setModifyPasswordDraft(v);
                    } else {
                      updateField('password', v);
                    }
                  }}
                />
                <PasswordStrengthBar password={activePasswordValue} />
                {isModify && form.passwordConfigured && !modifyPasswordDraft && (
                  <p className="mt-1 text-[11px] font-semibold text-mockstra-success">
                    Previously configured password hash retained safely.
                  </p>
                )}
              </div>

              <div>
                <PasswordInput
                  label="Confirm Password"
                  placeholder={
                    isModify && form.passwordConfigured
                      ? 'Leave blank to keep existing'
                      : 'Password'
                  }
                  leftIcon={<Lock size={15} />}
                  value={activeConfirmValue}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (isModify) {
                      setModifyConfirmDraft(v);
                    } else {
                      updateField('confirmPassword', v);
                    }
                  }}
                  error={
                    activeConfirmValue && activePasswordValue !== activeConfirmValue
                      ? 'Passwords do not match.'
                      : undefined
                  }
                />
              </div>
            </div>

            <div className="space-y-2.5">
              <div className="flex items-center gap-2.5">
                <StepNumberBadge step={7} />
                <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-1.5 rounded-2xl bg-mockstra-gradient-h px-4 py-1.5 text-mockstra-ink shadow-soft sm:rounded-full">
                  <span className="text-xs font-extrabold uppercase tracking-wide">
                    Recovery Questions Setup
                  </span>
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold">
                    <ShieldCheck size={13} />
                    Hashed & Salted
                  </span>
                </div>
              </div>

              <div className="space-y-2 sm:pl-10">
                {([1, 2, 3] as RecoveryQuestionNumber[]).map((qNum) => (
                  <div
                    key={qNum}
                    className="grid grid-cols-1 items-center gap-2 sm:grid-cols-[42px_1fr_1fr]"
                  >
                    <span className="inline-flex h-9 items-center justify-center rounded-xl bg-mockstra-gradient text-xs font-extrabold text-mockstra-ink shadow-soft">
                      Q{qNum}
                    </span>
                    <div className="rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-2 text-xs font-semibold text-mockstra-ink">
                      {RECOVERY_QUESTIONS[qNum]}
                    </div>
                    <Input
                      placeholder="Answer"
                      aria-label={`Answer for recovery question ${qNum}`}
                      value={form.recoveryAnswers[qNum]}
                      onChange={(e) => updateRecoveryAnswer(qNum, e.target.value)}
                    />
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* Footer CTA pair */}
        <div className="flex flex-wrap items-center justify-center gap-3.5">
          <Button
            variant="secondary"
            size="lg"
            onClick={handleReviewDetails}
            leftIcon={<User size={16} />}
          >
            Review Details
          </Button>
          <Button
            type="submit"
            variant="gradient"
            size="lg"
            loading={submitting}
          >
            Complete Registration
          </Button>
        </div>

        <p className="text-center text-xs font-medium text-mockstra-muted">
          Already have an account?{' '}
          <Link to="/sign-in" className="font-bold text-mockstra-ink underline">
            Sign In
          </Link>
        </p>
      </form>
    </EntryLayout>
  );
}
