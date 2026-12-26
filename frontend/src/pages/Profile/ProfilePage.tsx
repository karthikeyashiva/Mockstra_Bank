import { useEffect, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { KeyRound, LifeBuoy, Mail, Phone, ShieldAlert, ShieldCheck, User } from 'lucide-react';
import {
  AlertBanner,
  Button,
  Checkbox,
  ConfirmModal,
  Input,
  MaskedSecretBadge,
  Modal,
  PasswordInput,
  PhotoPdfUploader,
  PinBoxes,
  ReviewDocumentCard,
  Select,
  VerifiedEmailBadge,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useNotifications } from '@/context/NotificationContext';
import { useToast } from '@/context/ToastContext';
import { BankingLayout } from '@/layouts/BankingLayout';
import { ApiRequestError, resolveApiUrl } from '@/services/apiClient';
import { customerService, type CustomerRecoveryQuestionItem } from '@/services/customerService';
import { emailService } from '@/services/emailService';
import {
  RECOVERY_QUESTIONS,
  type AddressFields,
  type RecoveryQuestionNumber,
  type SupportCategory,
  type SupportRequestRecord,
} from '@/types';
import { formatIsoDateDisplay, formatTimestampDisplay } from '@/utils/dates';
import { addressSchema, otpSchema } from '@/utils/validation';

const EMPTY_ADDRESS: AddressFields = {
  houseNumber: '',
  streetArea: '',
  city: '',
  district: '',
  state: '',
};

const DEFAULT_RECOVERY_QUESTIONS: CustomerRecoveryQuestionItem[] = (
  [1, 2, 3] as RecoveryQuestionNumber[]
).map((qNum) => ({
  questionNumber: qNum,
  questionText: RECOVERY_QUESTIONS[qNum],
}));

/** Supporting Module: Customer Profile, BLOB Attachments, & Account Security/Reactivation. */
export function ProfilePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { profile, account, refreshAccountData } = useAuth();
  const { refreshNotifications } = useNotifications();
  const { pushToast } = useToast();

  const paramTab = searchParams.get('tab');
  const initialTab =
    paramTab === 'security' ? 'security' : paramTab === 'support' ? 'support' : 'profile';
  const [activeTab, setActiveTab] = useState<'profile' | 'security' | 'support'>(initialTab);

  // Editable Profile State
  const [firstName, setFirstName] = useState('');
  const [middleName, setMiddleName] = useState('');
  const [lastName, setLastName] = useState('');
  const [mobileNumber, setMobileNumber] = useState('');
  const [currentAddress, setCurrentAddress] = useState<AddressFields>(EMPTY_ADDRESS);
  const [sameAsCurrentAddress, setSameAsCurrentAddress] = useState(false);
  const [permanentAddress, setPermanentAddress] = useState<AddressFields>(EMPTY_ADDRESS);
  const [savingProfile, setSavingProfile] = useState(false);
  const [mediaBusy, setMediaBusy] = useState(false);
  const [photoPreviewOpen, setPhotoPreviewOpen] = useState(false);

  // Account Deactivation & Reactivation State
  const [deactivateOpen, setDeactivateOpen] = useState(false);
  const [statusBusy, setStatusBusy] = useState(false);
  const [reactivationMode, setReactivationMode] = useState<'otp' | 'recovery_questions'>('otp');
  const [recoveryUnlocked, setRecoveryUnlocked] = useState(false);
  const [reactivationOtp, setReactivationOtp] = useState('');
  const [otpSending, setOtpSending] = useState(false);
  const [otpNotice, setOtpNotice] = useState<string | null>(null);
  const [cooldownSec, setCooldownSec] = useState(0);
  const [answers, setAnswers] = useState<Record<RecoveryQuestionNumber, string>>({
    1: '',
    2: '',
    3: '',
  });
  const [storedQuestions, setStoredQuestions] = useState<CustomerRecoveryQuestionItem[]>(
    DEFAULT_RECOVERY_QUESTIONS
  );
  const [reEnrollOpen, setReEnrollOpen] = useState(false);
  const [reEnrollPassword, setReEnrollPassword] = useState('');
  const [reEnrollOtp, setReEnrollOtp] = useState('');
  const [reEnrollOtpSending, setReEnrollOtpSending] = useState(false);
  const [reEnrollOtpNotice, setReEnrollOtpNotice] = useState<string | null>(null);
  const [reEnrollCooldownSec, setReEnrollCooldownSec] = useState(0);
  const [reEnrollAnswers, setReEnrollAnswers] = useState<Record<RecoveryQuestionNumber, string>>({
    1: '',
    2: '',
    3: '',
  });
  const [reEnrollBusy, setReEnrollBusy] = useState(false);
  const [reEnrollError, setReEnrollError] = useState<string | null>(null);
  const [reEnrollSuccess, setReEnrollSuccess] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Support Requests state
  const [supportRequests, setSupportRequests] = useState<SupportRequestRecord[]>([]);
  const [supportLoading, setSupportLoading] = useState(false);
  const [supportSubmitting, setSupportSubmitting] = useState(false);
  const [supportCategory, setSupportCategory] = useState<SupportCategory>('general');
  const [supportSubject, setSupportSubject] = useState('');
  const [supportDescription, setSupportDescription] = useState('');

  useEffect(() => {
    const paramTabVal = searchParams.get('tab');
    if (paramTabVal === 'security') setActiveTab('security');
    else if (paramTabVal === 'support') setActiveTab('support');
    else setActiveTab('profile');
  }, [searchParams]);

  useEffect(() => {
    if (activeTab !== 'support') return;
    setSupportLoading(true);
    void customerService
      .listSupportRequests()
      .then(setSupportRequests)
      .catch(() => {})
      .finally(() => setSupportLoading(false));
  }, [activeTab]);

  const isAccountActive = account?.status === 'active';

  useEffect(() => {
    if (activeTab !== 'security') return;
    let active = true;
    void customerService
      .getRecoveryQuestions()
      .then((res) => {
        if (active && res.questions.length === 3) {
          setStoredQuestions(res.questions);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [activeTab]);

  useEffect(() => {
    if (activeTab !== 'security' || isAccountActive) return;
    void customerService
      .getReactivationOptions()
      .then((opts) => {
        if (opts.fallbackAvailable) {
          setRecoveryUnlocked(true);
        }
      })
      .catch(() => {});
  }, [activeTab, isAccountActive]);

  useEffect(() => {
    if (!profile) return;
    setFirstName(profile.firstName);
    setMiddleName(profile.middleName);
    setLastName(profile.lastName);
    setMobileNumber(profile.mobileNumber ?? '');
    setCurrentAddress({
      houseNumber: profile.currentAddress.houseNumber,
      streetArea: profile.currentAddress.streetArea,
      city: profile.currentAddress.city,
      district: profile.currentAddress.district,
      state: profile.currentAddress.state,
    });
    setSameAsCurrentAddress(Boolean(profile.permanentAddress.sameAsCurrent));
    setPermanentAddress({
      houseNumber: profile.permanentAddress.houseNumber,
      streetArea: profile.permanentAddress.streetArea,
      city: profile.permanentAddress.city,
      district: profile.permanentAddress.district,
      state: profile.permanentAddress.state,
    });
  }, [profile]);

  useEffect(() => {
    if (cooldownSec <= 0) return;
    const t = window.setInterval(() => setCooldownSec((s) => Math.max(0, s - 1)), 1000);
    return () => window.clearInterval(t);
  }, [cooldownSec]);

  useEffect(() => {
    if (reEnrollCooldownSec <= 0) return;
    const t = window.setInterval(() => setReEnrollCooldownSec((s) => Math.max(0, s - 1)), 1000);
    return () => window.clearInterval(t);
  }, [reEnrollCooldownSec]);

  const photoUrl = profile?.profilePhotoUrl ? resolveApiUrl(profile.profilePhotoUrl) : null;

  const switchTab = (next: 'profile' | 'security' | 'support') => {
    setActiveTab(next);
    if (next === 'security' || next === 'support') {
      searchParams.set('tab', next);
    } else {
      searchParams.delete('tab');
    }
    setSearchParams(searchParams, { replace: true });
    setErrorMsg(null);
  };

  const handleSubmitSupportRequest = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    if (supportSubject.trim().length < 3 || supportDescription.trim().length < 10) {
      setErrorMsg('Enter a clear subject (3+ chars) and description (10+ chars).');
      return;
    }
    setSupportSubmitting(true);
    try {
      const created = await customerService.createSupportRequest({
        category: supportCategory,
        subject: supportSubject.trim(),
        description: supportDescription.trim(),
      });
      setSupportRequests((prev) => [created, ...prev]);
      setSupportSubject('');
      setSupportDescription('');
      await refreshNotifications();
      pushToast('success', `Support request ${created.requestUid} saved cleanly.`);
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Unable to submit support request.');
    } finally {
      setSupportSubmitting(false);
    }
  };

  const handleCloseSupportRequest = async (uid: string) => {
    setErrorMsg(null);
    try {
      const updated = await customerService.closeSupportRequest(uid);
      setSupportRequests((prev) => prev.map((r) => (r.requestUid === uid ? updated : r)));
      pushToast('info', `Support request ${uid} closed.`);
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Unable to update support request.');
    }
  };

  const handleSaveProfile = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    if (!firstName.trim() || !lastName.trim()) {
      setErrorMsg('First Name and Last Name are required.');
      return;
    }
    const curCheck = addressSchema.safeParse(currentAddress);
    if (!curCheck.success) {
      setErrorMsg(`Current Address: ${curCheck.error.issues[0]?.message ?? 'Incomplete.'}`);
      return;
    }
    const permToUse = sameAsCurrentAddress ? curCheck.data : permanentAddress;
    const permCheck = addressSchema.safeParse(permToUse);
    if (!permCheck.success) {
      setErrorMsg(`Permanent Address: ${permCheck.error.issues[0]?.message ?? 'Incomplete.'}`);
      return;
    }

    setSavingProfile(true);
    try {
      await customerService.updateProfile({
        firstName: firstName.trim(),
        middleName: middleName.trim(),
        lastName: lastName.trim(),
        mobileNumber: mobileNumber.trim() || null,
        currentAddress: curCheck.data,
        sameAsCurrentAddress,
        permanentAddress: permCheck.data,
      });
      await refreshAccountData();
      pushToast('success', 'Customer profile updated in SQLite.');
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Profile update failed.');
    } finally {
      setSavingProfile(false);
    }
  };

  const handleUploadPhoto = async (file: File) => {
    setMediaBusy(true);
    setErrorMsg(null);
    try {
      await customerService.uploadDocument('profile_photo', file);
      await refreshAccountData();
      pushToast('success', 'Profile photo saved.');
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Photo upload failed.');
    } finally {
      setMediaBusy(false);
    }
  };

  const handleRemovePhoto = async () => {
    setMediaBusy(true);
    try {
      await customerService.removeDocument('profile_photo');
      await refreshAccountData();
      pushToast('info', 'Profile photo removed.');
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Failed to remove photo.');
    } finally {
      setMediaBusy(false);
    }
  };

  const handleUploadPdf = async (file: File) => {
    setMediaBusy(true);
    setErrorMsg(null);
    try {
      await customerService.uploadDocument('pdf_attachment', file);
      await refreshAccountData();
      pushToast('success', 'PDF document stored securely.');
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'PDF upload failed.');
    } finally {
      setMediaBusy(false);
    }
  };

  const handleRemovePdf = async () => {
    setMediaBusy(true);
    try {
      await customerService.removeDocument('pdf_attachment');
      await refreshAccountData();
      pushToast('info', 'PDF document removed.');
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Failed to remove PDF.');
    } finally {
      setMediaBusy(false);
    }
  };

  const handleSendReactivationOtp = async () => {
    if (!profile) return;
    setErrorMsg(null);
    setOtpSending(true);
    try {
      const res = await emailService.sendOtp({
        email: profile.email,
        purpose: 'account_reactivation',
      });
      setOtpNotice(res.message || 'OTP Sent Successfully via Brevo SMTP.');
      setCooldownSec(res.resendCooldownSeconds || 60);
    } catch (err) {
      if (err instanceof ApiRequestError && err.code === 'OTP_DAILY_LIMIT_REACHED') {
        setRecoveryUnlocked(true);
        setReactivationMode('recovery_questions');
        setOtpNotice('Daily OTP limit reached. Use your 3 Recovery Questions below.');
      } else if (err instanceof ApiRequestError && err.code === 'OTP_COOLDOWN') {
        const retrySec = Number(err.details?.retryAfterSeconds ?? 0);
        if (retrySec > 0) setCooldownSec(retrySec);
        setOtpNotice(err.message);
      } else {
        setErrorMsg(err instanceof ApiRequestError ? err.message : 'Email Delivery Failed.');
      }
    } finally {
      setOtpSending(false);
    }
  };

  const handleDeactivateAccount = async () => {
    setStatusBusy(true);
    setErrorMsg(null);
    try {
      const { message } = await customerService.changeAccountStatus({
        action: 'deactivate',
        reason: 'Customer requested account deactivation.',
      });
      setDeactivateOpen(false);
      await Promise.all([refreshAccountData(), refreshNotifications()]);
      pushToast('warning', message || 'Bank account deactivated.');
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Account deactivation failed.');
    } finally {
      setStatusBusy(false);
    }
  };

  const handleReactivateAccount = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);

    if (reactivationMode === 'otp' && !otpSchema.safeParse(reactivationOtp).success) {
      setErrorMsg('Enter the 6-digit email OTP sent to your registered email address.');
      return;
    }
    if (
      reactivationMode === 'recovery_questions' &&
      (!answers[1].trim() || !answers[2].trim() || !answers[3].trim())
    ) {
      setErrorMsg('All three recovery question answers are required.');
      return;
    }

    setStatusBusy(true);
    try {
      const { message } = await customerService.changeAccountStatus({
        action: 'reactivate',
        verificationMode: reactivationMode,
        otp: reactivationMode === 'otp' ? reactivationOtp : undefined,
        recoveryAnswers:
          reactivationMode === 'recovery_questions'
            ? [
                { questionNumber: 1, answer: answers[1].trim() },
                { questionNumber: 2, answer: answers[2].trim() },
                { questionNumber: 3, answer: answers[3].trim() },
              ]
            : undefined,
      });
      setReactivationOtp('');
      setAnswers({ 1: '', 2: '', 3: '' });
      await Promise.all([refreshAccountData(), refreshNotifications()]);
      pushToast('success', message || 'Bank account reactivated.');
    } catch (err) {
      setErrorMsg(
        err instanceof ApiRequestError ? err.message : 'Account reactivation failed.'
      );
    } finally {
      setStatusBusy(false);
    }
  };

  const handleSendReEnrollOtp = async () => {
    if (!profile) return;
    setReEnrollError(null);
    setReEnrollSuccess(null);
    setReEnrollOtpSending(true);
    try {
      const res = await emailService.sendOtp({
        email: profile.email,
        purpose: 'account_reactivation',
      });
      setReEnrollOtpNotice(res.message || 'Verification OTP sent to your registered email.');
      setReEnrollCooldownSec(res.resendCooldownSeconds || 60);
    } catch (err) {
      if (err instanceof ApiRequestError && err.code === 'OTP_COOLDOWN') {
        const retrySec = Number(err.details?.retryAfterSeconds ?? 0);
        if (retrySec > 0) setReEnrollCooldownSec(retrySec);
        setReEnrollOtpNotice(err.message);
      } else {
        setReEnrollError(err instanceof ApiRequestError ? err.message : 'Email Delivery Failed.');
      }
    } finally {
      setReEnrollOtpSending(false);
    }
  };

  const handleReenrollRecoveryQuestions = async (e: FormEvent) => {
    e.preventDefault();
    setReEnrollError(null);
    setReEnrollSuccess(null);

    if (!reEnrollPassword) {
      setReEnrollError('Current account password is required.');
      return;
    }
    if (!otpSchema.safeParse(reEnrollOtp).success) {
      setReEnrollError('Enter the 6-digit verification OTP sent to your registered email.');
      return;
    }
    if (
      !reEnrollAnswers[1].trim() ||
      !reEnrollAnswers[2].trim() ||
      !reEnrollAnswers[3].trim()
    ) {
      setReEnrollError('All three recovery question answers are required.');
      return;
    }

    setReEnrollBusy(true);
    try {
      const { data, message } = await customerService.updateRecoveryQuestions({
        currentPassword: reEnrollPassword,
        otp: reEnrollOtp.trim(),
        recoveryAnswers: [
          { questionNumber: 1, answer: reEnrollAnswers[1].trim() },
          { questionNumber: 2, answer: reEnrollAnswers[2].trim() },
          { questionNumber: 3, answer: reEnrollAnswers[3].trim() },
        ],
      });
      if (data.questions.length === 3) {
        setStoredQuestions(data.questions);
      }
      setReEnrollPassword('');
      setReEnrollOtp('');
      setReEnrollOtpNotice(null);
      setReEnrollAnswers({ 1: '', 2: '', 3: '' });
      setReEnrollOpen(false);
      const okMsg = message || 'Recovery questions updated successfully.';
      setReEnrollSuccess(okMsg);
      await Promise.all([refreshAccountData(), refreshNotifications()]);
      pushToast('success', okMsg);
    } catch (err) {
      setReEnrollError(
        err instanceof ApiRequestError
          ? err.message
          : 'Unable to update recovery questions.'
      );
    } finally {
      setReEnrollBusy(false);
    }
  };

  return (
    <BankingLayout>
      <div className="space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <h1 className="text-2xl font-extrabold tracking-tight text-mockstra-ink sm:text-3xl">
              Customer Profile &amp; Security
            </h1>
            <p className="text-sm font-medium text-mockstra-muted">
              Manage your verified Mockstra identity, stored BLOB documents, and account protection.
            </p>
          </div>
          <div className="inline-flex rounded-full border border-mockstra-border bg-white p-1 shadow-soft">
            <button
              type="button"
              onClick={() => switchTab('profile')}
              className={`rounded-full px-4 py-1.5 text-xs font-bold transition ${
                activeTab === 'profile'
                  ? 'bg-mockstra-gradient text-mockstra-ink shadow-soft'
                  : 'text-mockstra-muted hover:text-mockstra-ink'
              }`}
            >
              Profile Details
            </button>
            <button
              type="button"
              onClick={() => switchTab('security')}
              className={`rounded-full px-4 py-1.5 text-xs font-bold transition ${
                activeTab === 'security'
                  ? 'bg-mockstra-gradient text-mockstra-ink shadow-soft'
                  : 'text-mockstra-muted hover:text-mockstra-ink'
              }`}
            >
              Account Security
            </button>
            <button
              type="button"
              onClick={() => switchTab('support')}
              className={`rounded-full px-4 py-1.5 text-xs font-bold transition ${
                activeTab === 'support'
                  ? 'bg-mockstra-gradient text-mockstra-ink shadow-soft'
                  : 'text-mockstra-muted hover:text-mockstra-ink'
              }`}
            >
              Support Requests
            </button>
          </div>
        </header>

        {errorMsg && <AlertBanner tone="error" title="Profile Notice" message={errorMsg} />}

        {activeTab === 'profile' ? (
          <div className="grid gap-6 lg:grid-cols-12">
            {/* Left Column: Photo, PDF & Verified Account Summary */}
            <section className="mockstra-surface-card space-y-5 p-6 lg:col-span-5">
              <div className="flex flex-col items-center">
                <PhotoPdfUploader
                  profilePhotoPreviewUrl={photoUrl}
                  profilePhotoName={profile?.profilePhotoUrl ? 'Profile Photo' : null}
                  gender={profile?.gender}
                  pdfAttachmentName={profile?.pdfAttachment?.originalFilename ?? null}
                  pdfAttachmentSize={profile?.pdfAttachment?.byteSize ?? null}
                  onImageSelected={(f) => void handleUploadPhoto(f)}
                  onImageRemoved={() => void handleRemovePhoto()}
                  onPdfSelected={(f) => void handleUploadPdf(f)}
                  onPdfRemoved={() => void handleRemovePdf()}
                  onImagePreview={() => setPhotoPreviewOpen(true)}
                />
                {mediaBusy && (
                  <p className="mt-1.5 text-xs font-medium text-mockstra-muted">
                    Syncing attachment with SQLite BLOB storage...
                  </p>
                )}
              </div>

              {profile?.pdfAttachment && (
                <div className="space-y-2">
                  <ReviewDocumentCard
                    filename={profile.pdfAttachment.originalFilename}
                    byteSize={profile.pdfAttachment.byteSize}
                  />
                  <Button
                    variant="secondary"
                    size="sm"
                    fullWidth
                    onClick={() =>
                      void customerService.downloadDocument(
                        profile.pdfAttachment!.id,
                        profile.pdfAttachment!.originalFilename
                      )
                    }
                  >
                    Download Stored PDF
                  </Button>
                </div>
              )}

              <div className="space-y-2.5 border-t border-mockstra-border/70 pt-4 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-mockstra-muted">Full Name</span>
                  <span className="font-bold text-mockstra-ink">{profile?.fullName ?? '—'}</span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-mockstra-muted">Email</span>
                  <span className="inline-flex items-center gap-1.5 font-bold text-mockstra-ink">
                    {profile?.email ?? '—'}
                    <VerifiedEmailBadge verified={Boolean(profile?.emailVerified)} />
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-mockstra-muted">Phone Number</span>
                  <span className="font-bold text-mockstra-ink">
                    {profile?.mobileNumber || 'Not supplied'}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-mockstra-muted">Gender</span>
                  <span className="font-bold text-mockstra-ink">{profile?.gender ?? '—'}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-mockstra-muted">Date of Birth / Age</span>
                  <span className="font-bold text-mockstra-ink">
                    {profile?.dateOfBirth ? `${formatIsoDateDisplay(profile.dateOfBirth)} (${profile.age} yrs)` : '—'}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-mockstra-muted">Account Number</span>
                  <span className="font-mono font-bold text-mockstra-ink">
                    {account?.accountNumber ?? '—'}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-mockstra-muted">Mock IFSC Code</span>
                  <span className="font-mono font-bold text-mockstra-ink">
                    {account?.mockIfscCode ?? '—'}
                  </span>
                </div>
              </div>
            </section>

            {/* Right Column: Update Contact & Address Details */}
            <form
              onSubmit={handleSaveProfile}
              className="mockstra-surface-card space-y-5 p-6 lg:col-span-7"
            >
              <h2 className="text-lg font-extrabold text-mockstra-ink">
                Update Personal &amp; Address Details
              </h2>

              <div className="grid gap-3 sm:grid-cols-3">
                <Input
                  label="First Name"
                  leftIcon={<User size={14} />}
                  value={firstName}
                  onChange={(e) => setFirstName(e.target.value)}
                />
                <Input
                  label="Middle Name"
                  value={middleName}
                  onChange={(e) => setMiddleName(e.target.value)}
                />
                <Input
                  label="Last Name"
                  value={lastName}
                  onChange={(e) => setLastName(e.target.value)}
                />
              </div>

              <Input
                label="Phone Number"
                placeholder="Optional phone number"
                leftIcon={<Phone size={14} />}
                value={mobileNumber}
                onChange={(e) => setMobileNumber(e.target.value)}
              />

              <div className="space-y-3 border-t border-mockstra-border/70 pt-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-extrabold uppercase tracking-wide text-mockstra-ink">
                    Current Address
                  </h3>
                  <Checkbox
                    label="Same as Current Address"
                    checked={sameAsCurrentAddress}
                    onChange={(checked) => {
                      setSameAsCurrentAddress(checked);
                      if (checked) setPermanentAddress({ ...currentAddress });
                    }}
                  />
                </div>

                <div className="grid gap-2 sm:grid-cols-5">
                  <Input
                    aria-label="Current Address House Number"
                    placeholder="House No."
                    value={currentAddress.houseNumber}
                    onChange={(e) => {
                      const next = { ...currentAddress, houseNumber: e.target.value };
                      setCurrentAddress(next);
                      if (sameAsCurrentAddress) setPermanentAddress(next);
                    }}
                  />
                  <Input
                    aria-label="Current Address Street / Area"
                    placeholder="Street / Area"
                    value={currentAddress.streetArea}
                    onChange={(e) => {
                      const next = { ...currentAddress, streetArea: e.target.value };
                      setCurrentAddress(next);
                      if (sameAsCurrentAddress) setPermanentAddress(next);
                    }}
                  />
                  <Input
                    aria-label="Current Address City"
                    placeholder="City"
                    value={currentAddress.city}
                    onChange={(e) => {
                      const next = { ...currentAddress, city: e.target.value };
                      setCurrentAddress(next);
                      if (sameAsCurrentAddress) setPermanentAddress(next);
                    }}
                  />
                  <Input
                    aria-label="Current Address District"
                    placeholder="District"
                    value={currentAddress.district}
                    onChange={(e) => {
                      const next = { ...currentAddress, district: e.target.value };
                      setCurrentAddress(next);
                      if (sameAsCurrentAddress) setPermanentAddress(next);
                    }}
                  />
                  <Input
                    aria-label="Current Address State"
                    placeholder="State"
                    value={currentAddress.state}
                    onChange={(e) => {
                      const next = { ...currentAddress, state: e.target.value };
                      setCurrentAddress(next);
                      if (sameAsCurrentAddress) setPermanentAddress(next);
                    }}
                  />
                </div>

                <h3 className="pt-1 text-xs font-extrabold uppercase tracking-wide text-mockstra-ink">
                  Permanent Address
                </h3>
                <div className="grid gap-2 sm:grid-cols-5">
                  <Input
                    aria-label="Permanent Address House Number"
                    placeholder="House No."
                    disabled={sameAsCurrentAddress}
                    value={permanentAddress.houseNumber}
                    onChange={(e) =>
                      setPermanentAddress((p) => ({ ...p, houseNumber: e.target.value }))
                    }
                  />
                  <Input
                    aria-label="Permanent Address Street / Area"
                    placeholder="Street / Area"
                    disabled={sameAsCurrentAddress}
                    value={permanentAddress.streetArea}
                    onChange={(e) =>
                      setPermanentAddress((p) => ({ ...p, streetArea: e.target.value }))
                    }
                  />
                  <Input
                    aria-label="Permanent Address City"
                    placeholder="City"
                    disabled={sameAsCurrentAddress}
                    value={permanentAddress.city}
                    onChange={(e) =>
                      setPermanentAddress((p) => ({ ...p, city: e.target.value }))
                    }
                  />
                  <Input
                    aria-label="Permanent Address District"
                    placeholder="District"
                    disabled={sameAsCurrentAddress}
                    value={permanentAddress.district}
                    onChange={(e) =>
                      setPermanentAddress((p) => ({ ...p, district: e.target.value }))
                    }
                  />
                  <Input
                    aria-label="Permanent Address State"
                    placeholder="State"
                    disabled={sameAsCurrentAddress}
                    value={permanentAddress.state}
                    onChange={(e) =>
                      setPermanentAddress((p) => ({ ...p, state: e.target.value }))
                    }
                  />
                </div>
              </div>

              <div className="flex justify-end pt-2">
                <Button type="submit" variant="gradient" size="lg" loading={savingProfile}>
                  Save Profile Changes
                </Button>
              </div>
            </form>
          </div>
        ) : activeTab === 'security' ? (
          <div className="grid gap-6 lg:grid-cols-2">
            {/* Account Status & Reactivation */}
            <section className="mockstra-surface-card space-y-5 p-6">
              <div className="flex items-center justify-between">
                <h2 className="text-lg font-extrabold text-mockstra-ink">
                  Bank Account Protection
                </h2>
                <span
                  className={`rounded-full px-3 py-1 text-xs font-bold ${
                    isAccountActive
                      ? 'bg-mockstra-success/10 text-mockstra-success'
                      : 'bg-mockstra-danger/15 text-mockstra-danger'
                  }`}
                >
                  {isAccountActive ? 'Active' : 'Deactivated'}
                </span>
              </div>

              {isAccountActive ? (
                <div className="space-y-4">
                  <p className="text-sm text-mockstra-muted">
                    Deactivating your Mockstra bank account blocks deposits, withdrawals, transfers,
                    ATM usage, and new card applications without deleting your balance or cards.
                  </p>
                  <Button
                    variant="danger"
                    leftIcon={<ShieldAlert size={15} />}
                    onClick={() => setDeactivateOpen(true)}
                  >
                    Deactivate Bank Account
                  </Button>
                </div>
              ) : (
                <form onSubmit={handleReactivateAccount} className="space-y-4">
                  <AlertBanner
                    tone="warning"
                    title="Reactivate Account"
                    message="Verify your identity via Brevo Email OTP or all three Recovery Questions to restore Active status."
                  />

                  <div className="flex flex-wrap gap-2">
                    <Button
                      variant={reactivationMode === 'otp' ? 'gradient' : 'secondary'}
                      size="sm"
                      leftIcon={<Mail size={14} />}
                      onClick={() => setReactivationMode('otp')}
                    >
                      Email OTP
                    </Button>
                    <Button
                      variant={reactivationMode === 'recovery_questions' ? 'gradient' : 'secondary'}
                      size="sm"
                      leftIcon={<ShieldCheck size={14} />}
                      disabled={!recoveryUnlocked}
                      onClick={() => setReactivationMode('recovery_questions')}
                    >
                      {recoveryUnlocked
                        ? 'Recovery Questions'
                        : 'Recovery Questions (Unlocks on Daily Limit)'}
                    </Button>
                  </div>

                  {otpNotice && <AlertBanner tone="info" message={otpNotice} />}

                  {reactivationMode === 'otp' ? (
                    <div className="space-y-3">
                      <Button
                        variant="gradient"
                        size="sm"
                        loading={otpSending}
                        disabled={cooldownSec > 0}
                        onClick={handleSendReactivationOtp}
                      >
                        {cooldownSec > 0
                          ? `Resend OTP (${cooldownSec}s)`
                          : 'Send Reactivation OTP'}
                      </Button>
                      <PinBoxes
                        length={6}
                        masked={false}
                        label="6-Digit Email OTP"
                        value={reactivationOtp}
                        onChange={setReactivationOtp}
                      />
                    </div>
                  ) : (
                    <div className="space-y-2.5">
                      {storedQuestions.map((qItem) => (
                        <Input
                          key={qItem.questionNumber}
                          label={`Q${qItem.questionNumber}. ${qItem.questionText}`}
                          placeholder="Answer"
                          value={answers[qItem.questionNumber]}
                          onChange={(e) =>
                            setAnswers((prev) => ({
                              ...prev,
                              [qItem.questionNumber]: e.target.value,
                            }))
                          }
                        />
                      ))}
                    </div>
                  )}

                  <Button type="submit" variant="gradient" loading={statusBusy}>
                    Confirm &amp; Reactivate Account
                  </Button>
                </form>
              )}
            </section>

            {/* Secret Hygiene & Credential Reset */}
            <section className="mockstra-surface-card space-y-5 p-6">
              <h2 className="text-lg font-extrabold text-mockstra-ink">
                Credentials &amp; Privacy
              </h2>
              <p className="text-xs text-mockstra-muted">
                For your protection, passwords, recovery answers, OTP hashes, and card PINs are
                stored solely as cryptographic hashes and are never revealed in UI views.
              </p>

              <div className="space-y-3">
                <div className="flex items-center justify-between rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-4 py-3">
                  <span className="text-xs font-bold text-mockstra-ink">Account Password</span>
                  <MaskedSecretBadge label="Password Hash" configured />
                </div>
                <div className="flex items-center justify-between rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-4 py-3">
                  <span className="text-xs font-bold text-mockstra-ink">
                    Recovery Questions (3)
                  </span>
                  <MaskedSecretBadge
                    label="Salted Hashes"
                    configured={Boolean(profile?.recoveryQuestionsConfigured)}
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2.5 pt-2">
                <Link
                  to="/forgot-password"
                  className="inline-flex items-center gap-2 rounded-full border border-mockstra-border bg-white px-5 py-2.5 text-xs font-bold text-mockstra-ink shadow-soft transition hover:bg-mockstra-bg-alt"
                >
                  <KeyRound size={15} />
                  Update / Reset Account Password
                </Link>
                <Button
                  type="button"
                  variant={reEnrollOpen ? 'secondary' : 'gradient'}
                  size="sm"
                  leftIcon={<ShieldCheck size={15} />}
                  onClick={() => {
                    setReEnrollOpen((prev) => !prev);
                    setReEnrollError(null);
                    setReEnrollSuccess(null);
                  }}
                >
                  {reEnrollOpen
                    ? 'Close Recovery Questions Update'
                    : 'Update / Re-enroll Recovery Questions'}
                </Button>
              </div>

              {reEnrollSuccess && <AlertBanner tone="success" message={reEnrollSuccess} />}

              {reEnrollOpen && (
                <form
                  onSubmit={handleReenrollRecoveryQuestions}
                  noValidate
                  className="space-y-3 rounded-2xl border border-mockstra-border bg-mockstra-bg-alt/40 p-4"
                >
                  <p className="text-xs font-bold text-mockstra-ink">
                    Re-enroll Your 3 Security Recovery Questions
                  </p>
                  <p className="text-[11px] text-mockstra-muted">
                    Verify your current account password and a 6-digit Brevo Email OTP to securely
                    replace all three recovery answers.
                  </p>

                  {reEnrollError && <AlertBanner tone="error" message={reEnrollError} />}
                  {reEnrollOtpNotice && <AlertBanner tone="info" message={reEnrollOtpNotice} />}

                  <PasswordInput
                    label="Current Account Password"
                    placeholder="Enter your current account password"
                    value={reEnrollPassword}
                    onChange={(e) => setReEnrollPassword(e.target.value)}
                    required
                  />

                  <div className="flex flex-wrap items-end justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <PinBoxes
                        length={6}
                        masked={false}
                        label="6-Digit Verification OTP"
                        ariaPrefix="Recovery update OTP digit"
                        value={reEnrollOtp}
                        onChange={setReEnrollOtp}
                      />
                    </div>
                    <Button
                      type="button"
                      variant="outlined"
                      size="sm"
                      loading={reEnrollOtpSending}
                      disabled={reEnrollCooldownSec > 0}
                      onClick={handleSendReEnrollOtp}
                    >
                      {reEnrollCooldownSec > 0
                        ? `Resend OTP (${reEnrollCooldownSec}s)`
                        : 'Send Verification OTP'}
                    </Button>
                  </div>

                  <div className="space-y-2.5 pt-1">
                    {storedQuestions.map((qItem) => (
                      <Input
                        key={qItem.questionNumber}
                        label={`New Answer — Q${qItem.questionNumber}. ${qItem.questionText}`}
                        placeholder="Enter new recovery answer"
                        value={reEnrollAnswers[qItem.questionNumber]}
                        onChange={(e) =>
                          setReEnrollAnswers((prev) => ({
                            ...prev,
                            [qItem.questionNumber]: e.target.value,
                          }))
                        }
                      />
                    ))}
                  </div>

                  <div className="flex flex-wrap justify-end gap-2 pt-1">
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        setReEnrollOpen(false);
                        setReEnrollError(null);
                      }}
                    >
                      Cancel
                    </Button>
                    <Button type="submit" variant="gradient" size="sm" loading={reEnrollBusy}>
                      Save New Recovery Questions
                    </Button>
                  </div>
                </form>
              )}
            </section>
          </div>
        ) : activeTab === 'support' ? (
          <div className="grid gap-6 lg:grid-cols-12">
            <section className="mockstra-surface-card space-y-4 p-6 lg:col-span-5">
              <h2 className="inline-flex items-center gap-2 text-lg font-extrabold text-mockstra-ink">
                <LifeBuoy size={18} />
                New Support Request
              </h2>
              <form onSubmit={handleSubmitSupportRequest} className="space-y-3" noValidate>
                <Select
                  label="Category"
                  value={supportCategory}
                  options={[
                    { value: 'general', label: 'General Inquiry' },
                    { value: 'account', label: 'Account & Profile' },
                    { value: 'card', label: 'Cards & ATM' },
                    { value: 'transaction', label: 'Deposits & Transfers' },
                    { value: 'otp_security', label: 'OTP & Security' },
                  ]}
                  onChange={(e) => setSupportCategory(e.target.value as SupportCategory)}
                />
                <Input
                  label="Subject"
                  placeholder="Briefly describe your request"
                  value={supportSubject}
                  onChange={(e) => setSupportSubject(e.target.value)}
                  required
                />
                <div>
                  <label className="mb-1.5 block text-xs font-semibold text-mockstra-ink">
                    Description
                  </label>
                  <textarea
                    rows={4}
                    placeholder="Provide details without sharing passwords, PINs, or OTPs..."
                    value={supportDescription}
                    onChange={(e) => setSupportDescription(e.target.value)}
                    className="w-full rounded-xl border border-mockstra-border bg-white p-3 text-sm text-mockstra-ink placeholder:text-mockstra-muted focus:border-mockstra-periwinkle focus:outline-none focus:ring-2 focus:ring-mockstra-periwinkle/25"
                  />
                </div>
                <Button type="submit" variant="gradient" loading={supportSubmitting}>
                  Submit Support Request
                </Button>
              </form>
            </section>

            <section className="mockstra-surface-card space-y-4 p-6 lg:col-span-7">
              <h2 className="text-lg font-extrabold text-mockstra-ink">Your Support History</h2>
              {supportLoading ? (
                <p className="text-xs text-mockstra-muted">Loading support requests...</p>
              ) : supportRequests.length === 0 ? (
                <p className="text-xs text-mockstra-muted">
                  No support requests submitted yet. Submitted requests are persisted in SQLite under your customer record.
                </p>
              ) : (
                <div className="space-y-3">
                  {supportRequests.map((req) => (
                    <div
                      key={req.requestUid}
                      className="rounded-xl border border-mockstra-border bg-white p-4 space-y-1.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-xs font-bold text-mockstra-ink">
                          {req.requestUid} • {req.category}
                        </span>
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold uppercase ${
                            req.status === 'closed'
                              ? 'bg-slate-100 text-mockstra-muted'
                              : 'bg-emerald-50 text-mockstra-success'
                          }`}
                        >
                          {req.status}
                        </span>
                      </div>
                      <p className="text-sm font-bold text-mockstra-ink">{req.subject}</p>
                      <p className="text-xs text-mockstra-secondary">{req.description}</p>
                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-[11px] text-mockstra-muted">
                        <span>{formatTimestampDisplay(req.createdAt)}</span>
                        {req.status !== 'closed' && (
                          <Button
                            variant="secondary"
                            size="sm"
                            onClick={() => void handleCloseSupportRequest(req.requestUid)}
                          >
                            Mark Closed
                          </Button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        ) : (
          <div className="space-y-6">
            <p className="text-xs text-mockstra-muted">Select a Profile tab above.</p>
          </div>
        )}
      </div>

      {photoUrl && (
        <Modal
          open={photoPreviewOpen}
          onClose={() => setPhotoPreviewOpen(false)}
          title="Profile Photograph"
          subtitle={profile?.fullName ?? 'Customer'}
          size="lg"
        >
          <img
            src={photoUrl}
            alt={`${profile?.fullName ?? 'Customer'} profile photograph`}
            className="mx-auto max-h-[70vh] max-w-full object-contain"
          />
        </Modal>
      )}

      <ConfirmModal
        open={deactivateOpen}
        title="Deactivate Bank Account?"
        description="You can reactivate later using Email OTP or your 3 Security Recovery Questions."
        confirmLabel="Deactivate Account"
        destructive
        loading={statusBusy}
        onConfirm={handleDeactivateAccount}
        onClose={() => setDeactivateOpen(false)}
      />
    </BankingLayout>
  );
}
