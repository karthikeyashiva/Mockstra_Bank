import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import {
  AccountNumberBoxes,
  CardPreview,
  CustomerAvatar,
  DenominationTable,
  MaskedSecretBadge,
  NotificationBell,
  PhotoPdfUploader,
  PinBoxes,
  Sidebar,
  SignaturePad,
  VerifiedEmailBadge,
} from '@/components';
import { createEmptyDenominationCounts } from '@/utils/currency';
import type { SignatureType } from '@/types';

function ControlledDenomination({ includeOneRupee = false }: { includeOneRupee?: boolean }) {
  const [counts, setCounts] = useState(createEmptyDenominationCounts);
  return (
    <DenominationTable
      counts={counts}
      onChange={setCounts}
      includeOneRupee={includeOneRupee}
    />
  );
}

describe('Output 2 reusable components', () => {
  it('DenominationTable calculates totals & words and rejects negative/fractional counts', async () => {
    const user = userEvent.setup();
    render(<ControlledDenomination />);

    const n2000 = screen.getByLabelText('Count for ₹2000 notes');
    const n500 = screen.getByLabelText('Count for ₹500 notes');
    const n100 = screen.getByLabelText('Count for ₹100 notes');

    await user.type(n2000, '1');
    await user.type(n500, '2');
    await user.type(n100, '3');

    expect(screen.getByTestId('denom-amount-2000')).toHaveTextContent('₹2,000.00');
    expect(screen.getByTestId('denom-amount-500')).toHaveTextContent('₹1,000.00');
    expect(screen.getByTestId('denom-amount-100')).toHaveTextContent('₹300.00');
    expect(screen.getByTestId('denom-total')).toHaveTextContent('₹3,300.00');
    expect(screen.getByTestId('denom-amount-words')).toHaveTextContent(
      'Three Thousand Three Hundred Rupees Only'
    );

    // Attempt negative & fractional input — rejected
    fireEvent.change(n2000, { target: { value: '-5' } });
    fireEvent.change(n2000, { target: { value: '1.5' } });
    expect(screen.getByTestId('denom-total')).toHaveTextContent('₹3,300.00');
  });

  it('AccountNumberBoxes renders exactly 16 inputs and supports pasting 16 digits', () => {
    const onChange = vi.fn();
    render(<AccountNumberBoxes value="" onChange={onChange} />);
    const inputs = screen.getAllByRole('textbox');
    expect(inputs).toHaveLength(16);

    fireEvent.paste(inputs[0], {
      clipboardData: { getData: () => '4829163750280001' },
    });
    expect(onChange).toHaveBeenCalledWith('4829163750280001');
  });

  it('PinBoxes renders 4 masked PIN inputs and 6 OTP inputs', () => {
    const { rerender } = render(<PinBoxes length={4} value="" onChange={() => {}} masked />);
    expect(document.querySelectorAll('input[type="password"]')).toHaveLength(4);
    rerender(<PinBoxes length={6} value="" onChange={() => {}} masked={false} />);
    expect(document.querySelectorAll('input[type="text"]')).toHaveLength(6);
  });

  it('PhotoPdfUploader opens menu with exactly Upload Image and Upload PDF', async () => {
    const user = userEvent.setup();
    render(
      <PhotoPdfUploader
        profilePhotoPreviewUrl={null}
        profilePhotoName={null}
        pdfAttachmentName={null}
        pdfAttachmentSize={null}
        onImageSelected={() => {}}
        onImageRemoved={() => {}}
        onPdfSelected={() => {}}
        onPdfRemoved={() => {}}
      />
    );

    await user.click(screen.getByRole('button', { name: /^Upload Photo$/i }));
    const menuItems = screen.getAllByRole('menuitem');
    expect(menuItems).toHaveLength(2);
    expect(menuItems[0]).toHaveTextContent('Upload Image');
    expect(menuItems[1]).toHaveTextContent('Upload PDF');
  });

  it('SignaturePad updates typed handwritten preview and switches to draw mode', async () => {
    const user = userEvent.setup();
    function Harness() {
      const [mode, setMode] = useState<SignatureType>('type');
      const [text, setText] = useState('');
      return (
        <SignaturePad
          signatureType={mode}
          typedText={text}
          imagePreviewUrl={null}
          onTypeChange={setMode}
          onTypedTextChange={setText}
          onImageSave={() => {}}
          onClear={() => {}}
        />
      );
    }
    render(<Harness />);
    await user.type(screen.getByLabelText('Typed signature'), 'Aarav Mehta');
    expect(screen.getByText('Aarav Mehta')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /^Draw$/i }));
    expect(screen.getByLabelText('Signature drawing canvas')).toBeInTheDocument();
  });

  it('Review badges never expose secret values', () => {
    render(
      <>
        <VerifiedEmailBadge verified={false} />
        <MaskedSecretBadge label="Account Password" configured />
      </>
    );
    expect(screen.getByText('Not Verified')).toBeInTheDocument();
    expect(screen.getByText('Configured (hidden)')).toBeInTheDocument();
  });

  it('NotificationBell displays unread badge and triggers mark-all-read', async () => {
    const user = userEvent.setup();
    const onMarkAllRead = vi.fn();
    render(
      <NotificationBell
        unreadCount={1}
        onMarkRead={() => {}}
        onMarkAllRead={onMarkAllRead}
        onViewAll={() => {}}
        notifications={[
          {
            id: 1,
            eventType: 'deposit_completed',
            title: 'Deposit Successful',
            message: 'Credited to savings account.',
            relatedEntityType: 'transaction',
            relatedEntityId: 'MTX1',
            isRead: false,
            readAt: null,
            createdAt: '2026-12-22T15:00:00.000Z',
          },
        ]}
      />
    );
    expect(screen.getByTestId('notif-unread-badge')).toHaveTextContent('1');
    await user.click(screen.getByRole('button', { name: /Notifications/i }));
    await user.click(screen.getByRole('button', { name: /Mark all read/i }));
    expect(onMarkAllRead).toHaveBeenCalledTimes(1);
  });

  it('Sidebar lists all required modules including Money Transfer, Transaction Analytics and AI Assistant', async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    render(<Sidebar activeId="dashboard" onNavigate={onNavigate} />);

    for (const label of [
      'Dashboard',
      'Deposit',
      'Withdraw',
      'ATM',
      'Cards',
      'Transaction Analytics',
      'Money Transfer',
      'AI Assistant',
    ]) {
      expect(screen.getByRole('button', { name: label })).toBeInTheDocument();
    }
    const orderedLabels = screen
      .getAllByRole('button')
      .map((btn) => btn.textContent?.trim())
      .filter(Boolean);
    expect(orderedLabels.indexOf('Money Transfer')).toBe(
      orderedLabels.indexOf('Transaction Analytics') + 1
    );
    expect(screen.queryByRole('button', { name: 'Admin' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Money Transfer' }));
    expect(onNavigate).toHaveBeenCalledWith(
      '/transfer',
      expect.objectContaining({ id: 'transfer' })
    );
    await user.click(screen.getByRole('button', { name: 'Transaction Analytics' }));
    expect(onNavigate).toHaveBeenCalledWith(
      '/analytics',
      expect.objectContaining({ id: 'analytics' })
    );
  });

  it('CardPreview labels simulation context clearly', () => {
    render(<CardPreview cardCategory="debit" cardholderName="TEST HOLDER" />);
    expect(screen.getByText('Mockstra Bank')).toBeInTheDocument();
    expect(screen.getByText('Debit Card')).toBeInTheDocument();
    expect(screen.getByText('Simulation')).toBeInTheDocument();
  });

  it('CustomerAvatar selects gender SVG when no photo exists and falls back cleanly on image error', () => {
    const { rerender } = render(
      <CustomerAvatar name="Rohan" gender="Male" ariaLabel="Rohan avatar" />
    );
    expect(screen.getByLabelText('Rohan avatar').querySelector('svg')).toBeInTheDocument();

    rerender(<CustomerAvatar name="Ananya" gender="Female" ariaLabel="Ananya avatar" />);
    expect(screen.getByLabelText('Ananya avatar').querySelector('svg')).toBeInTheDocument();

    rerender(<CustomerAvatar name="Sam" gender="Prefer not to say" ariaLabel="Sam avatar" />);
    expect(screen.getByLabelText('Sam avatar').querySelector('svg')).toBeInTheDocument();

    rerender(
      <CustomerAvatar
        name="Rohan"
        gender="Male"
        photoUrl="/api/photo.png"
        ariaLabel="Rohan photo"
      />
    );
    const img = screen.getByAltText('Rohan profile');
    expect(img).toHaveAttribute('src', '/api/photo.png');
    fireEvent.error(img);
    expect(screen.queryByAltText('Rohan profile')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Rohan photo').querySelector('svg')).toBeInTheDocument();
  });
});
