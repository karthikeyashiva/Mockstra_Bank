import type { ReactNode } from 'react';
import { CheckCircle2, FileText, Lock, ShieldCheck } from 'lucide-react';
import type { SignatureType } from '@/types';
import { formatBytes } from '@/utils/files';

export function ReviewSection({
  stepNumber,
  title,
  headingLevel = 'h2',
  children,
}: {
  stepNumber?: number;
  title: string;
  headingLevel?: 'h2' | 'h3';
  children: ReactNode;
}) {
  const Heading = headingLevel;
  return (
    <section className="space-y-3">
      <div className="flex items-center gap-2.5 rounded-full bg-mockstra-gradient-h px-4 py-1.5 text-mockstra-ink shadow-soft">
        {stepNumber !== undefined && (
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-white/45 text-xs font-bold">
            {stepNumber}
          </span>
        )}
        <Heading className="text-xs font-bold uppercase tracking-wide">{title}</Heading>
      </div>
      <div className="px-1">{children}</div>
    </section>
  );
}

export function ReviewField({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="rounded-xl border border-mockstra-border bg-mockstra-bg-alt/50 px-3 py-2">
      <div className="text-[10px] font-bold uppercase tracking-wide text-mockstra-muted">
        {label}
      </div>
      <div className="mt-0.5 text-sm font-semibold text-mockstra-ink break-words">
        {value || <span className="font-normal text-mockstra-muted">Not provided</span>}
      </div>
    </div>
  );
}

export function VerifiedEmailBadge({ verified }: { verified: boolean }) {
  if (!verified) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-mockstra-warning/35 bg-mockstra-warning-bg px-2.5 py-0.5 text-[11px] font-semibold text-mockstra-warning">
        Not Verified
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-mockstra-success/30 bg-mockstra-success-bg px-2.5 py-0.5 text-[11px] font-semibold text-mockstra-success">
      <CheckCircle2 size={12} />
      <span>Verified</span>
    </span>
  );
}

/** Never renders an actual password, OTP, or card PIN — shows masked status only. */
export function MaskedSecretBadge({
  label,
  configured,
}: {
  label: string;
  configured: boolean;
}) {
  return (
    <div className="flex items-center justify-between rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-2">
      <div className="flex items-center gap-2 text-xs font-semibold text-mockstra-ink">
        <Lock size={14} className="text-mockstra-purple-deep" />
        <span>{label}</span>
      </div>
      <span
        className={`inline-flex items-center gap-1 text-xs font-semibold ${
          configured ? 'text-mockstra-success' : 'text-mockstra-muted'
        }`}
      >
        <ShieldCheck size={13} />
        <span>{configured ? 'Configured (hidden)' : 'Not set'}</span>
      </span>
    </div>
  );
}

export function ReviewSignaturePreview({
  signatureType,
  typedText,
  imageUrl,
}: {
  signatureType: SignatureType;
  typedText?: string | null;
  imageUrl?: string | null;
}) {
  return (
    <div className="flex min-h-[70px] items-center justify-center rounded-xl border border-mockstra-border bg-white px-4 py-2">
      {signatureType === 'type' ? (
        <span className="font-signature text-3xl text-mockstra-ink">
          {typedText || 'Not provided'}
        </span>
      ) : imageUrl ? (
        <img
          src={imageUrl}
          alt="Customer signature"
          className="max-h-14 max-w-full object-contain"
        />
      ) : (
        <span className="text-xs text-mockstra-muted">No signature provided</span>
      )}
    </div>
  );
}

export function ReviewDocumentCard({
  filename,
  byteSize,
}: {
  filename: string;
  byteSize?: number | null;
}) {
  return (
    <div className="inline-flex items-center gap-2 rounded-xl border border-mockstra-border bg-white px-3 py-2 text-xs font-semibold text-mockstra-ink shadow-soft">
      <FileText size={16} className="text-mockstra-danger" />
      <span className="max-w-[240px] truncate">{filename}</span>
      {byteSize !== undefined && byteSize !== null && (
        <span className="font-normal text-mockstra-muted">({formatBytes(byteSize)})</span>
      )}
    </div>
  );
}
