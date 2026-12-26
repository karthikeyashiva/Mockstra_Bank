import { useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import {
  AccountNumberBoxes,
  AlertBanner,
  Badge,
  GradientBorderCard,
  MockstraHubBadge,
  MockstraLogo,
  PhotoPdfUploader,
  PinBoxes,
  ReviewDocumentCard,
  ReviewSignaturePreview,
  Sidebar,
  SignaturePad,
  SurfaceCard,
  TopHeader,
  WatermarkCard,
} from '@/components';
import { formatBytes, validateImageFile, validatePdfFile } from '@/utils/files';
import {
  calculateAgeFromIso,
  dmyToIso,
  formatIsoDateDisplay,
  formatTimestampDisplay,
  getTodayIsoDate,
  isoToDmy,
} from '@/utils/dates';
import type { SignatureType } from '@/types';

describe('files.ts utilities', () => {
  it('formats bytes cleanly across B, KB, and MB', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2.0 KB');
    expect(formatBytes(2 * 1024 * 1024)).toBe('2.00 MB');
  });

  it('validates image types, empty files, and size limits', () => {
    const okPng = new File([new Uint8Array([1, 2, 3])], 'avatar.png', { type: 'image/png' });
    const badMime = new File([new Uint8Array([1, 2])], 'avatar.gif', { type: 'image/gif' });
    const emptyPng = new File([], 'empty.png', { type: 'image/png' });
    const bigPng = new File([new Uint8Array(200)], 'big.webp', { type: 'image/webp' });

    expect(validateImageFile(okPng).valid).toBe(true);
    expect(validateImageFile(badMime).valid).toBe(false);
    expect(validateImageFile(emptyPng).valid).toBe(false);
    expect(validateImageFile(bigPng, 100).valid).toBe(false);
  });

  it('validates PDF documents, empty files, and size limits', () => {
    const okPdf = new File([new Uint8Array([37, 80, 68, 70])], 'kyc.pdf', {
      type: 'application/pdf',
    });
    const okPdfNoMime = new File([new Uint8Array([37, 80, 68, 70])], 'kyc2.pdf', { type: '' });
    const badExt = new File([new Uint8Array([1, 2])], 'kyc.txt', { type: 'text/plain' });
    const emptyPdf = new File([], 'empty.pdf', { type: 'application/pdf' });
    const bigPdf = new File([new Uint8Array(500)], 'huge.pdf', { type: 'application/pdf' });

    expect(validatePdfFile(okPdf).valid).toBe(true);
    expect(validatePdfFile(okPdfNoMime).valid).toBe(true);
    expect(validatePdfFile(badExt).valid).toBe(false);
    expect(validatePdfFile(emptyPdf).valid).toBe(false);
    expect(validatePdfFile(bigPdf, 100).valid).toBe(false);
  });
});

describe('dates.ts utilities', () => {
  it('handles today, DMY/ISO conversions, display formatting, and age calculation', () => {
    expect(getTodayIsoDate()).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(isoToDmy('1998-08-15')).toEqual({ year: '1998', month: '08', day: '15' });
    expect(isoToDmy('bad')).toEqual({ year: '', month: '', day: '' });
    expect(dmyToIso('15', '8', '1998')).toBe('1998-08-15');
    expect(dmyToIso('31', '02', '2000')).toBeNull();
    expect(dmyToIso('1', '13', '2000')).toBeNull();
    expect(dmyToIso('aa', '01', '2000')).toBeNull();
    expect(formatIsoDateDisplay('1998-08-15')).toBe('15 / 08 / 1998');
    expect(formatIsoDateDisplay('invalid')).toBe('invalid');
    expect(formatTimestampDisplay('not-a-date')).toBe('not-a-date');
    expect(formatTimestampDisplay('2026-12-22T10:30:00.000Z')).toContain('2026');
    expect(calculateAgeFromIso('2000-01-01')).toBeGreaterThanOrEqual(25);
    expect(calculateAgeFromIso('invalid')).toBeNull();
  });
});

describe('Brand, Card, Feedback, and Review targeted coverage', () => {
  it('renders all MockstraLogo variants and clickable/static MockstraHubBadge', async () => {
    const user = userEvent.setup();
    const onHubClick = vi.fn();
    render(
      <>
        <MockstraLogo variant="square-lg" />
        <MockstraLogo variant="square-sm" />
        <MockstraLogo variant="pill-header" />
        <MockstraLogo variant="auth-header" />
        <MockstraHubBadge />
        <MockstraHubBadge onClick={onHubClick} />
      </>
    );
    expect(screen.getAllByLabelText('Mockstra')).toHaveLength(2);
    expect(screen.getAllByText('Mockstra Bank')).toHaveLength(2);
    await user.click(screen.getByRole('button', { name: /Mockstra hub/i }));
    expect(onHubClick).toHaveBeenCalledTimes(1);
  });

  it('renders SurfaceCard, GradientBorderCard, WatermarkCard, Badge, and dismissible AlertBanner', async () => {
    const user = userEvent.setup();
    const onDismiss = vi.fn();
    render(
      <>
        <SurfaceCard padding="sm">Surface content</SurfaceCard>
        <GradientBorderCard padding="md">Gradient border content</GradientBorderCard>
        <WatermarkCard padding="lg">Watermark content</WatermarkCard>
        <Badge tone="success">Active</Badge>
        <AlertBanner tone="warning" title="Heads up" message="Test warning" onDismiss={onDismiss} />
      </>
    );
    expect(screen.getByText('Surface content')).toBeInTheDocument();
    expect(screen.getByText('Gradient border content')).toBeInTheDocument();
    expect(screen.getByText('Watermark content')).toBeInTheDocument();
    expect(screen.getByText('Active')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Dismiss message' }));
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it('renders ReviewSignaturePreview (type/image/empty) and ReviewDocumentCard', () => {
    render(
      <>
        <ReviewSignaturePreview signatureType="type" typedText="K. Rao" />
        <ReviewSignaturePreview signatureType="draw" imageUrl="data:image/png;base64,abc" />
        <ReviewSignaturePreview signatureType="upload" imageUrl={null} />
        <ReviewDocumentCard filename="kyc_doc.pdf" byteSize={4096} />
      </>
    );
    expect(screen.getByText('K. Rao')).toBeInTheDocument();
    expect(screen.getByAltText('Customer signature')).toBeInTheDocument();
    expect(screen.getByText('No signature provided')).toBeInTheDocument();
    expect(screen.getByText('kyc_doc.pdf')).toBeInTheDocument();
    expect(screen.getByText('(4.0 KB)')).toBeInTheDocument();
  });
});

describe('Interactive upload, signature, pin, account boxes, and nav coverage', () => {
  it('four-digit PIN eye control stays outside the boxes and toggles visibility', async () => {
    const user = userEvent.setup();
    const Harness = () => {
      const [value, setValue] = useState('');
      return <PinBoxes length={4} masked value={value} onChange={setValue} ariaPrefix="Test PIN digit" />;
    };
    render(<Harness />);

    const boxes = screen.getAllByLabelText(/Test PIN digit/i);
    expect(boxes).toHaveLength(4);
    await user.type(boxes[0], '1');
    expect(boxes[0]).toHaveAttribute('type', 'password');
    await user.click(screen.getByRole('button', { name: 'Show PIN' }));
    expect(boxes[0]).toHaveAttribute('type', 'text');
  });

  it('PhotoPdfUploader handles valid/invalid image & PDF selection and removal', async () => {
    const user = userEvent.setup();
    const onImageSelected = vi.fn();
    const onImageRemoved = vi.fn();
    const onPdfSelected = vi.fn();
    const onPdfRemoved = vi.fn();

    const { rerender } = render(
      <PhotoPdfUploader
        profilePhotoPreviewUrl={null}
        profilePhotoName={null}
        pdfAttachmentName={null}
        pdfAttachmentSize={null}
        onImageSelected={onImageSelected}
        onImageRemoved={onImageRemoved}
        onPdfSelected={onPdfSelected}
        onPdfRemoved={onPdfRemoved}
      />
    );

    const imgInput = screen.getByTestId('upload-image-input');
    const pdfInput = screen.getByTestId('upload-pdf-input');

    // Invalid image shows alert
    fireEvent.change(imgInput, {
      target: { files: [new File(['x'], 'bad.gif', { type: 'image/gif' })] },
    });
    expect(screen.getByRole('alert')).toHaveTextContent(/JPG, JPEG, PNG, and WebP/i);

    // Valid image fires callback
    fireEvent.change(imgInput, {
      target: { files: [new File([new Uint8Array([1, 2, 3])], 'me.png', { type: 'image/png' })] },
    });
    await waitFor(() => expect(onImageSelected).toHaveBeenCalledTimes(1));

    // Invalid PDF shows alert
    fireEvent.change(pdfInput, {
      target: { files: [new File(['x'], 'bad.docx', { type: 'application/msword' })] },
    });
    expect(screen.getByRole('alert')).toHaveTextContent(/PDF documents/i);

    // Valid PDF fires callback
    const validPdf = new File([new Uint8Array([37, 80, 68, 70])], 'id.pdf', {
      type: 'application/pdf',
    });
    fireEvent.change(pdfInput, { target: { files: [validPdf] } });
    expect(onPdfSelected).toHaveBeenCalledWith(validPdf);

    // Remove buttons appear when populated
    rerender(
      <PhotoPdfUploader
        profilePhotoPreviewUrl="data:image/png;base64,abc"
        profilePhotoName="me.png"
        pdfAttachmentName="id.pdf"
        pdfAttachmentSize={1024}
        onImageSelected={onImageSelected}
        onImageRemoved={onImageRemoved}
        onPdfSelected={onPdfSelected}
        onPdfRemoved={onPdfRemoved}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Remove Photo' }));
    await user.click(screen.getByRole('button', { name: 'Remove PDF attachment' }));
    expect(onImageRemoved).toHaveBeenCalledTimes(1);
    expect(onPdfRemoved).toHaveBeenCalledTimes(1);
  });

  it('SignaturePad covers draw validation, drawing/save/clear, and upload validation/success', async () => {
    const user = userEvent.setup();
    const onImageSave = vi.fn();
    const onClear = vi.fn();

    function Harness() {
      const [mode, setMode] = useState<SignatureType>('draw');
      const [img, setImg] = useState<string | null>(null);
      return (
        <SignaturePad
          signatureType={mode}
          typedText=""
          imagePreviewUrl={img}
          onTypeChange={setMode}
          onTypedTextChange={() => {}}
          onImageSave={(url, name) => {
            setImg(url);
            onImageSave(url, name);
          }}
          onClear={() => {
            setImg(null);
            onClear();
          }}
        />
      );
    }

    render(<Harness />);

    // Save without stroke shows validation error
    await user.click(screen.getByRole('button', { name: /Save/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(/draw your signature/i);

    // Draw stroke, save, then clear
    const canvas = screen.getByLabelText('Signature drawing canvas');
    fireEvent.pointerDown(canvas, { clientX: 10, clientY: 10, pointerId: 1 });
    fireEvent.pointerMove(canvas, { clientX: 40, clientY: 20, pointerId: 1 });
    fireEvent.pointerUp(canvas, { pointerId: 1 });
    await user.click(screen.getByRole('button', { name: /Save/i }));
    expect(onImageSave).toHaveBeenCalledWith(
      expect.stringContaining('data:image/png'),
      'drawn-signature.png'
    );
    await user.click(screen.getByRole('button', { name: /Clear/i }));
    expect(onClear).toHaveBeenCalledTimes(1);

    // Switch to upload mode via select dropdown
    await user.selectOptions(screen.getByLabelText('Signature mode'), 'upload');
    const fileInput = screen.getByLabelText('Upload signature image file');
    fireEvent.change(fileInput, {
      target: { files: [new File(['x'], 'sig.txt', { type: 'text/plain' })] },
    });
    expect(screen.getByRole('alert')).toHaveTextContent(/JPG, JPEG, PNG, and WebP/i);

    fireEvent.change(fileInput, {
      target: { files: [new File([new Uint8Array([1, 2, 3])], 'sig.png', { type: 'image/png' })] },
    });
    await waitFor(() => expect(onImageSave).toHaveBeenCalledTimes(2));
  });

  it('PinBoxes and AccountNumberBoxes cover typing, paste, backspace, and arrow navigation', () => {
    const onPin = vi.fn();
    const { rerender } = render(
      <PinBoxes length={4} value="12" onChange={onPin} masked ariaPrefix="PIN digit" />
    );
    const pin1 = screen.getByLabelText('PIN digit 1');
    const pin2 = screen.getByLabelText('PIN digit 2');
    const pin3 = screen.getByLabelText('PIN digit 3');
    fireEvent.change(pin3, { target: { value: '9' } });
    expect(onPin).toHaveBeenCalledWith('129');
    fireEvent.paste(pin1, { clipboardData: { getData: () => '4829' } });
    expect(onPin).toHaveBeenCalledWith('4829');
    fireEvent.keyDown(pin2, { key: 'ArrowLeft' });
    fireEvent.keyDown(pin2, { key: 'ArrowRight' });
    rerender(<PinBoxes length={4} value="" onChange={onPin} masked ariaPrefix="PIN digit" />);
    fireEvent.keyDown(screen.getByLabelText('PIN digit 2'), { key: 'Backspace' });

    const onAcct = vi.fn();
    render(<AccountNumberBoxes value="482916375028000" onChange={onAcct} />);
    const d1 = screen.getByLabelText('Account digit 1');
    const d2 = screen.getByLabelText('Account digit 2');
    const d16 = screen.getByLabelText('Account digit 16');
    fireEvent.change(d16, { target: { value: '1' } });
    expect(onAcct).toHaveBeenCalledWith('4829163750280001');
    fireEvent.keyDown(d2, { key: 'ArrowLeft' });
    fireEvent.keyDown(d1, { key: 'ArrowRight' });
  });

  it('Sidebar supports mobile drawer close & collapse toggle; TopHeader logo click fires', async () => {
    const user = userEvent.setup();
    const onToggleCollapse = vi.fn();
    const onCloseMobile = vi.fn();
    const onLogoClick = vi.fn();

    render(
      <>
        <TopHeader
          onLogoClick={onLogoClick}
          notificationProps={{
            notifications: [],
            unreadCount: 0,
            onMarkRead: () => {},
            onMarkAllRead: () => {},
            onViewAll: () => {},
          }}
          profileProps={{
            fullName: 'Preview',
            email: 'preview@mockstra.local',
            onProfile: () => {},
            onNotifications: () => {},
            onSignOut: () => {},
          }}
        />
        <Sidebar
          activeId="dashboard"
          mobileOpen
          collapsed
          onToggleCollapse={onToggleCollapse}
          onCloseMobile={onCloseMobile}
          onNavigate={() => {}}
        />
      </>
    );

    await user.click(screen.getByRole('button', { name: /Mockstra Bank/i }));
    expect(onLogoClick).toHaveBeenCalledTimes(1);
    await user.click(screen.getAllByRole('button', { name: 'Expand sidebar menu' })[0]);
    expect(onToggleCollapse).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole('button', { name: 'Close navigation drawer' }));
    expect(onCloseMobile).toHaveBeenCalledTimes(1);
  });
});
