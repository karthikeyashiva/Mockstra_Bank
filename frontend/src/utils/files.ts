/** File validation helpers for images (JPG/JPEG/PNG/WebP) and PDF uploads. */

import {
  ALLOWED_IMAGE_MIME_TYPES,
  ALLOWED_PDF_MIME_TYPES,
  DEFAULT_MAX_UPLOAD_BYTES,
} from '@/styles/theme';

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export interface FileValidationResult {
  valid: boolean;
  error?: string;
}

export function validateImageFile(
  file: File,
  maxBytes = DEFAULT_MAX_UPLOAD_BYTES
): FileValidationResult {
  const mime = file.type.toLowerCase();
  const extOk = /\.(jpe?g|png|webp)$/i.test(file.name);
  if (
    (!ALLOWED_IMAGE_MIME_TYPES.includes(mime as (typeof ALLOWED_IMAGE_MIME_TYPES)[number]) &&
      mime !== '') ||
    !extOk
  ) {
    return {
      valid: false,
      error: 'Only JPG, JPEG, PNG, and WebP image files are supported.',
    };
  }
  if (file.size <= 0) {
    return { valid: false, error: 'Selected image file is empty.' };
  }
  if (file.size > maxBytes) {
    return {
      valid: false,
      error: `Image exceeds the maximum allowed size of ${formatBytes(maxBytes)}.`,
    };
  }
  return { valid: true };
}

export function validatePdfFile(
  file: File,
  maxBytes = DEFAULT_MAX_UPLOAD_BYTES
): FileValidationResult {
  const mime = file.type.toLowerCase();
  const extOk = /\.pdf$/i.test(file.name);
  if (
    (!ALLOWED_PDF_MIME_TYPES.includes(mime as (typeof ALLOWED_PDF_MIME_TYPES)[number]) &&
      mime !== '') ||
    !extOk
  ) {
    return {
      valid: false,
      error: 'Only PDF documents (.pdf) are supported.',
    };
  }
  if (file.size <= 0) {
    return { valid: false, error: 'Selected PDF file is empty.' };
  }
  if (file.size > maxBytes) {
    return {
      valid: false,
      error: `PDF exceeds the maximum allowed size of ${formatBytes(maxBytes)}.`,
    };
  }
  return { valid: true };
}

export function validateTextDocFile(
  file: File,
  maxBytes = DEFAULT_MAX_UPLOAD_BYTES
): FileValidationResult {
  const extOk = /\.(txt|md)$/i.test(file.name);
  if (!extOk) {
    return {
      valid: false,
      error: 'Only plain text (.txt) or Markdown (.md) documents are supported.',
    };
  }
  if (file.size <= 0) {
    return { valid: false, error: 'Selected text document is empty.' };
  }
  if (file.size > maxBytes) {
    return {
      valid: false,
      error: `Document exceeds the maximum allowed size of ${formatBytes(maxBytes)}.`,
    };
  }
  return { valid: true };
}
