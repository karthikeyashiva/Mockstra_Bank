import { useEffect, useRef, useState } from 'react';
import { FileText, Image as ImageIcon, Plus, Trash2 } from 'lucide-react';
import type { Gender } from '@/types';
import { formatBytes, validateImageFile, validatePdfFile } from '@/utils/files';
import { CustomerAvatar } from '../brand/CustomerAvatar';

export interface PhotoPdfUploaderProps {
  profilePhotoPreviewUrl: string | null;
  profilePhotoName: string | null;
  gender?: Gender | '' | string | null;
  pdfAttachmentName: string | null;
  pdfAttachmentSize: number | null;
  onImageSelected: (file: File, previewUrl: string) => void;
  onImageRemoved: () => void;
  onPdfSelected: (file: File) => void;
  onPdfRemoved: () => void;
  onImagePreview?: () => void;
  maxBytes?: number;
  disabled?: boolean;
}

/**
 * Circular avatar uploader matching PDF pages 4–6.
 * Clicking "+ Upload Photo" reveals EXACTLY two choices:
 *   1. Photo icon — Upload Image (JPG/JPEG/PNG/WebP, original clarity)
 *   2. PDF icon   — Upload PDF (.pdf)
 * Profile photo and PDF attachment are kept strictly separate.
 */
export function PhotoPdfUploader({
  profilePhotoPreviewUrl,
  profilePhotoName,
  gender,
  pdfAttachmentName,
  pdfAttachmentSize,
  onImageSelected,
  onImageRemoved,
  onPdfSelected,
  onPdfRemoved,
  onImagePreview,
  maxBytes,
  disabled = false,
}: PhotoPdfUploaderProps) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const imageInputRef = useRef<HTMLInputElement>(null);
  const pdfInputRef = useRef<HTMLInputElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!menuOpen) return;
    const onOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onOutside);
    return () => document.removeEventListener('mousedown', onOutside);
  }, [menuOpen]);

  const handleImageChange = (file?: File) => {
    setMenuOpen(false);
    if (!file) return;
    const result = validateImageFile(file, maxBytes);
    if (!result.valid) {
      setError(result.error ?? 'Invalid image file.');
      return;
    }
    setError(null);
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        onImageSelected(file, reader.result);
      }
    };
    reader.readAsDataURL(file);
  };

  const handlePdfChange = (file?: File) => {
    setMenuOpen(false);
    if (!file) return;
    const result = validatePdfFile(file, maxBytes);
    if (!result.valid) {
      setError(result.error ?? 'Invalid PDF document.');
      return;
    }
    setError(null);
    onPdfSelected(file);
  };

  return (
    <div ref={containerRef} className="relative flex flex-col items-center gap-2">
      <div className="relative">
        <button
          type="button"
          disabled={disabled}
          onClick={() => {
            if (profilePhotoPreviewUrl && onImagePreview) {
              onImagePreview();
            } else {
              setMenuOpen((o) => !o);
            }
          }}
          aria-expanded={menuOpen}
          aria-haspopup="menu"
          aria-label="Upload Photo or PDF"
          className="mockstra-gradient-ring group relative flex h-24 w-24 items-center justify-center overflow-hidden rounded-full shadow-soft transition hover:shadow-card-hover disabled:cursor-not-allowed disabled:opacity-60"
        >
          {profilePhotoPreviewUrl ? (
            <img
              src={profilePhotoPreviewUrl}
              alt={profilePhotoName ?? 'Uploaded customer profile'}
              className="h-full w-full object-cover"
            />
          ) : (
            <CustomerAvatar
              gender={gender}
              sizeClass="h-full w-full border-0 shadow-none"
              ariaLabel="Default gender-matched avatar"
            />
          )}
          {!disabled && (
            <span className="absolute bottom-1 right-1 flex h-6 w-6 items-center justify-center rounded-full bg-mockstra-gradient text-mockstra-ink shadow-soft">
              <Plus size={14} strokeWidth={2.5} />
            </span>
          )}
        </button>

        {menuOpen && !disabled && (
          <div
            role="menu"
            aria-label="Upload options"
            className="animate-fade-in absolute left-1/2 top-full z-30 mt-2 w-48 -translate-x-1/2 rounded-2xl border border-mockstra-border bg-white p-1.5 shadow-card-hover"
          >
            <button
              type="button"
              role="menuitem"
              onClick={() => imageInputRef.current?.click()}
              className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-left text-xs font-semibold text-mockstra-ink transition hover:bg-mockstra-gradient-soft"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-mockstra-gradient-soft text-mockstra-purple-deep">
                <ImageIcon size={15} />
              </span>
              <span>Upload Image</span>
            </button>
            <button
              type="button"
              role="menuitem"
              onClick={() => pdfInputRef.current?.click()}
              className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-left text-xs font-semibold text-mockstra-ink transition hover:bg-mockstra-gradient-soft"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-mockstra-danger-bg text-mockstra-danger">
                <FileText size={15} />
              </span>
              <span>Upload PDF</span>
            </button>
          </div>
        )}
      </div>

      <button
        type="button"
        disabled={disabled}
        onClick={() => setMenuOpen((o) => !o)}
        className="inline-flex items-center gap-1 text-xs font-semibold text-mockstra-ink hover:text-mockstra-purple-deep disabled:opacity-60"
      >
        <Plus size={12} />
        <span>Upload Photo</span>
      </button>

      {/* Hidden inputs keeping image and PDF completely distinct */}
      <input
        ref={imageInputRef}
        type="file"
        aria-label="Upload profile image file"
        accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
        className="hidden"
        data-testid="upload-image-input"
        onChange={(e) => {
          handleImageChange(e.target.files?.[0]);
          e.target.value = '';
        }}
      />
      <input
        ref={pdfInputRef}
        type="file"
        aria-label="Upload PDF document file"
        accept=".pdf,application/pdf"
        className="hidden"
        data-testid="upload-pdf-input"
        onChange={(e) => {
          handlePdfChange(e.target.files?.[0]);
          e.target.value = '';
        }}
      />

      {error && (
        <p role="alert" className="max-w-xs text-center text-xs font-medium text-mockstra-danger">
          {error}
        </p>
      )}

      {/* Active attachment badges */}
      <div className="flex flex-wrap items-center justify-center gap-2">
        {profilePhotoPreviewUrl && !disabled && (
          <button
            type="button"
            onClick={onImageRemoved}
            className="inline-flex items-center gap-1 rounded-full border border-mockstra-border bg-white px-2.5 py-0.5 text-[11px] font-medium text-mockstra-danger hover:bg-mockstra-danger-bg"
          >
            <Trash2 size={11} />
            <span>Remove Photo</span>
          </button>
        )}
        {pdfAttachmentName && (
          <div className="inline-flex items-center gap-1.5 rounded-full border border-mockstra-border bg-mockstra-bg-alt px-3 py-1 text-[11px] font-medium text-mockstra-ink">
            <FileText size={12} className="text-mockstra-danger" />
            <span className="max-w-[160px] truncate">{pdfAttachmentName}</span>
            {pdfAttachmentSize !== null && (
              <span className="text-mockstra-muted">({formatBytes(pdfAttachmentSize)})</span>
            )}
            {!disabled && (
              <button
                type="button"
                aria-label="Remove PDF attachment"
                onClick={onPdfRemoved}
                className="ml-0.5 text-mockstra-danger hover:opacity-80"
              >
                <Trash2 size={11} />
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
