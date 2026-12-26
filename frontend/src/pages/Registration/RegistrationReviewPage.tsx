import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FileCheck2, FilePenLine } from 'lucide-react';
import {
  AlertBanner,
  Button,
  CustomerAvatar,
  MaskedSecretBadge,
  ReviewDocumentCard,
  ReviewField,
  ReviewSection,
  ReviewSignaturePreview,
  VerifiedEmailBadge,
} from '@/components';
import { useAuth } from '@/context/AuthContext';
import { useRegistration } from '@/context/RegistrationContext';
import { useToast } from '@/context/ToastContext';
import { EntryLayout } from '@/layouts/EntryLayout';
import { ApiRequestError } from '@/services/apiClient';
import type { AddressFields } from '@/types';
import { syncAndSubmitRegistration } from './registrationHelpers';

function formatAddressLine(addr: AddressFields): string {
  const parts = [addr.houseNumber, addr.streetArea, addr.city, addr.district, addr.state]
    .map((p) => p.trim())
    .filter(Boolean);
  return parts.length > 0 ? parts.join(', ') : 'Not entered';
}

/** Screen 5: Review Registration Details (shares RegistrationContext state; never exposes secrets). */
export function RegistrationReviewPage() {
  const navigate = useNavigate();
  const { applyAuthenticatedSession } = useAuth();
  const { pushToast } = useToast();
  const { form, ensureSessionToken, resetRegistration } = useRegistration();

  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const dobDisplay =
    form.dobDay && form.dobMonth && form.dobYear
      ? `${form.dobDay.padStart(2, '0')} / ${form.dobMonth.padStart(2, '0')} / ${form.dobYear}`
      : 'Not entered';

  const handleCompleteRegistration = async () => {
    setErrorMsg(null);
    setSubmitting(true);
    try {
      const { data, message } = await syncAndSubmitRegistration(form, ensureSessionToken);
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

  return (
    <EntryLayout
      showBankHeader
      pillLabel="Review Details"
      pillIcon={<FileCheck2 size={15} />}
      maxWidthClass="max-w-3xl"
    >
      <div className="w-full space-y-5">
        <div className="mockstra-surface-card space-y-5 p-5 sm:p-8">
          {errorMsg && (
            <AlertBanner tone="error" title="Complete Registration Check" message={errorMsg} />
          )}

          {/* Profile Photo & PDF Document */}
          <div className="flex flex-col items-center gap-3 border-b border-mockstra-border/70 pb-5">
            {form.profilePhotoPreviewUrl ? (
              <img
                src={form.profilePhotoPreviewUrl}
                alt="Uploaded customer profile"
                className="h-24 w-24 rounded-full border-2 border-mockstra-purple/40 object-cover shadow-soft"
              />
            ) : (
              <CustomerAvatar
                gender={form.gender}
                sizeClass="h-24 w-24"
                ariaLabel="Default customer avatar"
              />
            )}
            <p className="text-xs font-medium text-mockstra-muted">
              {form.profilePhotoPreviewUrl
                ? `Uploaded Photo: ${form.profilePhotoName || 'Customer Photograph'}`
                : form.gender
                  ? `Default ${form.gender} Avatar (no photograph uploaded)`
                  : 'Default Avatar (no photograph uploaded)'}
            </p>

            {form.pdfAttachmentName && (
              <div className="w-full max-w-md">
                <ReviewDocumentCard
                  filename={form.pdfAttachmentName}
                  byteSize={form.pdfAttachmentSize}
                />
              </div>
            )}
          </div>

          <ReviewSection stepNumber={1} title="Personal Identity">
            <ReviewField label="First Name" value={form.firstName} />
            <ReviewField label="Middle Name" value={form.middleName || '—'} />
            <ReviewField label="Last Name" value={form.lastName} />
          </ReviewSection>

          <ReviewSection stepNumber={2} title="Gender & Date of Birth">
            <ReviewField label="Gender" value={form.gender} />
            <ReviewField label="Date of Birth" value={dobDisplay} />
            <ReviewField label="Mobile Number" value={form.mobileNumber || 'Not supplied'} />
          </ReviewSection>

          <ReviewSection stepNumber={4} title="Email Verification">
            <ReviewField label="Email Address" value={form.email} />
            <div className="flex flex-col justify-end rounded-xl border border-mockstra-border/70 bg-mockstra-bg-alt/60 px-3 py-2">
              <span className="text-[11px] font-semibold uppercase tracking-wide text-mockstra-muted">
                Verification Status
              </span>
              <div className="mt-1">
                <VerifiedEmailBadge verified={form.emailVerified} />
              </div>
            </div>
          </ReviewSection>

          <ReviewSection stepNumber={5} title="Address Details">
            <div className="sm:col-span-2">
              <ReviewField
                label="Current Address"
                value={formatAddressLine(form.currentAddress)}
              />
            </div>
            <div className="sm:col-span-2">
              <ReviewField
                label={
                  form.sameAsCurrentAddress
                    ? 'Permanent Address (Same as Current)'
                    : 'Permanent Address'
                }
                value={formatAddressLine(
                  form.sameAsCurrentAddress ? form.currentAddress : form.permanentAddress
                )}
              />
            </div>
          </ReviewSection>

          <ReviewSection stepNumber={6} title="Signature Preview">
            <div className="sm:col-span-2">
              <ReviewSignaturePreview
                signatureType={form.signatureType}
                typedText={form.signatureTypedText}
                imageUrl={form.signatureImagePreviewUrl}
              />
            </div>
          </ReviewSection>

          <ReviewSection stepNumber={7} title="Security Configuration">
            <div className="flex flex-col gap-1 rounded-xl border border-mockstra-border/70 bg-mockstra-bg-alt/60 px-3 py-2">
              <span className="text-[11px] font-semibold uppercase tracking-wide text-mockstra-muted">
                Account Password
              </span>
              <div>
                <MaskedSecretBadge label="Password" configured={form.passwordConfigured} />
              </div>
            </div>
            <div className="flex flex-col gap-1 rounded-xl border border-mockstra-border/70 bg-mockstra-bg-alt/60 px-3 py-2">
              <span className="text-[11px] font-semibold uppercase tracking-wide text-mockstra-muted">
                Recovery Questions (3)
              </span>
              <div>
                <MaskedSecretBadge
                  label="Recovery Answers"
                  configured={form.recoveryQuestionsConfigured}
                />
              </div>
            </div>
          </ReviewSection>
        </div>

        {/* Footer CTA pair */}
        <div className="flex flex-wrap items-center justify-center gap-3.5">
          <Button
            variant="secondary"
            size="lg"
            leftIcon={<FilePenLine size={16} />}
            onClick={() => navigate('/register/modify')}
          >
            Modify Details
          </Button>
          <Button
            variant="gradient"
            size="lg"
            loading={submitting}
            onClick={handleCompleteRegistration}
          >
            Complete Registration
          </Button>
        </div>
      </div>
    </EntryLayout>
  );
}
